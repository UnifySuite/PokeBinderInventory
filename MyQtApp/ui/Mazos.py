"""Fachada retrocompatible para el paquete modular `MyQtApp.ui.mazos`."""

from MyQtApp.ui.mazos import (
    DECK_BOXES_STYLE_FILE,
    DeckBoxCustomizeDialog,
    DeckCardTileWidget,
    DeckDropZoneFrame,
    DraggableCollectionCardWidget,
    MazosView,
    _DEFAULT_DESIGN_KEYS,
    _load_deck_box_styles,
    _save_deck_box_styles,
)

__all__ = [
    "DECK_BOXES_STYLE_FILE",
    "_DEFAULT_DESIGN_KEYS",
    "_load_deck_box_styles",
    "_save_deck_box_styles",
    "DeckCardTileWidget",
    "DeckDropZoneFrame",
    "DraggableCollectionCardWidget",
    "DeckBoxCustomizeDialog",
    "MazosView",
]
