"""Fachada retrocompatible para el paquete modular `MyQtApp.ui.ajustes`."""

from MyQtApp.ui.ajustes import (
    PRESET_AVATARS,
    AjustesWidget,
    AvatarPickerDialog,
    DeleteAccountDialog,
    EditUsernameDialog,
    PasswordConfigDialog,
    PokeBinderInfoDialog,
    RestoreBackupDialog,
    _get_circular_avatar,
    _make_divider,
    _make_section_card,
    _make_setting_row,
    _make_slider_row,
    _style_settings_combobox,
    resolve_avatar_path,
)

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
