from PyQt6.QtWidgets import (
    QWidget, QLabel, QVBoxLayout, QScrollArea, QGridLayout,
    QHBoxLayout, QLineEdit, QComboBox, QPushButton, QGraphicsOpacityEffect,
    QSizePolicy, QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
    QSpinBox
)
from PyQt6.QtGui import QPixmap
from PyQt6.QtCore import Qt, pyqtSignal, QTimer, QPropertyAnimation, QUrl, QEasingCurve, QRect, QPoint
from PyQt6.QtMultimedia import QSoundEffect
import os

from MyQtApp.app.getImgs import (
    get_pixmap_from_zip, get_webp_pixmap, get_card_placeholder_pixmap,
    has_exact_lang_image, CardImageLoaderManager, tcgdex_to_pokemontcg_id,
    TCGDEX_TO_PTCG_SET_MAP,
)
from MyQtApp.app.filtro import (
    sort_filter_values, format_filter_option_label, apply_tag_filter,
    apply_expansion_filter, populate_expansion_combo,
)
from MyQtApp.app.price_updater import format_price, get_active_currency
from MyQtApp.app.pokemon_generations import build_card_name_search_filter
from MyQtApp.ui.CardWidget import ClickableLabel, CardItemWidget, VariantLegendBar, CardZoomOverlay
from MyQtApp.ui.card_viewer.widget_pool import CardWidgetPool
from MyQtApp.ui.FilterVisualBar import EnergyTypeFilterBar
from sqlalchemy import Integer, cast, func
from ..session import SessionLocal
from ..models import Cartas  # tu modelo SQLAlchemy

from MyQtApp.config import (
    SOUNDS_DIR,
    get_enabled_card_languages,
    normalize_variant_name,
    parse_card_variants,
)
from MyQtApp.i18n import t, language_manager

_SHADOWED_ALIAS_IDS: set[int] | None = None


def _get_shadowed_alias_ids(session) -> set[int]:
    """
    Identifica en memoria IDs duplicados por convención de código (ej. sv08.5-040 vs sv8pt5-40 en EN)
    para no mostrar cartas repetidas en Buscar, sin borrar filas de Cartas que referencien colecciones.
    Usa consulta DBAPI cruda + motor nativo Rust (`pokebinder_core`) si está disponible.
    """
    global _SHADOWED_ALIAS_IDS
    if _SHADOWED_ALIAS_IDS is not None:
        return _SHADOWED_ALIAS_IDS

    rows = None
    try:
        raw_conn = session.connection().connection
        cur = raw_conn.cursor()
        try:
            cur.execute(
                "SELECT id, id_api, idioma, rarity, image_url FROM Cartas "
                "WHERE idioma IN ('en', 'es', 'fr', 'pt')"
            )
            rows = cur.fetchall()
        finally:
            cur.close()
    except Exception:
        rows = (
            session.query(Cartas.id, Cartas.id_api, Cartas.idioma, Cartas.rarity, Cartas.image_url)
            .filter(Cartas.idioma.in_(("en", "es", "fr", "pt")))
            .all()
        )

    try:
        import pokebinder_core

        if hasattr(pokebinder_core, "compute_shadowed_alias_ids_fast"):
            _SHADOWED_ALIAS_IDS = set(
                pokebinder_core.compute_shadowed_alias_ids_fast(rows, TCGDEX_TO_PTCG_SET_MAP)
            )
            return _SHADOWED_ALIAS_IDS
    except Exception:
        pass

    from collections import defaultdict
    groups: dict[tuple[str, str], list[tuple[int, int]]] = defaultdict(list)
    for rid, cid, lang, rar, img in rows:
        if not cid:
            continue
        canon = tcgdex_to_pokemontcg_id(cid).lower()
        score = 0
        if rar and rar not in ("Desconocida", "Desconocido"):
            score += 4
        if img:
            score += 2
        if cid.lower() == canon:
            score += 1
        groups[((lang or "en").lower(), canon)].append((score, rid))

    shadowed: set[int] = set()
    for entries in groups.values():
        if len(entries) > 1:
            entries.sort(key=lambda x: (-x[0], x[1]))
            for _sc, dup_rid in entries[1:]:
                shadowed.add(dup_rid)

    _SHADOWED_ALIAS_IDS = shadowed
    return _SHADOWED_ALIAS_IDS


def _split_card_key(key: str, default_lang: str = "es") -> tuple[str, str, str]:
    """Descompone 'id_api:idioma:variante' de forma retrocompatible."""
    parts = str(key or "").split(":", 2)
    if len(parts) == 3:
        return parts[0], (parts[1] or default_lang), normalize_variant_name(parts[2])
    if len(parts) == 2:
        return parts[0], (parts[1] or default_lang), "Normal"
    return parts[0], default_lang, "Normal"


class GaleriaCartas(QWidget):
    CARTAS_POR_PAGINA = 30

    def __init__(self, path_imagenes):
        super().__init__()
        self.path_imagenes = path_imagenes
        self.session = SessionLocal()

        self.labels_por_id = {}
        self.card_widgets_por_key = {}
        self._current_card_size = (120, 170)
        self.cartas_seleccionadas = set()
        self.cantidades_seleccionadas = {}
        self.current_page = 0
        self.total_cartas = 0
        self._active_type = None
        self._active_generation = None
        self._last_cols_per_row = None
        self._view_mode = "grid"  # "grid" | "list"
        self._current_cards_map = {}
        self._expanded_index: list[tuple[int, str]] = []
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
        self.main_layout.setContentsMargins(10, 10, 10, 8)
        self.main_layout.setSpacing(8)

        # Header estructurado en 2 filas
        header_vbox = QVBoxLayout()
        header_vbox.setSpacing(6)

        # Fila 1: Buscador (expansible) + Botón Sync Precios
        row1 = QHBoxLayout()
        row1.setSpacing(8)

        self.buscador = QLineEdit()
        self.buscador.setProperty("class", "SearchInput")
        self.buscador.setPlaceholderText(t("Buscar carta por nombre..."))
        self.buscador.setMinimumWidth(180)
        self.timer_busqueda = QTimer()
        self.timer_busqueda.setSingleShot(True)
        self.timer_busqueda.timeout.connect(self.reset_page_and_actualizar)
        self.buscador.textChanged.connect(self.on_text_changed)
        row1.addWidget(self.buscador, stretch=1)

        self.btn_limpiar = QPushButton(t("Limpiar Filtros"))
        self.btn_limpiar.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_limpiar.setProperty("class", "CleanBtn")
        self.btn_limpiar.clicked.connect(self.limpiar_filtros)
        row1.addWidget(self.btn_limpiar)

        self.btn_sync_precios = QPushButton(t("Actualizar Precios"))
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

        # Fila 2: Combos de Filtros distribuidos limpiamente
        row2 = QHBoxLayout()
        row2.setSpacing(6)

        self.filtros = {}
        campos = {
            "Etapa": Cartas.stage,
            "Rule Box": Cartas.especial_type,
            "Entrenador": Cartas.trainer,
            "Rareza": Cartas.rarity,
            "Tag": Cartas.tag,
            "Expansión": Cartas.set_id,
        }

        for etiqueta, columna in campos.items():
            combo = QComboBox()
            combo.addItem(f"{t(etiqueta)}: {t('Todos')}", None)
            if columna is Cartas.tag:
                combo.setToolTip(t("Tag (Etiqueta)"))
            elif columna is Cartas.set_id:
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

        self.main_layout.addLayout(header_vbox)

        # Scroll
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding
        )

        self.container = QWidget()
        self.container.setObjectName("GaleriaContainer")
        self.grid = QGridLayout(self.container)
        self.scroll.setWidget(self.container)
        self.main_layout.addWidget(self.scroll, stretch=1)

        # Vista de Lista tipo Excel con columnas ajustables (Issue #58)
        self.list_table = QTableWidget()
        self.list_table.setColumnCount(11)
        self.list_table.setHorizontalHeaderLabels([
            t("#Dex"), t("Nombre"), t("Tipo"), t("Generación"),
            t("Rareza"), t("Variante"), t("Edición"), t("Etapa"), t("Idioma"),
            f"{t('Precio')} ({get_active_currency()})", t("Copias")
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
        self.list_table.setColumnWidth(1, 185)
        self.list_table.setColumnWidth(2, 80)
        self.list_table.setColumnWidth(3, 90)
        self.list_table.setColumnWidth(4, 110)
        self.list_table.setColumnWidth(5, 115)
        self.list_table.setColumnWidth(6, 135)
        self.list_table.setColumnWidth(7, 80)
        self.list_table.setColumnWidth(8, 58)
        self.list_table.setColumnWidth(9, 88)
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

        # Paginación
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

        # Sonido
        self.sonido_pagina = QSoundEffect()
        self.sonido_pagina.setSource(QUrl.fromLocalFile(os.path.join(SOUNDS_DIR, "paginas.wav")))
        self.sonido_pagina.setVolume(0.5)

        self.cargar_filtros()
        self.actualizar_total_cartas()
        self.actualizar_galeria()
        language_manager.language_changed.connect(self.retranslate_ui)
        language_manager.card_languages_changed.connect(self._on_card_languages_changed)

    def _populate_idioma_combo(self):
        prev_lang = self.combo_idioma.currentData() if self.combo_idioma.count() > 0 else None
        enabled_langs = set(get_enabled_card_languages())
        all_options = [
            ("Español 🇪🇸", "es"),
            ("English 🇬🇧", "en"),
            ("日本語 🇯🇵", "ja"),
            ("Français 🇫🇷", "fr"),
            ("Português 🇵🇹", "pt"),
            ("简体中文 🇨🇳", "zh-cn"),
            ("繁體中文 🇹🇼", "zh"),
        ]
        self.combo_idioma.blockSignals(True)
        self.combo_idioma.clear()
        self.combo_idioma.addItem(f"{t('Idioma')}: {t('Todos')}", None)
        for label, code in all_options:
            if code in enabled_langs:
                self.combo_idioma.addItem(label, code)
        if prev_lang:
            idx = self.combo_idioma.findData(prev_lang)
            self.combo_idioma.setCurrentIndex(idx if idx >= 0 else 0)
        else:
            self.combo_idioma.setCurrentIndex(0)
        self.combo_idioma.blockSignals(False)

    def _on_card_languages_changed(self, _enabled_optional=None):
        self._populate_idioma_combo()
        self.reset_page_and_actualizar()

    def cargar_filtros(self):
        curr_lang = language_manager.current_language
        for columna, combo in self.filtros.items():
            field_name = getattr(columna, "key", str(columna))
            prev_val = self._get_filter_value(combo)
            if field_name == "set_id":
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
            valores = [] if field_name == "tag" else self.session.query(columna).filter(columna != None).distinct().all()
            for raw_val in sort_filter_values(field_name, valores):
                display_txt = format_filter_option_label(field_name, raw_val, curr_lang)
                combo.addItem(display_txt, raw_val)
            if prev_val:
                idx = combo.findData(prev_val)
                if idx < 0:
                    idx = combo.findText(prev_val, Qt.MatchFlag.MatchFixedString)
                combo.setCurrentIndex(idx if idx >= 0 else 0)
            combo.blockSignals(False)

    def on_text_changed(self):
        self.timer_busqueda.start(300)

    def reset_page_and_actualizar(self):
        self.current_page = 0
        self.actualizar_total_cartas()
        self.actualizar_con_transicion()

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

        if hasattr(self, "combo_idioma"):
            self.combo_idioma.blockSignals(True)
            self.combo_idioma.setCurrentIndex(0)
            self.combo_idioma.blockSignals(False)

        self.reset_page_and_actualizar()

    def _get_filter_value(self, combo):
        if combo.currentIndex() <= 0:
            return None
        data = combo.currentData()
        if data is not None:
            return str(data).strip() or None
        return combo.currentText().strip() or None

    def _build_language_query(self):
        selected_lang = self.combo_idioma.currentData()
        if selected_lang:
            return self.session.query(Cartas).filter(Cartas.idioma == selected_lang)

        enabled_langs = get_enabled_card_languages()
        return self.session.query(Cartas).filter(Cartas.idioma.in_(enabled_langs))

    def _build_filtered_query(self):
        query = self._build_language_query()

        text = self.buscador.text().strip().lower()
        if text:
            query = query.filter(build_card_name_search_filter(text, Cartas))

        for col, combo in self.filtros.items():
            if val := self._get_filter_value(combo):
                if col is Cartas.tag:
                    query = apply_tag_filter(query, col, val)
                elif col is Cartas.set_id:
                    query = apply_expansion_filter(query, val)
                else:
                    query = query.filter(col == val)

        if getattr(self, "_active_type", None):
            query = query.filter(Cartas.type == self._active_type)

        if getattr(self, "_active_generation", None):
            query = query.filter(Cartas.generacion.ilike(f"%{self._active_generation}%"))

        has_gen_filter = bool(getattr(self, "_active_generation", None))
        has_type_filter = bool(getattr(self, "_active_type", None))
        set_combo = self.filtros.get(Cartas.set_id)
        has_set_filter = bool(set_combo and self._get_filter_value(set_combo))
        num_int = cast(Cartas.number, Integer)
        if has_gen_filter or has_type_filter:
            query = query.order_by(
                Cartas.pokedex_id.is_(None),
                Cartas.pokedex_id.asc(),
                Cartas.nombre.asc(),
                Cartas.set_id.asc(),
                num_int.asc(),
                Cartas.number.asc(),
                Cartas.id.asc(),
            )
        elif text or has_set_filter:
            query = query.order_by(
                Cartas.set_id.asc(),
                num_int.asc(),
                Cartas.number.asc(),
                Cartas.id.asc(),
            )
        else:
            query = query.order_by(Cartas.id.asc())
        return query

    def actualizar_total_cartas(self):
        shadowed = _get_shadowed_alias_ids(self.session)
        query = self._build_filtered_query()
        stmt = query.with_entities(
            Cartas.id,
            Cartas.variantes_disponibles,
            Cartas.rarity,
            Cartas.especial_type,
            Cartas.idioma,
            Cartas.set_id,
        ).statement

        # Ejecutar SQL compilado directo en el cursor DBAPI (evita hidratar 150k+ objetos Row de SQLAlchemy)
        meta_rows = None
        try:
            sa_conn = self.session.connection()
            compiled = stmt.compile(
                dialect=sa_conn.dialect,
                compile_kwargs={"render_postcompile": True},
            )
            raw_cur = sa_conn.connection.cursor()
            try:
                raw_cur.execute(str(compiled), compiled.params)
                meta_rows = raw_cur.fetchall()
            finally:
                raw_cur.close()
        except Exception:
            meta_rows = self.session.execute(stmt).all()

        expanded_idx = None
        try:
            import pokebinder_core

            if hasattr(pokebinder_core, "expand_variants_fast"):
                expanded_idx = pokebinder_core.expand_variants_fast(meta_rows, shadowed)
        except Exception:
            expanded_idx = None

        if expanded_idx is None:
            expanded_idx = []
            for rid, v_raw, rar, esp, clang, sid in meta_rows:
                if rid in shadowed:
                    continue
                if v_raw and v_raw != "normal,reverse,holo":
                    for tok in v_raw.split(","):
                        t_clean = tok.strip()
                        if t_clean:
                            expanded_idx.append((rid, t_clean))
                else:
                    for v in parse_card_variants(v_raw, rarity=rar, especial_type=esp, idioma=clang, set_id=sid):
                        expanded_idx.append((rid, v))

        self._expanded_index = expanded_idx
        self.total_cartas = len(expanded_idx)

    def _fetch_expanded_page(self) -> list[tuple[Cartas, str]]:
        """Obtiene exactamente CARTAS_POR_PAGINA pares (Carta, variante) desde el índice expandido en <2 ms."""
        if not self._expanded_index and self.total_cartas > 0:
            self.actualizar_total_cartas()
        start = self.current_page * self.CARTAS_POR_PAGINA
        end = start + self.CARTAS_POR_PAGINA
        page_pairs = self._expanded_index[start:end]
        if not page_pairs:
            return []

        needed_ids = list({rid for rid, _v in page_pairs})
        cards_by_id = {
            c.id: c
            for c in self.session.query(Cartas).filter(Cartas.id.in_(needed_ids)).all()
        }
        return [(cards_by_id[rid], v) for rid, v in page_pairs if rid in cards_by_id]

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

    def actualizar_galeria(self):
        self.container.setUpdatesEnabled(False)
        try:
            # Reciclar widgets de la cuadrícula sin destruir ni recrear ~300 sub-widgets Qt
            self._card_pool.begin_batch(self.grid)

            self.labels_por_id.clear()
            self.card_widgets_por_key.clear()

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

            expanded_items = self._fetch_expanded_page()

            self._current_cards_map.clear()
            for c, var in expanded_items:
                c_lang = c.idioma or language_manager.current_language
                self._current_cards_map[f"{c.id_api}:{c_lang}:{var}"] = (c, var)

            if self._view_mode == "list":
                self._card_pool.end_batch()
                self._populate_list_table(expanded_items)
                total_paginas = max(1, (self.total_cartas + self.CARTAS_POR_PAGINA - 1) // self.CARTAS_POR_PAGINA)
                self.lbl_pagina.setText(f"{t('Página')} {self.current_page+1} {t('de')} {total_paginas}")
                self.btn_anterior.setEnabled(self.current_page > 0)
                self.btn_siguiente.setEnabled(self.current_page < total_paginas - 1)
                return

            row, col = 0, 0
            for carta, variante in expanded_items:
                card_lang = carta.idioma or language_manager.current_language
                card_key = f"{carta.id_api}:{card_lang}:{variante}"
                nombre_archivo = carta.nombre.lower().replace(' ', '_')
                needs_download = not has_exact_lang_image(carta.id_api, carta.nombre, card_lang, variante=variante)

                # 1. Intentar cargar versión .webp exacta en el idioma y variante de la carta
                pix = get_webp_pixmap(
                    carta.id_api, carta.nombre, card_lang, size=size, allow_lang_fallback=False, variante=variante
                )

                # 2. Si no existe en ese idioma exacto, buscar fallback local (solo sets occidentales compatibles) y encolar descarga .webp
                if not pix:
                    needs_download = True
                    if card_lang in ("en", "es", "fr", "pt"):
                        pix = get_webp_pixmap(
                            carta.id_api, carta.nombre, card_lang, size=size, allow_lang_fallback=True, variante=variante
                        )
                        if not pix:
                            pix = get_pixmap_from_zip(nombre_archivo, size=size, id_api=carta.id_api)
                        if not pix:
                            ruta_alt = os.path.join(self.path_imagenes, f"{nombre_archivo}_{carta.id_api}.webp")
                            if os.path.exists(ruta_alt):
                                pix = QPixmap(ruta_alt).scaled(size[0], size[1], Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)

                # 3. Nunca ocultar la carta: mostrar placeholder limpio mientras se descarga el .webp
                if not pix or pix.isNull():
                    pix = get_card_placeholder_pixmap(size, carta.nombre)
                    needs_download = True

                def _make_card_widget(
                    _c=carta, _p=pix, _s=size, _v=variante, _k=card_key
                ):
                    w = CardItemWidget(
                        _c,
                        _p,
                        _s,
                        variante=_v,
                        card_key=_k,
                        interactive_variant=False,
                        parent=self.container,
                    )
                    w.image_label.clicked.connect(self.seleccionar_carta)
                    w.copy_qty_changed.connect(self._on_card_copy_qty_changed)
                    return w

                card_widget, reused = self._card_pool.acquire(_make_card_widget)
                if reused:
                    card_widget.rebind(
                        carta,
                        pix,
                        size,
                        variante=variante,
                        owned_qty=None,
                        card_key=card_key,
                        interactive_variant=False,
                    )
                else:
                    card_widget.image_label.card_key = card_key

                if card_key in self.cartas_seleccionadas:
                    card_widget.image_label.setStyleSheet("border: 2.5px solid #00cccc; border-radius: 6px; background-color: rgba(0, 255, 200, 0.25);")
                    qty = self.cantidades_seleccionadas.setdefault(card_key, 1)
                    card_widget.set_selection_stepper(True, qty)
                else:
                    card_widget.image_label.setStyleSheet("border: none; background-color: transparent;")
                    card_widget.set_selection_stepper(False, 1)

                self.labels_por_id.setdefault(card_key, []).append(card_widget.image_label)
                self.card_widgets_por_key.setdefault(card_key, []).append(card_widget)
                card_widget.show()
                self.grid.addWidget(card_widget, row, col)

                if needs_download:
                    self.image_loader.request_image(
                        card_key,
                        carta.id_api,
                        carta.nombre,
                        idioma=card_lang,
                        set_id=getattr(carta, "set_id", None),
                        number=getattr(carta, "number", None),
                        variante=variante,
                    )

                col += 1
                if col == cols_per_row:
                    row, col = row + 1, 0

            self._card_pool.end_batch()

            total_paginas = max(1, (self.total_cartas + self.CARTAS_POR_PAGINA - 1) // self.CARTAS_POR_PAGINA)
            self.lbl_pagina.setText(f"{t('Página')} {self.current_page+1} {t('de')} {total_paginas}")
            self.btn_anterior.setEnabled(self.current_page > 0)
            self.btn_siguiente.setEnabled(self.current_page < total_paginas - 1)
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

    def _populate_list_table(self, expanded_items):
        self.list_table.blockSignals(True)
        self.list_table.setHorizontalHeaderItem(
            9, QTableWidgetItem(f"{t('Precio')} ({get_active_currency()})")
        )
        self.list_table.setRowCount(len(expanded_items))
        for r_idx, (carta, variante) in enumerate(expanded_items):
            card_lang = carta.idioma or language_manager.current_language
            card_key = f"{carta.id_api}:{card_lang}:{variante}"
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
                carta.stage or "-",
                (card_lang or "").upper(),
                price_val,
            ]
            for c_idx, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                if c_idx == 0:
                    item.setData(Qt.ItemDataRole.UserRole, card_key)
                if c_idx in (0, 8, 9):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.list_table.setItem(r_idx, c_idx, item)

            is_sel = card_key in self.cartas_seleccionadas
            spin = QSpinBox(self.list_table)
            spin.setRange(1, 99)
            spin.setValue(self.cantidades_seleccionadas.get(card_key, 1) if is_sel else 1)
            spin.setEnabled(is_sel)
            spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
            spin.valueChanged.connect(lambda val, ck=card_key: self._on_card_copy_qty_changed(ck, val))
            self.list_table.setCellWidget(r_idx, 10, spin)

            if is_sel:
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
        for k in page_keys - selected_page_keys:
            self.cantidades_seleccionadas.pop(k, None)
        for k in selected_page_keys:
            self.cantidades_seleccionadas.setdefault(k, 1)
        for r in range(self.list_table.rowCount()):
            it = self.list_table.item(r, 0)
            spin = self.list_table.cellWidget(r, 10)
            if it and spin is not None:
                ck = it.data(Qt.ItemDataRole.UserRole)
                active = ck in self.cartas_seleccionadas
                spin.blockSignals(True)
                spin.setEnabled(active)
                if not active:
                    spin.setValue(1)
                else:
                    spin.setValue(self.cantidades_seleccionadas.get(ck, 1))
                spin.blockSignals(False)

    def _on_list_double_clicked(self, row: int, _col: int):
        item = self.list_table.item(row, 0)
        if not item:
            return
        card_key = item.data(Qt.ItemDataRole.UserRole)
        entry = self._current_cards_map.get(card_key)
        win = self.window()
        if not entry or not win:
            return
        carta, variante = entry if isinstance(entry, tuple) else (entry, "Normal")
        c_lang = carta.idioma or language_manager.current_language
        pix = get_webp_pixmap(
            carta.id_api, carta.nombre, c_lang, size=(360, 500), allow_lang_fallback=True, variante=variante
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
            variante=variante,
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

    def retranslate_ui(self):
        self.buscador.setPlaceholderText(t("Buscar carta por nombre..."))
        if hasattr(self, 'btn_limpiar'):
            self.btn_limpiar.setText(t("Limpiar Filtros"))
        self.btn_sync_precios.setText(t("Actualizar Precios"))
        if hasattr(self, 'btn_seleccionar_todo'):
            self.btn_seleccionar_todo.setText(t("Seleccionar Todo"))
        self.btn_anterior.setText(t("Anterior"))
        self.btn_siguiente.setText(t("Siguiente"))
        total_paginas = max(1, (self.total_cartas + self.CARTAS_POR_PAGINA - 1) // self.CARTAS_POR_PAGINA)
        self.lbl_pagina.setText(f"{t('Página')} {self.current_page+1} {t('de')} {total_paginas}")
        
        curr_lang = language_manager.current_language
        campos_labels = [
            ("Etapa", Cartas.stage),
            ("Rule Box", Cartas.especial_type),
            ("Entrenador", Cartas.trainer),
            ("Rareza", Cartas.rarity),
            ("Tag", Cartas.tag),
            ("Expansión", Cartas.set_id),
        ]
        for etiqueta, columna in campos_labels:
            if columna in self.filtros:
                cb = self.filtros[columna]
                field_name = getattr(columna, "key", str(columna))
                selected_data = self._get_filter_value(cb)
                if columna is Cartas.set_id:
                    cb.setToolTip(t("Filtrar por expansión de Pokémon TCG"))
                    populate_expansion_combo(
                        cb,
                        f"{t('Expansión')}: {t('Todos')}",
                        curr_lang,
                        selected_key=selected_data,
                    )
                    continue
                cb.blockSignals(True)
                if columna is Cartas.tag:
                    cb.setToolTip(t("Tag (Etiqueta)"))
                if cb.count() > 0:
                    cb.setItemText(0, f"{t(etiqueta)}: {t('Todos')}")
                for i in range(1, cb.count()):
                    raw_val = cb.itemData(i)
                    if raw_val is not None:
                        cb.setItemText(i, format_filter_option_label(field_name, raw_val, curr_lang))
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
        total_paginas = max(1, (self.total_cartas + self.CARTAS_POR_PAGINA - 1) // self.CARTAS_POR_PAGINA)
        if self.current_page < total_paginas - 1:
            self.current_page += 1
            self.actualizar_con_transicion()
            from MyQtApp.config import load_settings
            settings = load_settings()
            vol = (settings.get("volumen_sonido", 80) / 100.0) * 0.5
            self.sonido_pagina.setVolume(vol)
            self.sonido_pagina.play()

    def _on_card_copy_qty_changed(self, card_key: str, qty: int):
        qty_clean = max(1, min(99, int(qty or 1)))
        self.cantidades_seleccionadas[card_key] = qty_clean
        for cw in self.card_widgets_por_key.get(card_key, []):
            try:
                cw.set_selection_stepper(card_key in self.cartas_seleccionadas, qty_clean)
            except RuntimeError:
                pass

    def _sync_steppers_for_key(self, card_key: str):
        is_sel = card_key in self.cartas_seleccionadas
        qty = self.cantidades_seleccionadas.get(card_key, 1) if is_sel else 1
        for cw in self.card_widgets_por_key.get(card_key, []):
            try:
                cw.set_selection_stepper(is_sel, qty)
            except RuntimeError:
                pass

    def seleccionar_carta(self, label_obj, id_carta):
        card_key = getattr(label_obj, 'card_key', None) or id_carta

        if card_key in self.cartas_seleccionadas:
            self.cartas_seleccionadas.remove(card_key)
            self.cantidades_seleccionadas.pop(card_key, None)
            style = "border: none; background-color: transparent;"
        else:
            self.cartas_seleccionadas.add(card_key)
            self.cantidades_seleccionadas.setdefault(card_key, 1)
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
        """Selecciona o deselecciona todas las cartas actualmente desplegadas en la página."""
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
                for key in page_keys:
                    self.cantidades_seleccionadas.pop(key, None)
                self.list_table.clearSelection()
            else:
                self.cartas_seleccionadas |= page_keys
                for key in page_keys:
                    self.cantidades_seleccionadas.setdefault(key, 1)
                self.list_table.selectAll()
            for r in range(self.list_table.rowCount()):
                it = self.list_table.item(r, 0)
                spin = self.list_table.cellWidget(r, 10)
                if it and spin is not None:
                    ck = it.data(Qt.ItemDataRole.UserRole)
                    active = ck in self.cartas_seleccionadas
                    spin.blockSignals(True)
                    spin.setEnabled(active)
                    spin.setValue(self.cantidades_seleccionadas.get(ck, 1) if active else 1)
                    spin.blockSignals(False)
            self.list_table.blockSignals(False)
            return

        if not self.labels_por_id:
            return

        # Comprobar si todas las cartas de la página ya están seleccionadas
        page_keys = set(self.labels_por_id.keys())
        all_selected = page_keys.issubset(self.cartas_seleccionadas)

        if all_selected:
            # Deseleccionar todas las cartas de esta página
            for key in page_keys:
                self.cartas_seleccionadas.discard(key)
                self.cantidades_seleccionadas.pop(key, None)
                for lbl in self.labels_por_id.get(key, []):
                    lbl.setStyleSheet("border: none; background-color: transparent;")
                self._sync_steppers_for_key(key)
        else:
            # Seleccionar todas las cartas de esta página
            for key in page_keys:
                self.cartas_seleccionadas.add(key)
                self.cantidades_seleccionadas.setdefault(key, 1)
                for lbl in self.labels_por_id.get(key, []):
                    lbl.setStyleSheet("border: 2.5px solid #00cccc; border-radius: 6px; background-color: rgba(0, 255, 200, 0.25);")
                self._sync_steppers_for_key(key)

    def get_cartas_seleccionadas(self):
        if not self.cartas_seleccionadas:
            return []

        resultado = []
        for key in self.cartas_seleccionadas:
            id_api, lang, variante = _split_card_key(key, language_manager.current_language)

            c = self.session.query(Cartas.id_api, Cartas.nombre, Cartas.idioma)\
                .filter(Cartas.id_api == id_api, Cartas.idioma == lang).first()
            if not c:
                c = self.session.query(Cartas.id_api, Cartas.nombre, Cartas.idioma)\
                    .filter(Cartas.id_api == id_api).first()

            if c:
                qty = max(1, int(self.cantidades_seleccionadas.get(key, 1) or 1))
                resultado.append({
                    "id_api": c[0],
                    "nombre": c[1],
                    "idioma": c[2],
                    "variante": variante,
                    "cantidad": qty,
                })

        return resultado

    def limpiar_seleccion(self):
        self.cartas_seleccionadas.clear()
        self.cantidades_seleccionadas.clear()
        if hasattr(self, "list_table"):
            self.list_table.blockSignals(True)
            self.list_table.clearSelection()
            for r in range(self.list_table.rowCount()):
                spin = self.list_table.cellWidget(r, 10)
                if spin is not None:
                    spin.blockSignals(True)
                    spin.setEnabled(False)
                    spin.setValue(1)
                    spin.blockSignals(False)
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

        # Obtener pares únicos (id_api, idioma) de las cartas actualmente desplegadas
        seen_pairs = set()
        id_list = []
        for k in self.labels_por_id.keys():
            cid, clang, _v = _split_card_key(k, language_manager.current_language)
            if cid and (cid, clang) not in seen_pairs:
                seen_pairs.add((cid, clang))
                id_list.append((cid, clang))
        if not id_list:
            return

        self.btn_sync_precios.setEnabled(False)
        self.btn_sync_precios.setText("🔄 Conectando...")

        self.price_thread = PriceUpdaterThread(id_list, parent=self)
        self.price_thread.progress.connect(self.on_precio_progreso)
        self.price_thread.finished.connect(self.on_precio_finalizado)
        self.price_thread.start()

    def on_precio_progreso(self, actual, total):
        self.btn_sync_precios.setText(f"Cargando ({actual}/{total})...")

    def on_precio_finalizado(self, actualizadas):
        self.session.expire_all()
        self.btn_sync_precios.setEnabled(True)
        self.btn_sync_precios.setText(t("Actualizar Precios"))
        self.actualizar_galeria()
