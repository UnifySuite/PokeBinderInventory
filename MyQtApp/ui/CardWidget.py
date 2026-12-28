"""Fachada de compatibilidad hacia atrás; la implementación vive en MyQtApp.ui.card_viewer."""

from MyQtApp.ui.card_viewer import (
    _ACTIVE_BG_THREADS,
    _track_detached_thread,
    _create_variant_swatch_icon,
    LanguageBadgeLabel,
    VariantBadgeButton,
    VariantLegendBar,
    VariantTagLabel,
    CardDetailDialog,
    CardPriceCompareDialog,
    InfoIconLabel,
    InteractiveCard3DWidget,
    CardZoomOverlay,
    ClickableLabel,
    CardItemWidget,
)

__all__ = [
    "_ACTIVE_BG_THREADS",
    "_track_detached_thread",
    "_create_variant_swatch_icon",
    "LanguageBadgeLabel",
    "VariantBadgeButton",
    "VariantLegendBar",
    "VariantTagLabel",
    "CardDetailDialog",
    "CardPriceCompareDialog",
    "InfoIconLabel",
    "InteractiveCard3DWidget",
    "CardZoomOverlay",
    "ClickableLabel",
    "CardItemWidget",
]
