"""Sistema propio de alertas, confirmaciones y sonidos suaves de PokeBinder.

Reemplaza los cuadros nativos de Windows (`QMessageBox`) para evitar el pitido
del sistema operativo (`MessageBeep`) y mantener 100% la estética de la app
(tema claro sakura y modo oscuro) con acordes suaves propios que respetan
el volumen de efectos configurado en Ajustes.
"""

from __future__ import annotations

import os
from typing import Optional

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QFont
from PyQt6.QtMultimedia import QSoundEffect
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from MyQtApp.config import SOUNDS_DIR, load_settings
from MyQtApp.i18n import t

_SOUND_CACHE: dict[str, QSoundEffect] = {}
_ALERTS_INSTALLED: bool = False

_SOUND_FILE_BY_KIND: dict[str, str] = {
    "success": "notify_success.wav",
    "info": "notify_info.wav",
    "question": "notify_info.wav",
    "warning": "notify_warning.wav",
    "wait": "notify_warning.wav",
    "error": "notify_warning.wav",
    "critical": "notify_warning.wav",
}


def play_ui_chime(kind: str = "info") -> None:
    """Reproduce un acorde suave propio de PokeBinder respetando `volumen_sonido`."""
    try:
        platform = os.environ.get("QT_QPA_PLATFORM", "").strip().lower()
        if platform in ("offscreen", "minimal", "minimalegl"):
            return

        app = QApplication.instance()
        if app is None:
            return

        settings = load_settings()
        vol_pct = int(settings.get("volumen_sonido", 80) or 0)
        if vol_pct <= 0:
            return

        norm_kind = str(kind or "info").strip().lower()
        filename = _SOUND_FILE_BY_KIND.get(norm_kind, "notify_info.wav")
        path = os.path.join(SOUNDS_DIR, filename)
        if not os.path.exists(path):
            fallback = os.path.join(SOUNDS_DIR, "click.wav")
            if not os.path.exists(fallback):
                return
            path = fallback

        effect = _SOUND_CACHE.get(path)
        if effect is None:
            effect = QSoundEffect(app)
            effect.setSource(QUrl.fromLocalFile(path))
            _SOUND_CACHE[path] = effect

        effect.setVolume(max(0.0, min(1.0, vol_pct / 100.0)))
        effect.play()
    except Exception:
        pass


_KIND_VISUALS: dict[str, tuple[str, str, str]] = {
    # kind -> (emoji, accent_light, accent_dark)
    "success": ("✅", "#16a34a", "#4ade80"),
    "info": ("💡", "#e25b70", "#f472b6"),
    "question": ("❓", "#e25b70", "#f472b6"),
    "warning": ("⚠️", "#d97706", "#fbbf24"),
    "error": ("⛔", "#dc2626", "#f87171"),
    "critical": ("⛔", "#dc2626", "#f87171"),
}

_STD_BTN_LABELS: dict[QMessageBox.StandardButton, str] = {
    QMessageBox.StandardButton.Ok: "Aceptar",
    QMessageBox.StandardButton.Yes: "Sí",
    QMessageBox.StandardButton.No: "No",
    QMessageBox.StandardButton.Cancel: "Cancelar",
    QMessageBox.StandardButton.Close: "Cerrar",
    QMessageBox.StandardButton.Apply: "Aplicar",
    QMessageBox.StandardButton.Discard: "Descartar",
    QMessageBox.StandardButton.Save: "Guardar",
}

_STD_BTN_ORDER: tuple[QMessageBox.StandardButton, ...] = (
    QMessageBox.StandardButton.Cancel,
    QMessageBox.StandardButton.Discard,
    QMessageBox.StandardButton.No,
    QMessageBox.StandardButton.Close,
    QMessageBox.StandardButton.Apply,
    QMessageBox.StandardButton.Save,
    QMessageBox.StandardButton.Yes,
    QMessageBox.StandardButton.Ok,
)


class PokeAlertDialog(QDialog):
    """Diálogo de alerta/confirmación personalizado de PokeBinder (cero sonidos de Windows)."""

    def __init__(
        self,
        title: str,
        text: str,
        kind: str = "info",
        buttons=QMessageBox.StandardButton.Ok,
        default_button=QMessageBox.StandardButton.NoButton,
        parent=None,
        play_sound: bool = True,
    ):
        super().__init__(parent)
        self._kind = str(kind or "info").lower()
        self._clicked_button = QMessageBox.StandardButton.Cancel
        self._play_sound = bool(play_sound)
        self._sound_played = False

        dark_mode = bool(load_settings().get("tema_oscuro", False))
        icon_char, accent_light, accent_dark = _KIND_VISUALS.get(
            self._kind, _KIND_VISUALS["info"]
        )
        accent = accent_dark if dark_mode else accent_light

        bg_main = "#0f172a" if dark_mode else "#fff5f7"
        bg_card = "#1e293b" if dark_mode else "#ffffff"
        border_col = "#334155" if dark_mode else "#f2b8c3"
        title_col = "#f8fafc" if dark_mode else "#5a2a3a"
        body_col = "#cbd5e1" if dark_mode else "#4a2533"
        sec_bg = "#334155" if dark_mode else "#fff0f3"
        sec_fg = "#f1f5f9" if dark_mode else "#5a2a3a"
        sec_hover = "#475569" if dark_mode else "#fad8de"

        self.setWindowTitle(str(title or "PokeBinder"))
        self.setModal(True)
        self.setMinimumWidth(360)
        self.setMaximumWidth(540)
        self.setStyleSheet(f"""
            QDialog {{
                background-color: {bg_main};
            }}
            QFrame#AlertCard {{
                background-color: {bg_card};
                border: 1.5px solid {border_col};
                border-radius: 14px;
            }}
        """)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 14)

        card = QFrame(self)
        card.setObjectName("AlertCard")
        card_lay = QVBoxLayout(card)
        card_lay.setContentsMargins(18, 16, 18, 16)
        card_lay.setSpacing(14)

        # Cabecera con ícono + título
        header = QHBoxLayout()
        header.setSpacing(10)

        lbl_ico = QLabel(icon_char, card)
        lbl_ico.setFixedSize(36, 36)
        lbl_ico.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_ico.setStyleSheet(
            f"background-color: {sec_bg}; border: 1.5px solid {accent};"
            f" border-radius: 18px; font-size: 16px;"
        )
        header.addWidget(lbl_ico)

        lbl_title = QLabel(str(title or "PokeBinder"), card)
        lbl_title.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        lbl_title.setStyleSheet(f"color: {title_col}; background: transparent; border: none;")
        lbl_title.setWordWrap(True)
        header.addWidget(lbl_title, 1)
        card_lay.addLayout(header)

        # Cuerpo del mensaje
        lbl_msg = QLabel(str(text or ""), card)
        lbl_msg.setFont(QFont("Segoe UI", 10))
        lbl_msg.setStyleSheet(f"color: {body_col}; background: transparent; border: none;")
        lbl_msg.setWordWrap(True)
        lbl_msg.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        card_lay.addWidget(lbl_msg)

        # Botonera
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.addStretch()

        active_btns = [b for b in _STD_BTN_ORDER if bool(buttons & b)]
        if not active_btns:
            active_btns = [QMessageBox.StandardButton.Ok]

        primary_set = {
            QMessageBox.StandardButton.Ok,
            QMessageBox.StandardButton.Yes,
            QMessageBox.StandardButton.Save,
            QMessageBox.StandardButton.Apply,
        }

        primary_style = f"""
            QPushButton {{
                background-color: {accent};
                color: #ffffff;
                border: 1.5px solid {accent};
                border-radius: 9px;
                padding: 6px 18px;
                font-size: 12px;
                font-weight: 700;
                min-width: 82px;
            }}
            QPushButton:hover {{
                background-color: #c94358;
                border-color: #c94358;
            }}
        """
        secondary_style = f"""
            QPushButton {{
                background-color: {sec_bg};
                color: {sec_fg};
                border: 1.5px solid {border_col};
                border-radius: 9px;
                padding: 6px 16px;
                font-size: 12px;
                font-weight: 600;
                min-width: 82px;
            }}
            QPushButton:hover {{
                background-color: {sec_hover};
                border-color: {accent};
            }}
        """

        self._button_map: dict[QMessageBox.StandardButton, QPushButton] = {}
        for std_btn in active_btns:
            label = t(_STD_BTN_LABELS.get(std_btn, "Aceptar"))
            btn = QPushButton(label, card)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedHeight(34)
            is_primary = (std_btn == default_button) or (
                default_button == QMessageBox.StandardButton.NoButton and std_btn in primary_set
            )
            btn.setStyleSheet(primary_style if is_primary else secondary_style)
            if is_primary:
                btn.setDefault(True)
            btn.clicked.connect(lambda checked=False, sb=std_btn: self._finish_with(sb))
            btn_row.addWidget(btn)
            self._button_map[std_btn] = btn

        # Valor de retorno por defecto si el usuario cierra con la X o Esc
        if QMessageBox.StandardButton.No in active_btns:
            self._clicked_button = QMessageBox.StandardButton.No
        elif QMessageBox.StandardButton.Cancel in active_btns:
            self._clicked_button = QMessageBox.StandardButton.Cancel
        else:
            self._clicked_button = active_btns[-1]

        card_lay.addLayout(btn_row)
        outer.addWidget(card)
        self.adjustSize()

    def _finish_with(self, std_btn: QMessageBox.StandardButton):
        self._clicked_button = std_btn
        self.accept()

    def showEvent(self, event):
        super().showEvent(event)
        if self._play_sound and not self._sound_played:
            self._sound_played = True
            play_ui_chime(self._kind)

    @property
    def clicked_standard_button(self) -> QMessageBox.StandardButton:
        return self._clicked_button


def _exec_poke_alert(
    parent,
    title: str,
    text: str,
    kind: str,
    buttons=QMessageBox.StandardButton.Ok,
    default_button=QMessageBox.StandardButton.NoButton,
) -> QMessageBox.StandardButton:
    dlg = PokeAlertDialog(
        title=title,
        text=text,
        kind=kind,
        buttons=buttons,
        default_button=default_button,
        parent=parent,
    )
    dlg.exec()
    return dlg.clicked_standard_button


def show_info_alert(parent, title: str, text: str) -> QMessageBox.StandardButton:
    return _exec_poke_alert(parent, title, text, kind="info")


def show_success_alert(parent, title: str, text: str) -> QMessageBox.StandardButton:
    return _exec_poke_alert(parent, title, text, kind="success")


def show_warning_alert(parent, title: str, text: str) -> QMessageBox.StandardButton:
    return _exec_poke_alert(parent, title, text, kind="warning")


def show_error_alert(parent, title: str, text: str) -> QMessageBox.StandardButton:
    return _exec_poke_alert(parent, title, text, kind="error")


def ask_confirm_alert(
    parent,
    title: str,
    text: str,
    default_yes: bool = False,
) -> bool:
    default_btn = QMessageBox.StandardButton.Yes if default_yes else QMessageBox.StandardButton.No
    res = _exec_poke_alert(
        parent,
        title,
        text,
        kind="question",
        buttons=QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        default_button=default_btn,
    )
    return res == QMessageBox.StandardButton.Yes


def ask_custom_buttons_alert(
    parent,
    title: str,
    text: str,
    button_labels: list[tuple[str, str]],
    kind: str = "warning",
    default_key: str | None = None,
) -> str | None:
    """
    Muestra un PokeAlertDialog con botones personalizados `[(key, label), ...]`.
    Retorna el `key` del botón pulsado o `None` si se cierra el diálogo.
    """
    dlg = PokeAlertDialog(
        title=title,
        text=text,
        kind=kind,
        buttons=QMessageBox.StandardButton.NoButton,
        parent=parent,
    )
    dlg.setMinimumWidth(480)
    dlg.setMaximumWidth(640)
    # Reemplazar botonera estándar por botones personalizados con el mismo estilo
    card = dlg.findChild(QFrame, "AlertCard")
    if card is not None and card.layout() is not None:
        old_btn_item = card.layout().takeAt(card.layout().count() - 1)
        if old_btn_item is not None and old_btn_item.layout() is not None:
            while old_btn_item.layout().count():
                ch = old_btn_item.layout().takeAt(0)
                if ch and ch.widget():
                    w_old = ch.widget()
                    w_old.hide()
                    w_old.setParent(None)
                    w_old.deleteLater()

        dark_mode = bool(load_settings().get("tema_oscuro", False))
        _ico, acc_l, acc_d = _KIND_VISUALS.get(kind, _KIND_VISUALS["warning"])
        accent = acc_d if dark_mode else acc_l
        border_col = "#334155" if dark_mode else "#f2b8c3"
        sec_bg = "#334155" if dark_mode else "#fff0f3"
        sec_fg = "#f1f5f9" if dark_mode else "#5a2a3a"
        sec_hover = "#475569" if dark_mode else "#fad8de"

        primary_style = f"""
            QPushButton {{
                background-color: {accent};
                color: #ffffff;
                border: 1.5px solid {accent};
                border-radius: 9px;
                padding: 6px 18px;
                font-size: 12px;
                font-weight: 700;
            }}
            QPushButton:hover {{
                background-color: #c94358;
                border-color: #c94358;
            }}
        """
        secondary_style = f"""
            QPushButton {{
                background-color: {sec_bg};
                color: {sec_fg};
                border: 1.5px solid {border_col};
                border-radius: 9px;
                padding: 6px 18px;
                font-size: 12px;
                font-weight: 600;
            }}
            QPushButton:hover {{
                background-color: {sec_hover};
                border-color: {accent};
            }}
        """

        chosen = [None]
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addStretch()

        def _pick(k: str):
            chosen[0] = k
            dlg.accept()

        for key, lbl in button_labels:
            btn = QPushButton(lbl, card)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedHeight(36)
            is_prim = (key == default_key)
            btn.setStyleSheet(primary_style if is_prim else secondary_style)
            btn.adjustSize()
            btn.setMinimumWidth(max(96, btn.sizeHint().width() + 12))
            if is_prim:
                btn.setDefault(True)
            btn.clicked.connect(lambda checked=False, _k=key: _pick(_k))
            row.addWidget(btn)

        card.layout().addLayout(row)
        dlg.adjustSize()
        dlg.exec()
        return chosen[0]

    dlg.exec()
    return None


def install_custom_alerts() -> None:
    """
    Redirige globalmente `QMessageBox.information/warning/critical/question`
    hacia `PokeAlertDialog` para eliminar por completo el sonido de sistema de Windows
    y unificar todas las alertas con la estética y sonidos propios de PokeBinder.
    """
    global _ALERTS_INSTALLED
    if _ALERTS_INSTALLED:
        return
    _ALERTS_INSTALLED = True

    def _patched_info(
        parent,
        title,
        text,
        buttons=QMessageBox.StandardButton.Ok,
        defaultButton=QMessageBox.StandardButton.NoButton,
    ):
        return _exec_poke_alert(parent, title, text, kind="success", buttons=buttons, default_button=defaultButton)

    def _patched_warning(
        parent,
        title,
        text,
        buttons=QMessageBox.StandardButton.Ok,
        defaultButton=QMessageBox.StandardButton.NoButton,
    ):
        return _exec_poke_alert(parent, title, text, kind="warning", buttons=buttons, default_button=defaultButton)

    def _patched_critical(
        parent,
        title,
        text,
        buttons=QMessageBox.StandardButton.Ok,
        defaultButton=QMessageBox.StandardButton.NoButton,
    ):
        return _exec_poke_alert(parent, title, text, kind="error", buttons=buttons, default_button=defaultButton)

    def _patched_question(
        parent,
        title,
        text,
        buttons=QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        defaultButton=QMessageBox.StandardButton.NoButton,
    ):
        return _exec_poke_alert(parent, title, text, kind="question", buttons=buttons, default_button=defaultButton)

    QMessageBox.information = staticmethod(_patched_info)
    QMessageBox.warning = staticmethod(_patched_warning)
    QMessageBox.critical = staticmethod(_patched_critical)
    QMessageBox.question = staticmethod(_patched_question)


_COLOR_DIALOG_INSTALLED: bool = False


def sync_custom_colors_to_dialog() -> None:
    """Carga los hasta 16 colores personalizados guardados en settings.json dentro de QColorDialog."""
    try:
        from PyQt6.QtGui import QColor
        from PyQt6.QtWidgets import QColorDialog

        saved = load_settings().get("custom_colors", [])
        if not isinstance(saved, list):
            return
        max_slots = QColorDialog.customCount()
        for idx in range(max_slots):
            if idx < len(saved) and isinstance(saved[idx], str) and QColor(saved[idx]).isValid():
                QColorDialog.setCustomColor(idx, QColor(saved[idx]))
            else:
                QColorDialog.setCustomColor(idx, QColor("#ffffff"))
    except Exception:
        pass


def persist_custom_colors_from_dialog(chosen_color=None) -> list[str]:
    """
    Lee los Custom Colors de QColorDialog, añade automáticamente `chosen_color` si es nuevo,
    y los persiste de forma permanente en `settings.json` (incluido en exportaciones de perfil).
    """
    try:
        from PyQt6.QtGui import QColor
        from PyQt6.QtWidgets import QColorDialog
        from MyQtApp.config import save_settings

        max_slots = QColorDialog.customCount()
        colors: list[str] = []
        seen: set[str] = set()

        for idx in range(max_slots):
            c = QColorDialog.customColor(idx)
            if c.isValid():
                hx = c.name().lower()
                # Ignorar los slots blancos vacíos por defecto de Qt
                if hx != "#ffffff" and hx not in seen:
                    colors.append(hx)
                    seen.add(hx)

        if chosen_color is not None and chosen_color.isValid():
            ch_hex = chosen_color.name().lower()
            if ch_hex != "#ffffff" and ch_hex not in seen:
                if len(colors) < max_slots:
                    colors.append(ch_hex)
                else:
                    colors = [ch_hex] + colors[: max_slots - 1]

        settings = load_settings()
        settings["custom_colors"] = colors[:max_slots]
        save_settings(settings)

        # Reflejar inmediatamente el orden actualizado en los 16 slots del diálogo
        for idx in range(max_slots):
            if idx < len(colors):
                QColorDialog.setCustomColor(idx, QColor(colors[idx]))
            else:
                QColorDialog.setCustomColor(idx, QColor("#ffffff"))
        return colors[:max_slots]
    except Exception:
        return []


def install_persistent_color_dialog() -> None:
    """Hace persistentes los Custom Colors de QColorDialog.getColor en toda la aplicación."""
    global _COLOR_DIALOG_INSTALLED
    if _COLOR_DIALOG_INSTALLED:
        return
    _COLOR_DIALOG_INSTALLED = True

    from PyQt6.QtWidgets import QColorDialog

    orig_get_color = QColorDialog.getColor
    sync_custom_colors_to_dialog()

    def _patched_get_color(*args, **kwargs):
        sync_custom_colors_to_dialog()
        chosen = orig_get_color(*args, **kwargs)
        persist_custom_colors_from_dialog(chosen if (chosen is not None and chosen.isValid()) else None)
        return chosen

    QColorDialog.getColor = staticmethod(_patched_get_color)
