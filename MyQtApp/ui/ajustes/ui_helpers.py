"""Helpers de interfaz, avatares y controles reutilizables para Ajustes."""

import os
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QSlider, QComboBox,
    QFrame, QListView, QSizePolicy
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPixmap, QPainter, QPainterPath, QColor, QPalette, QFont

from MyQtApp.config import PROJECT_ROOT, BUNDLE_DIR, EXE_DIR, ICONS_DIR, PERFIL_DIR


PRESET_AVATARS = [
    ("Blastoise", "assets/perfil/blastoise.webp"),
    ("Bulbasaur", "assets/perfil/bulbasaur.webp"),
    ("Charizard", "assets/perfil/charizard.webp"),
    ("Charmander", "assets/perfil/charmander.webp"),
    ("Charmeleon", "assets/perfil/charmeleon.webp"),
    ("Eevee", "assets/perfil/eevee.webp"),
    ("Espeon", "assets/perfil/espeon.webp"),
    ("Flareon", "assets/perfil/flareon.webp"),
    ("Ivysaur", "assets/perfil/ivysaur.webp"),
    ("Jolteon", "assets/perfil/jolteon.webp"),
    ("Leafeon", "assets/perfil/leafeon.webp"),
    ("Pichu", "assets/perfil/pichu.webp"),
    ("Pikachu", "assets/perfil/pikachu.webp"),
    ("Raichu", "assets/perfil/raichu.webp"),
    ("Snorlax", "assets/perfil/snorlax.webp"),
    ("Squirtle", "assets/perfil/squirtle.webp"),
    ("Sylveon", "assets/perfil/sylveon.webp"),
    ("Umbreon", "assets/perfil/umbreon.webp"),
    ("Vaporeon", "assets/perfil/vaporeon.webp"),
    ("Wartotle", "assets/perfil/wartotle.webp"),
]


def resolve_avatar_path(image_path: str | None) -> str | None:
    """Resuelve la ruta absoluta del avatar considerando modo dev y ejecutable empaquetado."""
    if not image_path:
        return None
    if os.path.isabs(image_path) and os.path.exists(image_path):
        return image_path

    # Posibles raíces donde buscar rutas relativas
    candidates = [
        os.path.join(BUNDLE_DIR, image_path),
        os.path.join(EXE_DIR, image_path),
        os.path.join(PROJECT_ROOT, image_path),
    ]

    # Si es nombre de archivo directo dentro de assets/perfil
    fname = os.path.basename(image_path)
    candidates.extend([
        os.path.join(PERFIL_DIR, fname),
        os.path.join(EXE_DIR, "assets", "perfil", fname),
        os.path.join(BUNDLE_DIR, "assets", "perfil", fname),
    ])

    for c in candidates:
        if os.path.exists(c):
            return c

    return None


def _get_circular_avatar(image_path: str | None, size: int = 56) -> QPixmap:
    pixmap = None
    resolved = resolve_avatar_path(image_path)
    if resolved:
        pixmap = QPixmap(resolved)

    if not pixmap or pixmap.isNull():
        # Intentar logo de fallback en bundle o exe
        fallback_candidates = [
            os.path.join(ICONS_DIR, "TCG_Logo.png"),
            os.path.join(BUNDLE_DIR, "assets", "icons", "TCG_Logo.png"),
            os.path.join(EXE_DIR, "assets", "icons", "TCG_Logo.png"),
        ]
        for fb in fallback_candidates:
            if os.path.exists(fb):
                pixmap = QPixmap(fb)
                break

    if not pixmap or pixmap.isNull():
        pixmap = QPixmap(size, size)
        pixmap.fill(QColor("#f7a8b8"))

    result = QPixmap(size, size)
    result.fill(Qt.GlobalColor.transparent)

    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

    path = QPainterPath()
    path.addEllipse(0, 0, size, size)
    painter.setClipPath(path)

    scaled = pixmap.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
    ox = (scaled.width() - size) // 2
    oy = (scaled.height() - size) // 2
    painter.drawPixmap(0, 0, scaled, ox, oy, size, size)
    painter.end()
    return result


def _make_divider():
    hr = QFrame()
    hr.setFrameShape(QFrame.Shape.HLine)
    hr.setFrameShadow(QFrame.Shadow.Sunken)
    hr.setStyleSheet("background-color: rgba(242, 156, 164, 0.3); border: none; max-height: 1px;")
    return hr


def _make_section_card(title: str, icon: str = "") -> tuple:
    """Crea una tarjeta de sección con título y devuelve (card_widget, inner_layout, title_lbl)."""
    card = QWidget()
    card.setObjectName("settings_card")
    card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    card.setStyleSheet("""
        QWidget#settings_card {
            background-color: rgba(255, 247, 248, 0.85);
            border: 1.5px solid rgba(242, 156, 164, 0.4);
            border-radius: 12px;
        }
    """)
    card_layout = QVBoxLayout(card)
    card_layout.setContentsMargins(18, 14, 18, 18)
    card_layout.setSpacing(12)

    title_lbl = None
    if title:
        title_lbl = QLabel(f"  {icon}  {title}" if icon else title)
        title_lbl.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        title_lbl.setStyleSheet("color: #a3364a; border: none; background: transparent; padding-bottom: 2px;")
        card_layout.addWidget(title_lbl)
        card_layout.addWidget(_make_divider())

    return card, card_layout, title_lbl


def _make_setting_row(label_text: str, control: QWidget, label_width: int = 140) -> tuple:
    """Crea una fila etiqueta + control bien alineada y devuelve (row_layout, lbl)."""
    row = QHBoxLayout()
    row.setSpacing(12)
    lbl = QLabel(label_text)
    lbl.setFont(QFont("Segoe UI", 10))
    lbl.setStyleSheet("color: #5a2a3a; border: none; background: transparent;")
    lbl.setFixedWidth(label_width)
    lbl.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
    row.addWidget(lbl)
    row.addWidget(control)
    return row, lbl


def _style_settings_combobox(combo: QComboBox):
    """Aplica QListView y alto contraste (fondo oscuro #1e293b + texto blanco #ffffff) a un QComboBox en Ajustes."""
    list_view = QListView(combo)
    combo.setView(list_view)

    combo.setStyleSheet("""
        QComboBox {
            background-color: #1e293b;
            color: #ffffff;
            border: 1.5px solid #f29ca4;
            border-radius: 6px;
            padding: 2px 10px;
            font-size: 10pt;
            font-weight: 600;
        }
        QComboBox:disabled {
            background-color: #334155;
            color: #94a3b8;
        }
        QComboBox::drop-down {
            border: none;
            width: 22px;
        }
        QComboBox QAbstractItemView {
            background-color: #1e293b;
            color: #ffffff;
            selection-background-color: #f56b7b;
            selection-color: #ffffff;
            border: 1.5px solid #f29ca4;
            border-radius: 6px;
            padding: 4px;
            outline: 0px;
        }
        QComboBox QAbstractItemView::item {
            color: #ffffff;
            background-color: #1e293b;
            min-height: 26px;
            padding: 3px 8px;
        }
        QComboBox QAbstractItemView::item:selected,
        QComboBox QAbstractItemView::item:hover {
            background-color: #f56b7b;
            color: #ffffff;
        }
    """)

    dark_bg = QColor("#1e293b")
    white_fg = QColor("#ffffff")
    accent_bg = QColor("#f56b7b")

    for target in (combo, combo.view()):
        if target is None:
            continue
        pal = target.palette()
        pal.setColor(QPalette.ColorRole.WindowText, white_fg)
        pal.setColor(QPalette.ColorRole.Text, white_fg)
        pal.setColor(QPalette.ColorRole.ButtonText, white_fg)
        pal.setColor(QPalette.ColorRole.Base, dark_bg)
        pal.setColor(QPalette.ColorRole.Window, dark_bg)
        pal.setColor(QPalette.ColorRole.Button, dark_bg)
        pal.setColor(QPalette.ColorRole.Highlight, accent_bg)
        pal.setColor(QPalette.ColorRole.HighlightedText, white_fg)
        target.setPalette(pal)

    for i in range(combo.count()):
        combo.setItemData(i, white_fg, Qt.ItemDataRole.ForegroundRole)
        combo.setItemData(i, dark_bg, Qt.ItemDataRole.BackgroundRole)


def _make_slider_row(label_text: str, icon: str, initial_value: int, callback) -> tuple:
    """Crea fila con ícono + slider + valor y devuelve (row_layout, slider, lbl)."""
    row = QHBoxLayout()
    row.setSpacing(10)

    lbl = QLabel(label_text)
    lbl.setFont(QFont("Segoe UI", 10))
    lbl.setStyleSheet("color: #5a2a3a; border: none; background: transparent;")
    lbl.setFixedWidth(140)
    lbl.setAlignment(Qt.AlignmentFlag.AlignVCenter)
    row.addWidget(lbl)

    icon_lbl = QLabel(icon)
    icon_lbl.setFixedWidth(24)
    icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    row.addWidget(icon_lbl)

    slider = QSlider(Qt.Orientation.Horizontal)
    slider.setRange(0, 100)
    slider.setValue(initial_value)
    slider.setFixedHeight(26)
    row.addWidget(slider, stretch=1)

    val_lbl = QLabel(f"{initial_value}%")
    val_lbl.setFont(QFont("Segoe UI", 9))
    val_lbl.setFixedWidth(36)
    val_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    val_lbl.setStyleSheet("color: #888; border: none; background: transparent;")
    row.addWidget(val_lbl)

    def _on_change(v):
        val_lbl.setText(f"{v}%")
        callback(v)

    slider.valueChanged.connect(_on_change)
    return row, slider, lbl
