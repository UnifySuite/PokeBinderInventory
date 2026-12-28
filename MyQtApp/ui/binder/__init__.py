"""Paquete modularizado del sistema de Binder."""

from MyQtApp.ui.binder.constants import (
    BINDER_MODES,
    BINDER_THEMES,
    BINDER_DESIGNS,
    BINDER_COVERS_DIR,
    resolve_design_key,
    get_design_default_interior_color,
    compute_responsive_binder_metrics,
)
from MyQtApp.ui.binder.widgets import (
    DraggableCardLabel,
    BinderSlot,
    BinderPage,
    BinderInsideCoverWidget,
)
from MyQtApp.ui.binder.sidebar import InventorySidebar
from MyQtApp.ui.binder.pricing_bar import (
    calculate_folder_prices,
    format_source_total,
    render_binder_price_pills,
)
from MyQtApp.ui.binder.folders_shelf import (
    create_folder_card_widget,
    open_folder_context_menu,
    open_binder_3d_viewer,
)
from MyQtApp.ui.binder.dialogs import (
    open_binder_editor_dialog,
    open_manage_folders_dialog,
)
from MyQtApp.ui.binder.view import BinderView

__all__ = [
    "BINDER_MODES",
    "BINDER_THEMES",
    "BINDER_DESIGNS",
    "BINDER_COVERS_DIR",
    "resolve_design_key",
    "get_design_default_interior_color",
    "compute_responsive_binder_metrics",
    "DraggableCardLabel",
    "BinderSlot",
    "BinderPage",
    "BinderInsideCoverWidget",
    "InventorySidebar",
    "calculate_folder_prices",
    "format_source_total",
    "render_binder_price_pills",
    "create_folder_card_widget",
    "open_folder_context_menu",
    "open_binder_3d_viewer",
    "open_binder_editor_dialog",
    "open_manage_folders_dialog",
    "BinderView",
]
