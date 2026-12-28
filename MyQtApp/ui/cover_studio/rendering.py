"""Primitivas vectoriales, stickers y renderizado de superficies para portadas 3D."""

from __future__ import annotations

import copy
import math
import os
import shutil
import uuid

from PyQt6.QtCore import Qt, QRectF, QPointF, QSize, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QPainter, QPainterPath, QColor, QLinearGradient, QRadialGradient,
    QPen, QBrush, QFont, QPixmap, QPolygonF, QTransform, QImage, QIcon
)
from PyQt6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QComboBox, QSlider, QSpinBox, QLineEdit, QColorDialog, QFileDialog,
    QListWidget, QListWidgetItem, QFrame, QScrollArea, QGridLayout,
    QSizePolicy, QMessageBox, QButtonGroup
)

from MyQtApp.config import (
    BUNDLE_DIR, EXE_DIR, PERFIL_DIR, PROJECT_ROOT, USER_DATA_DIR
)
from MyQtApp.i18n import t

CUSTOM_STICKERS_DIR = os.path.join(USER_DATA_DIR, "custom_stickers")

STICKER_PRESETS = [
    ("pokeball", "Pokéball", "#dc2626"),
    ("superball", "Super Ball", "#2563eb"),
    ("ultraball", "Ultra Ball", "#eab308"),
    ("masterball", "Master Ball", "#9333ea"),
    ("bolt", "Rayo", "#facc15"),
    ("flame", "Fuego", "#ef4444"),
    ("water", "Agua", "#0ea5e9"),
    ("leaf", "Planta", "#22c55e"),
    ("star", "Estrella", "#fbbf24"),
    ("crown", "Corona", "#f59e0b"),
    ("shield", "Escudo", "#6366f1"),
    ("heart", "Corazón", "#ec4899"),
    ("sparkle", "Destello", "#a855f7"),
    ("diamond", "Diamante", "#38bdf8"),
]

SHAPE_PRESETS = [
    ("rect", "Rectángulo"),
    ("rounded_rect", "Redondeado"),
    ("circle", "Círculo"),
    ("triangle", "Triángulo"),
    ("diamond_shape", "Rombo"),
    ("star_shape", "Estrella 5P"),
    ("hexagon", "Hexágono"),
    ("stripe", "Franja"),
    ("frame", "Marco"),
]

POKEMON_STICKER_FILES = [
    ("charizard.webp", "Charizard"),
    ("blastoise.webp", "Blastoise"),
    ("pikachu.webp", "Pikachu"),
    ("umbreon.webp", "Umbreon"),
    ("sylveon.webp", "Sylveon"),
    ("snorlax.webp", "Snorlax"),
]

_sticker_pixmap_cache: dict[str, QPixmap | None] = {}
_palette_icon_cache: dict[tuple, QIcon] = {}


def normalize_advanced_design(raw: dict | None) -> dict:
    if not isinstance(raw, dict):
        return {
            "front": [],
            "back": [],
            "inside": [],
            "back_color": None,
            "inside_color": None,
            "inside_show_pocket": True,
            "inside_show_title": True,
            "inside_title": None,
            "inside_subtitle": None,
        }
    return {
        "front": [copy.deepcopy(el) for el in raw.get("front", []) if isinstance(el, dict)],
        "back": [copy.deepcopy(el) for el in raw.get("back", []) if isinstance(el, dict)],
        "inside": [copy.deepcopy(el) for el in raw.get("inside", []) if isinstance(el, dict)],
        "back_color": raw.get("back_color") or None,
        "inside_color": raw.get("inside_color") or None,
        "inside_show_pocket": bool(raw.get("inside_show_pocket", True)),
        "inside_show_title": bool(raw.get("inside_show_title", True)),
        "inside_title": raw.get("inside_title") if raw.get("inside_title") is not None else None,
        "inside_subtitle": raw.get("inside_subtitle") if raw.get("inside_subtitle") is not None else None,
    }


def has_advanced_elements(raw: dict | None) -> bool:
    if not isinstance(raw, dict):
        return False
    return bool(
        raw.get("front")
        or raw.get("back")
        or raw.get("inside")
        or raw.get("back_color")
        or raw.get("inside_color")
        or raw.get("inside_title")
        or raw.get("inside_subtitle")
        or raw.get("inside_show_pocket") is False
        or raw.get("inside_show_title") is False
    )


def resolve_sticker_pixmap(path_or_name: str | None) -> QPixmap | None:
    if not path_or_name:
        return None
    if path_or_name in _sticker_pixmap_cache:
        return _sticker_pixmap_cache[path_or_name]

    candidates = [
        path_or_name,
        os.path.join(CUSTOM_STICKERS_DIR, path_or_name),
        os.path.join(PERFIL_DIR, path_or_name),
        os.path.join(BUNDLE_DIR, "assets", "perfil", path_or_name),
        os.path.join(EXE_DIR, "assets", "perfil", path_or_name),
        os.path.join(PROJECT_ROOT, "assets", "perfil", path_or_name),
    ]
    for p in candidates:
        if p and os.path.exists(p):
            pix = QPixmap(p)
            if not pix.isNull():
                _sticker_pixmap_cache[path_or_name] = pix
                return pix
    _sticker_pixmap_cache[path_or_name] = None
    return None


def _star_poly(cx: float, cy: float, r_out: float, r_in: float, pts: int = 5) -> QPolygonF:
    poly = QPolygonF()
    for i in range(pts * 2):
        ang = -math.pi / 2.0 + i * math.pi / pts
        r = r_out if i % 2 == 0 else r_in
        poly.append(QPointF(cx + math.cos(ang) * r, cy + math.sin(ang) * r))
    return poly


def _regular_poly(cx: float, cy: float, r: float, sides: int, angle_offset: float = -math.pi / 2.0) -> QPolygonF:
    poly = QPolygonF()
    for i in range(sides):
        ang = angle_offset + (2.0 * math.pi * i) / sides
        poly.append(QPointF(cx + math.cos(ang) * r, cy + math.sin(ang) * r))
    return poly


def _draw_vector_sticker(painter: QPainter, key: str, rect: QRectF, color: QColor, border_col: QColor, border_w: float):
    cx = rect.center().x()
    cy = rect.center().y()
    r = min(rect.width(), rect.height()) * 0.46

    if key in ("pokeball", "superball", "ultraball", "masterball"):
        painter.save()
        clip = QPainterPath()
        clip.addEllipse(QPointF(cx, cy), r, r)
        painter.setClipPath(clip)
        top_colors = {
            "pokeball": QColor("#dc2626"),
            "superball": QColor("#2563eb"),
            "ultraball": QColor("#18181b"),
            "masterball": QColor("#7e22ce"),
        }
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(top_colors[key])
        painter.drawRect(QRectF(cx - r, cy - r, r * 2, r))
        painter.setBrush(QColor("#f8fafc"))
        painter.drawRect(QRectF(cx - r, cy, r * 2, r))
        if key == "superball":
            painter.setBrush(QColor("#ef4444"))
            painter.drawPolygon(QPolygonF([
                QPointF(cx - r * 0.85, cy - r * 0.65),
                QPointF(cx - r * 0.35, cy - r * 0.18),
                QPointF(cx - r * 0.65, cy - r * 0.85),
            ]))
            painter.drawPolygon(QPolygonF([
                QPointF(cx + r * 0.85, cy - r * 0.65),
                QPointF(cx + r * 0.35, cy - r * 0.18),
                QPointF(cx + r * 0.65, cy - r * 0.85),
            ]))
        elif key == "ultraball":
            painter.setBrush(QColor("#eab308"))
            painter.drawRect(QRectF(cx - r * 0.55, cy - r * 0.95, r * 0.22, r * 0.85))
            painter.drawRect(QRectF(cx + r * 0.33, cy - r * 0.95, r * 0.22, r * 0.85))
        elif key == "masterball":
            painter.setBrush(QColor("#ec4899"))
            painter.drawEllipse(QPointF(cx - r * 0.52, cy - r * 0.42), r * 0.28, r * 0.20)
            painter.drawEllipse(QPointF(cx + r * 0.52, cy - r * 0.42), r * 0.28, r * 0.20)
        painter.setBrush(QColor("#18181b"))
        painter.drawRect(QRectF(cx - r, cy - r * 0.13, r * 2, r * 0.26))
        painter.restore()
        painter.setPen(QPen(QColor("#18181b"), max(1.5, r * 0.09)))
        painter.setBrush(QColor("#ffffff"))
        painter.drawEllipse(QPointF(cx, cy), r * 0.28, r * 0.28)
        painter.setPen(QPen(QColor("#18181b"), max(1.2, r * 0.08)))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(cx, cy), r, r)
        return

    painter.setBrush(color)
    painter.setPen(QPen(border_col, border_w) if border_w > 0 else Qt.PenStyle.NoPen)

    if key == "star":
        painter.drawPolygon(_star_poly(cx, cy, r, r * 0.44, 5))
    elif key == "sparkle":
        painter.drawPolygon(_star_poly(cx, cy, r, r * 0.28, 4))
    elif key == "bolt":
        poly = QPolygonF([
            QPointF(cx + r * 0.18, cy - r),
            QPointF(cx - r * 0.48, cy + r * 0.08),
            QPointF(cx - r * 0.02, cy + r * 0.08),
            QPointF(cx - r * 0.22, cy + r),
            QPointF(cx + r * 0.52, cy - r * 0.10),
            QPointF(cx + r * 0.05, cy - r * 0.10),
        ])
        painter.drawPolygon(poly)
    elif key == "flame":
        path = QPainterPath()
        path.moveTo(cx, cy - r)
        path.cubicTo(cx + r * 0.85, cy - r * 0.3, cx + r * 0.85, cy + r * 0.75, cx, cy + r)
        path.cubicTo(cx - r * 0.85, cy + r * 0.75, cx - r * 0.85, cy - r * 0.2, cx, cy - r)
        painter.drawPath(path)
    elif key == "water":
        path = QPainterPath()
        path.moveTo(cx, cy - r)
        path.cubicTo(cx + r * 0.9, cy + r * 0.1, cx + r * 0.75, cy + r * 0.95, cx, cy + r)
        path.cubicTo(cx - r * 0.75, cy + r * 0.95, cx - r * 0.9, cy + r * 0.1, cx, cy - r)
        painter.drawPath(path)
    elif key == "leaf":
        path = QPainterPath()
        path.moveTo(cx + r * 0.8, cy - r * 0.8)
        path.cubicTo(cx + r * 0.9, cy + r * 0.6, cx - r * 0.2, cy + r * 0.95, cx - r * 0.8, cy + r * 0.8)
        path.cubicTo(cx - r * 0.9, cy - r * 0.6, cx + r * 0.2, cy - r * 0.95, cx + r * 0.8, cy - r * 0.8)
        painter.drawPath(path)
    elif key == "crown":
        poly = QPolygonF([
            QPointF(cx - r * 0.85, cy + r * 0.55),
            QPointF(cx - r * 0.9, cy - r * 0.45),
            QPointF(cx - r * 0.4, cy + r * 0.05),
            QPointF(cx, cy - r * 0.72),
            QPointF(cx + r * 0.4, cy + r * 0.05),
            QPointF(cx + r * 0.9, cy - r * 0.45),
            QPointF(cx + r * 0.85, cy + r * 0.55),
        ])
        painter.drawPolygon(poly)
    elif key == "shield":
        path = QPainterPath()
        path.moveTo(cx, cy - r * 0.92)
        path.lineTo(cx + r * 0.85, cy - r * 0.55)
        path.cubicTo(cx + r * 0.82, cy + r * 0.35, cx + r * 0.25, cy + r * 0.85, cx, cy + r * 0.95)
        path.cubicTo(cx - r * 0.25, cy + r * 0.85, cx - r * 0.82, cy + r * 0.35, cx - r * 0.85, cy - r * 0.55)
        path.closeSubpath()
        painter.drawPath(path)
    elif key == "heart":
        path = QPainterPath()
        path.moveTo(cx, cy + r * 0.85)
        path.cubicTo(cx - r * 1.25, cy + r * 0.1, cx - r * 0.85, cy - r * 0.95, cx, cy - r * 0.35)
        path.cubicTo(cx + r * 0.85, cy - r * 0.95, cx + r * 1.25, cy + r * 0.1, cx, cy + r * 0.85)
        painter.drawPath(path)
    elif key == "diamond":
        poly = QPolygonF([
            QPointF(cx - r * 0.55, cy - r * 0.65),
            QPointF(cx + r * 0.55, cy - r * 0.65),
            QPointF(cx + r * 0.95, cy - r * 0.15),
            QPointF(cx, cy + r * 0.85),
            QPointF(cx - r * 0.95, cy - r * 0.15),
        ])
        painter.drawPolygon(poly)


def render_advanced_elements(painter: QPainter, target_rect: QRectF, elements: list[dict] | None):
    """Dibuja la lista de stickers, figuras geométricas, imágenes y texto sobre target_rect."""
    if not elements or target_rect.width() <= 2 or target_rect.height() <= 2:
        return

    ordered_elements = [
        el for el in elements if isinstance(el, dict) and el.get("kind") != "text"
    ] + [
        el for el in elements if isinstance(el, dict) and el.get("kind") == "text"
    ]

    for el in ordered_elements:
        cx = target_rect.left() + float(el.get("x", 0.5)) * target_rect.width()
        cy = target_rect.top() + float(el.get("y", 0.5)) * target_rect.height()
        ew = max(8.0, float(el.get("w", 0.22)) * target_rect.width())
        eh = max(8.0, float(el.get("h", 0.22)) * target_rect.height())
        rot = float(el.get("rotation", 0.0))
        opacity = max(0.05, min(1.0, float(el.get("opacity", 1.0))))
        fill_col = QColor(el.get("color", "#fbbf24"))
        if not fill_col.isValid():
            fill_col = QColor("#fbbf24")
        border_col = QColor(el.get("border_color", "#ffffff"))
        if not border_col.isValid():
            border_col = QColor("#ffffff")
        border_w = max(0.0, float(el.get("border_width", 2.0)))

        painter.save()
        painter.setOpacity(painter.opacity() * opacity)
        painter.translate(cx, cy)
        if rot:
            painter.rotate(rot)
        local_rect = QRectF(-ew / 2.0, -eh / 2.0, ew, eh)

        kind = el.get("kind", "sticker")
        if kind == "sticker":
            _draw_vector_sticker(painter, el.get("key", "pokeball"), local_rect, fill_col, border_col, border_w)
        elif kind == "image":
            pix = resolve_sticker_pixmap(el.get("image_path") or el.get("key"))
            if pix and not pix.isNull():
                scaled = pix.scaled(
                    int(max(8, ew)), int(max(8, eh)),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                painter.drawPixmap(
                    QPointF(-scaled.width() / 2.0, -scaled.height() / 2.0),
                    scaled,
                )
        elif kind == "shape":
            shape_key = el.get("key", "circle")
            if shape_key == "frame":
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(fill_col, max(2.5, border_w + 2.0)))
                painter.drawRoundedRect(local_rect, 8, 8)
            else:
                painter.setBrush(fill_col)
                painter.setPen(QPen(border_col, border_w) if border_w > 0 else Qt.PenStyle.NoPen)
                if shape_key == "rect":
                    painter.drawRect(local_rect)
                elif shape_key == "rounded_rect":
                    painter.drawRoundedRect(local_rect, min(ew, eh) * 0.22, min(ew, eh) * 0.22)
                elif shape_key == "circle":
                    painter.drawEllipse(local_rect)
                elif shape_key == "triangle":
                    painter.drawPolygon(_regular_poly(0, 0, min(ew, eh) * 0.48, 3))
                elif shape_key == "diamond_shape":
                    painter.drawPolygon(QPolygonF([
                        QPointF(0, -eh * 0.48),
                        QPointF(ew * 0.48, 0),
                        QPointF(0, eh * 0.48),
                        QPointF(-ew * 0.48, 0),
                    ]))
                elif shape_key == "star_shape":
                    r = min(ew, eh) * 0.48
                    painter.drawPolygon(_star_poly(0, 0, r, r * 0.45, 5))
                elif shape_key == "hexagon":
                    painter.drawPolygon(_regular_poly(0, 0, min(ew, eh) * 0.48, 6))
                elif shape_key == "stripe":
                    painter.drawRoundedRect(QRectF(-ew * 0.5, -eh * 0.18, ew, eh * 0.36), 4, 4)
        elif kind == "text":
            txt = str(el.get("text") or "PokeBinder")
            font_px = max(9, int(eh * 0.52))
            font = QFont("Segoe UI", font_px, QFont.Weight.Black)
            painter.setFont(font)
            if border_w > 0:
                painter.setPen(QPen(border_col, max(1.0, border_w)))
                painter.drawText(local_rect.translated(1.5, 1.5), Qt.AlignmentFlag.AlignCenter, txt)
            painter.setPen(fill_col)
            painter.drawText(local_rect, Qt.AlignmentFlag.AlignCenter, txt)

        painter.restore()


def _render_palette_icon(
    kind: str,
    key_or_file: str,
    color_hex: str = "#f59e0b",
    size: int = 44,
) -> QIcon:
    """Genera y cachea un QIcon visual de alta nitidez para la paleta de stickers y figuras."""
    cache_key = (kind, key_or_file, color_hex, int(size))
    cached = _palette_icon_cache.get(cache_key)
    if cached is not None:
        return cached

    pix = QPixmap(int(size), int(size))
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        if kind == "sticker":
            el = {
                "kind": "sticker",
                "key": key_or_file,
                "x": 0.5,
                "y": 0.5,
                "w": 0.82,
                "h": 0.82,
                "rotation": 0,
                "color": color_hex,
                "border_color": "#3f2730",
                "border_width": 1.6,
                "opacity": 1.0,
            }
            render_advanced_elements(painter, QRectF(0.0, 0.0, float(size), float(size)), [el])
        elif kind == "image":
            src = resolve_sticker_pixmap(key_or_file)
            if src and not src.isNull():
                target_sz = max(8, int(size) - 4)
                scaled = src.scaled(
                    target_sz,
                    target_sz,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                ox = (float(size) - scaled.width()) / 2.0
                oy = (float(size) - scaled.height()) / 2.0
                painter.drawPixmap(QPointF(ox, oy), scaled)
        elif kind == "shape":
            if key_or_file == "stripe":
                w_ratio, h_ratio, rot = 0.84, 0.34, -14
            elif key_or_file == "frame":
                w_ratio, h_ratio, rot = 0.76, 0.76, 0
            else:
                w_ratio, h_ratio, rot = 0.78, 0.78, 0
            el = {
                "kind": "shape",
                "key": key_or_file,
                "x": 0.5,
                "y": 0.5,
                "w": w_ratio,
                "h": h_ratio,
                "rotation": rot,
                "color": color_hex,
                "border_color": "#92400e",
                "border_width": 1.8,
                "opacity": 0.95,
            }
            render_advanced_elements(painter, QRectF(0.0, 0.0, float(size), float(size)), [el])
    finally:
        painter.end()

    icon = QIcon(pix)
    _palette_icon_cache[cache_key] = icon
    return icon


def render_back_cover_surface(
    painter: QPainter,
    rect: QRectF,
    base_color: QColor,
    spine_color: QColor,
    strap_color: QColor,
    item_type: str = "binder",
    elements: list[dict] | None = None,
    name: str = "",
):
    """Dibuja la cara trasera (contraportada) del Binder o Portamazos + stickers traseros."""
    path = QPainterPath()
    path.addRoundedRect(rect, 12, 12)
    painter.save()
    painter.setClipPath(path)

    grad = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.bottom())
    grad.setColorAt(0.0, base_color.lighter(110))
    grad.setColorAt(0.55, base_color)
    grad.setColorAt(1.0, base_color.darker(125))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(grad)
    painter.drawRect(rect)

    # Textura / lomo en el lado derecho al mirar desde atrás
    if item_type == "binder":
        spine_w = max(14.0, rect.width() * 0.105)
        strap_w = max(12.0, rect.width() * 0.09)
        spine_x = rect.right() - spine_w
        painter.setBrush(spine_color)
        painter.drawRect(QRectF(spine_x, rect.top(), spine_w, rect.height()))
        strap_x = rect.left() + 12.0
        painter.setBrush(strap_color)
        painter.drawRect(QRectF(strap_x, rect.top(), strap_w, rect.height()))
    else:
        # Costura trasera estilo Alcove Flip Deck Box
        painter.setPen(QPen(QColor(255, 255, 255, 55), 1.4, Qt.PenStyle.DashLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect.adjusted(10, 10, -10, -10), 8, 8)
        painter.setPen(QPen(QColor(0, 0, 0, 110), 2.0))
        painter.drawLine(
            QPointF(rect.left(), rect.top() + rect.height() * 0.32),
            QPointF(rect.right(), rect.top() + rect.height() * 0.32),
        )

    non_text_elements = [e for e in (elements or []) if isinstance(e, dict) and e.get("kind") != "text"]
    text_elements = [e for e in (elements or []) if isinstance(e, dict) and e.get("kind") == "text"]

    if non_text_elements:
        render_advanced_elements(painter, rect, non_text_elements)

    # Sello discreto trasero (siempre encima de stickers y figuras)
    painter.setPen(QColor(255, 255, 255, 70))
    painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
    painter.drawText(
        QRectF(rect.left(), rect.bottom() - 28, rect.width(), 20),
        Qt.AlignmentFlag.AlignCenter,
        f"POKEBINDER  •  {name[:24]}" if name else "POKEBINDER STUDIO",
    )

    if text_elements:
        render_advanced_elements(painter, rect, text_elements)
    painter.restore()

    painter.setPen(QPen(QColor(255, 255, 255, 85), 1.5))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRoundedRect(rect, 12, 12)


def render_inside_cover_surface(
    painter: QPainter,
    rect: QRectF,
    interior_color: str | None,
    folder_name: str = "Mi Binder",
    advanced_design: dict | None = None,
    include_advanced: bool = True,
):
    """Dibuja la cara interior de portada del Binder con su bolsillo, emblema y stickers avanzados."""
    adv = normalize_advanced_design(advanced_design)
    effective_color = adv.get("inside_color") or interior_color or "#18181e"

    base_col = QColor(effective_color)
    if not base_col.isValid():
        base_col = QColor(24, 24, 30)

    luma = 0.299 * base_col.red() + 0.587 * base_col.green() + 0.114 * base_col.blue()
    text_col = QColor(45, 30, 40, 175) if luma > 155 else QColor(255, 255, 255, 165)
    seam_col = QColor(20, 20, 30, 55) if luma > 155 else QColor(255, 255, 255, 38)

    grad = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.bottom())
    grad.setColorAt(0.0, base_col.darker(118))
    grad.setColorAt(0.6, base_col.darker(108))
    grad.setColorAt(1.0, base_col.darker(126))
    painter.setBrush(grad)
    painter.setPen(QPen(seam_col, 1.2))
    painter.drawRoundedRect(rect, 7, 7)

    # Costura interior perimetral simulando forro de cuero/gamuza de portada
    painter.setPen(QPen(seam_col, 1.0, Qt.PenStyle.DashLine))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRoundedRect(rect.adjusted(10, 10, -10, -10), 6, 6)

    # Bolsillo interior inferior de portada
    if adv.get("inside_show_pocket", True):
        pocket_h = rect.height() * 0.24
        pocket_rect = QRectF(rect.left() + 14, rect.bottom() - pocket_h - 14, rect.width() - 28, pocket_h)
        pocket_path = QPainterPath()
        pocket_path.moveTo(pocket_rect.left(), pocket_rect.top() + 14)
        pocket_path.lineTo(pocket_rect.right(), pocket_rect.top())
        pocket_path.lineTo(pocket_rect.right(), pocket_rect.bottom())
        pocket_path.lineTo(pocket_rect.left(), pocket_rect.bottom())
        pocket_path.closeSubpath()
        painter.setPen(QPen(seam_col, 1.1))
        painter.setBrush(base_col.darker(132))
        painter.drawPath(pocket_path)

    inside_elements = (adv.get("inside") or []) if include_advanced else []
    non_text_elements = [e for e in inside_elements if isinstance(e, dict) and e.get("kind") != "text"]
    text_elements = [e for e in inside_elements if isinstance(e, dict) and e.get("kind") == "text"]

    if non_text_elements:
        clip_path = QPainterPath()
        clip_path.addRoundedRect(rect, 7, 7)
        painter.save()
        painter.setClipPath(clip_path)
        render_advanced_elements(painter, rect, non_text_elements)
        painter.restore()

    # Emblema de título / subtítulo del interior de portada (siempre encima de stickers y figuras)
    if adv.get("inside_show_title", True):
        custom_title = adv.get("inside_title")
        display_title = custom_title if (custom_title is not None and str(custom_title).strip()) else (folder_name or "Mi Binder")
        custom_sub = adv.get("inside_subtitle")
        display_sub = custom_sub if custom_sub is not None else "POKEBINDER  •  INTERIOR PORTADA"

        painter.setPen(text_col)
        painter.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        painter.drawText(
            QRectF(rect.left() + 18, rect.top() + rect.height() * 0.34, rect.width() - 36, 32),
            Qt.AlignmentFlag.AlignCenter,
            display_title,
        )
        if display_sub:
            painter.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
            painter.setPen(QColor(text_col.red(), text_col.green(), text_col.blue(), 120))
            painter.drawText(
                QRectF(rect.left() + 18, rect.top() + rect.height() * 0.34 + 28, rect.width() - 36, 22),
                Qt.AlignmentFlag.AlignCenter,
                display_sub,
            )

    if text_elements:
        clip_path = QPainterPath()
        clip_path.addRoundedRect(rect, 7, 7)
        painter.save()
        painter.setClipPath(clip_path)
        render_advanced_elements(painter, rect, text_elements)
        painter.restore()
