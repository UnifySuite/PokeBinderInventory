from PyQt6.QtWidgets import (
    QWidget, QLabel, QVBoxLayout, QScrollArea, QGridLayout,
    QHBoxLayout, QLineEdit, QComboBox, QPushButton, QGraphicsOpacityEffect,
    QSizePolicy, QDialog, QInputDialog, QMessageBox, QFrame, QMenu,
    QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView, QSpinBox
)
from PyQt6.QtGui import QPixmap, QAction, QColor, QPalette
from PyQt6.QtCore import Qt, pyqtSignal, QTimer, QPropertyAnimation, QUrl, QEasingCurve, QPoint, QRect
from PyQt6.QtMultimedia import QSoundEffect
import os

from MyQtApp.session import SessionLocal
from MyQtApp.models import Cartas, UsuarioCarta
from MyQtApp.app.getImgs import (
    get_pixmap_from_zip, get_webp_pixmap, get_card_placeholder_pixmap,
    has_exact_lang_image, CardImageLoaderManager
)
from MyQtApp.app.filtro import (
    sort_filter_values, format_filter_option_label, apply_tag_filter,
    apply_expansion_filter, populate_expansion_combo,
)
from MyQtApp.app.price_updater import format_price, get_active_currency
from MyQtApp.app.pokemon_generations import build_card_name_search_filter
from MyQtApp.ui.CardWidget import ClickableLabel, CardItemWidget, VariantLegendBar, CardZoomOverlay
from MyQtApp.ui.FilterVisualBar import EnergyTypeFilterBar
from MyQtApp.ui.toast import show_toast
from sqlalchemy import func, and_
from MyQtApp.config import SOUNDS_DIR, get_enabled_card_languages, normalize_variant_name
from MyQtApp.i18n import t, language_manager


def _split_inv_card_key(key: str, default_lang: str = "es") -> tuple[str, str | None, str | None]:
    """Descompone 'id_api:idioma:variante' de forma retrocompatible."""
    parts = str(key or "").split(":", 2)
    if len(parts) == 3:
        return parts[0], (parts[1] or default_lang), normalize_variant_name(parts[2])
    if len(parts) == 2:
        return parts[0], (parts[1] or default_lang), None
    return parts[0], None, None


from MyQtApp.ui.card_viewer.widget_pool import CardWidgetPool
from MyQtApp.ui.inventario.collections_mixin import InventarioCollectionsMixin


class GaleriaCartasInventario(InventarioCollectionsMixin, QWidget):
    CARTAS_POR_PAGINA = 30
    pending_qty_changes_changed = pyqtSignal(bool)

    def __init__(self, path_imagenes, nombre_usuario):
        super().__init__()
        self.nombre_usuario = nombre_usuario
        self.path_imagenes = path_imagenes
        self.session = SessionLocal()
        self.labels_por_id = {}
        self.card_widgets_por_key = {}
        self._current_card_size = (120, 170)
        self.cartas_seleccionadas = set()
        self._original_quantities: dict[str, int] = {}
        self._pending_quantities: dict[str, int] = {}
        self.carpeta_activa = None
        self.current_page = 0
        self.total_cartas = 0
        self._active_type = None
        self._active_generation = None
        self._last_cols_per_row = None
        self._view_mode = "grid"  # "grid" | "list"
        self._current_cards_map = {}
        self._card_pool: CardWidgetPool[CardItemWidget] = CardWidgetPool(
            max_pool_size=self.CARTAS_POR_PAGINA + 6
        )

        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(120)
        self._resize_timer.timeout.connect(self._on_resize_reflow)

        self.image_loader = CardImageLoaderManager(max_threads=6, parent=self)
        self.image_loader.image_ready.connect(self._on_async_image_ready)

        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(10, 8, 10, 8)
        self.main_layout.setSpacing(6)

        header_vbox = QVBoxLayout()
        header_vbox.setSpacing(6)

        row1 = QHBoxLayout()
        row1.setSpacing(8)

        self.buscador = QLineEdit()
        self.buscador.setPlaceholderText(t("BuscadorPlaceholder"))
        self.buscador.setProperty("class", "SearchInput")
        self.buscador.setMinimumWidth(140)
        row1.addWidget(self.buscador, stretch=1)

        self.timer_busqueda = QTimer()
        self.timer_busqueda.setSingleShot(True)
        self.timer_busqueda.timeout.connect(self.reset_page_and_actualizar)
        self.buscador.textChanged.connect(self.on_text_changed)

        self.btn_limpiar = QPushButton(t("Limpiar Filtros"))
        self.btn_limpiar.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_limpiar.setProperty("class", "CleanBtn")
        self.btn_limpiar.clicked.connect(self.limpiar_filtros)
        row1.addWidget(self.btn_limpiar)

        self.lbl_valor_total = QLabel(f"{t('Valor Inventario')} {format_price(0.0, 'USD', include_code=True)}")
        self.lbl_valor_total.setProperty("class", "ValorTotalLabel")
        row1.addWidget(self.lbl_valor_total)

        self.btn_sync_precios = QPushButton(t("Precios Real-Time"))
        self.btn_sync_precios.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_sync_precios.setProperty("class", "SyncBtn")
        self.btn_sync_precios.clicked.connect(self.iniciar_sincronizacion_precios)
        row1.addWidget(self.btn_sync_precios)

        self.btn_seleccionar_todo = QPushButton(t("Seleccionar Todo"))
        self.btn_seleccionar_todo.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_seleccionar_todo.setProperty("class", "SyncBtn")
        self.btn_seleccionar_todo.clicked.connect(self.toggle_seleccionar_pagina)
        row1.addWidget(self.btn_seleccionar_todo)

        header_vbox.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(6)

        self.filtros = {}
        campos = {
            "Etapa": "stage",
            "Rule Box": "especial_type",
            "Entrenador": "trainer",
            "Rareza": "rarity",
            "Tag": "tag",
            "Expansión": "set_id",
        }

        for etiqueta, columna in campos.items():
            combo = QComboBox()
            combo.addItem(f"{t(etiqueta)}: {t('Todos')}", None)
            if columna == "tag":
                combo.setToolTip(t("Tag (Etiqueta)"))
            elif columna == "set_id":
                combo.setToolTip(t("Filtrar por expansión de Pokémon TCG"))
            combo.setProperty("class", "FilterCombo")
            combo.currentIndexChanged.connect(self.reset_page_and_actualizar)
            self.filtros[columna] = combo
            row2.addWidget(combo, stretch=1)

        # Filtro de Idioma
        self.combo_idioma = QComboBox()
        self.combo_idioma.setProperty("class", "FilterCombo")
        self._populate_idioma_combo()
        self.combo_idioma.currentIndexChanged.connect(self.reset_page_and_actualizar)
        row2.addWidget(self.combo_idioma, stretch=1)

        header_vbox.addLayout(row2)

        # Barra complementaria de filtros visuales por Energía / Generación Pokémon + Zoom rápido (Etapa 2 / Issue #54)
        self.energy_bar = EnergyTypeFilterBar(self)
        self.energy_bar.type_selected.connect(self._on_energy_pill_selected)
        self.energy_bar.generation_selected.connect(self._on_generation_pill_selected)
        self.energy_bar.zoom_changed.connect(self._on_zoom_changed)
        header_vbox.addWidget(self.energy_bar)

        # Barra dedicada y vistosa de Carpetas de Colección (Issue #12 y #15, sin emojis)
        self.carpetas_bar = QFrame()
        self.carpetas_bar.setObjectName("CarpetasBar")
        self.carpetas_bar.setFixedHeight(42)
        self.carpetas_bar.setStyleSheet("""
            QFrame#CarpetasBar {
                background-color: #ffeef2;
                border: 1.5px solid #f3c8d1;
                border-radius: 10px;
            }
        """)
        carpetas_bar_layout = QHBoxLayout(self.carpetas_bar)
        carpetas_bar_layout.setContentsMargins(10, 3, 10, 3)
        carpetas_bar_layout.setSpacing(8)

        self.lbl_carpetas_titulo = QLabel(t("Colecciones"))
        self.lbl_carpetas_titulo.setStyleSheet(
            "font-size: 12px; font-weight: 700; color: #5a2a3a; border: none; background: transparent;"
        )
        carpetas_bar_layout.addWidget(self.lbl_carpetas_titulo)

        # Contenedor horizontal desplazable de pastillas de colecciones
        self.carpetas_scroll = QScrollArea()
        self.carpetas_scroll.setWidgetResizable(True)
        self.carpetas_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.carpetas_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.carpetas_scroll.setFixedHeight(30)
        self.carpetas_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        self.carpetas_pills_widget = QWidget()
        self.carpetas_pills_widget.setStyleSheet("background: transparent;")
        self.carpetas_pills_layout = QHBoxLayout(self.carpetas_pills_widget)
        self.carpetas_pills_layout.setContentsMargins(0, 0, 0, 0)
        self.carpetas_pills_layout.setSpacing(6)
        self.carpetas_scroll.setWidget(self.carpetas_pills_widget)
        carpetas_bar_layout.addWidget(self.carpetas_scroll, stretch=1)

        # Botón desplegable unificado para interactuar con la colección (Issue #40)
        self.btn_opciones_col = QPushButton(f"{t('Opciones')} ▾")
        self.btn_opciones_col.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_opciones_col.setFixedHeight(28)
        self.btn_opciones_col.setToolTip(t("Opciones para crear, asignar, quitar o eliminar en colecciones"))
        self.btn_opciones_col.setStyleSheet("""
            QPushButton {
                background-color: #f7a8b8;
                color: #ffffff;
                font-weight: 700;
                font-size: 12px;
                border: 1.5px solid #f29ca4;
                border-radius: 9px;
                padding: 2px 14px;
            }
            QPushButton:hover {
                background-color: #f56b7b;
                border-color: #f5475c;
            }
            QPushButton:pressed {
                background-color: #d44854;
            }
        """)
        self.btn_opciones_col.clicked.connect(self._mostrar_menu_opciones_coleccion)
        carpetas_bar_layout.addWidget(self.btn_opciones_col)

        header_vbox.addWidget(self.carpetas_bar)
        self.main_layout.addLayout(header_vbox)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding
        )

        self.container = QWidget()
        self.container.setObjectName("InventarioContainer")
        self.grid = QGridLayout(self.container)
        self.scroll.setWidget(self.container)
        self.main_layout.addWidget(self.scroll, stretch=1)

        # Vista de Lista tipo Excel con columnas ajustables (Issue #58)
        self.list_table = QTableWidget()
        self.list_table.setColumnCount(10)
        self.list_table.setHorizontalHeaderLabels([
            t("#Dex"), t("Nombre"), t("Tipo"), t("Generación"),
            t("Rareza"), t("Variante"), t("Edición"), t("Idioma"),
            t("Copias"), f"{t('Precio')} ({get_active_currency()})"
        ])
        self.list_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.list_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.list_table.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        self.list_table.setAlternatingRowColors(True)
        self.list_table.setShowGrid(True)
        self.list_table.verticalHeader().setVisible(False)
        self.list_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.list_table.horizontalHeader().setStretchLastSection(True)
        self.list_table.setColumnWidth(0, 58)
        self.list_table.setColumnWidth(1, 200)
        self.list_table.setColumnWidth(2, 85)
        self.list_table.setColumnWidth(3, 95)
        self.list_table.setColumnWidth(4, 115)
        self.list_table.setColumnWidth(5, 85)
        self.list_table.setColumnWidth(6, 140)
        self.list_table.setColumnWidth(7, 60)
        self.list_table.setColumnWidth(8, 65)
        self.list_table.setStyleSheet("""
            QTableWidget {
                background-color: #ffffff;
                alternate-background-color: #fff6f8;
                color: #3f2730;
                gridline-color: #f3c8d1;
                border: 1.5px solid #f2b8c3;
                border-radius: 10px;
                font-size: 12px;
                selection-background-color: #fde0e7;
                selection-color: #5a2a3a;
            }
            QHeaderView::section {
                background-color: #ffeef2;
                color: #5a2a3a;
                font-weight: 700;
                font-size: 12px;
                padding: 6px 8px;
                border: none;
                border-right: 1px solid #f2b8c3;
                border-bottom: 1.5px solid #f2b8c3;
            }
        """)
        self.list_table.itemSelectionChanged.connect(self._on_list_selection_changed)
        self.list_table.cellDoubleClicked.connect(self._on_list_double_clicked)
        self.list_table.setVisible(False)
        self.main_layout.addWidget(self.list_table, stretch=1)

        paginacion_layout = QHBoxLayout()
        self.btn_anterior = QPushButton(t("Anterior"))
        self.btn_anterior.setProperty("class", "PaginationBtn")
        self.btn_siguiente = QPushButton(t("Siguiente"))
        self.btn_siguiente.setProperty("class", "PaginationBtn")
        self.lbl_pagina = QLabel("")
        self.lbl_pagina.setProperty("class", "PaginationLabel")
        self.lbl_pagina.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.btn_anterior.clicked.connect(self.pagina_anterior)
        self.btn_siguiente.clicked.connect(self.pagina_siguiente)
        paginacion_layout.addWidget(self.btn_anterior)
        paginacion_layout.addWidget(self.lbl_pagina)
        paginacion_layout.addWidget(self.btn_siguiente)
        self.main_layout.addLayout(paginacion_layout)

        self.sonido_pagina = QSoundEffect()
        self.sonido_pagina.setSource(QUrl.fromLocalFile(os.path.join(SOUNDS_DIR, "paginas.wav")))
        self.sonido_pagina.setVolume(0.5)

        self.cargar_filtros()
        self.actualizar_total_cartas()
        self.actualizar_valor_total()
        self.actualizar_galeria()
        language_manager.language_changed.connect(self.retranslate_ui)
        language_manager.card_languages_changed.connect(self._on_card_languages_changed)

    def _populate_idioma_combo(self):
        prev_lang = self.combo_idioma.currentData() if self.combo_idioma.count() > 0 else None
        visible_langs = set(get_enabled_card_languages())
        try:
            owned_langs = (
                self.session.query(UsuarioCarta.idioma)
                .filter(UsuarioCarta.usuario_nombre == self.nombre_usuario)
                .distinct()
                .all()
            )
            for (lg,) in owned_langs:
                if lg:
                    visible_langs.add(str(lg).strip().lower())
        except Exception:
            pass

        all_options = [
            ("Español", "es"),
            ("English", "en"),
            ("日本語", "ja"),
            ("Français", "fr"),
            ("Português", "pt"),
            ("简体中文", "zh-cn"),
            ("繁體中文", "zh"),
        ]
        self.combo_idioma.blockSignals(True)
        self.combo_idioma.clear()
        self.combo_idioma.addItem(f"{t('Idioma')}: {t('Todos')}", None)
        for label, code in all_options:
            if code in visible_langs:
                self.combo_idioma.addItem(label, code)
        if prev_lang:
            idx = self.combo_idioma.findData(prev_lang)
            self.combo_idioma.setCurrentIndex(idx if idx >= 0 else 0)
        else:
            self.combo_idioma.setCurrentIndex(0)
        self.combo_idioma.blockSignals(False)

    def _on_card_languages_changed(self, _enabled_optional=None):
        self._populate_idioma_combo()


    # ✅ SQLAlchemy: cargar combos
    def cargar_filtros(self):
        curr_lang = language_manager.current_language
        for columna, combo in self.filtros.items():
            prev_val = self._get_filter_value(combo)
            if columna == "set_id":
                populate_expansion_combo(
                    combo,
                    f"{t('Expansión')}: {t('Todos')}",
                    curr_lang,
                    selected_key=prev_val,
                )
                continue
            combo.blockSignals(True)
            while combo.count() > 1:
                combo.removeItem(1)
            valores = (
                []
                if columna == "tag"
                else (
                    self.session.query(getattr(Cartas, columna))
                    .filter(getattr(Cartas, columna).isnot(None))
                    .distinct()
                    .all()
                )
            )
            for raw_val in sort_filter_values(columna, valores):
                display_txt = format_filter_option_label(columna, raw_val, curr_lang)
                combo.addItem(display_txt, raw_val)
            if prev_val:
                idx = combo.findData(prev_val)
                if idx < 0:
                    idx = combo.findText(prev_val, Qt.MatchFlag.MatchFixedString)
                combo.setCurrentIndex(idx if idx >= 0 else 0)
            combo.blockSignals(False)

        self.cargar_categorias_combo()



    def limpiar_filtros(self):
        self.buscador.blockSignals(True)
        self.buscador.clear()
        self.buscador.blockSignals(False)

        for combo in self.filtros.values():
            combo.blockSignals(True)
            combo.setCurrentIndex(0)
            combo.blockSignals(False)

        self._active_type = None
        self._active_generation = None
        if hasattr(self, "energy_bar"):
            self.energy_bar.reset_filters()

        if hasattr(self, 'combo_idioma'):
            self.combo_idioma.blockSignals(True)
            self.combo_idioma.setCurrentIndex(0)
            self.combo_idioma.blockSignals(False)

        self.carpeta_activa = None
        self.cargar_categorias_combo()

        self.reset_page_and_actualizar()

    def on_text_changed(self):
        self.timer_busqueda.start(300)

    def reset_page_and_actualizar(self):
        self.current_page = 0
        self.actualizar_total_cartas()
        self.actualizar_valor_total()
        self.actualizar_con_transicion()

    def _get_filter_value(self, combo):
        if combo.currentIndex() <= 0:
            return None
        data = combo.currentData()
        if data is not None:
            return str(data).strip() or None
        return combo.currentText().strip() or None

    # ✅ SQLAlchemy conteo
    def actualizar_total_cartas(self):
        q = self.session.query(func.count(UsuarioCarta.id)).join(
            Cartas,
            and_(
                Cartas.id_api == UsuarioCarta.carta_id,
                func.coalesce(Cartas.idioma, "es") == func.coalesce(UsuarioCarta.idioma, "es"),
            ),
        ).filter(
            UsuarioCarta.usuario_nombre == self.nombre_usuario
        )

        selected_lang = self.combo_idioma.currentData()
        if selected_lang:
            q = q.filter(Cartas.idioma == selected_lang)

        if self.carpeta_activa:
            q = q.filter(UsuarioCarta.categoria == self.carpeta_activa)

        texto = self.buscador.text().lower().strip()
        if texto:
            q = q.filter(build_card_name_search_filter(texto, Cartas))

        for columna, combo in self.filtros.items():
            if val := self._get_filter_value(combo):
                col_expr = getattr(Cartas, columna)
                if columna == "tag":
                    q = apply_tag_filter(q, col_expr, val)
                elif columna == "set_id":
                    q = apply_expansion_filter(q, val)
                else:
                    q = q.filter(col_expr == val)

        if getattr(self, "_active_type", None):
            q = q.filter(Cartas.type == self._active_type)

        if getattr(self, "_active_generation", None):
            q = q.filter(Cartas.generacion.ilike(f"%{self._active_generation}%"))

        self.total_cartas = q.scalar()

    def _compute_cols_per_row(self, card_w: int) -> int:
        h_spacing = self.grid.horizontalSpacing()
        if h_spacing < 0:
            h_spacing = 8
        vw = self.scroll.viewport().width() if hasattr(self, "scroll") and self.scroll.viewport() else 0
        if vw <= 100:
            return max(1, 760 // (card_w + h_spacing))
        margins = self.grid.contentsMargins()
        usable_w = max(0, vw - margins.left() - margins.right() - 20)
        return max(1, (usable_w + h_spacing) // (card_w + h_spacing))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_resize_timer"):
            self._resize_timer.start(120)

    def _on_resize_reflow(self):
        if self._view_mode != "grid":
            return
        w, _h = self._current_card_size
        new_cols = self._compute_cols_per_row(w)
        if new_cols != getattr(self, "_last_cols_per_row", None):
            self.actualizar_galeria()

    def actualizar_con_transicion(self):
        self.actualizar_galeria()
        self.container.update()
        self.scroll.viewport().update()

    def _on_widget_variant_changed(self, card_widget: CardItemWidget, cid: str, nueva_v: str):
        old_v = getattr(card_widget, "_inv_old_variante", card_widget.variante)
        old_ck = card_widget.card_key
        card_lang = card_widget.idioma
        self.cambiar_variante_carta(
            cid, nueva_v, idioma=card_lang, old_variante=old_v, old_card_key=old_ck
        )

    # ✅ SQLAlchemy mostrar cartas
    def actualizar_galeria(self):
        self.container.setUpdatesEnabled(False)
        try:
            # Reciclar widgets de la cuadrícula sin destruir/recrear ~330 sub-widgets Qt
            self._card_pool.begin_batch(self.grid)

            texto = self.buscador.text().lower().strip()

            # Obtener dimensiones de carta según zoom flexible guardado
            from MyQtApp.config import load_settings, get_card_zoom_pct, zoom_pct_to_card_size
            settings = load_settings()
            zoom_pct = get_card_zoom_pct(settings)
            size = zoom_pct_to_card_size(zoom_pct)
            cols_per_row = self._compute_cols_per_row(size[0])
            self._last_cols_per_row = cols_per_row
            self._current_card_size = size
            self._current_zoom_pct = zoom_pct
            if hasattr(self, "energy_bar"):
                self.energy_bar.set_active_zoom(zoom_pct)

            self.session.expire_all()
            q = self.session.query(Cartas, UsuarioCarta.variante, UsuarioCarta.cantidad).join(
                UsuarioCarta,
                and_(
                    Cartas.id_api == UsuarioCarta.carta_id,
                    func.coalesce(Cartas.idioma, 'es') == func.coalesce(UsuarioCarta.idioma, 'es')
                )
            ).filter(
                UsuarioCarta.usuario_nombre == self.nombre_usuario
            )

            selected_lang = self.combo_idioma.currentData()
            if selected_lang:
                q = q.filter(Cartas.idioma == selected_lang)

            if self.carpeta_activa:
                q = q.filter(UsuarioCarta.categoria == self.carpeta_activa)

            if texto:
                q = q.filter(build_card_name_search_filter(texto, Cartas))

            for columna, combo in self.filtros.items():
                if val := self._get_filter_value(combo):
                    col_expr = getattr(Cartas, columna)
                    if columna == "tag":
                        q = apply_tag_filter(q, col_expr, val)
                    elif columna == "set_id":
                        q = apply_expansion_filter(q, val)
                    else:
                        q = q.filter(col_expr == val)

            if getattr(self, "_active_type", None):
                q = q.filter(Cartas.type == self._active_type)

            if getattr(self, "_active_generation", None):
                q = q.filter(Cartas.generacion.ilike(f"%{self._active_generation}%"))

            # Issue #55: Ordenar por número de Pokédex cuando hay filtro de Generación o Energía/Tipo
            has_gen_filter = bool(getattr(self, "_active_generation", None))
            has_type_filter = bool(getattr(self, "_active_type", None))
            if has_gen_filter or has_type_filter:
                q = q.order_by(
                    Cartas.pokedex_id.is_(None),
                    Cartas.pokedex_id.asc(),
                    Cartas.nombre.asc(),
                )

            q = q.limit(self.CARTAS_POR_PAGINA).offset(self.current_page * self.CARTAS_POR_PAGINA)
            cartas_tuples = q.all()

            self._current_cards_map.clear()
            for c, v_db, _qty in cartas_tuples:
                c_lang = c.idioma or language_manager.current_language
                v_norm = normalize_variant_name(v_db or "Normal")
                self._current_cards_map[f"{c.id_api}:{c_lang}:{v_norm}"] = c

            if self._view_mode == "list":
                self._card_pool.end_batch()
                self._populate_list_table(cartas_tuples)
                total_pages = max(1, (self.total_cartas + self.CARTAS_POR_PAGINA - 1) // self.CARTAS_POR_PAGINA)
                self.lbl_pagina.setText(f"{t('Página')} {self.current_page + 1} {t('de')} {total_pages}")
                self.btn_anterior.setEnabled(self.current_page > 0)
                self.btn_siguiente.setEnabled(self.current_page < total_pages - 1)
                return

            row, col = 0, 0
            self.labels_por_id.clear()
            self.card_widgets_por_key.clear()

            for carta, variante_db, cantidad_db in cartas_tuples:
                nombre = carta.nombre
                id_api = carta.id_api
                card_lang = carta.idioma or language_manager.current_language
                variante = normalize_variant_name(variante_db or "Normal")
                card_key = f"{id_api}:{card_lang}:{variante}"
                nombre_archivo = nombre.lower().replace(" ", "_")
                needs_download = not has_exact_lang_image(id_api, nombre, card_lang, variante=variante)

                # 1. Intentar cargar versión .webp exacta por idioma y variante de la carta
                pixmap = get_webp_pixmap(
                    id_api, nombre, card_lang, size=size, allow_lang_fallback=False, variante=variante
                )
                if not pixmap:
                    needs_download = True
                    if card_lang in ("en", "es", "fr", "pt"):
                        pixmap = get_webp_pixmap(
                            id_api, nombre, card_lang, size=size, allow_lang_fallback=True, variante=variante
                        )
                        if not pixmap:
                            pixmap = get_pixmap_from_zip(nombre_archivo, size=size, id_api=id_api)
                        if not pixmap:
                            ruta_alt = os.path.join(self.path_imagenes, f"{nombre_archivo}_{id_api}.webp")
                            if os.path.exists(ruta_alt):
                                pixmap = QPixmap(ruta_alt).scaled(size[0], size[1], Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)

                if not pixmap or pixmap.isNull():
                    pixmap = get_card_placeholder_pixmap(size, nombre)
                    needs_download = True

                owned_qty = max(1, int(cantidad_db or 1))
                self._original_quantities[card_key] = owned_qty
                is_modified = card_key in self._pending_quantities
                effective_qty = self._pending_quantities.get(card_key, owned_qty)

                def _make_inv_card(
                    _c=carta, _p=pixmap, _s=size, _v=variante, _q=effective_qty, _k=card_key
                ):
                    w = CardItemWidget(
                        _c,
                        _p,
                        _s,
                        variante=_v,
                        owned_qty=_q,
                        card_key=_k,
                        interactive_variant=True,
                        parent=self.container,
                    )
                    w.image_label.clicked.connect(self.seleccionar_carta)
                    w.copy_qty_changed.connect(self._on_card_copy_qty_changed)
                    w.variant_badge.variant_changed.connect(
                        lambda cid, nueva_v, _w=w: self._on_widget_variant_changed(_w, cid, nueva_v)
                    )
                    return w

                card_widget, reused = self._card_pool.acquire(_make_inv_card)
                if reused:
                    card_widget.rebind(
                        carta,
                        pixmap,
                        size,
                        variante=variante,
                        owned_qty=effective_qty,
                        card_key=card_key,
                        interactive_variant=True,
                    )
                else:
                    card_widget.image_label.card_key = card_key
                card_widget._inv_old_variante = variante

                if is_modified:
                    card_widget.update_owned_badge(effective_qty, modified=True)

                if card_key in self.cartas_seleccionadas:
                    card_widget.image_label.setStyleSheet("border: 2.5px solid #00cccc; border-radius: 6px; background-color: rgba(0, 255, 200, 0.25);")
                    card_widget.set_selection_stepper(True, effective_qty, min_qty=0)
                else:
                    card_widget.image_label.setStyleSheet("border: none; background-color: transparent;")
                    card_widget.set_selection_stepper(False, effective_qty, min_qty=0)

                self.labels_por_id.setdefault(card_key, []).append(card_widget.image_label)
                self.card_widgets_por_key.setdefault(card_key, []).append(card_widget)
                card_widget.show()
                self.grid.addWidget(card_widget, row, col)

                if needs_download:
                    self.image_loader.request_image(
                        card_key,
                        id_api,
                        nombre,
                        idioma=card_lang,
                        set_id=getattr(carta, "set_id", None),
                        number=getattr(carta, "number", None),
                        variante=variante,
                    )

                col += 1
                if col == cols_per_row:
                    col = 0
                    row += 1

            self._card_pool.end_batch()

            total_pages = max(1, (self.total_cartas + self.CARTAS_POR_PAGINA - 1) // self.CARTAS_POR_PAGINA)
            self.lbl_pagina.setText(f"{t('Página')} {self.current_page + 1} {t('de')} {total_pages}")
            self.btn_anterior.setEnabled(self.current_page > 0)
            self.btn_siguiente.setEnabled(self.current_page < total_pages - 1)
        finally:
            self.container.setUpdatesEnabled(True)

    def _on_energy_pill_selected(self, type_val):
        """Aplica el filtro rápido por Tipo de Energía (Issue #65)."""
        self._active_type = type_val or None
        self.reset_page_and_actualizar()

    def _on_generation_pill_selected(self, gen_val):
        """Aplica el filtro rápido por Generación Pokémon (Issue #54)."""
        self._active_generation = gen_val or None
        self.reset_page_and_actualizar()

    def set_view_mode(self, mode: str):
        """Alterna entre vista de cuadrícula con imágenes ('grid') y vista de tabla ('list') (Issue #58)."""
        if mode not in ("grid", "list") or self._view_mode == mode:
            return
        self._view_mode = mode
        is_list = mode == "list"
        self.scroll.setVisible(not is_list)
        self.list_table.setVisible(is_list)
        self.actualizar_galeria()

    def _populate_list_table(self, cartas_tuples):
        self.list_table.blockSignals(True)
        self.list_table.setHorizontalHeaderItem(
            9, QTableWidgetItem(f"{t('Precio')} ({get_active_currency()})")
        )
        self.list_table.setRowCount(len(cartas_tuples))
        for r_idx, (carta, variante_db, cantidad_db) in enumerate(cartas_tuples):
            card_lang = carta.idioma or language_manager.current_language
            variante = normalize_variant_name(variante_db or "Normal")
            card_key = f"{carta.id_api}:{card_lang}:{variante}"
            owned_qty = max(1, int(cantidad_db or 1))
            self._original_quantities[card_key] = owned_qty
            effective_qty = self._pending_quantities.get(card_key, owned_qty)

            dex_txt = f"#{carta.pokedex_id:04d}" if getattr(carta, "pokedex_id", None) else "-"
            price_val = format_price(float(carta.price), "USD", include_code=False) if carta.price else "-"
            vals = [
                dex_txt,
                carta.nombre or "",
                carta.type or "-",
                getattr(carta, "generacion", None) or "-",
                carta.rarity or "-",
                variante,
                carta.edition or carta.set_name or "-",
                (card_lang or "").upper(),
                "",
                price_val,
            ]
            for c_idx, txt in enumerate(vals):
                if c_idx == 8:
                    continue
                item = QTableWidgetItem(txt)
                if c_idx == 0:
                    item.setData(Qt.ItemDataRole.UserRole, card_key)
                if c_idx in (0, 7, 9):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.list_table.setItem(r_idx, c_idx, item)

            spin = QSpinBox(self.list_table)
            spin.setRange(0, 99)
            spin.setValue(effective_qty)
            spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
            spin.valueChanged.connect(lambda val, ck=card_key: self._on_card_copy_qty_changed(ck, val))
            self.list_table.setCellWidget(r_idx, 8, spin)

            if card_key in self.cartas_seleccionadas:
                self.list_table.selectRow(r_idx)
        self.list_table.blockSignals(False)

    def _on_list_selection_changed(self):
        page_keys = {
            self.list_table.item(r, 0).data(Qt.ItemDataRole.UserRole)
            for r in range(self.list_table.rowCount())
            if self.list_table.item(r, 0)
        }
        selected_rows = {idx.row() for idx in self.list_table.selectedIndexes()}
        selected_page_keys = {
            self.list_table.item(r, 0).data(Qt.ItemDataRole.UserRole)
            for r in selected_rows
            if self.list_table.item(r, 0)
        }
        self.cartas_seleccionadas -= page_keys
        self.cartas_seleccionadas |= selected_page_keys

    def _on_list_double_clicked(self, row: int, _col: int):
        item = self.list_table.item(row, 0)
        if not item:
            return
        card_key = item.data(Qt.ItemDataRole.UserRole)
        carta = self._current_cards_map.get(card_key)
        win = self.window()
        if not carta or not win:
            return
        c_lang = carta.idioma or language_manager.current_language
        var_item = self.list_table.item(row, 5)
        var_txt = var_item.text() if var_item else None
        pix = get_webp_pixmap(
            carta.id_api, carta.nombre, c_lang, size=(360, 500), allow_lang_fallback=True, variante=var_txt
        )
        if not pix or pix.isNull():
            pix = get_card_placeholder_pixmap((360, 500), carta.nombre)
        vp = self.list_table.viewport()
        cell_rect = self.list_table.visualRect(self.list_table.model().index(row, max(0, _col)))
        if cell_rect.isValid():
            origin_rect = QRect(vp.mapToGlobal(cell_rect.topLeft()), cell_rect.size())
        else:
            center_pt = vp.mapToGlobal(vp.rect().center())
            origin_rect = QRect(center_pt.x() - 60, center_pt.y() - 85, 120, 170)
        overlay = CardZoomOverlay(win)
        overlay.show_zoom(
            pix,
            origin_rect,
            id_api=carta.id_api,
            nombre_archivo=carta.nombre.lower().replace(" ", "_"),
            set_id=getattr(carta, "set_id", None),
            number=getattr(carta, "number", None),
            idioma=c_lang,
            rarity=getattr(carta, "rarity", None),
            especial_type=getattr(carta, "especial_type", None),
            variante=var_txt,
            tag=getattr(carta, "tag", None),
            stage=getattr(carta, "stage", None),
            trainer=getattr(carta, "trainer", None),
        )

    def _on_zoom_changed(self, zoom_pct: int):
        """Aplica inmediatamente la escala flexible seleccionada (- / +) y la guarda."""
        from MyQtApp.config import load_settings, save_settings, clamp_card_zoom_pct
        settings = load_settings()
        settings["vista_zoom_pct"] = clamp_card_zoom_pct(zoom_pct)
        save_settings(settings)
        self.actualizar_galeria()

    def _on_async_image_ready(self, card_key: str, local_path: str):
        widgets = self.card_widgets_por_key.get(card_key)
        if not widgets or not os.path.exists(local_path):
            return
        pix = QPixmap(local_path)
        if pix.isNull():
            return
        w, h = self._current_card_size
        scaled = pix.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        for cw in list(widgets):
            try:
                cw.set_card_pixmap(scaled)
            except RuntimeError:
                pass

    def cambiar_variante_carta(self, id_api, nueva_variante, idioma=None, old_variante=None, old_card_key=None):
        nueva_norm = normalize_variant_name(nueva_variante)
        old_norm = normalize_variant_name(old_variante) if old_variante else None
        try:
            q = self.session.query(UsuarioCarta).filter(
                UsuarioCarta.usuario_nombre == self.nombre_usuario,
                UsuarioCarta.carta_id == id_api,
            )
            if idioma:
                q = q.filter(func.coalesce(UsuarioCarta.idioma, "es") == idioma)
            if old_norm:
                q = q.filter(func.coalesce(UsuarioCarta.variante, "Normal") == old_norm)
            rel = q.first()
            if rel:
                target_q = self.session.query(UsuarioCarta).filter(
                    UsuarioCarta.usuario_nombre == self.nombre_usuario,
                    UsuarioCarta.carta_id == id_api,
                    func.coalesce(UsuarioCarta.idioma, "es") == (rel.idioma or idioma or "es"),
                    func.coalesce(UsuarioCarta.variante, "Normal") == nueva_norm,
                    UsuarioCarta.id != rel.id,
                )
                existing_target = target_q.first()
                if existing_target:
                    existing_target.cantidad = max(1, int(existing_target.cantidad or 1)) + max(1, int(rel.cantidad or 1))
                    self.session.delete(rel)
                else:
                    rel.variante = nueva_norm
                self.session.commit()
                if old_card_key:
                    self._pending_quantities.pop(old_card_key, None)
                    self.cartas_seleccionadas.discard(old_card_key)
                self.actualizar_total_cartas()
                self.actualizar_galeria()
                show_toast(f"Variante actualizada: {nueva_norm}", "info")

        except Exception as e:
            self.session.rollback()
            print(f"Error cambiando variante en BD: {e}")

    def retranslate_ui(self):
        self.buscador.setPlaceholderText(t("Buscar carta por nombre..."))
        if hasattr(self, 'btn_limpiar'):
            self.btn_limpiar.setText(t("Limpiar Filtros"))
        self.btn_sync_precios.setText(t("Precios Real-Time"))
        if hasattr(self, 'btn_seleccionar_todo'):
            self.btn_seleccionar_todo.setText(t("Seleccionar Todo"))
        self.btn_anterior.setText(t("Anterior"))
        self.btn_siguiente.setText(t("Siguiente"))
        total_pages = max(1, (self.total_cartas + self.CARTAS_POR_PAGINA - 1) // self.CARTAS_POR_PAGINA)
        self.lbl_pagina.setText(f"{t('Página')} {self.current_page + 1} {t('de')} {total_pages}")
        self.actualizar_valor_total()

        curr_lang = language_manager.current_language
        campos_labels = [
            ("Etapa", "stage"),
            ("Rule Box", "especial_type"),
            ("Entrenador", "trainer"),
            ("Rareza", "rarity"),
            ("Tag", "tag"),
            ("Expansión", "set_id"),
        ]
        for etiqueta, columna in campos_labels:
            if columna in self.filtros:
                cb = self.filtros[columna]
                selected_data = self._get_filter_value(cb)
                if columna == "set_id":
                    cb.setToolTip(t("Filtrar por expansión de Pokémon TCG"))
                    populate_expansion_combo(
                        cb,
                        f"{t('Expansión')}: {t('Todos')}",
                        curr_lang,
                        selected_key=selected_data,
                    )
                    continue
                cb.blockSignals(True)
                if columna == "tag":
                    cb.setToolTip(t("Tag (Etiqueta)"))
                if cb.count() > 0:
                    cb.setItemText(0, f"{t(etiqueta)}: {t('Todos')}")
                for i in range(1, cb.count()):
                    raw_val = cb.itemData(i)
                    if raw_val is not None:
                        cb.setItemText(i, format_filter_option_label(columna, raw_val, curr_lang))
                if selected_data is not None:
                    idx = cb.findData(selected_data)
                    if idx < 0:
                        idx = cb.findText(selected_data, Qt.MatchFlag.MatchFixedString)
                    cb.setCurrentIndex(idx if idx >= 0 else 0)
                cb.blockSignals(False)

        if hasattr(self, "combo_idioma") and self.combo_idioma.count() > 0:
            self.combo_idioma.setItemText(0, f"{t('Idioma')}: {t('Todos')}")
        if hasattr(self, "list_table"):
            self.list_table.setHorizontalHeaderItem(
                9, QTableWidgetItem(f"{t('Precio')} ({get_active_currency()})")
            )

    def pagina_anterior(self):
        if self.current_page > 0:
            self.current_page -= 1
            self.actualizar_con_transicion()
            from MyQtApp.config import load_settings
            settings = load_settings()
            vol = (settings.get("volumen_sonido", 80) / 100.0) * 0.5
            self.sonido_pagina.setVolume(vol)
            self.sonido_pagina.play()

    def pagina_siguiente(self):
        total = max(1, (self.total_cartas + self.CARTAS_POR_PAGINA - 1) // self.CARTAS_POR_PAGINA)
        if self.current_page < total - 1:
            self.current_page += 1
            self.actualizar_con_transicion()
            from MyQtApp.config import load_settings
            settings = load_settings()
            vol = (settings.get("volumen_sonido", 80) / 100.0) * 0.5
            self.sonido_pagina.setVolume(vol)
            self.sonido_pagina.play()

    def _sync_steppers_for_key(self, card_key: str):
        is_sel = card_key in self.cartas_seleccionadas
        orig = self._original_quantities.get(card_key, 1)
        qty = self._pending_quantities.get(card_key, orig)
        is_modified = card_key in self._pending_quantities
        for cw in self.card_widgets_por_key.get(card_key, []):
            try:
                cw.set_selection_stepper(is_sel, qty, min_qty=0)
                cw.update_owned_badge(qty, modified=is_modified)
            except RuntimeError:
                pass

    def _on_card_copy_qty_changed(self, card_key: str, qty: int):
        qty_clean = max(0, min(99, int(qty)))
        orig = self._original_quantities.get(card_key, 1)
        if qty_clean == orig:
            self._pending_quantities.pop(card_key, None)
        else:
            self._pending_quantities[card_key] = qty_clean

        is_modified = card_key in self._pending_quantities
        is_sel = card_key in self.cartas_seleccionadas
        for cw in self.card_widgets_por_key.get(card_key, []):
            try:
                cw.set_selection_stepper(is_sel, qty_clean, min_qty=0)
                cw.update_owned_badge(qty_clean, modified=is_modified)
            except RuntimeError:
                pass

        if self._view_mode == "list" and hasattr(self, "list_table"):
            for r in range(self.list_table.rowCount()):
                it = self.list_table.item(r, 0)
                spin = self.list_table.cellWidget(r, 8)
                if it and spin is not None and it.data(Qt.ItemDataRole.UserRole) == card_key:
                    if spin.value() != qty_clean:
                        spin.blockSignals(True)
                        spin.setValue(qty_clean)
                        spin.blockSignals(False)

        self.pending_qty_changes_changed.emit(bool(self._pending_quantities))

    def has_pending_quantity_changes(self) -> bool:
        return bool(self._pending_quantities)

    def clear_pending_quantities(self, keys=None):
        if keys is None:
            self._pending_quantities.clear()
        else:
            for k in keys:
                self._pending_quantities.pop(k, None)
        self.pending_qty_changes_changed.emit(bool(self._pending_quantities))

    def guardar_cambios_cantidad(self) -> tuple[int, int]:
        """Guarda en BD las cantidades modificadas en la colección (elimina si cantidad == 0)."""
        if not self._pending_quantities:
            return 0, 0

        cambios = []
        zero_count = 0
        for card_key, new_qty in self._pending_quantities.items():
            id_api, lang, var_name = _split_inv_card_key(card_key, language_manager.current_language)
            if int(new_qty) <= 0:
                zero_count += 1
            cambios.append({
                "id_api": id_api,
                "idioma": lang or language_manager.current_language,
                "variante": var_name,
                "cantidad": max(0, int(new_qty)),
            })

        if zero_count > 0:
            resp = QMessageBox.question(
                self,
                t("Confirmar cambios"),
                f"{zero_count} carta(s) tienen cantidad 0 y serán eliminadas de tu colección.\n\n¿Deseas guardar los cambios?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if resp != QMessageBox.StandardButton.Yes:
                return 0, 0

        from MyQtApp.app.db_services import actualizar_cantidades_usuario
        actualizadas, eliminadas = actualizar_cantidades_usuario(self.nombre_usuario, cambios)
        self.session.expire_all()
        self._pending_quantities.clear()
        if eliminadas:
            self.cartas_seleccionadas.clear()
        self.pending_qty_changes_changed.emit(False)
        self.actualizar_total_cartas()
        self.actualizar_valor_total()
        self.actualizar_galeria()

        if actualizadas or eliminadas:
            parts = []
            if actualizadas:
                parts.append(f"{actualizadas} actualizada(s)")
            if eliminadas:
                parts.append(f"{eliminadas} eliminada(s)")
            show_toast(f"Cantidades guardadas: {', '.join(parts)}", "info")
        return actualizadas, eliminadas

    def seleccionar_carta(self, label_obj, id_carta):
        card_key = getattr(label_obj, 'card_key', None) or id_carta

        if card_key in self.cartas_seleccionadas:
            self.cartas_seleccionadas.remove(card_key)
            style = "border: none; background-color: transparent;"
        else:
            self.cartas_seleccionadas.add(card_key)
            style = "border: 2.5px solid #00cccc; border-radius: 6px; background-color: rgba(0, 255, 200, 0.25);"

        labels = self.labels_por_id.get(card_key, [])
        if isinstance(labels, list):
            if label_obj and label_obj not in labels:
                labels.append(label_obj)
            for lbl in labels:
                lbl.setStyleSheet(style)
        elif label_obj:
            label_obj.setStyleSheet(style)

        self._sync_steppers_for_key(card_key)

    def toggle_seleccionar_pagina(self):
        """Selecciona o deselecciona todas las cartas visibles en la página actual (Issue #49)."""
        if self._view_mode == "list":
            page_keys = {
                self.list_table.item(r, 0).data(Qt.ItemDataRole.UserRole)
                for r in range(self.list_table.rowCount())
                if self.list_table.item(r, 0)
            }
            if not page_keys:
                return
            all_selected = page_keys.issubset(self.cartas_seleccionadas)
            self.list_table.blockSignals(True)
            if all_selected:
                self.cartas_seleccionadas -= page_keys
                self.list_table.clearSelection()
            else:
                self.cartas_seleccionadas |= page_keys
                self.list_table.selectAll()
            self.list_table.blockSignals(False)
            return

        if not self.labels_por_id:
            return
        page_keys = set(self.labels_por_id.keys())
        all_selected = page_keys.issubset(self.cartas_seleccionadas)

        if all_selected:
            # Deseleccionar todas las cartas de esta página
            for key in page_keys:
                self.cartas_seleccionadas.discard(key)
                labels = self.labels_por_id.get(key, [])
                if isinstance(labels, list):
                    for lbl in labels:
                        lbl.setStyleSheet("border: none; background-color: transparent;")
                elif labels:
                    labels.setStyleSheet("border: none; background-color: transparent;")
                self._sync_steppers_for_key(key)
        else:
            # Seleccionar todas las cartas de esta página
            for key in page_keys:
                self.cartas_seleccionadas.add(key)
                labels = self.labels_por_id.get(key, [])
                if isinstance(labels, list):
                    for lbl in labels:
                        lbl.setStyleSheet("border: 2.5px solid #00cccc; border-radius: 6px; background-color: rgba(0, 255, 200, 0.25);")
                elif labels:
                    labels.setStyleSheet("border: 2.5px solid #00cccc; border-radius: 6px; background-color: rgba(0, 255, 200, 0.25);")
                self._sync_steppers_for_key(key)

    def get_cartas_seleccionadas(self):
        if not self.cartas_seleccionadas:
            return []

        resultado = []
        for key in self.cartas_seleccionadas:
            id_api, lang, var_name = _split_inv_card_key(key, language_manager.current_language)
            eff_lang = lang or language_manager.current_language

            c = self.session.query(Cartas.id_api, Cartas.nombre, Cartas.idioma)\
                .filter(Cartas.id_api == id_api, Cartas.idioma == eff_lang).first()
            if not c:
                c = self.session.query(Cartas.id_api, Cartas.nombre, Cartas.idioma)\
                    .filter(Cartas.id_api == id_api).first()

            if c:
                rq = self.session.query(UsuarioCarta.cantidad, UsuarioCarta.variante).filter(
                    UsuarioCarta.usuario_nombre == self.nombre_usuario,
                    UsuarioCarta.carta_id == c[0],
                    func.coalesce(UsuarioCarta.idioma, "es") == (c[2] or "es"),
                )
                if var_name:
                    rq = rq.filter(func.coalesce(UsuarioCarta.variante, "Normal") == var_name)
                rel = rq.first()
                qty = max(1, int(rel[0] or 1)) if rel else 1
                eff_var = normalize_variant_name((rel[1] if rel else var_name) or "Normal")
                resultado.append({
                    "id_api": c[0],
                    "nombre": c[1],
                    "idioma": c[2],
                    "variante": eff_var,
                    "cantidad": qty,
                })

        return resultado

    def limpiar_seleccion(self):
        self.cartas_seleccionadas.clear()
        if hasattr(self, "list_table"):
            self.list_table.blockSignals(True)
            self.list_table.clearSelection()
            self.list_table.blockSignals(False)
        for key, labels in self.labels_por_id.items():
            if isinstance(labels, list):
                for lbl in labels:
                    lbl.setStyleSheet("border: none; background-color: transparent;")
            elif labels:
                labels.setStyleSheet("border: none; background-color: transparent;")
            self._sync_steppers_for_key(key)

    def iniciar_sincronizacion_precios(self):
        from MyQtApp.app.price_updater import PriceUpdaterThread

        cartas_usuario = self.session.query(UsuarioCarta.carta_id, UsuarioCarta.idioma).filter(
            UsuarioCarta.usuario_nombre == self.nombre_usuario
        ).all()

        id_list = [(c[0], c[1] or "en") for c in cartas_usuario if c[0]]
        if not id_list:
            return

        self.btn_sync_precios.setEnabled(False)
        self.btn_sync_precios.setText("Conectando...")

        self.price_thread = PriceUpdaterThread(id_list, parent=self)
        self.price_thread.progress.connect(self.on_precio_progreso)
        self.price_thread.finished.connect(self.on_precio_finalizado)
        self.price_thread.start()

    def on_precio_progreso(self, actual, total):
        self.btn_sync_precios.setText(f"Cargando ({actual}/{total})...")

    def on_precio_finalizado(self, actualizadas):
        self.session.expire_all()
        self.btn_sync_precios.setEnabled(True)
        self.btn_sync_precios.setText(t("Precios Real-Time"))
        self.actualizar_valor_total()
        self.actualizar_galeria()

    def actualizar_valor_total(self):
        """Calcula el valor acumulado de la colección actualmente seleccionada ('Todas' o una sub-colección) (Issue #37)."""
        q = (
            self.session.query(func.sum(Cartas.price * func.coalesce(UsuarioCarta.cantidad, 1)))
            .join(
                UsuarioCarta,
                and_(
                    Cartas.id_api == UsuarioCarta.carta_id,
                    func.coalesce(Cartas.idioma, 'es') == func.coalesce(UsuarioCarta.idioma, 'es'),
                ),
            )
            .filter(
                UsuarioCarta.usuario_nombre == self.nombre_usuario,
                Cartas.price > 0,
            )
        )
        if self.carpeta_activa:
            q = q.filter(UsuarioCarta.categoria == self.carpeta_activa)

        res = q.scalar()
        total_val = float(res) if res else 0.0
        formatted_total = format_price(total_val, "USD", include_code=True)
        if self.carpeta_activa:
            self.lbl_valor_total.setText(f"{t('Valor')} ({self.carpeta_activa}): {formatted_total}")
        else:
            self.lbl_valor_total.setText(f"{t('Valor Colección')} ({t('Todas')}): {formatted_total}")
