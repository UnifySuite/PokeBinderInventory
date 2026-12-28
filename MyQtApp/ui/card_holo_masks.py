"""Adaptador Qt (QImage/QPixmap/QThread) sobre el motor puro de máscaras en MyQtApp.services.images."""

from __future__ import annotations

from collections import OrderedDict
import os
import threading

try:
    import numpy as np
except Exception:
    np = None  # type: ignore[assignment]

from PyQt6.QtCore import QThread, Qt, pyqtSignal
from PyQt6.QtGui import QImage, QPixmap

from MyQtApp.services.images.holo_profiles import (
    ETCH_ENABLED_PROFILES as _ETCH_ENABLED_PROFILES,
    get_profile_zone_tooltip,
)
from MyQtApp.services.images.holo_masks import (
    _CV2_AVAILABLE,
    MASK_SCHEMA_VERSION,
    ETCH_SCHEMA_VERSION,
    CANONICAL_W,
    CANONICAL_H,
    ETCH_W,
    ETCH_H,
    get_active_mask_backend,
    is_mask_engine_available,
    rgba_bytes_to_bgr,
    detect_art_window,
    detect_silver_holo_border,
    resolve_effective_archetype,
    detect_opaque_ui_mask,
    segment_window_subject,
    segment_fullart_subject,
    compose_foil_mask,
    compose_foil_mask_from_rgba,
    compose_etch_normal_map,
    compose_etch_map_from_rgba,
    build_mask_cache_key,
    build_etch_cache_key,
    save_mask_atomically as _save_mask_atomically,
    save_etch_map_atomically as _save_etch_map_atomically,
    get_or_compute_etch_map_from_rgba,
)

_MAX_MASK_CACHE = 128
_MAX_SCALED_MASK_CACHE = 256

_CACHE_LOCK = threading.RLock()
_MASK_QIMAGE_CACHE: "OrderedDict[str, tuple[QImage, bool]]" = OrderedDict()
_SCALED_MASK_CACHE: "OrderedDict[tuple[int, int, int], QImage]" = OrderedDict()


def _touch_lru(cache: OrderedDict, key, value, max_size: int):
    cache[key] = value
    cache.move_to_end(key)
    while len(cache) > max_size:
        cache.popitem(last=False)


def _qimage_to_rgba_buffer(qimg: QImage | None) -> tuple[bytes, int, int, int] | None:
    """Extrae bytes RGBA8888 (copiados de forma segura para cualquier hilo) desde un QImage."""
    if qimg is None or qimg.isNull():
        return None
    img = qimg.convertToFormat(QImage.Format.Format_RGBA8888)
    if img.isNull() or img.width() <= 0 or img.height() <= 0:
        return None
    bpl = img.bytesPerLine()
    ptr = img.constBits()
    ptr.setsize(img.height() * bpl)
    return bytes(ptr), img.width(), img.height(), bpl


def qimage_to_bgr(
    qimg: QImage | None,
    size: tuple[int, int] = (CANONICAL_W, CANONICAL_H),
):
    """Convierte un QImage de forma segura (respetando bytesPerLine) a BGR uint8."""
    extracted = _qimage_to_rgba_buffer(qimg)
    if extracted is None:
        return None
    rgba_bytes, w, h, bpl = extracted
    return rgba_bytes_to_bgr(rgba_bytes, w, h, stride=bpl, target_size=size)


def mask_u8_to_alpha_qimage(mask_u8) -> QImage:
    """Convierte una máscara uint8 (0=mate, 255=foil) directamente a QImage ARGB32 premultiplicada."""
    if np is None or mask_u8 is None:
        return QImage()
    h, w = mask_u8.shape[:2]
    clipped = np.clip(mask_u8, 0, 255).astype(np.uint8)
    premult = np.repeat(clipped[:, :, None], 4, axis=2)
    return QImage(premult.data, w, h, w * 4, QImage.Format.Format_ARGB32_Premultiplied).copy()


def _grayscale_qimage_to_alpha_qimage(gray_qimg: QImage) -> QImage | None:
    """Convierte un QImage cargado desde disco en máscara alfa RGBA."""
    if np is None or gray_qimg is None or gray_qimg.isNull():
        return None
    g = gray_qimg.convertToFormat(QImage.Format.Format_Grayscale8)
    if g.isNull() or g.width() <= 0 or g.height() <= 0:
        return None
    bpl = g.bytesPerLine()
    ptr = g.constBits()
    ptr.setsize(g.height() * bpl)
    arr = np.frombuffer(ptr, dtype=np.uint8).reshape((g.height(), bpl))[:, : g.width()].copy()
    return mask_u8_to_alpha_qimage(arr)


def get_scaled_mask_qimage(mask_qimg: QImage, width: int, height: int) -> QImage:
    """Obtiene una máscara pre-escalada en Format_ARGB32_Premultiplied desde caché LRU."""
    w = max(1, int(width))
    h = max(1, int(height))
    key = (int(mask_qimg.cacheKey()), w, h)
    with _CACHE_LOCK:
        cached = _SCALED_MASK_CACHE.get(key)
        if cached is not None and not cached.isNull():
            _SCALED_MASK_CACHE.move_to_end(key)
            return cached

    if mask_qimg.width() == w and mask_qimg.height() == h:
        scaled = mask_qimg
    else:
        scaled = mask_qimg.scaled(
            w,
            h,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    if scaled.format() != QImage.Format.Format_ARGB32_Premultiplied:
        scaled = scaled.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)

    with _CACHE_LOCK:
        _touch_lru(_SCALED_MASK_CACHE, key, scaled, _MAX_SCALED_MASK_CACHE)
    return scaled


def _build_cache_key(
    pixmap: QPixmap | QImage | None,
    id_api: str | None,
    idioma: str | None,
    profile_key: str,
    is_hd: bool,
) -> tuple[str, str | None]:
    ck = int(pixmap.cacheKey()) if pixmap is not None else 0
    return build_mask_cache_key(id_api, idioma, profile_key, is_hd, fallback_token=ck)


def get_initial_foil_mask(
    pixmap: QPixmap | None,
    id_api: str | None,
    idioma: str | None,
    profile_key: str,
    rarity: str | None = None,
    especial_type: str | None = None,
    stage: str | None = None,
    set_id: str | None = None,
    is_hd: bool = False,
) -> tuple[QImage | None, bool, str]:
    """Obtiene máscara desde memoria/disco o genera al instante la máscara heurística Nivel-1 (<8 ms)."""
    if (
        not is_mask_engine_available()
        or not profile_key
        or profile_key == "matte_none"
        or pixmap is None
        or pixmap.isNull()
    ):
        return None, True, ""

    cache_key, disk_path = _build_cache_key(pixmap, id_api, idioma, profile_key, is_hd)

    with _CACHE_LOCK:
        cached = _MASK_QIMAGE_CACHE.get(cache_key)
        if cached is not None and not cached[0].isNull():
            _MASK_QIMAGE_CACHE.move_to_end(cache_key)
            return cached[0], cached[1], cache_key

    if disk_path and os.path.exists(disk_path):
        loaded_qimg = QImage(disk_path)
        if not loaded_qimg.isNull():
            if loaded_qimg.hasAlphaChannel():
                alpha_qimg = loaded_qimg.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
            else:
                alpha_qimg = _grayscale_qimage_to_alpha_qimage(loaded_qimg)
            if alpha_qimg is not None and not alpha_qimg.isNull():
                with _CACHE_LOCK:
                    _touch_lru(_MASK_QIMAGE_CACHE, cache_key, (alpha_qimg, True), _MAX_MASK_CACHE)
                return alpha_qimg, True, cache_key

    extracted = _qimage_to_rgba_buffer(pixmap.toImage())
    if extracted is None:
        return None, True, ""
    rgba_bytes, w, h, bpl = extracted

    fast_u8 = compose_foil_mask_from_rgba(
        rgba_bytes,
        w,
        h,
        profile_key=profile_key,
        stride=bpl,
        rarity=rarity,
        especial_type=especial_type,
        stage=stage,
        set_id=set_id,
        use_ai=False,
    )
    if fast_u8 is None:
        return None, True, ""

    fast_qimg = mask_u8_to_alpha_qimage(fast_u8)
    with _CACHE_LOCK:
        _touch_lru(_MASK_QIMAGE_CACHE, cache_key, (fast_qimg, False), _MAX_MASK_CACHE)
    return fast_qimg, False, cache_key


class HoloMaskWorker(QThread):
    """Genera en segundo plano la máscara definitiva asistida por IA (rembg/GrabCut) usando QImage seguro."""

    mask_ready = pyqtSignal(str, QImage)

    def __init__(
        self,
        card_qimage: QImage,
        cache_key: str,
        id_api: str | None,
        idioma: str | None,
        profile_key: str,
        rarity: str | None = None,
        especial_type: str | None = None,
        stage: str | None = None,
        set_id: str | None = None,
        is_hd: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self._card_qimage = card_qimage.copy() if card_qimage and not card_qimage.isNull() else QImage()
        self.cache_key = cache_key
        self.id_api = id_api
        self.idioma = idioma
        self.profile_key = profile_key
        self.rarity = rarity
        self.especial_type = especial_type
        self.stage = stage
        self.set_id = set_id
        self.is_hd = bool(is_hd)

    def run(self):
        if (
            not is_mask_engine_available()
            or self._card_qimage.isNull()
            or not self.profile_key
            or self.profile_key == "matte_none"
        ):
            return
        extracted = _qimage_to_rgba_buffer(self._card_qimage)
        if extracted is None:
            return
        rgba_bytes, w, h, bpl = extracted

        refined_u8 = compose_foil_mask_from_rgba(
            rgba_bytes,
            w,
            h,
            profile_key=self.profile_key,
            stride=bpl,
            rarity=self.rarity,
            especial_type=self.especial_type,
            stage=self.stage,
            set_id=self.set_id,
            use_ai=True,
        )
        if refined_u8 is None:
            return

        _, disk_path = build_mask_cache_key(self.id_api, self.idioma, self.profile_key, self.is_hd)
        if disk_path:
            _save_mask_atomically(refined_u8, disk_path)

        refined_qimg = mask_u8_to_alpha_qimage(refined_u8)
        with _CACHE_LOCK:
            _touch_lru(_MASK_QIMAGE_CACHE, self.cache_key, (refined_qimg, True), _MAX_MASK_CACHE)

        try:
            self.mask_ready.emit(self.cache_key, refined_qimg)
        except RuntimeError:
            pass


def get_etch_normal_map(
    pixmap: QPixmap | None,
    id_api: str | None,
    idioma: str | None,
    profile_key: str,
    is_hd: bool = False,
):
    """Obtiene desde caché LRU/disco o genera al instante (<5 ms) el mapa de relieve de la carta."""
    if (
        not is_mask_engine_available()
        or profile_key not in _ETCH_ENABLED_PROFILES
        or pixmap is None
        or pixmap.isNull()
    ):
        return None

    ck = int(pixmap.cacheKey())
    # Consultar caché/disco primero sin convertir QPixmap a QImage si ya está en memoria/disco
    cached = get_or_compute_etch_map_from_rgba(
        None,
        0,
        0,
        id_api=id_api,
        idioma=idioma,
        profile_key=profile_key,
        is_hd=is_hd,
        fallback_token=ck,
    )
    if cached is not None:
        return cached

    extracted = _qimage_to_rgba_buffer(pixmap.toImage())
    if extracted is None:
        return None
    rgba_bytes, w, h, bpl = extracted
    return get_or_compute_etch_map_from_rgba(
        rgba_bytes,
        w,
        h,
        id_api=id_api,
        idioma=idioma,
        profile_key=profile_key,
        is_hd=is_hd,
        stride=bpl,
        fallback_token=ck,
    )


__all__ = [
    "_CV2_AVAILABLE",
    "MASK_SCHEMA_VERSION",
    "ETCH_SCHEMA_VERSION",
    "CANONICAL_W",
    "CANONICAL_H",
    "ETCH_W",
    "ETCH_H",
    "get_active_mask_backend",
    "is_mask_engine_available",
    "qimage_to_bgr",
    "mask_u8_to_alpha_qimage",
    "get_scaled_mask_qimage",
    "detect_art_window",
    "detect_silver_holo_border",
    "resolve_effective_archetype",
    "detect_opaque_ui_mask",
    "segment_window_subject",
    "segment_fullart_subject",
    "compose_foil_mask",
    "compose_foil_mask_from_rgba",
    "compose_etch_normal_map",
    "compose_etch_map_from_rgba",
    "get_initial_foil_mask",
    "HoloMaskWorker",
    "get_profile_zone_tooltip",
    "get_etch_normal_map",
    "build_mask_cache_key",
    "build_etch_cache_key",
]
