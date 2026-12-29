"""Vista principal y gestión de carpetas del Binder."""

import copy
import os
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QScrollArea,
    QGridLayout, QFrame, QPushButton, QApplication, QSizePolicy,
    QStackedWidget, QGraphicsOpacityEffect, QLineEdit, QComboBox,
    QDialog, QMessageBox,
)
from PyQt6.QtCore import (
    Qt, QEvent, QPoint, QEasingCurve,
    QPropertyAnimation, QRectF, QTimer, pyqtSignal,
)
from PyQt6.QtGui import (
    QPixmap, QShortcut, QKeySequence,
)
from sqlalchemy import func

from MyQtApp.config import IMAGES_DIR, BINDER_DATA_FILE, load_settings, save_settings
from MyQtApp.session import SessionLocal
from MyQtApp.models import Cartas, UsuarioCarta
from MyQtApp.app.getImgs import get_pixmap_from_zip, get_webp_pixmap, get_card_placeholder_pixmap
from MyQtApp.app.price_updater import PriceUpdaterThread
from MyQtApp.i18n import t, language_manager
from MyQtApp.ui.BinderCoverWidget import (
    BinderCoverWidget, resolve_design_key, get_design_default_interior_color,
)
from MyQtApp.ui.AdvancedCoverStudio import AdvancedCoverStudioDialog
from MyQtApp.ui.BinderBookAnimations import (
    BinderSpreadFrame,
    ZoomedSpreadViewport,
    PageFlipAnimationOverlay,
    BinderOpenAnimationOverlay,
    BinderViewZoomOverlay,
    BinderPageMinimap,
    render_transparent_cover_pixmap,
)
from MyQtApp.ui.pixmap_cache import get_cached_pixmap
from MyQtApp.ui.toast import show_toast
from MyQtApp.services.binder_store import (
    count_cards_by_page,
    count_used_cards_across_folders,
    extract_folder_card_entries,
    extract_sleeve_color,
    load_binder_file,
    parse_card_entry,
    reflow_folder_cards_for_mode,
    save_binder_file,
    swap_folder_pages,
)
from MyQtApp.ui.binder.constants import (
    BINDER_MODES,
    BINDER_MODE_ORDER,
    compute_responsive_binder_metrics,
    compute_responsive_single_page_metrics,
)
from MyQtApp.ui.binder.dialogs import (
    open_binder_editor_dialog,
    open_manage_folders_dialog,
)
from MyQtApp.ui.binder.folders_shelf import (
    create_folder_card_widget,
    open_binder_3d_viewer,
    open_folder_context_menu,
)
from MyQtApp.ui.binder.pricing_bar import (
    calculate_folder_prices,
    format_source_total,
    render_binder_price_pills,
)
from MyQtApp.ui.binder.widgets import (
    DraggableCardLabel,
    BinderSlot,
    BinderPage,
    BinderInsideCoverWidget,
    SinglePageSheetFrame,
    FloatingSideNavButton,
)
from MyQtApp.ui.binder.sidebar import InventorySidebar


class BinderView(QWidget):
    open_binder_in_print_requested = pyqtSignal(str, str)  # (folder_id, mode: "print" | "csv")
    inside_binder_changed = pyqtSignal(bool)
    selection_count_changed = pyqtSignal(int)

    def __init__(self, usuario, parent=None):
        super().__init__(parent)
        self.usuario = usuario
        self.binder_data = {}
        self.current_folder_id = None
        self.current_spread_index = 0 # 0 means pages 0 and 1
        self.current_page_index = 0   # Used in single-page ('paginas') mode
        _saved_view_mode = str(load_settings().get("binder_view_mode", "carpeta") or "carpeta").strip().lower()
        self.binder_view_mode = "paginas" if _saved_view_mode == "paginas" else "carpeta"
        self.current_mode = "3x3" # mode determined by folder
        self._active_flip_overlay = None
        self._active_open_overlay = None
        self._active_view_zoom_overlay = None
        self._drag_turn_state = None
        self._folder_cover_widgets = {}
        self._card_meta_cache: dict[tuple[str, str], Cartas] = {}
        self.show_card_details = False
        self.move_pages_mode = False
        self._selected_move_page: int | None = None
        self._folders_grid_cols: int | None = None
        self._suppress_folders_resize_render = False
        self._in_folders_resize_render = False
        self._last_spread_metrics: dict | None = None
        self._spread_resize_timer = QTimer(self)
        self._spread_resize_timer.setSingleShot(True)
        self._spread_resize_timer.timeout.connect(self._apply_responsive_spread_size)
        
        self.load_binder_data()
        
        # Main Layout
        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)
        
        # --- Left Panel: Inventory ---
        left_container = QWidget()
        left_container.setFixedWidth(240) # Sidebar width
        left_container.setStyleSheet("""
            background-color: #ffeef2; 
            border-right: 2px solid #f3c8d1;
        """)
        left_layout = QVBoxLayout(left_container)
        
        self.inventory = InventorySidebar(usuario, binder_view=self)
        self.inventory.card_removed_from_binder.connect(self.quitar_carta_arrastrada)
        left_layout.addWidget(self.inventory)
        
        main_layout.addWidget(left_container)
        
        # --- Right Panel: Stacked Widget (Vista Carpetas vs Vista Binder Páginas) ---
        self.main_stack = QStackedWidget()
        main_layout.addWidget(self.main_stack, 1)

        # 1. Pantalla: Vista de Carpetas (Gallery / Home de Carpetas)
        self.folders_view_widget = QWidget()
        self.setup_folders_view()
        self.main_stack.addWidget(self.folders_view_widget)

        # 2. Pantalla: Vista de Páginas del Binder
        self.binder_pages_widget = QWidget()
        self.setup_binder_pages_view()
        self.main_stack.addWidget(self.binder_pages_widget)

        self.main_stack.currentChanged.connect(self._on_main_stack_changed)

        # Mostrar carpetas inicialmente
        self.mostrar_vista_carpetas()
        language_manager.language_changed.connect(self.retranslate_ui)

    def is_inside_binder(self) -> bool:
        """Indica si actualmente se está visualizando el interior de una carpeta."""
        return self.main_stack.currentWidget() == self.binder_pages_widget

    def _on_main_stack_changed(self, index: int):
        self.inside_binder_changed.emit(self.is_inside_binder())

    def setup_folders_view(self):
        """Configura la vista inicial de binders del usuario (limpia y sin emojis)."""
        layout = QVBoxLayout(self.folders_view_widget)
        layout.setContentsMargins(28, 22, 28, 22)
        layout.setSpacing(16)

        # Header de Vista Binders (se oculta automáticamente cuando no hay carpetas)
        self.folders_header_widget = QWidget()
        self.folders_header_widget.setStyleSheet("background: transparent; border: none;")
        top_bar = QHBoxLayout(self.folders_header_widget)
        top_bar.setContentsMargins(0, 0, 0, 0)
        top_bar.setSpacing(14)

        self.lbl_folders_title = QLabel(t("Mis Binders"))
        self.lbl_folders_title.setStyleSheet("font-size: 21px; font-weight: 700; color: #5a2a3a;")
        top_bar.addWidget(self.lbl_folders_title)

        top_bar.addStretch()

        self.btn_crear_carpeta_main = QPushButton(f"+ {t('Nueva Carpeta')}")
        self.btn_crear_carpeta_main.setFixedHeight(38)
        self.btn_crear_carpeta_main.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_crear_carpeta_main.setStyleSheet("""
            QPushButton {
                background-color: #f7a8b8;
                color: #ffffff;
                font-size: 13px;
                font-weight: 700;
                border: 2px solid #f29ca4;
                border-radius: 12px;
                padding: 4px 20px;
            }
            QPushButton:hover {
                background-color: #f56b7b;
                border-color: #f5475c;
            }
            QPushButton:pressed {
                background-color: #d44854;
            }
        """)
        self.btn_crear_carpeta_main.clicked.connect(self.abrir_dialogo_crear_carpeta)
        top_bar.addWidget(self.btn_crear_carpeta_main)

        layout.addWidget(self.folders_header_widget)

        # Scroll Area para el catálogo de binders o el botón único de creación inicial
        self.folders_scroll = QScrollArea()
        self.folders_scroll.setWidgetResizable(True)
        self.folders_scroll.setStyleSheet("background-color: transparent; border: none;")

        self.folders_container = QWidget()
        self.folders_container.setStyleSheet("background: transparent;")
        self.folders_grid = QGridLayout(self.folders_container)
        self.folders_grid.setSpacing(22)
        self.folders_grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.folders_scroll.setWidget(self.folders_container)
        self.folders_scroll.viewport().installEventFilter(self)

        layout.addWidget(self.folders_scroll, 1)

    def showEvent(self, event):
        super().showEvent(event)
        self._reflow_folders_grid_if_needed()
        if self.is_inside_binder():
            self._spread_resize_timer.start(15)

    def eventFilter(self, obj, event):
        if (
            hasattr(self, "folders_scroll")
            and self.folders_scroll is not None
            and obj is self.folders_scroll.viewport()
            and event.type() == QEvent.Type.Resize
        ):
            self._reflow_folders_grid_if_needed()
        elif (
            hasattr(self, "spread_stack")
            and self.spread_stack is not None
            and obj is self.spread_stack
            and event.type() == QEvent.Type.Resize
        ):
            self._position_floating_page_nav()
            if (
                self.is_inside_binder()
                and self._active_flip_overlay is None
                and self._active_open_overlay is None
                and self._drag_turn_state is None
            ):
                self._spread_resize_timer.start(20)
        return super().eventFilter(obj, event)

    def _reflow_folders_grid_if_needed(self):
        """Re-ajusta la cuadrícula de binders cuando cambia el ancho disponible sin afectar el interior de un binder."""
        if (
            getattr(self, "_suppress_folders_resize_render", False)
            or getattr(self, "_in_folders_resize_render", False)
            or self.is_inside_binder()
            or self._active_open_overlay is not None
            or not self.folders_view_widget.isVisible()
        ):
            return
        if not self.get_user_folders():
            return
        new_cols = self._compute_folders_grid_cols()
        if new_cols != self._folders_grid_cols:
            self._in_folders_resize_render = True
            try:
                self.render_folders_grid()
            finally:
                self._in_folders_resize_render = False

    def setup_binder_pages_view(self):
        """Configura la vista interna del binder seleccionado."""
        right_layout = QVBoxLayout(self.binder_pages_widget)
        right_layout.setContentsMargins(16, 10, 16, 8)
        right_layout.setSpacing(6)
        
        # Header layout for Title, Folder Selector and Back Button
        header_layout = QHBoxLayout()
        header_layout.setSpacing(10)

        # Botón Volver a mis carpetas
        self.btn_back_to_folders = QPushButton(t("Volver a Carpetas"))
        self.btn_back_to_folders.setFixedHeight(32)
        self.btn_back_to_folders.setProperty("class", "pill")
        self.btn_back_to_folders.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_back_to_folders.clicked.connect(lambda: self.mostrar_vista_carpetas(animate_close=True))
        header_layout.addWidget(self.btn_back_to_folders)

        self.title_lbl = QLabel(t("Binder"))
        self.title_lbl.setStyleSheet("font-size: 17px; font-weight: bold; color: #5a2a3a;")
        header_layout.addWidget(self.title_lbl)

        self.combo_folders = QComboBox()
        self.combo_folders.setFixedHeight(30)
        self.combo_folders.setStyleSheet("""
            QComboBox {
                background-color: white;
                border: 1.5px solid #f29ca4;
                border-radius: 8px;
                padding: 2px 10px;
                font-weight: 600;
                color: #5a2a3a;
                min-width: 140px;
            }
        """)
        self.combo_folders.currentIndexChanged.connect(self.on_folder_selected)
        header_layout.addWidget(self.combo_folders)

        self.btn_edit_current_folder = QPushButton(t("Editar"))
        self.btn_edit_current_folder.setFixedHeight(30)
        self.btn_edit_current_folder.setProperty("class", "pill")
        self.btn_edit_current_folder.setToolTip(t("Editar portada, imagen, colores y opciones del binder actual"))
        self.btn_edit_current_folder.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_edit_current_folder.clicked.connect(self.editar_carpeta_actual)
        header_layout.addWidget(self.btn_edit_current_folder)

        header_layout.addStretch()

        right_layout.addLayout(header_layout)

        # Barra de Calculador de Precio Acumulativo del Binder por API (Issue #14)
        self.binder_price_bar = QFrame()
        self.binder_price_bar.setObjectName("BinderPriceBar")
        self.binder_price_bar.setStyleSheet("""
            QFrame#BinderPriceBar {
                background-color: #ffffff;
                border: 1.5px solid #f2c4ce;
                border-radius: 10px;
            }
        """)
        price_bar_layout = QHBoxLayout(self.binder_price_bar)
        price_bar_layout.setContentsMargins(12, 6, 12, 6)
        price_bar_layout.setSpacing(10)

        self.lbl_binder_price_title = QLabel(f"{t('Valor del Binder')}:")
        self.lbl_binder_price_title.setStyleSheet("font-size: 12px; font-weight: bold; color: #5a2a3a; border: none; background: transparent;")
        price_bar_layout.addWidget(self.lbl_binder_price_title)

        self.binder_prices_pills_container = QWidget()
        self.binder_prices_pills_container.setStyleSheet("background: transparent; border: none;")
        self.binder_prices_pills_layout = QHBoxLayout(self.binder_prices_pills_container)
        self.binder_prices_pills_layout.setContentsMargins(0, 0, 0, 0)
        self.binder_prices_pills_layout.setSpacing(8)
        price_bar_layout.addWidget(self.binder_prices_pills_container, 1)

        self.btn_sync_binder_prices = QPushButton(t("Cotizar Mercado"))
        self.btn_sync_binder_prices.setFixedHeight(26)
        self.btn_sync_binder_prices.setProperty("class", "pill")
        self.btn_sync_binder_prices.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_sync_binder_prices.clicked.connect(self.sincronizar_precios_binder_actual)
        price_bar_layout.addWidget(self.btn_sync_binder_prices)

        right_layout.addWidget(self.binder_price_bar)

        # Barra compacta con botón "Ver detalles" debajo de Valor del Binder (Issue #17, sin emojis)
        details_row = QHBoxLayout()
        details_row.setContentsMargins(2, 0, 2, 0)
        details_row.setSpacing(8)

        self.btn_ver_detalles = QPushButton(t("Ver detalles"))
        self.btn_ver_detalles.setCheckable(True)
        self.btn_ver_detalles.setChecked(False)
        self.btn_ver_detalles.setFixedHeight(26)
        self.btn_ver_detalles.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_ver_detalles.setToolTip(
            t("Activa o desactiva la variante, burbuja de info, idioma y color de fondo (sleeve) en las cartas")
        )
        self.btn_ver_detalles.clicked.connect(self.toggle_binder_card_details)
        self._refresh_ver_detalles_btn_style()
        details_row.addWidget(self.btn_ver_detalles)

        self.btn_vista_paginas = QPushButton(t("Vista páginas"))
        self.btn_vista_paginas.setCheckable(True)
        self.btn_vista_paginas.setChecked(self.is_single_page_mode())
        self.btn_vista_paginas.setFixedHeight(26)
        self.btn_vista_paginas.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_vista_paginas.setToolTip(
            t("Alterna entre la vista clásica de carpeta (2 páginas) y la vista directa por página individual más grande")
        )
        self.btn_vista_paginas.clicked.connect(self.toggle_binder_view_mode)
        self._refresh_vista_paginas_btn_style()
        details_row.addWidget(self.btn_vista_paginas)

        self.btn_mover_hojas = QPushButton(t("Mover hojas"))
        self.btn_mover_hojas.setCheckable(True)
        self.btn_mover_hojas.setChecked(False)
        self.btn_mover_hojas.setFixedHeight(26)
        self.btn_mover_hojas.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mover_hojas.setToolTip(
            t("Activa el modo para seleccionar o arrastrar una hoja completa hacia otra (intercambia sus cartas)")
        )
        self.btn_mover_hojas.clicked.connect(lambda: self.toggle_move_pages_mode())
        self._refresh_mover_hojas_btn_style()
        details_row.addWidget(self.btn_mover_hojas)

        details_row.addStretch()

        # Indicador discreto de página y botón Quitar contextual para Vista páginas (derecha de la barra)
        self.lbl_single_page_badge = QLabel(f"{t('Página')} 1")
        self.lbl_single_page_badge.setStyleSheet("""
            QLabel {
                background-color: rgba(245, 107, 123, 0.12);
                color: #5a2a3a;
                font-size: 11px;
                font-weight: 700;
                border: 1px solid #f2b8c3;
                border-radius: 9px;
                padding: 3px 12px;
            }
        """)
        self.lbl_single_page_badge.hide()
        details_row.addWidget(self.lbl_single_page_badge)

        self.btn_quitar_single = QPushButton(t("Quitar"))
        self.btn_quitar_single.setFixedHeight(26)
        self.btn_quitar_single.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_quitar_single.setStyleSheet("""
            QPushButton {
                background-color: #ef4444;
                color: #ffffff;
                font-size: 11px;
                font-weight: 700;
                border: none;
                border-radius: 9px;
                padding: 2px 12px;
            }
            QPushButton:hover {
                background-color: #dc2626;
            }
        """)
        self.btn_quitar_single.clicked.connect(self.quitar_cartas_seleccionadas)
        self.btn_quitar_single.hide()
        details_row.addWidget(self.btn_quitar_single)

        right_layout.addLayout(details_row)

        # Cuerpo principal: tira lateral izquierda de páginas (en Vista páginas) + Spread Stack
        body_row = QHBoxLayout()
        body_row.setContentsMargins(0, 0, 0, 0)
        body_row.setSpacing(6)

        self.side_page_minimap = BinderPageMinimap(self, orientation="vertical")
        self.side_page_minimap.spread_selected.connect(self.jump_to_spread)
        self.side_page_minimap.page_swap_requested.connect(self.swap_pages)
        self.side_page_minimap.page_move_clicked.connect(self.on_page_move_clicked)
        body_row.addWidget(self.side_page_minimap)

        # Spread Stack Container (Stacked Widget to allow transition animations)
        self.spread_stack = QStackedWidget()
        self.spread_stack.setMinimumSize(320, 260)
        self.spread_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.spread_stack.installEventFilter(self)
        body_row.addWidget(self.spread_stack, 1) # Expand

        right_layout.addLayout(body_row, 1)

        # Botones circulares flotantes laterales (‹ / ›) para Vista páginas (sin tapar ninguna carta)
        self.btn_float_prev = FloatingSideNavButton("‹", t("Anterior"), self.spread_stack)
        self.btn_float_prev.clicked.connect(self.prev_spread)
        self.btn_float_prev.hide()

        self.btn_float_next = FloatingSideNavButton("›", t("Siguiente"), self.spread_stack)
        self.btn_float_next.clicked.connect(self.next_spread)
        self.btn_float_next.hide()

        # References to current visible pages
        self.page_left = None
        self.page_right = None

        # Mini-mapa horizontal inferior (usado en Vista carpeta)
        self.page_minimap = BinderPageMinimap(self)
        self.page_minimap.spread_selected.connect(self.jump_to_spread)
        self.page_minimap.page_swap_requested.connect(self.swap_pages)
        self.page_minimap.page_move_clicked.connect(self.on_page_move_clicked)
        right_layout.addWidget(self.page_minimap)

        # Pagination Controls (barra inferior clásica para Vista carpeta)
        self.bottom_controls_widget = QWidget()
        self.bottom_controls_widget.setStyleSheet("background: transparent; border: none;")
        controls_layout = QHBoxLayout(self.bottom_controls_widget)
        controls_layout.setContentsMargins(0, 0, 0, 0)
        self.btn_prev = QPushButton(t("Anterior"))
        self.btn_next = QPushButton(t("Siguiente"))
        self.lbl_pages = QLabel(f"{t('Página')} 1 - 2")

        self.btn_quitar = QPushButton(t("Quitar"))
        self.btn_quitar.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_quitar.setStyleSheet("""
            QPushButton {
                background-color: #ef4444;
                color: white;
                font-weight: bold;
                font-size: 13px;
                border-radius: 12px;
                padding: 6px 16px;
                border: none;
            }
            QPushButton:disabled {
                background-color: #e2e8f0;
                color: #94a3b8;
            }
            QPushButton:hover:enabled {
                background-color: #dc2626;
            }
        """)
        self.btn_quitar.setEnabled(False)
        self.btn_quitar.clicked.connect(self.quitar_cartas_seleccionadas)

        for btn in [self.btn_prev, self.btn_next]:
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setProperty("class", "BinderNavBtn")
            
        self.btn_prev.clicked.connect(self.prev_spread)
        self.btn_next.clicked.connect(self.next_spread)
        
        controls_layout.addStretch()
        controls_layout.addWidget(self.btn_prev)
        controls_layout.addWidget(self.lbl_pages)
        controls_layout.addWidget(self.btn_next)
        controls_layout.addSpacing(24)
        controls_layout.addWidget(self.btn_quitar)
        controls_layout.addStretch()
        
        self.bottom_controls_widget.hide()
        right_layout.addWidget(self.bottom_controls_widget)

        # Indicaciones inferiores ocultas para dejar más espacio limpio al binder
        self.lbl_shortcuts_hint = QLabel("")
        self.lbl_shortcuts_hint.hide()

        self._sync_view_mode_chrome()

        self.binder_pages_widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._setup_binder_shortcuts()

    def _setup_binder_shortcuts(self):
        """Configura atajos de teclado ergonómicos para navegar el binder abierto."""
        ctx = Qt.ShortcutContext.WidgetWithChildrenShortcut
        self._sc_prev = QShortcut(QKeySequence(Qt.Key.Key_Left), self, context=ctx)
        self._sc_prev.activated.connect(self._shortcut_prev_spread)

        self._sc_next = QShortcut(QKeySequence(Qt.Key.Key_Right), self, context=ctx)
        self._sc_next.activated.connect(self._shortcut_next_spread)

        self._sc_esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self, context=ctx)
        self._sc_esc.activated.connect(self._shortcut_close_binder)

        self._sc_space = QShortcut(QKeySequence(Qt.Key.Key_Space), self, context=ctx)
        self._sc_space.activated.connect(self._shortcut_zoom_selected)

        self._sc_enter = QShortcut(QKeySequence(Qt.Key.Key_Return), self, context=ctx)
        self._sc_enter.activated.connect(self._shortcut_zoom_selected)

    def _can_trigger_binder_shortcut(self, allow_in_input=False) -> bool:
        if self.main_stack.currentWidget() is not self.binder_pages_widget:
            return False
        if self._active_flip_overlay is not None or self._active_open_overlay is not None:
            return False
        if not allow_in_input:
            fw = QApplication.focusWidget()
            if isinstance(fw, (QLineEdit, QComboBox)):
                return False
        return True

    def is_single_page_mode(self) -> bool:
        return getattr(self, "binder_view_mode", "carpeta") == "paginas"

    def _shortcut_prev_spread(self):
        active_idx = self.current_page_index if self.is_single_page_mode() else self.current_spread_index
        if self._can_trigger_binder_shortcut() and active_idx > 0:
            self.prev_spread()

    def _shortcut_next_spread(self):
        if self._can_trigger_binder_shortcut():
            self.next_spread()

    def _shortcut_close_binder(self):
        if not self._can_trigger_binder_shortcut(allow_in_input=True):
            return
        fw = QApplication.focusWidget()
        if isinstance(fw, QLineEdit):
            fw.clearFocus()
            self.binder_pages_widget.setFocus()
            return
        self.mostrar_vista_carpetas(animate_close=True)

    def _shortcut_zoom_selected(self):
        if not self._can_trigger_binder_shortcut():
            return
        for page in (self.page_left, self.page_right):
            if not page:
                continue
            for slot in page.slots:
                if slot.selected and slot.id_api:
                    slot._on_long_press()
                    return

    def _refresh_ver_detalles_btn_style(self):
        """Actualiza el texto y estilo del botón 'Ver detalles' según su estado activo (Issue #17)."""
        if not hasattr(self, "btn_ver_detalles") or not self.btn_ver_detalles:
            return
        active = bool(self.show_card_details)
        self.btn_ver_detalles.setChecked(active)
        self.btn_ver_detalles.setText(t("Ocultar detalles") if active else t("Ver detalles"))
        if active:
            self.btn_ver_detalles.setStyleSheet("""
                QPushButton {
                    background-color: #f56b7b;
                    color: #ffffff;
                    font-size: 11px;
                    font-weight: 700;
                    border: 1.5px solid #d44854;
                    border-radius: 9px;
                    padding: 2px 14px;
                }
                QPushButton:hover {
                    background-color: #e05263;
                }
            """)
        else:
            self.btn_ver_detalles.setStyleSheet("""
                QPushButton {
                    background-color: #ffffff;
                    color: #5a2a3a;
                    font-size: 11px;
                    font-weight: 700;
                    border: 1.5px solid #f2b8c3;
                    border-radius: 9px;
                    padding: 2px 14px;
                }
                QPushButton:hover {
                    background-color: #ffdfe6;
                    border-color: #f56b7b;
                }
            """)

    def toggle_binder_card_details(self):
        """Alterna la visibilidad de variante, burbuja de info e idioma en todas las cartas del binder."""
        self.show_card_details = not self.show_card_details
        self._refresh_ver_detalles_btn_style()
        for page in (self.page_left, self.page_right):
            if not page or not hasattr(page, "slots"):
                continue
            for slot in page.slots:
                slot.apply_details_visibility()

    def _refresh_vista_paginas_btn_style(self):
        """Actualiza texto y estilo del botón alternador entre Vista páginas y Vista carpeta."""
        if not hasattr(self, "btn_vista_paginas") or not self.btn_vista_paginas:
            return
        active = self.is_single_page_mode()
        self.btn_vista_paginas.setChecked(active)
        self.btn_vista_paginas.setText(t("Vista carpeta") if active else t("Vista páginas"))
        self.btn_vista_paginas.setToolTip(
            t("Alterna entre la vista clásica de carpeta (2 páginas) y la vista directa por página individual más grande")
        )
        if active:
            self.btn_vista_paginas.setStyleSheet("""
                QPushButton {
                    background-color: #f56b7b;
                    color: #ffffff;
                    font-size: 11px;
                    font-weight: 700;
                    border: 1.5px solid #d44854;
                    border-radius: 9px;
                    padding: 2px 14px;
                }
                QPushButton:hover {
                    background-color: #e05263;
                }
            """)
        else:
            self.btn_vista_paginas.setStyleSheet("""
                QPushButton {
                    background-color: #ffffff;
                    color: #5a2a3a;
                    font-size: 11px;
                    font-weight: 700;
                    border: 1.5px solid #f2b8c3;
                    border-radius: 9px;
                    padding: 2px 14px;
                }
                QPushButton:hover {
                    background-color: #ffdfe6;
                    border-color: #f56b7b;
                }
            """)

    def _sync_view_mode_chrome(self):
        """Muestra rail vertical en Vista páginas o tira horizontal en Vista carpeta; flechas flotantes en ambas vistas."""
        single = self.is_single_page_mode()
        if hasattr(self, "side_page_minimap") and self.side_page_minimap:
            self.side_page_minimap.setVisible(single)
        if hasattr(self, "page_minimap") and self.page_minimap:
            self.page_minimap.setVisible(not single)
        if hasattr(self, "bottom_controls_widget") and self.bottom_controls_widget:
            self.bottom_controls_widget.hide()
        if hasattr(self, "lbl_shortcuts_hint") and self.lbl_shortcuts_hint:
            self.lbl_shortcuts_hint.hide()
        if hasattr(self, "lbl_single_page_badge") and self.lbl_single_page_badge:
            self.lbl_single_page_badge.setVisible(True)
        if hasattr(self, "btn_quitar_single") and self.btn_quitar_single:
            self.btn_quitar_single.hide()
        if hasattr(self, "btn_float_prev") and self.btn_float_prev:
            self.btn_float_prev.setVisible(True)
        if hasattr(self, "btn_float_next") and self.btn_float_next:
            self.btn_float_next.setVisible(True)
        self._sync_floating_page_nav()

    def _position_floating_page_nav(self):
        if not hasattr(self, "spread_stack") or not self.spread_stack:
            return
        if not hasattr(self, "btn_float_prev") or not hasattr(self, "btn_float_next"):
            return
        sw = self.spread_stack.width()
        sh = self.spread_stack.height()
        bw = self.btn_float_prev.width()
        bh = self.btn_float_prev.height()
        cy = max(8, (sh - bh) // 2)

        left_x = 14
        right_x = max(14, sw - bw - 14)

        self.btn_float_prev.move(left_x, cy)
        self.btn_float_next.move(right_x, cy)
        self.btn_float_prev.raise_()
        self.btn_float_next.raise_()

    def _sync_floating_page_nav(self):
        single = self.is_single_page_mode()
        active_idx = max(0, int(self.current_page_index if single else self.current_spread_index))
        if hasattr(self, "lbl_single_page_badge") and self.lbl_single_page_badge:
            self.lbl_single_page_badge.setText(self._format_spread_label(active_idx))
            self.lbl_single_page_badge.show()
        if hasattr(self, "btn_quitar_single") and self.btn_quitar_single:
            self.btn_quitar_single.hide()
        if hasattr(self, "btn_float_prev") and self.btn_float_prev:
            self.btn_float_prev.apply_theme()
            self.btn_float_prev.setToolTip(t("Anterior"))
            self.btn_float_prev.setEnabled(active_idx > 0)
            self.btn_float_prev.show()
        if hasattr(self, "btn_float_next") and self.btn_float_next:
            self.btn_float_next.apply_theme()
            self.btn_float_next.setToolTip(t("Siguiente"))
            self.btn_float_next.setEnabled(True)
            self.btn_float_next.show()
        self._position_floating_page_nav()

    def _widget_rect_in_binder_pages(self, widget: QWidget, local_rect: QRectF | None = None) -> QRectF | None:
        if widget is None or not widget.isVisible():
            return None
        r = local_rect if local_rect is not None else QRectF(0.0, 0.0, float(widget.width()), float(widget.height()))
        if r.width() < 20 or r.height() < 20:
            return None
        tl = widget.mapTo(self.binder_pages_widget, r.topLeft().toPoint())
        return QRectF(float(tl.x()), float(tl.y()), r.width(), r.height())

    def toggle_binder_view_mode(self):
        """Alterna entre modo carpeta (2 páginas) y modo página individual con animación fluida de zoom."""
        self.stop_active_animations()

        animaciones_activas = bool(load_settings().get("animaciones", True))
        can_animate = (
            animaciones_activas
            and bool(self.current_folder_id)
            and self.is_inside_binder()
            and self.binder_pages_widget.isVisible()
            and self.spread_stack.currentWidget() is not None
        )

        going_to_single = not self.is_single_page_mode()
        bg_from_pix = None
        start_rect = None
        start_zoom_pix = None
        clip_from_rect = None

        if can_animate:
            try:
                cur_w = self.spread_stack.currentWidget()
                cur_frame = cur_w.spread_frame if isinstance(cur_w, ZoomedSpreadViewport) else cur_w
                if isinstance(cur_frame, BinderSpreadFrame):
                    board_local = cur_frame.get_board_rect()
                    start_rect = self._widget_rect_in_binder_pages(cur_frame, board_local)
                    clip_from_rect = self._widget_rect_in_binder_pages(self.spread_stack)
                    if not going_to_single:
                        start_zoom_pix = cur_frame.grab(board_local.toRect())
                    # Capturar fondo origen limpio SIN el binder detrás (evita doble imagen/desfase)
                    cur_w.setVisible(False)
                    if hasattr(self, "btn_float_prev") and self.btn_float_prev:
                        self.btn_float_prev.setVisible(False)
                    if hasattr(self, "btn_float_next") and self.btn_float_next:
                        self.btn_float_next.setVisible(False)
                    bg_from_pix = self.binder_pages_widget.grab()
                    cur_w.setVisible(True)
            except Exception:
                can_animate = False

        if can_animate:
            self.binder_pages_widget.setUpdatesEnabled(False)

        try:
            if self.is_single_page_mode():
                p = max(0, int(self.current_page_index))
                self.current_spread_index = 0 if p == 0 else (p + 1) // 2
                self.binder_view_mode = "carpeta"
            else:
                p_l, p_r = self._spread_page_indices(self.current_spread_index)
                self.current_page_index = p_l if p_l is not None else p_r
                self.binder_view_mode = "paginas"

            try:
                settings = load_settings()
                settings["binder_view_mode"] = self.binder_view_mode
                save_settings(settings)
            except Exception:
                pass

            self._refresh_vista_paginas_btn_style()
            self._sync_view_mode_chrome()
            self._last_spread_metrics = None
            if self.current_folder_id:
                self.update_spread(direction=0)
                self._apply_responsive_spread_size(force=True)
                self.update_selection_state()

            if can_animate and bg_from_pix is not None and start_rect is not None:
                try:
                    # Recalcular todos los layouts en cadena sin pintar un frame intermedio en pantalla
                    w_iter = self.spread_stack
                    chain = []
                    while w_iter is not None:
                        chain.append(w_iter)
                        if w_iter is self.binder_pages_widget:
                            break
                        w_iter = w_iter.parentWidget()
                    for w_node in reversed(chain):
                        if w_node.layout():
                            w_node.layout().activate()

                    # Reaplicar métricas responsivas ya con el nuevo tamaño real de spread_stack
                    self._apply_responsive_spread_size(force=True)

                    new_w = self.spread_stack.currentWidget()
                    if isinstance(new_w, ZoomedSpreadViewport):
                        new_w.setGeometry(self.spread_stack.rect())
                        new_w.sync_layout(animate=False)
                    elif new_w is not None:
                        new_w.setGeometry(self.spread_stack.rect())
                        if new_w.layout():
                            new_w.layout().activate()
                    self._position_floating_page_nav()

                    new_frame = new_w.spread_frame if isinstance(new_w, ZoomedSpreadViewport) else new_w
                    end_rect = None
                    zoom_pix = start_zoom_pix

                    if isinstance(new_frame, BinderSpreadFrame):
                        board_local = new_frame.get_board_rect()
                        end_rect = self._widget_rect_in_binder_pages(new_frame, board_local)
                        if going_to_single:
                            zoom_pix = new_frame.grab(board_local.toRect())

                    if end_rect is not None and zoom_pix is not None and not zoom_pix.isNull():
                        clip_to_rect = self._widget_rect_in_binder_pages(self.spread_stack)
                        # Capturar fondo destino limpio SIN el binder ni flechas detrás
                        new_w.setVisible(False)
                        if hasattr(self, "btn_float_prev") and self.btn_float_prev:
                            self.btn_float_prev.setVisible(False)
                        if hasattr(self, "btn_float_next") and self.btn_float_next:
                            self.btn_float_next.setVisible(False)
                        bg_to_pix = self.binder_pages_widget.grab()
                        new_w.setVisible(True)
                        self._sync_floating_page_nav()

                        overlay = BinderViewZoomOverlay(
                            parent=self.binder_pages_widget,
                            bg_from_pix=bg_from_pix,
                            bg_to_pix=bg_to_pix,
                            zoom_pix=zoom_pix,
                            start_rect=start_rect,
                            end_rect=end_rect,
                            zoom_in=going_to_single,
                            clip_from_rect=clip_from_rect,
                            clip_to_rect=clip_to_rect,
                        )
                        self._active_view_zoom_overlay = overlay
                        overlay.animation_finished.connect(
                            lambda target_ov=overlay: setattr(self, "_active_view_zoom_overlay", None)
                            if self._active_view_zoom_overlay is target_ov
                            else None
                        )
                except Exception as e:
                    print(f"Error en animación de zoom de vista del binder: {e}")
        finally:
            if can_animate:
                self.binder_pages_widget.setUpdatesEnabled(True)
                self.binder_pages_widget.update()

    def _refresh_mover_hojas_btn_style(self):
        if not hasattr(self, "btn_mover_hojas") or not self.btn_mover_hojas:
            return
        active = bool(self.move_pages_mode)
        self.btn_mover_hojas.setChecked(active)
        self.btn_mover_hojas.setText(t("Listo (Mover hojas)") if active else t("Mover hojas"))
        if active:
            self.btn_mover_hojas.setStyleSheet("""
                QPushButton {
                    background-color: #0284c7;
                    color: #ffffff;
                    font-size: 11px;
                    font-weight: 700;
                    border: 1.5px solid #0369a1;
                    border-radius: 9px;
                    padding: 2px 14px;
                }
                QPushButton:hover {
                    background-color: #0369a1;
                }
            """)
        else:
            self.btn_mover_hojas.setStyleSheet("""
                QPushButton {
                    background-color: #ffffff;
                    color: #5a2a3a;
                    font-size: 11px;
                    font-weight: 700;
                    border: 1.5px solid #f2b8c3;
                    border-radius: 9px;
                    padding: 2px 14px;
                }
                QPushButton:hover {
                    background-color: #e0f2fe;
                    border-color: #38bdf8;
                }
            """)

    def _apply_move_mode_to_visible_pages(self):
        current_spread = self.spread_stack.currentWidget() if hasattr(self, "spread_stack") else None
        if current_spread and hasattr(current_spread, "set_drag_turn_enabled"):
            current_spread.set_drag_turn_enabled(not self.move_pages_mode)
        for page in (self.page_left, self.page_right):
            if page and isinstance(page, BinderPage) and hasattr(page, "set_move_mode"):
                page.set_move_mode(
                    self.move_pages_mode,
                    selected=(self._selected_move_page == page.page_index),
                )

    def toggle_move_pages_mode(self, force_state: bool | None = None):
        """Activa o desactiva el modo de arrastre/intercambio completo de hojas del binder."""
        new_state = (not self.move_pages_mode) if force_state is None else bool(force_state)
        self.move_pages_mode = new_state
        self._selected_move_page = None
        self._refresh_mover_hojas_btn_style()
        self._apply_move_mode_to_visible_pages()
        self.refresh_page_minimap()
        if new_state and self.main_stack.currentWidget() is self.binder_pages_widget:
            show_toast(
                t("Arrastra una hoja (o haz clic en dos hojas en la barra inferior H1, H2...) para intercambiarlas"),
                "info",
                2800,
            )

    def on_page_move_clicked(self, page_idx: int):
        """Permite seleccionar origen y destino haciendo clic en hojas o píldoras H1, H2..."""
        if not self.move_pages_mode or page_idx < 0:
            return
        if self._selected_move_page is None:
            self._selected_move_page = page_idx
            self._apply_move_mode_to_visible_pages()
            self.refresh_page_minimap()
            show_toast(f"{t('Hoja')} {page_idx + 1} seleccionada. Ahora elige o arrastra hacia la hoja destino.", "info", 2200)
        elif self._selected_move_page == page_idx:
            self._selected_move_page = None
            self._apply_move_mode_to_visible_pages()
            self.refresh_page_minimap()
        else:
            src_page = self._selected_move_page
            self.swap_pages(src_page, page_idx)

    def swap_pages(self, page_a: int, page_b: int) -> bool:
        """
        Intercambia completamente todas las cartas entre dos hojas del binder (page_a <-> page_b).
        Si la hoja destino estaba vacía, mueve las cartas de page_a a page_b y deja page_a vacía.
        """
        if page_a < 0 or page_b < 0 or page_a == page_b or not self.current_folder_id:
            return False

        cards_dict = self._get_current_cards_dict(self.current_mode)
        changed, had_a, had_b = swap_folder_pages(cards_dict, page_a, page_b)
        if not changed:
            self._selected_move_page = None
            self._apply_move_mode_to_visible_pages()
            self.refresh_page_minimap()
            return False

        self._selected_move_page = None
        self.save_binder_data()
        self.update_spread(direction=0)
        self.update_selection_state()
        self.actualizar_resumen_precios_binder()
        self.refresh_page_minimap()

        if had_a and had_b:
            show_toast(f"{t('Hoja')} {page_a + 1} ↔ {t('Hoja')} {page_b + 1} intercambiadas", "info")
        else:
            show_toast(f"{t('Hoja')} {page_a + 1} movida a {t('Hoja')} {page_b + 1}", "info")
        return True

    def mostrar_vista_carpetas(self, animate_close=False):
        """Muestra la vista de catálogo/selección de carpetas, con animación 3D de cierre al volver."""
        if getattr(self, "move_pages_mode", False):
            self.toggle_move_pages_mode(False)
        from MyQtApp.config import load_settings
        animaciones_activas = load_settings().get("animaciones", True)

        if (
            animate_close
            and animaciones_activas
            and self.main_stack.currentWidget() is self.binder_pages_widget
            and self.current_folder_id
        ):
            closing_folder_id = self.current_folder_id
            current_spread = self.spread_stack.currentWidget()
            if current_spread and isinstance(current_spread, BinderSpreadFrame):
                try:
                    board_local = current_spread.get_board_rect()
                    if board_local.width() >= 80 and board_local.height() >= 80:
                        spread_pix = current_spread.grab(board_local.toRect())
                        top_left_stack = current_spread.mapTo(self.main_stack, board_local.topLeft().toPoint())
                        board_in_stack = QRectF(
                            float(top_left_stack.x()),
                            float(top_left_stack.y()),
                            board_local.width(),
                            board_local.height(),
                        )

                        # Capturar el fondo limpio de la vista de páginas SIN el binder abierto detrás
                        current_spread.setVisible(False)
                        pages_bg_pix = self.binder_pages_widget.grab()
                        current_spread.setVisible(True)

                        name, design, color, mode = self._get_current_folder_theme()
                        custom_image, _interior, locked = self._get_current_folder_extra()
                        adv_design = self.get_user_folders().get(closing_folder_id, {}).get("advanced_design")
                        b_type = self._get_current_folder_type(closing_folder_id)
                        cover_w = max(140, int(board_local.width() * 0.5))
                        cover_h = max(180, int(board_local.height()))
                        cover_pix = render_transparent_cover_pixmap(
                            name, design, color, mode, cover_w, cover_h,
                            custom_image=custom_image, locked=locked, advanced_design=adv_design,
                            binder_type=b_type,
                        )

                        # Cambiar a la estantería y calcular el destino exacto de la carpeta
                        self._suppress_folders_resize_render = True
                        try:
                            self.main_stack.setCurrentWidget(self.folders_view_widget)
                        finally:
                            self._suppress_folders_resize_render = False
                        self.render_folders_grid()
                        if self.folders_view_widget.layout():
                            self.folders_view_widget.layout().activate()
                        if self.folders_container.layout():
                            self.folders_container.layout().activate()
                        QApplication.processEvents()

                        target_rect_in_stack = None
                        target_cover = self._folder_cover_widgets.get(closing_folder_id)
                        if target_cover is not None:
                            try:
                                tl = target_cover.mapTo(self.main_stack, QPoint(0, 0))
                                target_rect_in_stack = QRectF(
                                    float(tl.x()),
                                    float(tl.y()),
                                    float(target_cover.width()),
                                    float(target_cover.height()),
                                )
                            except Exception:
                                target_rect_in_stack = None

                        shelf_pix = self.folders_view_widget.grab()

                        if self._active_open_overlay:
                            try:
                                self._active_open_overlay.cancel()
                            except Exception:
                                pass
                            self._active_open_overlay = None

                        overlay = BinderOpenAnimationOverlay(
                            parent=self.main_stack,
                            cover_pixmap=cover_pix,
                            spread_pixmap=spread_pix,
                            board_rect=board_in_stack,
                            origin_rect=target_rect_in_stack,
                            design=design,
                            color=color,
                            reverse=True,
                            shelf_pixmap=shelf_pix,
                            pages_bg_pixmap=pages_bg_pix,
                        )
                        self._active_open_overlay = overlay
                        overlay.animation_finished.connect(
                            lambda target_ov=overlay: setattr(self, "_active_open_overlay", None) if self._active_open_overlay is target_ov else None
                        )
                        return
                except Exception as e:
                    print(f"Error en animación de cierre de binder: {e}")

        self._suppress_folders_resize_render = True
        try:
            self.main_stack.setCurrentWidget(self.folders_view_widget)
        finally:
            self._suppress_folders_resize_render = False
        self.render_folders_grid()

    def stop_active_animations(self):
        """Detiene y limpia overlays de apertura/giro activos antes de cambiar de sección."""
        ov = self._active_open_overlay
        self._active_open_overlay = None
        if ov is not None:
            try:
                if hasattr(ov, "cancel"):
                    ov.cancel()
                else:
                    ov.hide()
                    ov.deleteLater()
            except Exception:
                pass

        flip_ov = self._active_flip_overlay
        self._active_flip_overlay = None
        if flip_ov is not None:
            try:
                if hasattr(flip_ov, "cancel"):
                    flip_ov.cancel()
                else:
                    flip_ov.hide()
                    flip_ov.deleteLater()
            except Exception:
                pass

        zoom_ov = getattr(self, "_active_view_zoom_overlay", None)
        self._active_view_zoom_overlay = None
        if zoom_ov is not None:
            try:
                if hasattr(zoom_ov, "cancel"):
                    zoom_ov.cancel()
                else:
                    zoom_ov.hide()
                    zoom_ov.deleteLater()
            except Exception:
                pass

        if getattr(self, "_drag_turn_state", None):
            try:
                ns = self._drag_turn_state.get("new_spread")
                if ns is not None:
                    ns.deleteLater()
            except Exception:
                pass
            self._drag_turn_state = None

        try:
            cur_sp = self.spread_stack.currentWidget() if hasattr(self, "spread_stack") else None
            if cur_sp is not None:
                cur_sp.setVisible(True)
        except Exception:
            pass
        try:
            if hasattr(self, "btn_prev"):
                active_idx = self.current_page_index if self.is_single_page_mode() else self.current_spread_index
                self.btn_prev.setEnabled(active_idx > 0)
            if hasattr(self, "btn_next"):
                self.btn_next.setEnabled(True)
        except Exception:
            pass

    def _get_current_folder_theme(self) -> tuple[str, str, str, str]:
        """Retorna (name, design, color, mode) de la carpeta actual."""
        folders = self.get_user_folders()
        folder = folders.get(self.current_folder_id, {})
        name = folder.get("name", "Binder")
        design = resolve_design_key(folder.get("design", "Charizard Fuego"))
        color = folder.get("color", "auto")
        mode = folder.get("mode", self.current_mode)
        return name, design, color, mode

    def _get_current_folder_extra(self) -> tuple[str | None, str, bool]:
        """Retorna (custom_image, interior_color, locked) de la carpeta actual."""
        folders = self.get_user_folders()
        folder = folders.get(self.current_folder_id, {})
        design = resolve_design_key(folder.get("design", "Charizard Fuego"))
        custom_image = folder.get("custom_image") or None
        interior_color = folder.get("interior_color") or get_design_default_interior_color(design)
        locked = bool(folder.get("locked", False))
        return custom_image, interior_color, locked

    def _get_current_folder_type(self, folder_id: str | None = None) -> str:
        """Retorna 'toploader' o 'normal' para la carpeta especificada o la actual (Issue #79)."""
        fid = folder_id or self.current_folder_id
        folder = self.get_user_folders().get(fid, {})
        return "toploader" if folder.get("binder_type") == "toploader" else "normal"

    def abrir_carpeta(self, folder_id, origin_widget=None):
        """Abre la carpeta seleccionada con animación 3D de apertura de libro/binder."""
        folders = self.get_user_folders()
        if folder_id not in folders:
            return

        from MyQtApp.config import load_settings
        animaciones_activas = load_settings().get("animaciones", True)

        # Capturar posición inicial de la portada y foto de la estantería ANTES de cambiar de vista
        origin_rect_in_stack = None
        shelf_pix = None
        if animaciones_activas and self.main_stack.currentWidget() is self.folders_view_widget:
            shelf_pix = self.folders_view_widget.grab()
            if origin_widget is not None:
                try:
                    top_left = origin_widget.mapTo(self.main_stack, QPoint(0, 0))
                    origin_rect_in_stack = QRectF(
                        float(top_left.x()),
                        float(top_left.y()),
                        float(origin_widget.width()),
                        float(origin_widget.height()),
                    )
                except Exception:
                    origin_rect_in_stack = None

        self.current_folder_id = folder_id
        folder = folders[folder_id]
        self.current_mode = folder.get("mode", "3x3")
        self.current_spread_index = 0
        self.current_page_index = 0
        if getattr(self, "move_pages_mode", False):
            self.move_pages_mode = False
            self._selected_move_page = None
            self._refresh_mover_hojas_btn_style()
        self.update_folder_combo()
        self.aplicar_estilo_carpeta_actual()
        self.update_spread(direction=0)
        self.actualizar_resumen_precios_binder()
        self.inventory.update_usage_badges()
        self.main_stack.setCurrentWidget(self.binder_pages_widget)
        self.binder_pages_widget.setFocus()

        # Recalcular con la geometría real de spread_stack ya visible antes de animar
        if self.binder_pages_widget.layout():
            self.binder_pages_widget.layout().activate()
        self._apply_responsive_spread_size(force=True)

        if animaciones_activas:
            current_spread = self.spread_stack.currentWidget()
            if current_spread:
                self._run_book_open_animation(origin_rect_in_stack, shelf_pix)

    def _run_book_open_animation(self, origin_rect_in_stack=None, shelf_pix=None):
        """Lanza el overlay 3D de apertura del binder sin que se vea el binder abierto por detrás."""
        current_spread = self.spread_stack.currentWidget()
        try:
            if not current_spread or not isinstance(current_spread, BinderSpreadFrame):
                return

            # Asegurar geometría final calculada antes de capturar los pixmaps
            if self.binder_pages_widget.layout():
                self.binder_pages_widget.layout().activate()
            if current_spread.layout():
                current_spread.layout().activate()
            QApplication.processEvents()

            board_local = current_spread.get_board_rect()
            if board_local.width() < 80 or board_local.height() < 80:
                return

            # Capturar el pliego abierto exacto
            spread_pix = current_spread.grab(board_local.toRect())
            if spread_pix.isNull():
                return

            # Ocultar el pliego real durante la animación y capturar el escritorio limpio sin binder detrás
            current_spread.setVisible(False)
            pages_bg_pix = self.binder_pages_widget.grab()

            # Renderizar portada física transparente (sin esquinas blancas)
            name, design, color, mode = self._get_current_folder_theme()
            custom_image, _interior, locked = self._get_current_folder_extra()
            adv_design = self.get_user_folders().get(self.current_folder_id, {}).get("advanced_design")
            cover_w = max(140, int(board_local.width() * 0.5))
            cover_h = max(180, int(board_local.height()))
            cover_pix = render_transparent_cover_pixmap(
                name, design, color, mode, cover_w, cover_h,
                custom_image=custom_image, locked=locked, advanced_design=adv_design,
                binder_type=self._get_current_folder_type(),
            )

            # Mapear el rectángulo del binder a coordenadas de self.main_stack
            top_left_stack = current_spread.mapTo(self.main_stack, board_local.topLeft().toPoint())
            board_in_stack = QRectF(
                float(top_left_stack.x()),
                float(top_left_stack.y()),
                board_local.width(),
                board_local.height(),
            )

            if self._active_open_overlay:
                try:
                    self._active_open_overlay.cancel()
                except Exception:
                    pass
                self._active_open_overlay = None

            overlay = BinderOpenAnimationOverlay(
                parent=self.main_stack,
                cover_pixmap=cover_pix,
                spread_pixmap=spread_pix,
                board_rect=board_in_stack,
                origin_rect=origin_rect_in_stack,
                design=design,
                color=color,
                reverse=False,
                shelf_pixmap=shelf_pix,
                pages_bg_pixmap=pages_bg_pix,
            )
            self._active_open_overlay = overlay

            def _on_open_done(target_ov=overlay):
                if self._active_open_overlay is target_ov:
                    self._active_open_overlay = None
                try:
                    if current_spread:
                        current_spread.setVisible(True)
                except RuntimeError:
                    pass

            overlay.animation_finished.connect(_on_open_done)
        except Exception as e:
            print(f"Error en animación de apertura de binder: {e}")
            try:
                if current_spread:
                    current_spread.setVisible(True)
            except Exception:
                pass

    def _extract_folder_card_entries(self, folder_data: dict) -> list[tuple[str, str]]:
        """Retorna lista de (id_api, idioma) de todas las cartas colocadas en el modo activo de la carpeta."""
        return extract_folder_card_entries(folder_data)

    def calcular_precios_carpeta(self, folder_data: dict) -> dict:
        """
        Calcula el valor acumulativo total de una carpeta/binder sumando el valor
        de cada carta dentro de ella, separado por cada fuente API disponible.
        """
        return calculate_folder_prices(folder_data)

    @staticmethod
    def _format_source_total(info: dict, active_curr: str) -> str:
        """Formatea el valor acumulado de una fuente de precios en la moneda activa."""
        return format_source_total(info, active_curr)

    def actualizar_resumen_precios_binder(self):
        """Refresca la barra de valor acumulativo por API de la carpeta actualmente abierta."""
        if not hasattr(self, "binder_prices_pills_layout"):
            return
        folders = self.get_user_folders()
        folder = folders.get(self.current_folder_id)
        if not folder:
            return
        res = self.calcular_precios_carpeta(folder)
        render_binder_price_pills(self.binder_prices_pills_layout, self.lbl_binder_price_title, res)

    def sincronizar_precios_binder_actual(self):
        """Consulta múltiples APIs en vivo para todas las cartas de la carpeta abierta."""
        folders = self.get_user_folders()
        folder = folders.get(self.current_folder_id)
        if not folder:
            return
        entries = self._extract_folder_card_entries(folder)
        if not entries:
            show_toast(t("Esta carpeta no tiene cartas para cotizar"), "info")
            return

        self.btn_sync_binder_prices.setEnabled(False)
        self.btn_sync_binder_prices.setText(t("Cotizando..."))

        self.binder_price_thread = PriceUpdaterThread(entries, parent=self)
        self.binder_price_thread.progress.connect(
            lambda cur, tot: self.btn_sync_binder_prices.setText(f"{cur}/{tot}...")
        )
        self.binder_price_thread.finished.connect(self._on_binder_prices_synced)
        self.binder_price_thread.error.connect(self._on_binder_prices_error)
        self.binder_price_thread.start()

    def _on_binder_prices_synced(self, actualizadas: int):
        self.btn_sync_binder_prices.setEnabled(True)
        self.btn_sync_binder_prices.setText(t("Cotizar Mercado"))
        self.actualizar_resumen_precios_binder()
        show_toast(f"Precios del binder actualizados ({actualizadas} cartas)", "info")

    def _on_binder_prices_error(self, err_msg: str):
        self.btn_sync_binder_prices.setEnabled(True)
        self.btn_sync_binder_prices.setText(t("Cotizar Mercado"))
        show_toast(f"Error al cotizar carpeta: {err_msg}", "error")

    def _compute_folders_grid_cols(self) -> int:
        """Calcula el número de columnas de la estantería según el ancho disponible del viewport."""
        vw = 0
        if hasattr(self, "folders_scroll") and self.folders_scroll is not None:
            vp = self.folders_scroll.viewport()
            if vp is not None:
                vw = vp.width()
        if vw <= 240:
            return 3
        return max(3, (vw - 32) // 240)

    def render_folders_grid(self):
        """Dibuja los binders con diseños físicos realistas o un único botón grande si no hay carpetas."""
        self._folder_cover_widgets.clear()
        for i in reversed(range(self.folders_grid.count())):
            item = self.folders_grid.takeAt(i)
            if item and item.widget():
                w = item.widget()
                w.hide()
                w.deleteLater()

        folders = self.get_user_folders()
        if not folders:
            self._folders_grid_cols = None
            # Estado vacío ultra limpio (Issue #12): un único botón grande preguntando si desea crear una carpeta, sin emojis
            self.folders_header_widget.setVisible(False)
            self.folders_grid.setAlignment(Qt.AlignmentFlag.AlignCenter)

            btn_first_folder = QPushButton(f"¿Quieres crear una carpeta?\n\n+ {t('Crear mi primera carpeta')}")
            btn_first_folder.setFixedSize(360, 175)
            btn_first_folder.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_first_folder.setStyleSheet("""
                QPushButton {
                    background-color: #fff0f4;
                    color: #5a2a3a;
                    font-size: 16px;
                    font-weight: 700;
                    border: 2.5px dashed #f29ca4;
                    border-radius: 20px;
                    padding: 20px;
                }
                QPushButton:hover {
                    background-color: #f7a8b8;
                    color: #ffffff;
                    border: 2.5px solid #f56b7b;
                }
                QPushButton:pressed {
                    background-color: #f56b7b;
                    color: #ffffff;
                    border-color: #d44854;
                }
            """)
            btn_first_folder.clicked.connect(self.abrir_dialogo_crear_carpeta)
            self.folders_grid.addWidget(btn_first_folder, 0, 0, Qt.AlignmentFlag.AlignCenter)
            return

        self.folders_header_widget.setVisible(True)
        self.folders_grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)

        cols = self._compute_folders_grid_cols()
        self._folders_grid_cols = cols
        row = 0
        col = 0
        for f_id, f_data in folders.items():
            card_widget = self._crear_tarjeta_carpeta(f_id, f_data)
            self.folders_grid.addWidget(card_widget, row, col)
            col += 1
            if col >= cols:
                col = 0
                row += 1

    def _crear_tarjeta_carpeta(self, f_id, f_data):
        """Crea la tarjeta visual de un Binder con portada física realista Ultra PRO y menú '...'."""
        return create_folder_card_widget(self, f_id, f_data)

    def _abrir_menu_carpeta(self, folder_id: str, anchor_btn: QPushButton):
        """Despliega el menú contextual '...' con acciones sobre el binder."""
        open_folder_context_menu(self, folder_id, anchor_btn)

    def _abrir_vista_3d_binder(self, folder_id: str):
        """Abre el Binder completo en el visor interactivo 3D (Issue #52)."""
        open_binder_3d_viewer(self, folder_id)

    def _toggle_bloquear_carpeta(self, folder_id: str):
        folders = self.get_user_folders()
        f_data = folders.get(folder_id)
        if not f_data:
            return
        new_state = not bool(f_data.get("locked", False))
        f_data["locked"] = new_state
        self.save_binder_data()
        self.render_folders_grid()
        msg = t("Binder bloqueado (protegido contra edición y eliminación)") if new_state else t("Binder desbloqueado")
        show_toast(msg, "info")

    def _duplicar_carpeta(self, folder_id: str):
        folders = self.get_user_folders()
        orig = folders.get(folder_id)
        if not orig:
            return
        import time
        new_id = f"folder_{int(time.time() * 1000)}"
        cloned = copy.deepcopy(orig)
        cloned["name"] = f"{orig.get('name', 'Binder')} (Copia)"
        cloned["locked"] = False
        folders[new_id] = cloned
        self.save_binder_data()
        self.render_folders_grid()
        self.update_folder_combo()
        self.inventory.update_usage_badges()
        show_toast(f"{t('Binder duplicado')}: {cloned['name']}", "success")

    def editar_carpeta_actual(self):
        if not self.current_folder_id:
            return
        folders = self.get_user_folders()
        f_data = folders.get(self.current_folder_id, {})
        if f_data.get("locked", False):
            show_toast(t("Este binder está bloqueado. Desbloquéalo desde Mis Binders para editarlo."), "warning", 3000)
            return
        self.abrir_dialogo_editar_carpeta(self.current_folder_id)

    def editar_interior_portada_actual(self):
        """Abre el estudio de diseño directamente en la cara interior de portada del Binder actual (Issue #59)."""
        if not self.current_folder_id:
            return
        folders = self.get_user_folders()
        folder = folders.get(self.current_folder_id)
        if not folder:
            return
        if folder.get("locked", False):
            show_toast(t("Este binder está bloqueado. Desbloquéalo desde Mis Binders para editarlo."), "warning", 3000)
            return

        name, design, color, mode = self._get_current_folder_theme()
        custom_image, interior_color, _locked = self._get_current_folder_extra()
        adv_design = folder.get("advanced_design")
        b_type = "toploader" if folder.get("binder_type") == "toploader" else "normal"

        preview_w = BinderCoverWidget(
            name=name,
            design=design,
            color=color,
            mode=mode,
            custom_image=custom_image,
            advanced_design=adv_design,
            binder_type=b_type,
        )
        studio = AdvancedCoverStudioDialog(
            item_type="binder",
            name=name,
            design_name=design,
            custom_color=color,
            custom_image=custom_image,
            advanced_design=adv_design,
            face_renderer=preview_w.render_face_pixmap,
            initial_face="inside",
            interior_color=interior_color,
            parent=self,
        )
        if studio.exec() == QDialog.DialogCode.Accepted:
            folder["advanced_design"] = studio.get_advanced_design()
            self.save_binder_data()
            self.render_folders_grid()
            self.update_spread(direction=0)
            show_toast(t("Interior de portada actualizado"), "success")

    def _eliminar_carpeta_directa(self, folder_id, folder_name):
        folders = self.get_user_folders()
        if len(folders) <= 0:
            return
        if folders.get(folder_id, {}).get("locked", False):
            show_toast(t("Este binder está bloqueado y no se puede eliminar."), "warning", 2500)
            return
        resp = QMessageBox.question(
            self,
            t("Confirmar Eliminación"),
            f"{t('¿Seguro que deseas eliminar la carpeta')} '{folder_name}'? {t('Las cartas que contenía seguirán existiendo en tu colección general.')}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if resp == QMessageBox.StandardButton.Yes:
            if folder_id in folders:
                del folders[folder_id]
                self.save_binder_data()
                if self.current_folder_id == folder_id:
                    self.current_folder_id = next(iter(folders.keys())) if folders else None
                show_toast(t("Carpeta eliminada"), "info")
                self.render_folders_grid()
                self.inventory.update_usage_badges()

    def update_folder_combo(self):
        """Llena el combo de carpetas del usuario."""
        self.combo_folders.blockSignals(True)
        self.combo_folders.clear()
        folders = self.get_user_folders()
        for f_id, f_data in folders.items():
            f_name = f_data.get("name", f_id)
            self.combo_folders.addItem(f_name, f_id)

        # Seleccionar la carpeta actual
        if self.current_folder_id:
            idx = self.combo_folders.findData(self.current_folder_id)
            if idx >= 0:
                self.combo_folders.setCurrentIndex(idx)
            else:
                if self.combo_folders.count() > 0:
                    self.combo_folders.setCurrentIndex(0)
                    self.current_folder_id = self.combo_folders.currentData()
        elif self.combo_folders.count() > 0:
            self.combo_folders.setCurrentIndex(0)
            self.current_folder_id = self.combo_folders.currentData()

        self.combo_folders.blockSignals(False)
        self.aplicar_estilo_carpeta_actual()

    def get_user_folders(self) -> dict:
        """Devuelve el diccionario de carpetas del usuario actual."""
        user_data = self.binder_data.setdefault(self.usuario, {})
        folders = user_data.setdefault("folders", {})
        return folders

    def aplicar_estilo_carpeta_actual(self):
        """Aplica el color y estilo visual definido para la carpeta actual."""
        folders = self.get_user_folders()
        folder = folders.get(self.current_folder_id, {})
        folder_mode = folder.get("mode")
        if folder_mode and folder_mode in BINDER_MODES:
            self.current_mode = folder_mode

    def on_folder_selected(self, index):
        folder_id = self.combo_folders.currentData()
        if not folder_id or folder_id == self.current_folder_id:
            return
        self.abrir_carpeta(folder_id)

    def abrir_dialogo_crear_carpeta(self):
        self._abrir_dialogo_binder(edit_folder_id=None)

    def abrir_dialogo_editar_carpeta(self, folder_id: str):
        folders = self.get_user_folders()
        if folder_id not in folders:
            return
        if folders[folder_id].get("locked", False):
            show_toast(t("Este binder está bloqueado. Desbloquéalo primero para editarlo."), "warning", 2500)
            return
        self._abrir_dialogo_binder(edit_folder_id=folder_id)

    def _abrir_dialogo_binder(self, edit_folder_id: str | None = None):
        open_binder_editor_dialog(self, edit_folder_id=edit_folder_id)

    def abrir_dialogo_administrar_carpetas(self):
        open_manage_folders_dialog(self)

    def get_selected_slots(self):
        selected = []
        for page_w in [self.page_left, self.page_right]:
            if page_w and hasattr(page_w, 'slots'):
                for slot in page_w.slots:
                    if slot.id_api and slot.selected:
                        selected.append(slot)
        return selected

    def update_selection_state(self):
        selected_slots = self.get_selected_slots()
        count = len(selected_slots)
        if count > 0:
            self.btn_quitar.setText(f"{t('Quitar')} ({count})")
            self.btn_quitar.setEnabled(True)
        else:
            self.btn_quitar.setText(t("Quitar"))
            self.btn_quitar.setEnabled(False)
        self.selection_count_changed.emit(count)
        self._sync_floating_page_nav()

    def quitar_cartas_seleccionadas(self):
        selected_slots = self.get_selected_slots()
        if not selected_slots:
            return

        for slot in selected_slots:
            self.set_card_at(slot.page_index, slot.slot_index, None, save=False)
            slot.set_selected(False)
            slot.clear_card(animate_remove=True)

        self.save_binder_data()
        self.update_selection_state()
        self.actualizar_resumen_precios_binder()
        self.refresh_page_minimap()
        self.inventory.update_usage_badges()

    def quitar_carta_arrastrada(self, source_slot_key: str):
        """Quita una carta del binder cuando el usuario la arrastra de vuelta a su colección (Issue #23)."""
        if not source_slot_key or "_" not in source_slot_key:
            return
        try:
            page_str, slot_str = source_slot_key.split("_", 1)
            page_idx = int(page_str)
            slot_idx = int(slot_str)
        except Exception:
            return

        self.set_card_at(page_idx, slot_idx, None)

        target_slot = self._get_visible_slot(page_idx, slot_idx)
        if target_slot is not None:
            target_slot.set_selected(False)
            target_slot.clear_card(animate_remove=True)

        self.update_selection_state()
        self.actualizar_resumen_precios_binder()
        self.refresh_page_minimap()
        self.inventory.update_usage_badges()
        show_toast(t("Carta devuelta a tu colección"), "info")

    def retranslate_ui(self):
        self.title_lbl.setText(t("Binder"))
        self.btn_prev.setText(t("Anterior"))
        self.btn_next.setText(t("Siguiente"))
        self.btn_quitar.setText(t("Quitar") if not self.get_selected_slots() else f"{t('Quitar')} ({len(self.get_selected_slots())})")
        active_idx = self.current_page_index if self.is_single_page_mode() else self.current_spread_index
        self.lbl_pages.setText(self._format_spread_label(active_idx))
        self._refresh_ver_detalles_btn_style()
        self._refresh_vista_paginas_btn_style()
        self._refresh_mover_hojas_btn_style()
        self._sync_floating_page_nav()
        self._apply_move_mode_to_visible_pages()
        if hasattr(self.inventory, 'retranslate_ui'):
            self.inventory.retranslate_ui()
        if hasattr(self, 'btn_back_to_folders'):
            self.btn_back_to_folders.setText(t("Volver a Carpetas"))
        if hasattr(self, 'lbl_folders_title'):
            self.lbl_folders_title.setText(t("Mis Binders"))
        if hasattr(self, 'btn_crear_carpeta_main'):
            self.btn_crear_carpeta_main.setText(f"+ {t('Nueva Carpeta')}")
        
    def load_binder_data(self):
        self.binder_data, needs_save = load_binder_file(BINDER_DATA_FILE, self.usuario)
        if needs_save:
            self.save_binder_data()

    def save_binder_data(self):
        save_binder_file(BINDER_DATA_FILE, self.binder_data)

    def _reflow_folder_cards_for_mode(self, folder_obj: dict, old_mode: str, new_mode: str) -> None:
        """Reajusta secuencialmente las cartas del binder al cambiar su cuadrícula."""
        reflow_folder_cards_for_mode(folder_obj, old_mode, new_mode)

    def _get_current_cards_dict(self, mode=None) -> dict:
        folders = self.get_user_folders()
        folder = folders.setdefault(self.current_folder_id, {})
        cards_by_mode = folder.setdefault("cards", {})
        target_mode = mode if mode else self.current_mode
        return cards_by_mode.setdefault(target_mode, {})

    def get_card_at(self, page, slot, mode=None):
        cards_dict = self._get_current_cards_dict(mode)
        key = f"{page}_{slot}"
        return cards_dict.get(key)
        
    def set_card_at(self, page, slot, card_id, save: bool = True):
        cards_dict = self._get_current_cards_dict(self.current_mode)
        key = f"{page}_{slot}"
        if card_id is None:
            if key in cards_dict:
                del cards_dict[key]
        else:
            cards_dict[key] = card_id
        if save:
            self.save_binder_data()

    def change_mode(self, mode):
        if self.current_mode == mode:
            return
        
        # Respect global animation setting
        from MyQtApp.config import load_settings
        settings = load_settings()
        animaciones_activas = settings.get("animaciones", True)
        
        if not animaciones_activas:
            self.current_mode = mode
            # Update buttons styling
            for m, btn in self.mode_buttons.items():
                btn.setProperty("class", "pill selected" if m == mode else "pill")
                btn.style().unpolish(btn)
                btn.style().polish(btn)
            self.update_spread(direction=0)
        else:
            self.fade_zoom_transition(mode)

    def fade_zoom_transition(self, new_mode):
        current_spread = self.spread_stack.currentWidget()
        if not current_spread:
            self.current_mode = new_mode
            # Update buttons styling
            for m, btn in self.mode_buttons.items():
                btn.setProperty("class", "pill selected" if m == new_mode else "pill")
                btn.style().unpolish(btn)
                btn.style().polish(btn)
            self.update_spread(direction=0)
            return

        # Create new spread for the new mode
        new_spread, new_left, new_right = self.create_spread_widget(self.current_spread_index, mode=new_mode)
        self.spread_stack.addWidget(new_spread)
        
        # Determine current stack geometry
        width = self.spread_stack.width()
        height = self.spread_stack.height()
        if width <= 0 or height <= 0:
            width = 750
            height = 550
            
        normal_rect = current_spread.geometry()
        if normal_rect.width() <= 0:
            normal_rect = QRect(0, 0, width, height)
            
        # Old shrink target: slightly smaller
        shrink_rect = QRect(
            int(normal_rect.x() + normal_rect.width() * 0.05),
            int(normal_rect.y() + normal_rect.height() * 0.05),
            int(normal_rect.width() * 0.9),
            int(normal_rect.height() * 0.9)
        )
        
        # New start rect: start from 0.9 scale
        grow_start_rect = QRect(
            int(normal_rect.x() + normal_rect.width() * 0.05),
            int(normal_rect.y() + normal_rect.height() * 0.05),
            int(normal_rect.width() * 0.9),
            int(normal_rect.height() * 0.9)
        )
        
        new_spread.setGeometry(grow_start_rect)
        new_spread.show()
        
        # Disable buttons temporarily during transition
        self.btn_prev.setEnabled(False)
        self.btn_next.setEnabled(False)
        if hasattr(self, "btn_float_prev") and self.btn_float_prev:
            self.btn_float_prev.setEnabled(False)
        if hasattr(self, "btn_float_next") and self.btn_float_next:
            self.btn_float_next.setEnabled(False)
        for btn in self.mode_buttons.values():
            btn.setEnabled(False)
            
        # Set up opacity effects
        eff_old = QGraphicsOpacityEffect(current_spread)
        current_spread.setGraphicsEffect(eff_old)
        
        eff_new = QGraphicsOpacityEffect(new_spread)
        new_spread.setGraphicsEffect(eff_new)
        
        eff_old.setOpacity(1.0)
        eff_new.setOpacity(0.0)
        
        duration = 220
        
        # Create animations
        self.anim_opacity_old = QPropertyAnimation(eff_old, b"opacity", self)
        self.anim_opacity_old.setDuration(duration)
        self.anim_opacity_old.setStartValue(1.0)
        self.anim_opacity_old.setEndValue(0.0)
        self.anim_opacity_old.setEasingCurve(QEasingCurve.Type.OutCubic)
        
        self.anim_opacity_new = QPropertyAnimation(eff_new, b"opacity", self)
        self.anim_opacity_new.setDuration(duration)
        self.anim_opacity_new.setStartValue(0.0)
        self.anim_opacity_new.setEndValue(1.0)
        self.anim_opacity_new.setEasingCurve(QEasingCurve.Type.OutCubic)
        
        self.anim_geom_old = QPropertyAnimation(current_spread, b"geometry", self)
        self.anim_geom_old.setDuration(duration)
        self.anim_geom_old.setStartValue(normal_rect)
        self.anim_geom_old.setEndValue(shrink_rect)
        self.anim_geom_old.setEasingCurve(QEasingCurve.Type.OutCubic)
        
        self.anim_geom_new = QPropertyAnimation(new_spread, b"geometry", self)
        self.anim_geom_new.setDuration(duration)
        self.anim_geom_new.setStartValue(grow_start_rect)
        self.anim_geom_new.setEndValue(normal_rect)
        self.anim_geom_new.setEasingCurve(QEasingCurve.Type.OutCubic)
        
        # Start animations
        self.anim_opacity_old.start()
        self.anim_opacity_new.start()
        self.anim_geom_old.start()
        self.anim_geom_new.start()
        
        # Update references and state
        self.current_mode = new_mode
        self.page_left = new_left
        self.page_right = new_right
        
        def on_finished():
            self.spread_stack.setCurrentWidget(new_spread)
            self.spread_stack.removeWidget(current_spread)
            current_spread.deleteLater()
            
            # Reset geometry constraints to normal
            new_spread.setGeometry(normal_rect)
            
            # Remove graphics effects so normal rendering behaves correctly
            new_spread.setGraphicsEffect(None)
            
            # Re-enable controls
            self.btn_prev.setEnabled(self.current_spread_index > 0)
            self.btn_next.setEnabled(True)
            for btn in self.mode_buttons.values():
                btn.setEnabled(True)
                
            # Update mode buttons selected style
            for m, btn in self.mode_buttons.items():
                btn.setProperty("class", "pill selected" if m == new_mode else "pill")
                btn.style().unpolish(btn)
                btn.style().polish(btn)
                
        self.anim_opacity_new.finished.connect(on_finished)
        
    @staticmethod
    def _page_to_spread_and_side(page_idx: int) -> tuple[int, str]:
        p = max(0, int(page_idx))
        spread_idx = 0 if p == 0 else (p + 1) // 2
        side = "left" if (p % 2 == 1) else "right"
        return spread_idx, side

    def _spread_page_indices(self, spread_index: int) -> tuple[int | None, int]:
        """Retorna (p_idx_left, p_idx_right). En el pliego 0, la izquierda es interior de portada (None) y la derecha es página 0."""
        if spread_index <= 0:
            return None, 0
        p1 = spread_index * 2 - 1
        return p1, p1 + 1

    def _format_spread_label(self, spread_index: int) -> str:
        if self.is_single_page_mode():
            return f"{t('Página')} {max(0, int(spread_index)) + 1}"
        p_left, p_right = self._spread_page_indices(spread_index)
        if p_left is None:
            return f"{t('Portada')}  |  {t('Página')} {p_right + 1}"
        return f"{t('Página')} {p_left + 1} - {p_right + 1}"

    def _get_responsive_metrics(self, mode: str | None = None) -> dict:
        """Calcula dimensiones responsivas del pliego o página individual según el espacio disponible."""
        target_mode = mode if mode else self.current_mode
        avail_w = 0
        avail_h = 0
        if hasattr(self, "spread_stack") and self.spread_stack is not None:
            avail_w = self.spread_stack.width()
            avail_h = self.spread_stack.height()
        if (avail_w < 200 or avail_h < 150) and hasattr(self, "main_stack") and self.main_stack is not None:
            avail_w = max(avail_w, self.main_stack.width() - 32)
            avail_h = max(avail_h, self.main_stack.height() - 220)
        if self.is_single_page_mode():
            return compute_responsive_single_page_metrics(target_mode, avail_w, avail_h)
        return compute_responsive_binder_metrics(target_mode, avail_w, avail_h)

    def _apply_responsive_spread_size(self, force: bool = False):
        """Ajusta en vivo el tamaño del binder abierto cuando cambia el tamaño disponible."""
        if not self.is_inside_binder():
            return
        if (
            self._active_flip_overlay is not None
            or self._active_open_overlay is not None
            or self._drag_turn_state is not None
        ):
            return
        current_spread = self.spread_stack.currentWidget() if hasattr(self, "spread_stack") else None
        if not current_spread:
            return

        if isinstance(current_spread, SinglePageSheetFrame):
            metrics = self._get_responsive_metrics(self.current_mode)
            if not force and self._last_spread_metrics == metrics:
                return
            self._last_spread_metrics = dict(metrics)
            if isinstance(self.page_left, BinderPage):
                self.page_left.set_slot_dimensions(
                    metrics["slot_w"],
                    metrics["slot_h"],
                    metrics["card_w"],
                    metrics["card_h"],
                    slot_spacing=metrics["slot_spacing"],
                    page_margin=metrics["page_margin"],
                    binding_strip_w=metrics.get("binding_strip_w", 16),
                )
            if current_spread.layout():
                current_spread.layout().activate()
            current_spread.update()
            return

        target_frame = current_spread.spread_frame if isinstance(current_spread, ZoomedSpreadViewport) else current_spread
        if not isinstance(target_frame, BinderSpreadFrame):
            return

        metrics = self._get_responsive_metrics(self.current_mode)
        if not force and self._last_spread_metrics == metrics:
            return
        self._last_spread_metrics = dict(metrics)

        target_frame.set_spine_spacing(metrics["spine_spacing"])
        for page in (self.page_left, self.page_right):
            if isinstance(page, BinderPage):
                page.set_slot_dimensions(
                    metrics["slot_w"],
                    metrics["slot_h"],
                    metrics["card_w"],
                    metrics["card_h"],
                    slot_spacing=metrics["slot_spacing"],
                    page_margin=metrics["page_margin"],
                )
            elif isinstance(page, BinderInsideCoverWidget):
                page.set_slot_dimensions(
                    metrics["slot_w"],
                    metrics["slot_h"],
                    slot_spacing=metrics["slot_spacing"],
                    page_margin=metrics["page_margin"],
                )
        if target_frame.layout():
            target_frame.layout().activate()
        target_frame.update()
        if isinstance(current_spread, ZoomedSpreadViewport):
            current_spread.sync_layout(animate=False)
            self._position_floating_page_nav()

    def create_spread_widget(self, spread_index, mode=None):
        folder_name, design, color, _ = self._get_current_folder_theme()
        _custom_img, interior_color, _locked = self._get_current_folder_extra()
        binder_type = self._get_current_folder_type()
        target_mode = mode if mode else self.current_mode
        cfg = self._get_responsive_metrics(target_mode)
        self._last_spread_metrics = dict(cfg)

        single_mode = self.is_single_page_mode()
        if single_mode:
            real_spread_idx, focus_side = self._page_to_spread_and_side(spread_index)
        else:
            real_spread_idx, focus_side = int(spread_index), "right"

        spread_widget = BinderSpreadFrame(
            design=design,
            color=color,
            can_go_prev=(real_spread_idx > 0),
            interior_color=interior_color,
            binder_type=binder_type,
        )
        spread_widget.drag_turn_started.connect(self._on_drag_turn_started)
        spread_widget.drag_turn_moved.connect(self._on_drag_turn_moved)
        spread_widget.drag_turn_released.connect(self._on_drag_turn_released)

        p_idx_1, p_idx_2 = self._spread_page_indices(real_spread_idx)
        spread_widget.set_spine_spacing(cfg["spine_spacing"])

        if p_idx_1 is None:
            adv_design = self.get_user_folders().get(self.current_folder_id, {}).get("advanced_design")
            page_left = BinderInsideCoverWidget(
                rows=cfg["rows"],
                cols=cfg["cols"],
                slot_w=cfg["slot_w"],
                slot_h=cfg["slot_h"],
                folder_name=folder_name,
                interior_color=interior_color,
                advanced_design=adv_design,
                locked=_locked,
                slot_spacing=cfg["slot_spacing"],
                page_margin=cfg["page_margin"],
            )
            page_left.edit_inside_requested.connect(self.editar_interior_portada_actual)
        else:
            page_left = BinderPage(
                p_idx_1, self,
                rows=cfg["rows"],
                cols=cfg["cols"],
                slot_w=cfg["slot_w"],
                slot_h=cfg["slot_h"],
                card_w=cfg["card_w"],
                card_h=cfg["card_h"],
                is_left=True,
                interior_color=interior_color,
                binder_type=binder_type,
                slot_spacing=cfg["slot_spacing"],
                page_margin=cfg["page_margin"],
            )
            self.populate_page(page_left, p_idx_1, target_mode)

        page_right = BinderPage(
            p_idx_2, self,
            rows=cfg["rows"],
            cols=cfg["cols"],
            slot_w=cfg["slot_w"],
            slot_h=cfg["slot_h"],
            card_w=cfg["card_w"],
            card_h=cfg["card_h"],
            is_left=False,
            interior_color=interior_color,
            binder_type=binder_type,
            slot_spacing=cfg["slot_spacing"],
            page_margin=cfg["page_margin"],
        )
        self.populate_page(page_right, p_idx_2, target_mode)

        spread_widget.set_drag_turn_enabled(not getattr(self, "move_pages_mode", False))
        if isinstance(page_left, BinderPage):
            page_left.set_move_mode(
                getattr(self, "move_pages_mode", False),
                selected=(self._selected_move_page == page_left.page_index),
            )
        if isinstance(page_right, BinderPage):
            page_right.set_move_mode(
                getattr(self, "move_pages_mode", False),
                selected=(self._selected_move_page == page_right.page_index),
            )

        spread_widget.spread_layout.addWidget(page_left)
        spread_widget.spread_layout.addWidget(page_right)

        if single_mode:
            viewport = ZoomedSpreadViewport(
                spread_frame=spread_widget,
                page_left=page_left,
                page_right=page_right,
                spread_index=real_spread_idx,
                focus_side=focus_side,
            )
            viewport.folder_id = self.current_folder_id
            viewport.mode = target_mode
            return viewport, page_left, page_right

        return spread_widget, page_left, page_right

    def update_spread(self, direction=0):
        single_mode = self.is_single_page_mode()
        active_idx = self.current_page_index if single_mode else self.current_spread_index

        # UI controls update
        self.lbl_pages.setText(self._format_spread_label(active_idx))
        self.btn_prev.setEnabled(active_idx > 0)
        self.btn_next.setEnabled(True)
        self._sync_view_mode_chrome()
        self.refresh_page_minimap()

        # Respect global animation setting
        settings = load_settings()
        animaciones_activas = settings.get("animaciones", True)

        # En Vista páginas (zoom): si estamos navegando (direction != 0) dentro del MISMO pliego,
        # MISMA carpeta y MISMO modo (ej. Pág 2 <-> Pág 3), deslizamos suavemente en horizontal sin reconstruir.
        if single_mode and direction != 0:
            target_spread_idx, target_side = self._page_to_spread_and_side(active_idx)
            cur_w = self.spread_stack.currentWidget() if hasattr(self, "spread_stack") else None
            if (
                isinstance(cur_w, ZoomedSpreadViewport)
                and cur_w.spread_index == target_spread_idx
                and getattr(cur_w, "folder_id", None) == self.current_folder_id
                and getattr(cur_w, "mode", None) == self.current_mode
            ):
                cur_w.pan_to_side(target_side, animate=animaciones_activas)
                self._position_floating_page_nav()
                return

        new_spread, new_left, new_right = self.create_spread_widget(active_idx)

        if direction == 0 or not animaciones_activas:
            while self.spread_stack.count() > 0:
                widget = self.spread_stack.widget(0)
                self.spread_stack.removeWidget(widget)
                widget.deleteLater()

            self.spread_stack.addWidget(new_spread)
            self.spread_stack.setCurrentWidget(new_spread)
            self.page_left = new_left
            self.page_right = new_right
            if isinstance(new_spread, ZoomedSpreadViewport):
                new_spread.sync_layout(animate=False)
            self._position_floating_page_nav()
        else:
            self.flip_page_transition(new_spread, direction, new_left, new_right)

    def _single_page_fade_transition(self, new_sheet, new_page):
        """Transición rápida y limpia de cambio de página para la vista directa por página."""
        while self.spread_stack.count() > 0:
            old_w = self.spread_stack.widget(0)
            self.spread_stack.removeWidget(old_w)
            old_w.deleteLater()

        self.spread_stack.addWidget(new_sheet)
        self.spread_stack.setCurrentWidget(new_sheet)
        self.page_left = new_page
        self.page_right = None
        self._position_floating_page_nav()

        eff = QGraphicsOpacityEffect(new_sheet)
        eff.setOpacity(0.18)
        new_sheet.setGraphicsEffect(eff)
        anim = QPropertyAnimation(eff, b"opacity", new_sheet)
        anim.setDuration(150)
        anim.setStartValue(0.18)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.finished.connect(lambda: new_sheet.setGraphicsEffect(None))
        new_sheet._page_fade_anim = anim
        anim.start()

    @staticmethod
    def _grab_page_transparent(widget: QWidget) -> QPixmap:
        """Captura una página del binder sobre un QPixmap transparente sin fondo opaco alrededor."""
        pix = QPixmap(widget.size())
        pix.fill(Qt.GlobalColor.transparent)
        widget.render(pix, flags=QWidget.RenderFlag.DrawChildren)
        return pix

    def _capture_spread_geometries(self, spread_widget, left_w, right_w):
        """Retorna (board_rect, left_rect, right_rect) mapeados a self.spread_stack."""
        board_local = spread_widget.get_board_rect()
        b_tl = spread_widget.mapTo(self.spread_stack, board_local.topLeft().toPoint())
        board_rect = QRectF(float(b_tl.x()), float(b_tl.y()), board_local.width(), board_local.height())

        l_tl = left_w.mapTo(self.spread_stack, QPoint(0, 0))
        left_rect = QRectF(float(l_tl.x()), float(l_tl.y()), float(left_w.width()), float(left_w.height()))

        r_tl = right_w.mapTo(self.spread_stack, QPoint(0, 0))
        right_rect = QRectF(float(r_tl.x()), float(r_tl.y()), float(right_w.width()), float(right_w.height()))
        return board_rect, left_rect, right_rect

    def flip_page_transition(self, new_spread, direction, new_left, new_right):
        """Transición 3D realista de cambio de página con curvatura orgánica, sombras y anillas."""
        current_spread = self.spread_stack.currentWidget()
        cur_is_zoomed = isinstance(current_spread, ZoomedSpreadViewport)
        new_is_zoomed = isinstance(new_spread, ZoomedSpreadViewport)
        cur_frame = current_spread.spread_frame if cur_is_zoomed else current_spread
        new_frame = new_spread.spread_frame if new_is_zoomed else new_spread

        if (
            not current_spread
            or not isinstance(cur_frame, BinderSpreadFrame)
            or not isinstance(new_frame, BinderSpreadFrame)
            or not self.page_left
            or not self.page_right
        ):
            self.spread_stack.addWidget(new_spread)
            self.spread_stack.setCurrentWidget(new_spread)
            self.page_left = new_left
            self.page_right = new_right
            if new_is_zoomed:
                new_spread.sync_layout(animate=False)
            self._position_floating_page_nav()
            return

        if self._active_flip_overlay is not None:
            try:
                self._active_flip_overlay.deleteLater()
            except Exception:
                pass
            self._active_flip_overlay = None

        old_side = current_spread.focus_side if cur_is_zoomed else None
        target_side = new_spread.focus_side if new_is_zoomed else None

        # Capturar las 2 páginas actuales con fondo transparente
        old_left_pix = self._grab_page_transparent(self.page_left)
        old_right_pix = self._grab_page_transparent(self.page_right)
        board_rect, left_rect, right_rect = self._capture_spread_geometries(
            cur_frame, self.page_left, self.page_right
        )

        # Preparar nuevo pliego con la misma geometría exacta para capturar sus páginas
        self.spread_stack.addWidget(new_spread)
        new_spread.setGeometry(current_spread.geometry())
        if new_is_zoomed:
            # Mantener el lomo en la misma posición durante el giro 3D y luego deslizar hacia target_side
            if old_side in ("left", "right"):
                new_spread.focus_side = old_side
            new_spread.sync_layout(animate=False)
        elif new_spread.layout():
            new_spread.layout().activate()
        new_left_pix = self._grab_page_transparent(new_left)
        new_right_pix = self._grab_page_transparent(new_right)

        # Cambiar el widget subyacente de inmediato; el overlay 3D cubre la transición sin parpadeo
        self.spread_stack.setCurrentWidget(new_spread)
        self.spread_stack.removeWidget(current_spread)
        current_spread.deleteLater()

        self.page_left = new_left
        self.page_right = new_right
        self.btn_prev.setEnabled(False)
        self.btn_next.setEnabled(False)
        if hasattr(self, "btn_float_prev") and self.btn_float_prev:
            self.btn_float_prev.setEnabled(False)
        if hasattr(self, "btn_float_next") and self.btn_float_next:
            self.btn_float_next.setEnabled(False)

        _, design, color, _ = self._get_current_folder_theme()
        _custom_img, interior_color, _locked = self._get_current_folder_extra()
        overlay = PageFlipAnimationOverlay(
            parent=self.spread_stack,
            old_left_pix=old_left_pix,
            old_right_pix=old_right_pix,
            new_left_pix=new_left_pix,
            new_right_pix=new_right_pix,
            board_rect=board_rect,
            left_page_rect=left_rect,
            right_page_rect=right_rect,
            direction=direction,
            design=design,
            color=color,
            interior_color=interior_color,
        )
        self._active_flip_overlay = overlay
        self._position_floating_page_nav()

        def on_flip_done(_completed):
            self._active_flip_overlay = None
            active_idx = self.current_page_index if self.is_single_page_mode() else self.current_spread_index
            self.btn_prev.setEnabled(active_idx > 0)
            self.btn_next.setEnabled(True)
            if new_is_zoomed and target_side in ("left", "right"):
                new_spread.pan_to_side(target_side, animate=True)
            self._sync_floating_page_nav()

        overlay.flip_completed.connect(on_flip_done)
        overlay.start_auto_flip(duration_ms=520, start_val=0.0, end_val=1.0)

    def _on_drag_turn_started(self, direction: int, start_x: float):
        """Inicia un giro de página interactivo arrastrando con el mouse desde el borde del binder."""
        if self._active_flip_overlay is not None or self._drag_turn_state is not None:
            return
        if direction == -1 and self.current_spread_index <= 0:
            return

        from MyQtApp.config import load_settings
        if not load_settings().get("animaciones", True):
            if direction == 1:
                self.next_spread()
            else:
                self.prev_spread()
            return

        current_spread = self.spread_stack.currentWidget()
        if not current_spread or not isinstance(current_spread, BinderSpreadFrame):
            return

        target_spread_index = self.current_spread_index + direction
        new_spread, new_left, new_right = self.create_spread_widget(target_spread_index)

        old_left_pix = self._grab_page_transparent(self.page_left)
        old_right_pix = self._grab_page_transparent(self.page_right)
        board_rect, left_rect, right_rect = self._capture_spread_geometries(
            current_spread, self.page_left, self.page_right
        )

        # Maquetar offscreen para capturar el pliego destino
        new_spread.setGeometry(current_spread.geometry())
        new_spread.layout().activate()
        new_left_pix = self._grab_page_transparent(new_left)
        new_right_pix = self._grab_page_transparent(new_right)

        _, design, color, _ = self._get_current_folder_theme()
        _custom_img, interior_color, _locked = self._get_current_folder_extra()
        overlay = PageFlipAnimationOverlay(
            parent=self.spread_stack,
            old_left_pix=old_left_pix,
            old_right_pix=old_right_pix,
            new_left_pix=new_left_pix,
            new_right_pix=new_right_pix,
            board_rect=board_rect,
            left_page_rect=left_rect,
            right_page_rect=right_rect,
            direction=direction,
            design=design,
            color=color,
            interior_color=interior_color,
        )
        overlay.set_progress(0.05)
        self._active_flip_overlay = overlay
        self.btn_prev.setEnabled(False)
        self.btn_next.setEnabled(False)
        if hasattr(self, "btn_float_prev") and self.btn_float_prev:
            self.btn_float_prev.setEnabled(False)
        if hasattr(self, "btn_float_next") and self.btn_float_next:
            self.btn_float_next.setEnabled(False)

        self._drag_turn_state = {
            "direction": direction,
            "start_x": start_x,
            "board_width": max(200.0, board_rect.width() * 0.85),
            "target_index": target_spread_index,
            "new_spread": new_spread,
            "new_left": new_left,
            "new_right": new_right,
            "current_spread": current_spread,
            "overlay": overlay,
        }

    def _on_drag_turn_moved(self, current_x: float):
        """Actualiza el ángulo de la hoja en tiempo real según la posición del cursor."""
        state = self._drag_turn_state
        if not state:
            return
        dx = (state["start_x"] - current_x) if state["direction"] == 1 else (current_x - state["start_x"])
        prog = max(0.02, min(0.98, 0.05 + dx / state["board_width"]))
        state["overlay"].set_progress(prog)

    def _on_drag_turn_released(self, _end_x: float):
        """Al soltar el mouse, completa el giro si pasó el umbral o regresa suavemente la hoja."""
        state = self._drag_turn_state
        if not state:
            return
        self._drag_turn_state = None
        overlay = state["overlay"]
        prog = overlay.progress()
        complete = prog >= 0.30

        def on_finish(did_complete):
            self._active_flip_overlay = None
            if did_complete:
                self.current_spread_index = state["target_index"]
                self.spread_stack.addWidget(state["new_spread"])
                self.spread_stack.setCurrentWidget(state["new_spread"])
                self.spread_stack.removeWidget(state["current_spread"])
                state["current_spread"].deleteLater()
                self.page_left = state["new_left"]
                self.page_right = state["new_right"]
                self.lbl_pages.setText(self._format_spread_label(self.current_spread_index))
                self.refresh_page_minimap()
            else:
                state["new_spread"].deleteLater()
            self.btn_prev.setEnabled(self.current_spread_index > 0)
            self.btn_next.setEnabled(True)

        overlay.flip_completed.connect(on_finish)
        if complete:
            rem_ms = max(140, int(420 * (1.0 - prog)))
            overlay.start_auto_flip(duration_ms=rem_ms, start_val=prog, end_val=1.0)
        else:
            rem_ms = max(140, int(360 * prog))
            overlay.start_auto_flip(duration_ms=rem_ms, start_val=prog, end_val=0.0)

    def _get_card_meta(self, card_id: str, card_lang: str, session=None):
        """Retorna el objeto Cartas desde caché en memoria o consultando BD con expunge seguro."""
        key = (str(card_id), str(card_lang or "en"))
        cached = self._card_meta_cache.get(key)
        if cached is not None:
            return cached

        owns_session = session is None
        s = session if session is not None else SessionLocal()
        try:
            carta = s.query(Cartas).filter(Cartas.id_api == card_id, Cartas.idioma == card_lang).first()
            if not carta:
                carta = s.query(Cartas).filter(Cartas.id_api == card_id).first()
            if carta is not None:
                s.expunge(carta)
                self._card_meta_cache[key] = carta
                real_lang = carta.idioma or card_lang or "en"
                self._card_meta_cache[(str(card_id), str(real_lang))] = carta
            return carta
        finally:
            if owns_session:
                s.close()

    def _preload_cards_meta(self, entries: list[tuple[str, str]]) -> None:
        """Precarga en una sola consulta SQL todas las cartas de una página que no están en caché."""
        missing = []
        for cid, lang in entries:
            if cid and (str(cid), str(lang or "en")) not in self._card_meta_cache:
                missing.append((str(cid), str(lang or "en")))
        if not missing:
            return
        unique_ids = list({cid for cid, _ in missing})
        session = SessionLocal()
        try:
            rows = session.query(Cartas).filter(Cartas.id_api.in_(unique_ids)).all()
            by_id: dict[str, list[Cartas]] = {}
            for c in rows:
                session.expunge(c)
                self._card_meta_cache[(str(c.id_api), str(c.idioma or "en"))] = c
                by_id.setdefault(str(c.id_api), []).append(c)
            for cid, lang in missing:
                if (cid, lang) not in self._card_meta_cache:
                    cands = by_id.get(cid)
                    if cands:
                        self._card_meta_cache[(cid, lang)] = cands[0]
        finally:
            session.close()

    def populate_page(self, page_widget, page_idx, mode=None):
        target_mode = mode if mode else self.current_mode
        cfg = BINDER_MODES.get(target_mode, BINDER_MODES["3x3"])
        slots_per_page = cfg["rows"] * cfg["cols"]

        slot_entries = []
        to_preload = []
        for i in range(slots_per_page):
            card_info = self.get_card_at(page_idx, i, target_mode)
            slot = page_widget.get_slot(i)
            if card_info and slot:
                card_id, card_lang, card_var = self._parse_card_entry(card_info)
                if card_id:
                    sleeve_col = self._extract_sleeve_color(card_info)
                    slot_entries.append((slot, card_id, card_lang, card_var, sleeve_col))
                    to_preload.append((card_id, card_lang))

        if to_preload:
            self._preload_cards_meta(to_preload)

        for slot, card_id, card_lang, card_var, sleeve_color in slot_entries:
            carta = self._get_card_meta(card_id, card_lang)
            if carta:
                c_lang = carta.idioma or card_lang
                nombre = carta.nombre
                nombre_archivo = nombre.lower().replace(" ", "_")

                pixmap = get_webp_pixmap(card_id, nombre, c_lang, size=None, variante=card_var)
                if not pixmap:
                    pixmap = get_pixmap_from_zip(nombre_archivo, size=(360, 504), id_api=card_id)
                if not pixmap:
                    ruta_alt = os.path.join(IMAGES_DIR, f"{nombre_archivo}_{card_id}.webp")
                    pixmap = get_cached_pixmap(ruta_alt)
                if not pixmap or pixmap.isNull():
                    pixmap = get_card_placeholder_pixmap((slot.card_w, slot.card_h), nombre)

                slot.set_card(
                    card_id, nombre_archivo, pixmap,
                    idioma=c_lang, variante=card_var, carta=carta, sleeve_color=sleeve_color,
                )

    def update_slot_variant(self, page, slot, nueva_variante):
        target_mode = self.current_mode
        cards_dict = self._get_current_cards_dict(target_mode)
        key = f"{page}_{slot}"
        existing = cards_dict.get(key)
        
        if isinstance(existing, dict):
            existing["variante"] = nueva_variante
            cards_dict[key] = existing
        elif isinstance(existing, str):
            cards_dict[key] = {
                "id_api": existing,
                "variante": nueva_variante
            }
        else:
            return

        self.save_binder_data()
        show_toast(f"Variante en Binder guardada: {nueva_variante}", "info")

    def update_slot_sleeve_color(self, page: int, slot: int, sleeve_color: str | None):
        """Persiste o elimina el color de fondo (sleeve) de un bolsillo específico (Issue #78)."""
        cards_dict = self._get_current_cards_dict(self.current_mode)
        key = f"{page}_{slot}"
        existing = cards_dict.get(key)

        if isinstance(existing, dict):
            if sleeve_color:
                existing["sleeve_color"] = sleeve_color
            else:
                existing.pop("sleeve_color", None)
            cards_dict[key] = existing
        elif isinstance(existing, str):
            if ":" in existing:
                cid, clang = existing.split(":", 1)
            else:
                cid, clang = existing, "en"
            entry = {"id_api": cid, "idioma": clang, "variante": "Normal"}
            if sleeve_color:
                entry["sleeve_color"] = sleeve_color
            cards_dict[key] = entry
        else:
            return

        self.save_binder_data()
        show_toast(t("Fondo de carta actualizado") if sleeve_color else t("Fondo de carta quitado"), "info", 1600)


    def _get_visible_slot(self, page_idx: int, slot_idx: int):
        """Retorna el BinderSlot visible si page_idx está actualmente renderizado en pantalla."""
        if self.is_single_page_mode():
            if page_idx == self.current_page_index and self.page_left is not None and hasattr(self.page_left, "get_slot"):
                return self.page_left.get_slot(slot_idx)
            return None
        p_l, p_r = self._spread_page_indices(self.current_spread_index)
        target_page_widget = None
        if p_l is not None and page_idx == p_l:
            target_page_widget = self.page_left
        elif page_idx == p_r:
            target_page_widget = self.page_right
        if target_page_widget is not None and hasattr(target_page_widget, "get_slot"):
            return target_page_widget.get_slot(slot_idx)
        return None

    @staticmethod
    def _extract_sleeve_color(card_info) -> str | None:
        return extract_sleeve_color(card_info)

    def _parse_card_entry(self, card_info) -> tuple[str | None, str, str]:
        """Extrae (card_id, idioma, variante) de una entrada almacenada en binder_data."""
        return parse_card_entry(card_info)

    def _render_card_entry_into_slot(self, slot_widget, card_info, animate_insert: bool = False):
        """Carga los datos e imagen de card_info en slot_widget usando caché de metadatos e imágenes."""
        if not slot_widget or not card_info:
            return
        card_id, card_lang, card_var = self._parse_card_entry(card_info)
        sleeve_col = self._extract_sleeve_color(card_info)
        if not card_id:
            return
        carta = self._get_card_meta(card_id, card_lang)
        if carta:
            n_archivo = carta.nombre.lower().replace(" ", "_")
            c_lang = carta.idioma or card_lang
            pixmap = get_webp_pixmap(
                card_id, carta.nombre, c_lang, size=None, variante=card_var
            )
            if not pixmap:
                pixmap = get_pixmap_from_zip(n_archivo, size=(360, 504), id_api=card_id)
            if not pixmap:
                ruta_alt = os.path.join(IMAGES_DIR, f"{n_archivo}_{card_id}.webp")
                pixmap = get_cached_pixmap(ruta_alt)
            if not pixmap or pixmap.isNull():
                pixmap = get_card_placeholder_pixmap((slot_widget.card_w, slot_widget.card_h), carta.nombre)
            slot_widget.set_card(
                card_id, n_archivo, pixmap,
                idioma=c_lang, variante=card_var, carta=carta,
                animate_insert=animate_insert, sleeve_color=sleeve_col,
            )

    def get_used_card_counts_across_all_binders(self) -> tuple[dict[tuple, int], dict[str, int]]:
        """
        Cuenta todas las copias colocadas de cada carta sumando TODOS los binders del usuario (Issue #24).
        Retorna (exact_counts[(id_api, idioma, variante) y (id_api, idioma)], no_lang_counts[id_api]).
        """
        return count_used_cards_across_folders(self.get_user_folders())

    def get_owned_copies(self, card_id: str, idioma: str | None = None, variante: str | None = None) -> int:
        """Retorna el total de copias que posee el usuario en su colección general para esa carta/variante."""
        from MyQtApp.config import normalize_variant_name
        session = SessionLocal()
        try:
            q = session.query(UsuarioCarta).filter(
                UsuarioCarta.usuario_nombre == self.usuario,
                UsuarioCarta.carta_id == card_id,
            )
            if idioma:
                q = q.filter(func.coalesce(UsuarioCarta.idioma, "es") == idioma)
            if variante:
                q = q.filter(func.coalesce(UsuarioCarta.variante, "Normal") == normalize_variant_name(variante))
            rows = q.all()
            if rows:
                return sum(max(1, int(getattr(r, "cantidad", 1) or 1)) for r in rows)
            return 0
        finally:
            session.close()

    def get_remaining_copies(self, card_id: str, idioma: str | None = None, variante: str | None = None) -> int:
        """Retorna cuántas copias siguen disponibles para colocar considerando todos los binders."""
        from MyQtApp.config import normalize_variant_name
        owned = self.get_owned_copies(card_id, idioma, variante)
        if owned <= 0:
            return 0
        exact_used, no_lang_used = self.get_used_card_counts_across_all_binders()
        if idioma and variante:
            vnorm = normalize_variant_name(variante)
            used = exact_used.get((card_id, idioma, vnorm), 0) + (
                no_lang_used.get(card_id, 0) if vnorm == "Normal" else 0
            )
        elif idioma:
            used = exact_used.get((card_id, idioma), 0) + no_lang_used.get(card_id, 0)
        else:
            used = sum(cnt for k, cnt in exact_used.items() if len(k) == 2 and k[0] == card_id) + no_lang_used.get(card_id, 0)
        return max(0, owned - used)

    def handle_drop(self, page_idx, slot_idx, card_id, source_slot=None, nombre_archivo=None, idioma=None, variante="Normal"):
        if not idioma:
            idioma = "en"

        card_data_entry = {"id_api": card_id, "idioma": idioma, "variante": variante or "Normal"}
        existing_target = self.get_card_at(page_idx, slot_idx)

        # If the drag came from another slot in the binder
        if source_slot:
            try:
                src_page_str, src_slot_str = source_slot.split('_')
                src_page = int(src_page_str)
                src_slot = int(src_slot_str)

                # Soltar en el mismo bolsillo no hace nada
                if src_page == page_idx and src_slot == slot_idx:
                    return

                src_entry = self.get_card_at(src_page, src_slot)
                if src_entry is not None:
                    card_data_entry = copy.deepcopy(src_entry) if isinstance(src_entry, dict) else src_entry

                src_slot_widget = self._get_visible_slot(src_page, src_slot)
                if src_slot_widget:
                    src_slot_widget.set_selected(False)

                if existing_target is not None:
                    # Issue #60: Intercambiar posiciones en lugar de sobrescribir/eliminar la carta existente
                    swapped_entry = copy.deepcopy(existing_target) if isinstance(existing_target, dict) else existing_target
                    self.set_card_at(src_page, src_slot, swapped_entry, save=False)
                    if src_slot_widget:
                        self._render_card_entry_into_slot(src_slot_widget, swapped_entry, animate_insert=True)
                else:
                    self.set_card_at(src_page, src_slot, None, save=False)
                    if src_slot_widget:
                        src_slot_widget.clear_card()
            except Exception as e:
                print(f"Error resolving source slot during move: {e}")
        else:
            # Issue #24: Verificar límite compartido de copias disponibles por variante en todos los binders
            from MyQtApp.config import normalize_variant_name
            var_norm = normalize_variant_name(variante)
            same_as_target = False
            if existing_target is not None:
                t_id, t_lang, t_var = self._parse_card_entry(existing_target)
                same_as_target = (
                    t_id == card_id
                    and (t_lang or "en") == idioma
                    and normalize_variant_name(t_var) == var_norm
                )
            if not same_as_target and self.get_remaining_copies(card_id, idioma, var_norm) <= 0:
                show_toast(
                    t("No te quedan copias disponibles de esta carta (ya están repartidas en tus binders)."),
                    "warning",
                    2600,
                )
                return

        # Update target slot data and UI
        self.set_card_at(page_idx, slot_idx, card_data_entry, save=True)
        target_slot_widget = self._get_visible_slot(page_idx, slot_idx)
        if target_slot_widget:
            target_slot_widget.set_selected(False)
            self._render_card_entry_into_slot(target_slot_widget, card_data_entry, animate_insert=True)

        self.update_selection_state()
        self.actualizar_resumen_precios_binder()
        self.refresh_page_minimap()
        self.inventory.update_usage_badges()

    def refresh_page_minimap(self):
        """Actualiza la tira de mini-pliegos o páginas individuales (inferior o lateral izquierda)."""
        cards_dict = self._get_current_cards_dict(self.current_mode)
        page_counts = count_cards_by_page(cards_dict)
        cfg = BINDER_MODES.get(self.current_mode, BINDER_MODES["3x3"])
        slots_per_page = cfg["rows"] * cfg["cols"]
        single = self.is_single_page_mode()
        active_idx = self.current_page_index if single else self.current_spread_index
        target_minimap = self.side_page_minimap if (single and hasattr(self, "side_page_minimap")) else getattr(self, "page_minimap", None)
        if not target_minimap:
            return
        target_minimap.refresh(
            active_idx,
            page_counts,
            slots_per_page,
            page_move_mode=getattr(self, "move_pages_mode", False),
            selected_move_page=getattr(self, "_selected_move_page", None),
            single_page_mode=single,
        )

    def jump_to_spread(self, target_spread_index: int):
        """Salta directamente a un pliego o página del mini-mapa."""
        if target_spread_index < 0:
            return
        if self._active_flip_overlay is not None or self._active_open_overlay is not None:
            return
        if self.is_single_page_mode():
            if target_spread_index == self.current_page_index:
                return
            direction = 1 if target_spread_index > self.current_page_index else -1
            self.current_page_index = target_spread_index
            self.update_spread(direction=direction)
            return
        if target_spread_index == self.current_spread_index:
            return
        direction = 1 if target_spread_index > self.current_spread_index else -1
        self.current_spread_index = target_spread_index
        self.update_spread(direction=direction)

    def prev_spread(self):
        if self.is_single_page_mode():
            if self.current_page_index > 0:
                self.current_page_index -= 1
                self.update_spread(direction=-1)
            return
        if self.current_spread_index > 0:
            self.current_spread_index -= 1
            self.update_spread(direction=-1)
            
    def clear_binder(self):
        # Clear data for this user for the current mode in the current folder
        cards_dict = self._get_current_cards_dict(self.current_mode)
        cards_dict.clear()
        self.save_binder_data()
        self.update_spread(direction=0)
        self.actualizar_resumen_precios_binder()
        self.refresh_page_minimap()
        self.inventory.update_usage_badges()
        
    def next_spread(self):
        if self.is_single_page_mode():
            self.current_page_index += 1
            self.update_spread(direction=1)
            return
        self.current_spread_index += 1
        self.update_spread(direction=1)

    # Should be called if Inventory changes (e.g. from Index)
    def refresh_inventory(self):
        self.inventory.refresh()
