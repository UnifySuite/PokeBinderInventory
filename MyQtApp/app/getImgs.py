import hashlib
import io
import os
import re
import sqlite3
import time
import threading
import requests
from PIL import Image
from PyQt6.QtGui import QImage, QPixmap, QPainter, QColor, QFont, QLinearGradient
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QObject, QRunnable, QThreadPool, QRect
from MyQtApp.ui.pixmap_cache import get_cached_pixmap

from MyQtApp.config import (
    ASSETS_DIR,
    DB_PATH,
    EXE_DIR,
    IMAGES_DIR,
    IMAGES_HD_DIR,
    IMAGES_WEBP_DIR,
    TCGDEX_LANG_MAP,
    normalize_lang_code,
    normalize_variant_name,
)

os.makedirs(IMAGES_DIR, exist_ok=True)
os.makedirs(IMAGES_HD_DIR, exist_ok=True)
os.makedirs(IMAGES_WEBP_DIR, exist_ok=True)

# Caché en memoria thread-safe para evitar os.walk e hilos de carga pesados
_cache_lock = threading.RLock()
_image_cache = {}
_cache_initialized = False
_pixmap_cache = {}
_placeholder_cache = {}

# Índice ligero de URLs de imagen por idioma obtenido desde TCGdex (1 petición por idioma/sesión)
_tcgdex_index_lock = threading.Lock()
_tcgdex_image_index = {}  # lang_code -> {card_id_lower: image_base_url}
_failed_downloads: dict[tuple, float] = {}  # key -> monotonic timestamp (TTL 60s para recuperar ante fallos 503/red)
_FAILED_DOWNLOAD_TTL_SEC = 60.0
_MIN_HD_WIDTH_PX = 550

# Caché en memoria de image_url almacenadas en SQLite (Cartas.image_url)
_db_img_lock = threading.Lock()
_db_image_urls = None  # {(id_lower, lang_code): url}
_db_image_urls_any = None  # {id_lower: url}
_db_variant_image_urls = None  # {(id_lower, lang_code, var_norm): url}
_db_variant_image_urls_any = None  # {(id_lower, var_norm): url}

# MD5 exactos de los placeholders "card back" devueltos con HTTP 200 por images.scrydex.com
_KNOWN_PLACEHOLDER_MD5S = {
    "f294d6fb8b51e54d7fb2df30fd76d283",  # scrydex EN small
    "66788e2bfb19d923b2dbd2ebe52ad82c",  # scrydex EN large
    "4539d12ff1be1eadd275a4593c6975ee",  # scrydex EN medium
    "8d6b1f7c375b5d51d9b3980bd413175a",  # scrydex JA small
    "60812dfa6dc695e9d96852e53a228cf1",  # scrydex JA large
    "4a46ee6546fda3f1c66605b96701f7a1",  # scrydex JA medium
}

# Mapeo exacto de set_id TCGdex/alternativos -> set_id oficial pokemontcg.io / Scrydex
TCGDEX_TO_PTCG_SET_MAP = {
    "30th": "me55",
    "me01": "me1",
    "me02": "me2",
    "me02.5": "me2pt5",
    "me03": "me3",
    "me04": "me4",
    "me05": "me5",
    "me05.5": "me55",
    "me06": "me6",
    "sv01": "sv1",
    "sv02": "sv2",
    "sv03": "sv3",
    "sv03.5": "sv3pt5",
    "sv04": "sv4",
    "sv04.5": "sv4pt5",
    "sv05": "sv5",
    "sv06": "sv6",
    "sv06.5": "sv6pt5",
    "sv07": "sv7",
    "sv08": "sv8",
    "sv08.5": "sv8pt5",
    "sv09": "sv9",
    "sv10.5b": "zsv10pt5",
    "sv10.5w": "rsv10pt5",
    "swsh3.5": "swsh35",
    "swsh4.5": "swsh45",
    "swsh4.5sv": "swsh45sv",
    "swsh9.5tg": "swsh9tg",
    "swsh10.5": "pgo",
    "swsh10.5tg": "swsh10tg",
    "swsh11.5tg": "swsh11tg",
    "swsh12.5": "swsh12pt5",
    "swsh12.5gg": "swsh12pt5gg",
    "swsh12.5tg": "swsh12tg",
    "sm3.5": "sm35",
    "sm7.5": "sm75",
    "sm11.5": "sm115",
    "2011bw": "mcd11",
    "2012bw": "mcd12",
    "2014xy": "mcd14",
    "2015xy": "mcd15",
    "2016xy": "mcd16",
    "2017sm": "mcd17",
    "2018sm": "mcd18",
    "2019sm": "mcd19",
    "2021swsh": "mcd21",
    "2022swsh": "mcd22",
    "fut2020": "fut20",
    "lc": "base6",
    "exu": "ex10",
}

# Mapeo exacto set_id -> código Limitless TCG CDN (tpci/{CODE}/{CODE}_{NUM}_R_{LANG}_SM.png)
SET_TO_LIMITLESS_CODE = {
    "me6": "DLR", "me06": "DLR",
    "me55": "30C", "me55c": "30C", "30th": "30C", "me05.5": "30C",
    "me5": "PBL", "me05": "PBL",
    "me4": "CRI", "me04": "CRI",
    "me3": "POR", "me03": "POR",
    "me2pt5": "ASC", "me02.5": "ASC",
    "me2": "PFL", "me02": "PFL",
    "me1": "MEG", "me01": "MEG",
    "mep": "MEP", "mee": "MEE",
    "zsv10pt5": "BLK", "sv10.5b": "BLK",
    "rsv10pt5": "WHT", "sv10.5w": "WHT",
    "sv10": "DRI",
    "sv9": "JTG", "sv09": "JTG",
    "sv8pt5": "PRE", "sv08.5": "PRE",
    "sv8": "SSP", "sv08": "SSP",
    "sv7": "SCR", "sv07": "SCR",
    "sv6pt5": "SFA", "sv06.5": "SFA",
    "sv6": "TWM", "sv06": "TWM",
    "sv5": "TEF", "sv05": "TEF",
    "sv4pt5": "PAF", "sv04.5": "PAF",
    "sv4": "PAR", "sv04": "PAR",
    "sv3pt5": "MEW", "sv03.5": "MEW",
    "sv3": "OBF", "sv03": "OBF",
    "sv2": "PAL", "sv02": "PAL",
    "sv1": "SVI", "sv01": "SVI",
    "svp": "SVP", "sve": "SVE",
    "swsh12pt5": "CRZ", "swsh12.5": "CRZ", "swsh12pt5gg": "CRZ", "swsh12.5gg": "CRZ",
    "swsh12": "SIT", "swsh12tg": "SIT", "swsh12.5tg": "SIT",
    "swsh11": "LOR", "swsh11tg": "LOR", "swsh11.5tg": "LOR",
    "pgo": "PGO", "swsh10.5": "PGO",
    "swsh10": "ASR", "swsh10tg": "ASR", "swsh10.5tg": "ASR",
    "swsh9": "BRS", "swsh9tg": "BRS", "swsh9.5tg": "BRS",
    "swsh8": "FST",
    "cel25": "CEL", "cel25c": "CEL",
    "swsh7": "EVS",
    "swsh6": "CRE",
    "swsh5": "BST",
    "swsh45": "SHF", "swsh4.5": "SHF", "swsh45sv": "SHF", "swsh4.5sv": "SHF",
    "swsh4": "VIV",
    "swsh35": "CPA", "swsh3.5": "CPA",
    "swsh3": "DAA",
    "swsh2": "RCL",
    "swsh1": "SSH",
    "swshp": "SP",
    "sm12": "CEC",
    "sm115": "HIF", "sma": "HIF", "sm11.5": "HIF",
    "sm11": "UNM",
    "sm10": "UNB",
    "det1": "DET",
    "sm9": "TEU",
    "sm8": "LOT",
    "sm75": "DRM", "sm7.5": "DRM",
    "sm7": "CES",
    "sm6": "FLI",
    "sm5": "UPR",
    "sm4": "CIN",
    "sm35": "SLG", "sm3.5": "SLG",
    "sm3": "BUS",
    "sm2": "GRI",
    "sm1": "SUM",
    "smp": "SMP",
    "xy12": "EVO",
    "xy11": "STS",
    "xy10": "FCO",
    "g1": "GEN",
    "xy9": "BKP",
    "xy8": "BKT",
    "xy7": "AOR",
    "xy6": "ROS",
    "dc1": "DCR",
    "xy5": "PRC",
    "xy4": "PHF",
    "xy3": "FFI",
    "xy2": "FLF",
    "xy1": "XY",
    "xy0": "KSS",
    "xyp": "XYP",
    "bw11": "LTR", "bw10": "PLB", "bw9": "PLF", "bw8": "PLS",
    "bw7": "BCR", "dv1": "DRV", "bw6": "DRX", "bw5": "DEX",
    "bw4": "NXD", "bw3": "NVI", "bw2": "EPO", "bw1": "BLW", "bwp": "BWP",
    "col1": "CL", "hgss4": "TM", "hgss3": "UD", "hgss2": "UL", "hgss1": "HS", "hsp": "HSP",
    "pl4": "AR", "pl3": "SV", "pl2": "RR", "pl1": "PL",
    "dp7": "SF", "dp6": "LA", "dp5": "MD", "dp4": "GE", "dp3": "SW", "dp2": "MT", "dp1": "DP", "dpp": "DPP",
    "ex16": "PK", "ex15": "DF", "ex14": "CG", "ex13": "HP", "ex12": "LM", "ex11": "DS",
    "ex10": "UF", "ex9": "EM", "ex8": "DX", "ex7": "TRR", "ex6": "RG", "ex5": "HL",
    "ex4": "MA", "ex3": "DR", "ex2": "SS", "ex1": "RS",
    "ecard3": "SK", "ecard2": "AQ", "ecard1": "EX",
    "base6": "LC", "lc": "LC", "neo4": "N4", "neo3": "N3", "neo2": "N2", "neo1": "N1",
    "gym2": "G2", "gym1": "G1", "base5": "TR", "base4": "B2", "base3": "FO", "base2": "JU", "base1": "BS",
}

_POCKET_SET_RE = re.compile(r"^(?:[ABC]\d+[a-z]?|P-[ABC]|SP1)$")
_LIMITLESS_LANG_MAP = {
    "en": "EN",
    "es": "ES",
    "fr": "FR",
    "pt": "PT",
    "de": "DE",
    "it": "IT",
}

_HTTP_HEADERS = {
    "User-Agent": "PokeBinder/2.4 (https://github.com/UnifySuite/PokeBinderInventory)"
}


def _clean_card_filename(nombre_archivo: str) -> str:
    raw = str(nombre_archivo or "card").lower().replace(" ", "_")
    cleaned = "".join(c for c in raw if c.isalnum() or c == "_")
    return cleaned or "card"


def _init_cache():
    global _cache_initialized
    with _cache_lock:
        if _cache_initialized:
            return
        print("Inicializando caché de imágenes...")
        dirs_to_scan = [IMAGES_DIR, IMAGES_WEBP_DIR]
        used_rust = False
        try:
            import pokebinder_core

            if hasattr(pokebinder_core, "index_image_cache_fast"):
                rust_map = pokebinder_core.index_image_cache_fast([d for d in dirs_to_scan if d])
                _image_cache.update(rust_map)
                used_rust = True
        except Exception:
            used_rust = False

        if not used_rust:
            for d in dirs_to_scan:
                if os.path.exists(d):
                    for root, _, files in os.walk(d):
                        for f in files:
                            full_path = os.path.join(root, f)
                            f_lower = f.lower()
                            _image_cache[f_lower] = full_path
                            try:
                                rel = os.path.relpath(full_path, d).replace("\\", "/").lower()
                                _image_cache[rel] = full_path
                            except Exception:
                                pass
        _cache_initialized = True
        print(f"Caché de imágenes listo con {len(_image_cache)} archivos registrados.")


def register_image_in_cache(full_path: str, base_dir: str = None):
    """Registra una imagen recién descargada en los diccionarios de caché en memoria."""
    if not full_path or not os.path.exists(full_path):
        return
    with _cache_lock:
        f_lower = os.path.basename(full_path).lower()
        _image_cache[f_lower] = full_path
        for root_dir in [base_dir, IMAGES_DIR, IMAGES_WEBP_DIR]:
            if root_dir:
                try:
                    rel = os.path.relpath(full_path, root_dir).replace("\\", "/").lower()
                    if not rel.startswith(".."):
                        _image_cache[rel] = full_path
                except Exception:
                    pass


def get_pixmap_from_zip(relative_path, size=None, id_api=None):
    """
    Carga una imagen desde la carpeta assets/images y la retorna como QPixmap,
    utilizando un caché en memoria para evitar recargas costosas de disco.
    """
    cache_key = (relative_path, size, id_api)
    if cache_key in _pixmap_cache:
        return _pixmap_cache[cache_key]

    try:
        _init_cache()

        rel_path = relative_path.replace("\\\\", "/").lstrip("/")
        base_name = os.path.basename(rel_path)
        name_no_ext, ext = os.path.splitext(base_name)

        raw_name = name_no_ext.lower().replace(" ", "_")
        alnum_name = "".join(c for c in raw_name if c.isalnum() or c == "_")

        name_variants = [raw_name]
        if alnum_name != raw_name:
            name_variants.append(alnum_name)

        clean_id = str(id_api).lower() if id_api else None

        found = None
        candidates_keys = []
        extensions = [".webp", ".png", ".jpg", ".jpeg"]

        for n in name_variants:
            if clean_id:
                for e in extensions:
                    candidates_keys.append(f"{n}_{clean_id}{e}")
            if ext:
                candidates_keys.append(f"{n}{ext.lower()}")
            for e in extensions:
                candidates_keys.append(f"{n}{e}")

        if ext and base_name.lower() not in candidates_keys:
            candidates_keys.append(base_name.lower())

        with _cache_lock:
            for key in candidates_keys:
                if key in _image_cache:
                    found = _image_cache[key]
                    break

            if not found and clean_id:
                suffixes = tuple(f"_{clean_id}{e}" for e in extensions)
                for key, path in _image_cache.items():
                    if key.startswith(("ja/", "zh/", "zh-cn/")) or "_var_" in key:
                        continue
                    if key.endswith(suffixes):
                        found = path
                        break

        if not found:
            for search_dir in [IMAGES_DIR, IMAGES_WEBP_DIR]:
                for n in name_variants:
                    if clean_id:
                        for e in extensions:
                            for target_id in [id_api, clean_id]:
                                posible = os.path.join(search_dir, f"{n}_{target_id}{e}")
                                if os.path.exists(posible):
                                    found = posible
                                    register_image_in_cache(posible, search_dir)
                                    break
                            if found:
                                break
                    if found:
                        break
                if found:
                    break

        if not found:
            return None

        pix = QPixmap(found)
        if pix.isNull():
            return None

        if size:
            pix = pix.scaled(
                size[0],
                size[1],
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )

        _pixmap_cache[cache_key] = pix
        return pix

    except Exception as e:
        print(f"Error al procesar la imagen: {str(e)}")
        return None


def save_bytes_as_webp(image_bytes: bytes, target_path: str, quality=85) -> bool:
    """Convierte cualquier byte de imagen (PNG/JPG/WebP) a formato .webp comprimido."""
    try:
        os.makedirs(os.path.dirname(target_path), exist_ok=True)
        # Si ya viene en formato WebP válido (RIFF....WEBP), guardar directo sin recodificar
        if len(image_bytes) > 12 and image_bytes[:4] == b"RIFF" and image_bytes[8:12] == b"WEBP":
            with open(target_path, "wb") as f:
                f.write(image_bytes)
            return True

        img = Image.open(io.BytesIO(image_bytes))
        if img.mode in ("RGBA", "P"):
            img = img.convert("RGBA")
        else:
            img = img.convert("RGB")
        img.save(target_path, "WEBP", quality=quality, optimize=True)
        return True
    except Exception as e:
        print(f"Error convirtiendo a WebP: {e}")
        return False


def save_bytes_as_png(image_bytes: bytes, target_path: str) -> bool:
    """Guarda cualquier byte de imagen (PNG/WebP/JPG) en alta definición en formato .png en assets/images_hd."""
    try:
        os.makedirs(os.path.dirname(target_path), exist_ok=True)
        img = Image.open(io.BytesIO(image_bytes))
        if img.mode != "RGBA":
            img = img.convert("RGBA")
        # compress_level=2 es ~6x más rápido que optimize=True y evita retrasos al abrir zoom HD
        img.save(target_path, "PNG", compress_level=2)
        return True
    except Exception as e:
        print(f"Error guardando PNG HD: {e}")
        return False


def _variant_slug(variante: str | None) -> str:
    v = normalize_variant_name(variante)
    if not v or v == "Normal":
        return ""
    return "".join(c for c in v.lower().replace(" ", "_") if c.isalnum() or c == "_")


def get_hd_pixmap(id_api, nombre_archivo=None, idioma="es", size=None, variante=None):
    """Busca y retorna la versión en alta definición (.png) guardada localmente en assets/images_hd."""
    if not id_api:
        return None

    lang_code = normalize_lang_code(idioma)
    clean_id = str(id_api).lower()
    clean_name = _clean_card_filename(nombre_archivo)
    vslug = _variant_slug(variante)

    candidates = []
    if vslug:
        candidates.extend([
            os.path.join(IMAGES_HD_DIR, lang_code, f"{clean_name}_{clean_id}_var_{vslug}_hires.png"),
            os.path.join(IMAGES_HD_DIR, f"{clean_name}_{clean_id}_var_{vslug}_hires.png"),
        ])
    else:
        candidates.extend([
            os.path.join(IMAGES_HD_DIR, lang_code, f"{clean_name}_{clean_id}_hires.png"),
            os.path.join(IMAGES_HD_DIR, lang_code, f"{clean_name}_{clean_id}.png"),
            os.path.join(IMAGES_HD_DIR, f"{clean_name}_{clean_id}_hires.png"),
            os.path.join(IMAGES_HD_DIR, f"{clean_name}_{clean_id}.png"),
        ])

    for path in candidates:
        if os.path.exists(path):
            pix = (
                get_cached_pixmap(path, size[0], size[1], keep_aspect=True, smooth=True)
                if size
                else get_cached_pixmap(path)
            )
            if pix and not pix.isNull():
                return pix

    if vslug and not get_variant_image_url(id_api, lang_code, variante):
        return get_hd_pixmap(id_api, nombre_archivo=nombre_archivo, idioma=idioma, size=size, variante=None)
    return None


def get_webp_pixmap(id_api, nombre_archivo=None, idioma="es", size=None, allow_lang_fallback=True, variante=None):
    """Busca y retorna la versión comprimida en .webp/png/jpg de la carta según idioma y variante."""
    if not id_api:
        return None

    lang_code = normalize_lang_code(idioma)
    clean_id = str(id_api).lower()
    clean_name = _clean_card_filename(nombre_archivo)
    vslug = _variant_slug(variante)

    # 1. Probar primero si ya tenemos versión HD guardada localmente
    hd_pix = get_hd_pixmap(id_api, nombre_archivo, idioma, size, variante=variante)
    if hd_pix and not hd_pix.isNull():
        return hd_pix

    _init_cache()

    if vslug:
        var_keys = [
            f"{lang_code}/{clean_name}_{clean_id}_var_{vslug}.webp",
            f"{lang_code}/{clean_name}_{clean_id}_var_{vslug}.png",
        ]
        with _cache_lock:
            for k in var_keys:
                path = _image_cache.get(k)
                if path and os.path.exists(path):
                    pix = (
                        get_cached_pixmap(path, size[0], size[1], keep_aspect=True, smooth=True)
                        if size
                        else get_cached_pixmap(path)
                    )
                    if pix and not pix.isNull():
                        return pix

    is_western = lang_code in ("en", "es", "fr", "pt")
    possible_keys = [
        f"{lang_code}/{clean_name}_{clean_id}.webp",
        f"{lang_code}/{clean_name}_{clean_id}.png",
    ]
    if allow_lang_fallback and is_western:
        possible_keys.extend([
            f"en/{clean_name}_{clean_id}.webp",
            f"es/{clean_name}_{clean_id}.webp",
            f"{clean_name}_{clean_id}.webp",
            f"{clean_name}_{clean_id}.png",
        ])

    with _cache_lock:
        for k in possible_keys:
            path = _image_cache.get(k)
            if path and os.path.exists(path):
                pix = (
                    get_cached_pixmap(path, size[0], size[1], keep_aspect=True, smooth=True)
                    if size
                    else get_cached_pixmap(path)
                )
                if pix and not pix.isNull():
                    return pix

    if allow_lang_fallback and is_western:
        pix = get_pixmap_from_zip(clean_name, size=size, id_api=clean_id)
        if pix and not pix.isNull():
            return pix

    return None


def has_exact_lang_image(id_api, nombre_archivo=None, idioma="es", variante=None) -> bool:
    """Verifica rápidamente si existe una imagen local exacta para ese id_api, idioma y variante."""
    if not id_api:
        return False
    _init_cache()
    lang_code = normalize_lang_code(idioma)
    clean_id = str(id_api).lower()
    clean_name = _clean_card_filename(nombre_archivo)
    vslug = _variant_slug(variante)
    if vslug and get_variant_image_url(id_api, lang_code, variante):
        hd_cand = os.path.join(IMAGES_HD_DIR, lang_code, f"{clean_name}_{clean_id}_var_{vslug}_hires.png")
        if os.path.exists(hd_cand):
            return True
        with _cache_lock:
            for ext in (".webp", ".png", ".jpg"):
                k = f"{lang_code}/{clean_name}_{clean_id}_var_{vslug}{ext}"
                if k in _image_cache and os.path.exists(_image_cache[k]):
                    return True
        return False
    with _cache_lock:
        for ext in (".webp", ".png", ".jpg"):
            k = f"{lang_code}/{clean_name}_{clean_id}{ext}"
            if k in _image_cache and os.path.exists(_image_cache[k]):
                return True
    return False


def get_card_placeholder_pixmap(size=(120, 170), card_name: str = "") -> QPixmap:
    """Genera un placeholder limpio basado en card_back.png mientras se descarga el .webp."""
    w, h = int(size[0]), int(size[1])
    base_key = (w, h)
    base_pix = _placeholder_cache.get(base_key)

    if base_pix is None:
        card_back_candidates = [
            os.path.join(ASSETS_DIR, "card_back.png"),
            os.path.join(EXE_DIR, "assets", "card_back.png"),
        ]
        loaded = None
        for p in card_back_candidates:
            if os.path.exists(p):
                tmp = QPixmap(p)
                if not tmp.isNull():
                    loaded = tmp.scaled(
                        w, h,
                        Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                    break

        if loaded is None:
            loaded = QPixmap(w, h)
            loaded.fill(Qt.GlobalColor.transparent)
            p = QPainter(loaded)
            grad = QLinearGradient(0, 0, w, h)
            grad.setColorAt(0.0, QColor("#2a2038"))
            grad.setColorAt(1.0, QColor("#4a2d4c"))
            p.fillRect(0, 0, w, h, grad)
            p.end()

        _placeholder_cache[base_key] = loaded
        base_pix = loaded

    if not card_name:
        return base_pix

    result = QPixmap(base_pix)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    bar_h = max(24, int(h * 0.22))
    bar_rect = QRect(4, h - bar_h - 4, w - 8, bar_h)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(15, 23, 42, 200))
    painter.drawRoundedRect(bar_rect, 6, 6)

    painter.setPen(QColor("#f8fafc"))
    font = QFont("Segoe UI", max(7, min(9, int(w / 14))), QFont.Weight.Bold)
    painter.setFont(font)
    display_name = card_name if len(card_name) <= 18 else card_name[:16] + "..."
    painter.drawText(bar_rect, Qt.AlignmentFlag.AlignCenter, display_name)
    painter.end()
    return result


def invalidate_db_image_url_cache():
    """Invalida el caché en memoria de Cartas.image_url y carta_variante_imagenes tras una sincronización."""
    global _db_image_urls, _db_image_urls_any, _db_variant_image_urls, _db_variant_image_urls_any
    with _db_img_lock:
        _db_image_urls = None
        _db_image_urls_any = None
        _db_variant_image_urls = None
        _db_variant_image_urls_any = None
    _failed_downloads.clear()


def _load_db_variant_image_urls():
    global _db_variant_image_urls, _db_variant_image_urls_any
    with _db_img_lock:
        if _db_variant_image_urls is not None:
            return _db_variant_image_urls, _db_variant_image_urls_any
        by_lang = {}
        by_any = {}
        if DB_PATH and os.path.exists(DB_PATH):
            try:
                conn = sqlite3.connect(DB_PATH, timeout=5)
                cur = conn.cursor()
                has_tbl = cur.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='carta_variante_imagenes'"
                ).fetchone()
                if has_tbl:
                    for cid, lang, var, url in cur.execute(
                        "SELECT id_api, idioma, variante, image_url FROM carta_variante_imagenes WHERE image_url IS NOT NULL AND image_url != ''"
                    ).fetchall():
                        if not cid or not var or not url:
                            continue
                        cl = str(cid).lower()
                        lc = normalize_lang_code(lang or "en")
                        vn = normalize_variant_name(var)
                        by_lang[(cl, lc, vn)] = url
                        if (cl, vn) not in by_any or lc == "en":
                            by_any[(cl, vn)] = url
                conn.close()
            except Exception:
                pass
        _db_variant_image_urls = by_lang
        _db_variant_image_urls_any = by_any
        return _db_variant_image_urls, _db_variant_image_urls_any


def get_variant_image_url(id_api: str | None, idioma: str = "es", variante: str | None = None) -> str | None:
    """Devuelve la URL de imagen específica para una variante (Poké Ball, Master Ball, Reverse, etc.) si existe."""
    if not id_api or not variante:
        return None
    vn = normalize_variant_name(variante)
    if vn == "Normal":
        return None
    lang_code = normalize_lang_code(idioma)
    cl = str(id_api).lower()
    canon = tcgdex_to_pokemontcg_id(id_api).lower()
    by_lang, _by_any = _load_db_variant_image_urls()
    exact = by_lang.get((cl, lang_code, vn))
    if exact:
        return exact
    if lang_code in ("en", "es", "fr", "pt"):
        return (
            by_lang.get((canon, lang_code, vn))
            or by_lang.get((cl, "en", vn))
            or by_lang.get((canon, "en", vn))
        )
    return None


def get_available_variant_images(id_api: str | None, idioma: str = "es") -> dict[str, str]:
    """Retorna {variante_normalizada: image_url} con las variantes que poseen escaneo propio para esta carta."""
    if not id_api:
        return {}
    lang_code = normalize_lang_code(idioma)
    cl = str(id_api).lower()
    canon = tcgdex_to_pokemontcg_id(id_api).lower()
    by_lang, _by_any = _load_db_variant_image_urls()
    found = {}
    if lang_code in ("en", "es", "fr", "pt"):
        for (cid, lc, var), url in by_lang.items():
            if cid in (cl, canon) and lc == "en":
                found[var] = url
        for (cid, lc, var), url in by_lang.items():
            if cid in (cl, canon) and lc == lang_code:
                found[var] = url
    else:
        for (cid, lc, var), url in by_lang.items():
            if cid == cl and lc == lang_code:
                found[var] = url
    return found


def _load_db_image_urls():
    global _db_image_urls, _db_image_urls_any
    with _db_img_lock:
        if _db_image_urls is not None:
            return _db_image_urls, _db_image_urls_any
        by_lang = {}
        by_any = {}
        if DB_PATH and os.path.exists(DB_PATH):
            try:
                conn = sqlite3.connect(DB_PATH, timeout=5)
                cur = conn.cursor()
                cols = {r[1] for r in cur.execute("PRAGMA table_info(Cartas)").fetchall()}
                if "image_url" in cols:
                    for cid, lang, url in cur.execute(
                        "SELECT id_api, idioma, image_url FROM Cartas WHERE image_url IS NOT NULL AND image_url != ''"
                    ).fetchall():
                        if not cid or not url:
                            continue
                        cl = str(cid).lower()
                        lc = normalize_lang_code(lang or "en")
                        by_lang[(cl, lc)] = url
                        if cl not in by_any or lc == "en":
                            by_any[cl] = url
                conn.close()
            except Exception:
                pass
        _db_image_urls = by_lang
        _db_image_urls_any = by_any
        return _db_image_urls, _db_image_urls_any


def _is_valid_image_response(resp: requests.Response) -> bool:
    """Valida que la respuesta HTTP contiene una imagen real y NO un placeholder o página HTML."""
    if resp is None or resp.status_code != 200:
        return False
    content = resp.content
    if not content or len(content) < 300:
        return False
    ct = (resp.headers.get("content-type") or "").lower()
    if ct and not (ct.startswith("image/") or "octet-stream" in ct):
        return False
    # Rechazar placeholders conocidos de Scrydex (HTTP 200 con dorso genérico)
    digest = hashlib.md5(content).hexdigest()
    if digest in _KNOWN_PLACEHOLDER_MD5S:
        return False
    # Comprobar firmas básicas de imagen (WebP, PNG, JPEG, GIF)
    if (
        (len(content) > 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP")
        or content[:8] == b"\x89PNG\r\n\x1a\n"
        or content[:2] == b"\xff\xd8"
        or content[:6] in (b"GIF87a", b"GIF89a")
    ):
        return True
    try:
        img = Image.open(io.BytesIO(content))
        img.verify()
        return True
    except Exception:
        return False


def _upgrade_url_for_hires(url: str) -> list[str]:
    """Devuelve variantes en alta resolución (preferidas primero) para una URL de imagen dada."""
    if not url:
        return []
    out = []
    if "assets.tcgdex.net/" in url:
        base = re.sub(r"/(low|high)\.(webp|png|jpg)$", "", url)
        out.extend([f"{base}/high.png", f"{base}/high.webp", f"{base}/low.webp"])
    elif "images.scrydex.com/pokemon/" in url:
        base = re.sub(r"/(small|medium|large)$", "", url)
        out.extend([f"{base}/large", f"{base}/medium", f"{base}/small"])
    elif "images.pokemontcg.io/" in url:
        if url.endswith(".png") and not url.endswith("_hires.png"):
            out.append(url[:-4] + "_hires.png")
        out.append(url)
    elif "limitlesstcg.nyc3.cdn.digitaloceanspaces.com/" in url:
        # En Limitless TCG: .png sin sufijo = 736x1024 Full HD; _LG.png = 460x640; _SM.png = 274x381
        if url.endswith("_SM.png"):
            out.append(url[:-7] + ".png")
            out.append(url[:-7] + "_LG.png")
        elif url.endswith("_LG.png"):
            out.append(url[:-7] + ".png")
        elif url.endswith("_SM.webp"):
            out.append(url[:-8] + ".webp")
        out.append(url)
    elif "tcgplayer-cdn.tcgplayer.com/product/" in url:
        m = re.search(r"/product/(\d+)", url)
        if m:
            pid = m.group(1)
            out.append(f"https://tcgplayer-cdn.tcgplayer.com/product/{pid}_in_1000x1000.jpg")
            out.append(f"https://tcgplayer-cdn.tcgplayer.com/product/{pid}_in_400x400.jpg")
        out.append(url)
    else:
        out.append(url)
    return out


def tcgdex_to_pokemontcg_id(id_api: str) -> str:
    """Convierte IDs estilo TCGdex (ej. sv03.5-001, swsh9.5tg-TG14, 30th-071) a formato pokemontcg.io/Scrydex."""
    if not id_api or "-" not in id_api:
        return id_api or ""
    set_part, num_part = id_api.split("-", 1)
    s_raw = set_part.lower()
    if s_raw in TCGDEX_TO_PTCG_SET_MAP:
        s = TCGDEX_TO_PTCG_SET_MAP[s_raw]
    else:
        # ej. sv03.5 -> sv3pt5, sv01 -> sv1, swsh12.5 -> swsh12pt5
        s = re.sub(r"^([a-z]+)0+(\d)", r"\1\2", s_raw)
        s = s.replace(".", "pt")
    n = num_part.lstrip("0") if num_part.isdigit() else num_part
    n = n or "0"
    return f"{s}-{n}"


def _build_limitless_urls(id_api: str, lang_code: str, set_id: str | None = None, number: str | None = None, hires: bool = False) -> list[str]:
    """Construye URLs candidatas de Limitless TCG CDN (internacional multi-idioma, JP y Pocket)."""
    urls = []
    if not id_api:
        return urls
    s_part = set_id or (id_api.split("-", 1)[0] if "-" in id_api else "")
    n_part = number or (id_api.split("-", 1)[1] if "-" in id_api else "")
    if not s_part or not n_part:
        return urls

    # 1. Pokémon TCG Pocket (A1..A4b, B1..B4b, C1..C2, P-A..P-C)
    if _POCKET_SET_RE.match(s_part):
        n_pad = n_part.zfill(3) if n_part.isdigit() else n_part
        if hires:
            urls.append(f"https://limitlesstcg.nyc3.cdn.digitaloceanspaces.com/pocket/{s_part}/{s_part}_{n_pad}_EN.webp")
        urls.append(f"https://limitlesstcg.nyc3.cdn.digitaloceanspaces.com/pocket/{s_part}/{s_part}_{n_pad}_EN_SM.webp")
        return urls

    # 2. Cartas japonesas (/tpc/{SET}/...) — exclusivo para JA (ZH posee numeración propia en promos y sets TW)
    if lang_code == "ja":
        # En Limitless JP los números suelen ir sin ceros a la izquierda (o 3 dígitos para algunos sets)
        jp_set = s_part
        if jp_set.lower() == "sv-p":
            jp_set = "SVP"
        n_clean = n_part.lstrip("0") or "0" if n_part.isdigit() else n_part
        n_pad = n_part.zfill(3) if n_part.isdigit() else n_part
        for nc in dict.fromkeys([n_clean, n_pad]):
            if hires:
                urls.append(f"https://limitlesstcg.nyc3.cdn.digitaloceanspaces.com/tpc/{jp_set}/{jp_set}_{nc}_R_JP.png")
                urls.append(f"https://limitlesstcg.nyc3.cdn.digitaloceanspaces.com/tpc/{jp_set}/{jp_set}_{nc}_R_JP_LG.png")
            urls.append(f"https://limitlesstcg.nyc3.cdn.digitaloceanspaces.com/tpc/{jp_set}/{jp_set}_{nc}_R_JP_SM.png")
        return urls

    # 3. Cartas internacionales (/tpci/{CODE}/{CODE}_{NUM}_R_{LANG}_SM.png)
    lim_code = SET_TO_LIMITLESS_CODE.get(s_part.lower())
    if not lim_code:
        ptcg = tcgdex_to_pokemontcg_id(id_api)
        if "-" in ptcg:
            lim_code = SET_TO_LIMITLESS_CODE.get(ptcg.split("-", 1)[0].lower())
    if not lim_code:
        return urls

    # Normalizar número para Limitless:
    # - Promos como SWSH202 -> 202, XY04 -> 004, SM12 -> 012, SVP001 -> 001
    num_candidates = []
    raw_n = str(n_part).strip()
    m_promo = re.match(r"^(?:SWSH|XY|SM|BW|HGSS|DP|SVP|MEP)0*(\d+[a-z]?)$", raw_n, re.IGNORECASE)
    if m_promo:
        digits = m_promo.group(1)
        if digits.isdigit():
            num_candidates.append(digits.zfill(3))
            num_candidates.append(digits)
        else:
            num_candidates.append(digits)
    elif raw_n.isdigit():
        num_candidates.append(raw_n.zfill(3))
        if raw_n.lstrip("0"):
            num_candidates.append(raw_n.lstrip("0"))
    else:
        num_candidates.append(raw_n)

    lim_langs = []
    native_lim = _LIMITLESS_LANG_MAP.get(lang_code)
    if native_lim:
        lim_langs.append(native_lim)
    if "EN" not in lim_langs:
        lim_langs.append("EN")

    suffixes = (".png", "_LG.png", "_SM.png") if hires else ("_SM.png", "_LG.png")
    for ll in lim_langs:
        for nc in dict.fromkeys(num_candidates):
            for suf in suffixes:
                urls.append(f"https://limitlesstcg.nyc3.cdn.digitaloceanspaces.com/tpci/{lim_code}/{lim_code}_{nc}_R_{ll}{suf}")
    return urls


def _build_scrydex_urls(id_api: str, lang_code: str, set_id: str | None = None, number: str | None = None, hires: bool = False) -> list[str]:
    """Construye URLs candidatas de Scrydex CDN (occidentales y JA)."""
    urls = []
    if not id_api or "-" not in id_api:
        return urls
    if lang_code in ("zh", "zh-cn"):
        return urls
    size_order = ("large", "medium", "small") if hires else ("small", "medium")
    if lang_code == "ja":
        s_part = (set_id or id_api.split("-", 1)[0]).lower().replace("-", "")
        n_part = number or id_api.split("-", 1)[1]
        n_clean = n_part.lstrip("0") or "0" if n_part.isdigit() else n_part
        for sz in size_order:
            urls.append(f"https://images.scrydex.com/pokemon/{s_part}_ja-{n_clean}/{sz}")
        return urls

    ptcg_id = tcgdex_to_pokemontcg_id(id_api)
    if ptcg_id and "-" in ptcg_id:
        for sz in size_order:
            urls.append(f"https://images.scrydex.com/pokemon/{ptcg_id}/{sz}")
    return urls


def build_candidate_image_urls(
    id_api: str,
    idioma: str = "es",
    set_id: str | None = None,
    number: str | None = None,
    hires: bool = False,
) -> list[str]:
    """
    Construye una lista ordenada y deduplicada de URLs candidatas consultando 6 fuentes:
    1. URL verificada guardada en SQLite (Cartas.image_url)
    2. Índice TCGdex idioma nativo (assets.tcgdex.net)
    3. Limitless TCG CDN en idioma nativo (ES/FR/PT/EN/JA/Pocket)
    4. Scrydex CDN (images.scrydex.com, con mapeo completo de sets + soporte JA)
    5. Pokémon TCG CDN (images.pokemontcg.io, con mapeo completo de sets)
    6. Fallbacks EN (TCGdex EN + DB EN)
    """
    lang_code = normalize_lang_code(idioma)
    clean_id = str(id_api).lower()
    urls = []

    # 1. URL directa almacenada en la BD
    by_lang, by_any = _load_db_image_urls()
    db_url = by_lang.get((clean_id, lang_code))
    if db_url:
        if hires:
            urls.extend(_upgrade_url_for_hires(db_url))
        else:
            urls.append(db_url)

    # 2. Índice TCGdex del idioma nativo
    idx_native = _get_tcgdex_image_index(lang_code)
    base_native = idx_native.get(clean_id)
    if base_native:
        if hires:
            urls.extend([f"{base_native}/high.png", f"{base_native}/high.webp", f"{base_native}/low.webp"])
        else:
            urls.extend([f"{base_native}/low.webp", f"{base_native}/high.webp"])

    # 3. Limitless TCG CDN (nativo ES/FR/PT/EN/JA/Pocket)
    urls.extend(_build_limitless_urls(id_api, lang_code, set_id=set_id, number=number, hires=hires))

    # 4. Scrydex CDN (cubre ME1..ME6, ME55, MEP, SWSH TG, SV, JA...)
    urls.extend(_build_scrydex_urls(id_api, lang_code, set_id=set_id, number=number, hires=hires))

    # 5. Pokémon TCG CDN (images.pokemontcg.io) con alias completo
    is_western = lang_code in ("en", "es", "fr", "pt")

    # 5. Pokémon TCG CDN (images.pokemontcg.io) SOLO para sets occidentales que comparten numeración
    if is_western:
        ptcg_id = tcgdex_to_pokemontcg_id(id_api)
        if "-" in ptcg_id:
            p_set, p_num = ptcg_id.split("-", 1)
            if hires:
                urls.append(f"https://images.pokemontcg.io/{p_set}/{p_num}_hires.png")
            urls.append(f"https://images.pokemontcg.io/{p_set}/{p_num}.png")
        if set_id and number:
            mapped_s = TCGDEX_TO_PTCG_SET_MAP.get(str(set_id).lower(), str(set_id))
            num_clean = str(number).lstrip("0") if str(number).isdigit() else str(number)
            if hires:
                urls.append(f"https://images.pokemontcg.io/{mapped_s}/{num_clean or number}_hires.png")
            urls.append(f"https://images.pokemontcg.io/{mapped_s}/{num_clean or number}.png")

    # 6. Fallbacks EN (SOLO para idiomas occidentales es/fr/pt, nunca hacia sets asiáticos con numeración distinta)
    if is_western and lang_code != "en":
        idx_en = _get_tcgdex_image_index("en")
        base_en = idx_en.get(clean_id)
        if base_en:
            if hires:
                urls.extend([f"{base_en}/high.png", f"{base_en}/high.webp", f"{base_en}/low.webp"])
            else:
                urls.append(f"{base_en}/low.webp")
        db_en = by_lang.get((clean_id, "en"))
        if db_en and db_en != db_url:
            if hires:
                urls.extend(_upgrade_url_for_hires(db_en))
            else:
                urls.append(db_en)

    # Deduplicar preservando orden exacto
    seen = set()
    unique_urls = []
    for u in urls:
        if u and u not in seen:
            seen.add(u)
            unique_urls.append(u)
    return unique_urls


def _get_tcgdex_image_index(lang_code: str) -> dict:
    """
    Descarga y cachea en memoria el mapa {id_lower: base_image_url} de TCGdex para un idioma.
    Solo hace 1 llamada HTTP por idioma en toda la sesión, acelerando drásticamente la galería.
    """
    lang_code = normalize_lang_code(lang_code)
    if lang_code not in ("en", "es", "fr", "pt", "ja", "zh"):
        return {}
    with _tcgdex_index_lock:
        if lang_code in _tcgdex_image_index:
            return _tcgdex_image_index[lang_code]

    tcgdex_lang = TCGDEX_LANG_MAP.get(lang_code, "en")
    mapping = {}
    try:
        resp = requests.get(
            f"https://api.tcgdex.net/v2/{tcgdex_lang}/cards",
            headers=_HTTP_HEADERS,
            timeout=15,
        )
        if resp.status_code == 200:
            for item in resp.json():
                cid = item.get("id")
                img = item.get("image")
                if cid and img:
                    mapping[cid.lower()] = img
    except Exception as e:
        print(f"No se pudo cargar índice TCGdex [{lang_code}]: {e}")

    with _tcgdex_index_lock:
        _tcgdex_image_index[lang_code] = mapping
    return mapping


def _is_recent_failure(fail_key: tuple) -> bool:
    ts = _failed_downloads.get(fail_key)
    if ts is None:
        return False
    if (time.monotonic() - ts) < _FAILED_DOWNLOAD_TTL_SEC:
        return True
    _failed_downloads.pop(fail_key, None)
    return False


def _record_failure(fail_key: tuple) -> None:
    _failed_downloads[fail_key] = time.monotonic()


def download_card_webp(
    id_api: str,
    nombre_archivo: str = None,
    idioma: str = "es",
    set_id: str = None,
    number: str = None,
    variante: str = None,
) -> str | None:
    """
    Descarga y guarda la imagen .webp de una carta (o de su variante específica si existe en BD)
    consultando múltiples APIs en cascada:
    0. Escaneo real por variante (carta_variante_imagenes: Poké Ball, Master Ball, Reverse, Cosmo...)
    1. Fast-path: URL verificada en SQLite (Cartas.image_url — sin descargar índices de red)
    2. TCGdex (idioma nativo)
    3. Limitless TCG CDN (ES/FR/PT/EN/JA/Pocket)
    4. Scrydex CDN (con rechazo estricto de placeholders)
    5. Pokémon TCG CDN (images.pokemontcg.io con mapeo de sets corregido)
    6. Fallback TCGdex EN / BD EN
    Retorna la ruta local del archivo .webp guardado o None si no se encontró en ninguna fuente.
    """
    if not id_api:
        return None

    lang_code = normalize_lang_code(idioma)
    clean_id = str(id_api).lower()
    clean_name = _clean_card_filename(nombre_archivo or id_api)
    vslug = _variant_slug(variante)
    var_url = get_variant_image_url(id_api, lang_code, variante) if vslug else None

    target_dir = os.path.join(IMAGES_DIR, lang_code)
    os.makedirs(target_dir, exist_ok=True)

    if vslug and var_url:
        var_target_path = os.path.join(target_dir, f"{clean_name}_{clean_id}_var_{vslug}.webp")
        if os.path.exists(var_target_path) and os.path.getsize(var_target_path) > 300:
            register_image_in_cache(var_target_path, IMAGES_DIR)
            return var_target_path
        var_fail_key = (clean_id, lang_code, vslug)
        if not _is_recent_failure(var_fail_key):
            for cand_u in dict.fromkeys([var_url] + _upgrade_url_for_hires(var_url)):
                try:
                    resp = requests.get(cand_u, headers=_HTTP_HEADERS, timeout=10)
                    if _is_valid_image_response(resp):
                        if save_bytes_as_webp(resp.content, var_target_path):
                            register_image_in_cache(var_target_path, IMAGES_DIR)
                            return var_target_path
                except Exception:
                    continue
            _record_failure(var_fail_key)

    target_path = os.path.join(target_dir, f"{clean_name}_{clean_id}.webp")

    if os.path.exists(target_path) and os.path.getsize(target_path) > 300:
        register_image_in_cache(target_path, IMAGES_DIR)
        return target_path

    fail_key = (clean_id, lang_code)
    if _is_recent_failure(fail_key):
        return None

    # Fast-path: probar directamente la URL guardada en SQLite antes de consultar índices remotos
    tried_urls = set()
    by_lang, _by_any = _load_db_image_urls()
    db_url = by_lang.get((clean_id, lang_code))
    if db_url:
        tried_urls.add(db_url)
        try:
            resp = requests.get(db_url, headers=_HTTP_HEADERS, timeout=10)
            if _is_valid_image_response(resp):
                if save_bytes_as_webp(resp.content, target_path):
                    register_image_in_cache(target_path, IMAGES_DIR)
                    return target_path
        except Exception:
            pass

    unique_urls = build_candidate_image_urls(
        id_api,
        idioma=lang_code,
        set_id=set_id,
        number=number,
        hires=False,
    )

    for url in unique_urls:
        if url in tried_urls:
            continue
        tried_urls.add(url)
        try:
            resp = requests.get(url, headers=_HTTP_HEADERS, timeout=10)
            if _is_valid_image_response(resp):
                if save_bytes_as_webp(resp.content, target_path):
                    register_image_in_cache(target_path, IMAGES_DIR)
                    return target_path
        except Exception:
            continue

    _record_failure(fail_key)
    return None


class _WebpFetchSignals(QObject):
    image_ready = pyqtSignal(str, str)  # (card_key, local_file_path)


class WebpImageFetchWorker(QRunnable):
    """Tarea ligera para descargar una imagen .webp en segundo plano sin bloquear la UI."""

    def __init__(
        self,
        card_key: str,
        id_api: str,
        nombre: str,
        idioma: str,
        set_id: str,
        number: str,
        signals: _WebpFetchSignals,
        variante: str = None,
    ):
        super().__init__()
        self.card_key = card_key
        self.id_api = id_api
        self.nombre = nombre
        self.idioma = idioma
        self.set_id = set_id
        self.number = number
        self.variante = variante
        self.signals = signals

    def run(self):
        path = download_card_webp(
            self.id_api,
            nombre_archivo=self.nombre,
            idioma=self.idioma,
            set_id=self.set_id,
            number=self.number,
            variante=self.variante,
        )
        try:
            self.signals.image_ready.emit(self.card_key, path or "")
        except RuntimeError:
            pass


class CardImageLoaderManager(QObject):
    """Gestor concurrente (QThreadPool) para cargar imágenes .webp faltantes bajo demanda."""
    image_ready = pyqtSignal(str, str)  # (card_key, local_file_path)

    def __init__(self, max_threads: int = 10, parent=None):
        super().__init__(parent)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(max(10, int(max_threads or 10)))
        self._in_flight = set()
        self._signals = _WebpFetchSignals()
        self._signals.image_ready.connect(self._on_worker_ready)

    def request_image(
        self,
        card_key: str,
        id_api: str,
        nombre: str,
        idioma: str = "es",
        set_id: str = None,
        number: str = None,
        variante: str = None,
    ):
        if card_key in self._in_flight:
            return
        self._in_flight.add(card_key)
        worker = WebpImageFetchWorker(
            card_key, id_api, nombre, idioma, set_id, number, self._signals, variante=variante
        )
        self.pool.start(worker)

    def _on_worker_ready(self, card_key: str, local_path: str):
        self._in_flight.discard(card_key)
        if local_path:
            self.image_ready.emit(card_key, local_path)


def _image_width_from_bytes(image_bytes: bytes) -> int:
    try:
        with Image.open(io.BytesIO(image_bytes)) as im:
            return int(im.size[0])
    except Exception:
        return 0


class HDImageDownloaderThread(QThread):
    """Hilo en segundo plano para obtener e integrar la imagen Full HD en formato .png (incluyendo variantes)."""
    image_loaded = pyqtSignal(object, str)  # (QImage/QPixmap, id_api)

    def __init__(self, id_api, set_id=None, number=None, nombre_archivo=None, idioma="es", variante=None, parent=None):
        super().__init__(parent)
        self.id_api = id_api
        self.set_id = set_id
        self.number = number
        self.nombre_archivo = nombre_archivo or (id_api or "card")
        self.idioma = normalize_lang_code(idioma)
        self.variante = normalize_variant_name(variante) if variante else None

    def _emit_image_bytes(self, image_bytes: bytes, target_path: str | None = None):
        qimg = QImage.fromData(image_bytes)
        if qimg.isNull():
            return False
        if target_path:
            save_bytes_as_png(image_bytes, target_path)
        self.image_loaded.emit(qimg, self.id_api)
        return True

    def run(self):
        if not self.id_api:
            return

        clean_id = str(self.id_api).lower()
        clean_name = _clean_card_filename(self.nombre_archivo)
        vslug = _variant_slug(self.variante)
        var_url = get_variant_image_url(self.id_api, self.idioma, self.variante) if vslug else None

        lang_dir = os.path.join(IMAGES_HD_DIR, self.idioma)
        os.makedirs(lang_dir, exist_ok=True)

        base_hd_png_target = os.path.join(lang_dir, f"{clean_name}_{clean_id}_hires.png")
        root_base_hd_png_target = os.path.join(IMAGES_HD_DIR, f"{clean_name}_{clean_id}_hires.png")

        if vslug and var_url:
            var_hd_png_target = os.path.join(lang_dir, f"{clean_name}_{clean_id}_var_{vslug}_hires.png")
            root_var_hd_png_target = os.path.join(IMAGES_HD_DIR, f"{clean_name}_{clean_id}_var_{vslug}_hires.png")
            for target in [var_hd_png_target, root_var_hd_png_target]:
                if os.path.exists(target):
                    qimg = QImage(target)
                    if not qimg.isNull():
                        self.image_loaded.emit(qimg, self.id_api)
                        return
        else:
            var_hd_png_target = None

        # 1b. Si la variante seleccionada tiene escaneo propio en BD, descargarlo primero en HD
        tried_urls = set()
        if var_url and var_hd_png_target:
            for url in _upgrade_url_for_hires(var_url):
                tried_urls.add(url)
                try:
                    resp = requests.get(url, headers=_HTTP_HEADERS, timeout=12)
                    if _is_valid_image_response(resp):
                        if self._emit_image_bytes(resp.content, var_hd_png_target):
                            return
                except Exception as e:
                    print(f"Error descargando variante HD desde {url}: {e}")

        # 1. Si la imagen HD PNG base ya existe localmente (con resolución real), cargarla directamente
        for target in [base_hd_png_target, root_base_hd_png_target]:
            if os.path.exists(target):
                qimg = QImage(target)
                if not qimg.isNull() and qimg.width() >= _MIN_HD_WIDTH_PX:
                    self.image_loaded.emit(qimg, self.id_api)
                    return

        hd_png_target = base_hd_png_target
        best_w = 0
        best_bytes: bytes | None = None

        def _try_url(cand_url: str) -> bool:
            nonlocal best_w, best_bytes
            if not cand_url or cand_url in tried_urls:
                return False
            tried_urls.add(cand_url)
            try:
                resp = requests.get(cand_url, headers=_HTTP_HEADERS, timeout=12)
                if not _is_valid_image_response(resp):
                    return False
                w = _image_width_from_bytes(resp.content)
                if w > best_w:
                    best_w = w
                    best_bytes = resp.content
                if w >= _MIN_HD_WIDTH_PX:
                    return self._emit_image_bytes(resp.content, hd_png_target)
            except Exception as e:
                print(f"Error descargando imagen HD desde {cand_url}: {e}")
            return False

        # 2. Fast-path HD desde URL guardada en SQLite (solo corta temprano si alcanza >= 550px de ancho)
        by_lang, _by_any = _load_db_image_urls()
        db_url = by_lang.get((clean_id, self.idioma))
        if db_url:
            for url in _upgrade_url_for_hires(db_url):
                if _try_url(url):
                    return

        # 3. Cascada completa multi-API HD si el fast-path no alcanzó HD real
        urls_to_try = build_candidate_image_urls(
            self.id_api,
            idioma=self.idioma,
            set_id=self.set_id,
            number=self.number,
            hires=True,
        )
        for url in urls_to_try:
            if _try_url(url):
                return

        # Si ninguna fuente alcanzó 550px (ej. CHS 300x419 o sets antiguos), emitir la mejor disponible sin envenenar images_hd
        if best_bytes is not None:
            self._emit_image_bytes(best_bytes, target_path=None)
