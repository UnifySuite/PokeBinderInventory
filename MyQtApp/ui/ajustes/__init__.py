"""Paquete modularizado de la vista de Ajustes."""

from MyQtApp.ui.ajustes.ui_helpers import (
    PRESET_AVATARS,
    resolve_avatar_path,
    _get_circular_avatar,
    _make_divider,
    _make_section_card,
    _make_setting_row,
    _style_settings_combobox,
    _make_slider_row,
)
from MyQtApp.ui.ajustes.account_dialogs import (
    AvatarPickerDialog,
    EditUsernameDialog,
    PasswordConfigDialog,
    DeleteAccountDialog,
)
from MyQtApp.ui.ajustes.system_dialogs import (
    RestoreBackupDialog,
    PokeBinderInfoDialog,
)
from MyQtApp.ui.ajustes.view import AjustesWidget

__all__ = [
    "PRESET_AVATARS",
    "resolve_avatar_path",
    "_get_circular_avatar",
    "_make_divider",
    "_make_section_card",
    "_make_setting_row",
    "_style_settings_combobox",
    "_make_slider_row",
    "AvatarPickerDialog",
    "EditUsernameDialog",
    "PasswordConfigDialog",
    "DeleteAccountDialog",
    "RestoreBackupDialog",
    "PokeBinderInfoDialog",
    "AjustesWidget",
]
