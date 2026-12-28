"""Insignias y controles de idioma/variante reutilizables para cartas."""

from PyQt6.QtCore import Qt, QPoint, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QIcon, QPainter, QPalette, QPen, QPixmap
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QMenu, QPushButton, QWidget

from MyQtApp.config import (
    VARIANT_COLOR_MAP,
    VARIANT_SHORT_LABELS,
    normalize_lang_code,
    normalize_variant_name,
)


class LanguageBadgeLabel(QLabel):
    """Etiqueta distintiva con el idioma de la carta (ej. ES, EN, JA, FR, PT, ZH)."""

    _FLAG_MAP = {
        "ES": "🇪🇸 ES",
        "EN": "🇬🇧 EN",
        "JA": "🇯🇵 JA",
        "FR": "🇫🇷 FR",
        "PT": "🇵🇹 PT",
        "ZH": "🇹🇼 ZH-TW",
        "ZH-CN": "🇨🇳 ZH-CN",
    }

    def __init__(self, idioma="es", parent=None):
        super().__init__(parent)
        self._lang_code = ""
        self.setStyleSheet("""
            QLabel {
                background-color: rgba(15, 23, 42, 0.88);
                color: #f8fafc;
                font-weight: bold;
                font-size: 10px;
                border: 1px solid rgba(56, 189, 248, 0.6);
                border-radius: 4px;
                padding: 1px 5px;
            }
        """)
        self.set_idioma(idioma)

    def set_idioma(self, idioma="es"):
        lang_code = normalize_lang_code(idioma).upper()
        if lang_code == self._lang_code:
            return
        self._lang_code = lang_code
        display_text = self._FLAG_MAP.get(lang_code, f"🌐 {lang_code}")
        self.setText(display_text)
        self.adjustSize()


def _create_variant_swatch_icon(color_hex: str, border_hex: str) -> QIcon:
    """Crea un ícono cuadrado redondeado con el color de la variante para el menú desplegable."""
    pix = QPixmap(14, 14)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor(color_hex))
    painter.setPen(QPen(QColor(border_hex), 1.5))
    painter.drawRoundedRect(1, 1, 12, 12, 3, 3)
    painter.end()
    return QIcon(pix)


class VariantBadgeButton(QPushButton):
    """Botón/Badge rectangular vertical para identificar (o cambiar en Colecciones) la variante de la carta."""

    variant_changed = pyqtSignal(str, str)  # (id_api, nueva_variante)

    def __init__(self, id_api, variante_actual="Normal", parent=None, allowed_variants=None, interactive=True):
        super().__init__(parent)
        self.id_api = id_api
        self.variante_actual = normalize_variant_name(variante_actual)
        self.allowed_variants = [normalize_variant_name(v) for v in (allowed_variants or []) if v]
        self.interactive = bool(interactive)
        self.setFixedSize(14, 38)
        if self.interactive:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.clicked.connect(self.open_variant_menu)
        else:
            self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.update_appearance()

    def update_appearance(self):
        self.variante_actual = normalize_variant_name(self.variante_actual)
        info = VARIANT_COLOR_MAP.get(self.variante_actual, VARIANT_COLOR_MAP["Normal"])
        color = info["color"]
        border = info["border"]
        name = info["name"]
        if self.interactive:
            self.setToolTip(f"Variante: {name}\n(Haz clic para cambiar variante)")
        else:
            self.setToolTip(f"Variante: {name}")
        self.setStyleSheet(f"""
            QPushButton {{
                background-color: {color};
                border: 1.5px solid {border};
                border-radius: 4px;
            }}
            QPushButton:hover {{
                border: 2px solid #ffffff;
            }}
        """)

    def set_variante(self, variante: str):
        self.variante_actual = normalize_variant_name(variante)
        self.update_appearance()

    def rebind(self, id_api, variante_actual="Normal", allowed_variants=None, interactive=True):
        """Reutiliza el botón de variante para otra carta sin recrear el widget."""
        self.id_api = id_api
        self.variante_actual = normalize_variant_name(variante_actual)
        self.allowed_variants = [normalize_variant_name(v) for v in (allowed_variants or []) if v]
        new_interactive = bool(interactive)
        if new_interactive != self.interactive:
            self.interactive = new_interactive
            if self.interactive:
                self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
                self.setCursor(Qt.CursorShape.PointingHandCursor)
                try:
                    self.clicked.disconnect(self.open_variant_menu)
                except TypeError:
                    pass
                self.clicked.connect(self.open_variant_menu)
            else:
                try:
                    self.clicked.disconnect(self.open_variant_menu)
                except TypeError:
                    pass
                self.unsetCursor()
                self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.update_appearance()

    def open_variant_menu(self):
        if not self.interactive:
            return
        menu = QMenu(self)
        pal = menu.palette()
        pal.setColor(QPalette.ColorRole.Window, QColor("#0f172a"))
        pal.setColor(QPalette.ColorRole.Base, QColor("#0f172a"))
        pal.setColor(QPalette.ColorRole.WindowText, QColor("#ffffff"))
        pal.setColor(QPalette.ColorRole.Text, QColor("#ffffff"))
        pal.setColor(QPalette.ColorRole.ButtonText, QColor("#ffffff"))
        pal.setColor(QPalette.ColorRole.Highlight, QColor("#e25b70"))
        pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
        menu.setPalette(pal)
        menu.setStyleSheet("""
            QMenu {
                background-color: #0f172a;
                color: #ffffff;
                border: 1.5px solid #f29ca4;
                border-radius: 8px;
                padding: 4px;
                font-size: 12px;
            }
            QMenu::item {
                padding: 5px 18px 5px 8px;
                border-radius: 5px;
                color: #ffffff;
                background-color: transparent;
            }
            QMenu::item:selected {
                background-color: #e25b70;
                color: #ffffff;
            }
            QMenu::item:checked {
                font-weight: bold;
                color: #ffffff;
                background-color: rgba(242, 156, 164, 0.25);
            }
            QMenu::separator {
                height: 1px;
                background: #334155;
                margin: 4px 8px;
            }
        """)
        official = [k for k in self.allowed_variants if k in VARIANT_COLOR_MAP]
        shown = set()
        if official:
            for key in official:
                if key in shown:
                    continue
                shown.add(key)
                info = VARIANT_COLOR_MAP[key]
                icon = _create_variant_swatch_icon(info["color"], info["border"])
                act = QAction(icon, f"{info['name']} ★", menu)
                act.setCheckable(True)
                act.setChecked(key == self.variante_actual)
                act.triggered.connect(lambda checked=False, v=key: self._select_variant(v))
                menu.addAction(act)
            remaining = [k for k in VARIANT_COLOR_MAP if k not in shown]
            if remaining:
                menu.addSeparator()
        for key, info in VARIANT_COLOR_MAP.items():
            if key in shown:
                continue
            icon = _create_variant_swatch_icon(info["color"], info["border"])
            act = QAction(icon, info["name"], menu)
            act.setCheckable(True)
            act.setChecked(key == self.variante_actual)
            act.triggered.connect(lambda checked=False, v=key: self._select_variant(v))
            menu.addAction(act)

        menu.exec(self.mapToGlobal(QPoint(0, self.height() + 2)))

    def _select_variant(self, nueva_variante: str):
        nueva_variante = normalize_variant_name(nueva_variante)
        if nueva_variante == self.variante_actual:
            return
        self.variante_actual = nueva_variante
        self.update_appearance()
        self.variant_changed.emit(self.id_api, nueva_variante)


class VariantLegendBar(QWidget):
    """Barra horizontal explicativa de los colores de Variantes."""

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 4, 10, 4)
        layout.setSpacing(12)

        lbl_title = QLabel("Variantes:", self)
        lbl_title.setStyleSheet("font-weight: bold; font-size: 11px; color: #38bdf8;")
        layout.addWidget(lbl_title)

        for _key, info in VARIANT_COLOR_MAP.items():
            item_widget = QWidget(self)
            item_layout = QHBoxLayout(item_widget)
            item_layout.setContentsMargins(0, 0, 0, 0)
            item_layout.setSpacing(5)

            badge = QLabel(self)
            badge.setFixedSize(10, 18)
            badge.setStyleSheet(
                f"background-color: {info['color']}; border: 1px solid {info['border']}; border-radius: 3px;"
            )

            txt = QLabel(f"{info['name']}", self)
            txt.setStyleSheet("font-size: 11px; color: #f8fafc; font-weight: 500;")

            item_layout.addWidget(badge)
            item_layout.addWidget(txt)
            layout.addWidget(item_widget)

        layout.addStretch()
        self.setStyleSheet("""
            QWidget {
                background-color: rgba(15, 23, 42, 0.75);
                border: 1px solid rgba(56, 189, 248, 0.3);
                border-radius: 10px;
            }
        """)


class VariantTagLabel(QLabel):
    """Píldora compacta con el nombre corto y color de la variante (ej. Reverse, Poké Ball, Master Ball)."""

    def __init__(self, variante="Normal", card_w: int = 120, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._card_w = card_w
        self.set_variante(variante)

    def set_variante(self, variante: str, card_w: int | None = None):
        if card_w is not None:
            self._card_w = int(card_w)
        vn = normalize_variant_name(variante)
        info = VARIANT_COLOR_MAP.get(vn, VARIANT_COLOR_MAP["Normal"])
        short_lbl = VARIANT_SHORT_LABELS.get(vn, vn)
        c = QColor(info["color"])
        fsize = 8 if self._card_w < 96 else 9
        pad = "1px 4px" if self._card_w < 96 else "1px 5px"
        self.setText(short_lbl)
        self.setStyleSheet(f"""
            QLabel {{
                background-color: rgba({c.red()}, {c.green()}, {c.blue()}, 222);
                color: #ffffff;
                font-weight: 800;
                font-size: {fsize}px;
                border: 1px solid {info['border']};
                border-radius: 4px;
                padding: {pad};
            }}
        """)
        self.adjustSize()
