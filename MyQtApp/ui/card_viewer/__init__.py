"""Paquete modularizado del visor de cartas, badges, diálogo de precios y zoom 3D."""

from MyQtApp.ui.card_viewer.threads import _ACTIVE_BG_THREADS, _track_detached_thread
from MyQtApp.ui.card_viewer.badges import (
    LanguageBadgeLabel,
    VariantBadgeButton,
    VariantLegendBar,
    VariantTagLabel,
    _create_variant_swatch_icon,
)
from MyQtApp.ui.card_viewer.detail_dialog import (
    CardDetailDialog,
    CardPriceCompareDialog,
    InfoIconLabel,
)
from MyQtApp.ui.card_viewer.gl_card_renderer import (
    CardGLCanvas,
    is_gpu_renderer_allowed,
)
from MyQtApp.ui.card_viewer.zoom_overlay import (
    CardZoomOverlay,
    InteractiveCard3DWidget,
)
from MyQtApp.ui.card_viewer.card_item import (
    CardItemWidget,
    ClickableLabel,
)
from MyQtApp.ui.card_viewer.widget_pool import CardWidgetPool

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
    "CardGLCanvas",
    "is_gpu_renderer_allowed",
    "InteractiveCard3DWidget",
    "CardZoomOverlay",
    "ClickableLabel",
    "CardItemWidget",
    "CardWidgetPool",
]
