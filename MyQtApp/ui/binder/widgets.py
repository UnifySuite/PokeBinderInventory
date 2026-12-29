"""Widgets visuales interactivos de las páginas y bolsillos del Binder."""

from PyQt6.QtWidgets import (
    QWidget, QLabel, QGridLayout, QHBoxLayout, QPushButton, QApplication, QFrame,
    QMenu, QWidgetAction, QColorDialog, QScrollArea,
)
from PyQt6.QtCore import Qt, QMimeData, QPoint, QPointF, QRect, QRectF, QTimer, pyqtSignal
from PyQt6.QtGui import QDrag, QPainter, QPainterPath, QLinearGradient, QColor, QPen, QAction, QPalette, QFont

from MyQtApp.config import load_settings

from MyQtApp.session import SessionLocal
from MyQtApp.models import Cartas
from MyQtApp.app.getImgs import get_pixmap_from_zip, get_webp_pixmap
from MyQtApp.i18n import t, language_manager
from MyQtApp.ui.CardWidget import CardZoomOverlay, VariantBadgeButton, LanguageBadgeLabel, InfoIconLabel
from MyQtApp.ui.AdvancedCoverStudio import render_inside_cover_surface
from MyQtApp.ui.BinderBookAnimations import (
    CardSlideInOverlay,
    _paint_binder_board_background,
    resolve_binder_palette,
)
from MyQtApp.ui.pixmap_cache import scale_cached_pixmap
from MyQtApp.ui.toast import show_toast
from MyQtApp.ui.binder.constants import PAGE_DRAG_MIME, SLEEVE_COLOR_PRESETS


class DraggableCardLabel(QLabel):
    def __init__(self, id_api, nombre_archivo, pixmap, parent=None):
        super().__init__(parent)
        self.id_api = id_api
        self.nombre_archivo = nombre_archivo
        self.drag_start_position = QPoint()
        self.setPixmap(pixmap)
        self.setScaledContents(True)
        self.setFixedSize(100, 140)
        self.setStyleSheet("border: 1px solid #ddd; border-radius: 5px;")

        self.long_press_timer = QTimer(self)
        self.long_press_timer.setSingleShot(True)
        self.long_press_timer.timeout.connect(self._on_long_press)

    def mousePressEvent(self, event):
        try:
            if event.button() == Qt.MouseButton.LeftButton:
                self._warned_empty_drag = False
                self.drag_start_position = event.pos()
                self.long_press_timer.start(260)
            super().mousePressEvent(event)
        except Exception as e:
            print(f"Error en DraggableCardLabel mousePressEvent: {e}")

    def mouseMoveEvent(self, event):
        try:
            if not (event.buttons() & Qt.MouseButton.LeftButton):
                return
            if (
                getattr(self, "drag_start_position", None)
                and (event.pos() - self.drag_start_position).manhattanLength() >= QApplication.startDragDistance()
            ):
                self.long_press_timer.stop()
                if getattr(self, "remaining_copies", 1) <= 0:
                    if not getattr(self, "_warned_empty_drag", False):
                        self._warned_empty_drag = True
                        show_toast(
                            t("No te quedan copias disponibles de esta carta (ya están repartidas en tus binders)."),
                            "warning",
                            2600,
                        )
                    return

                drag = QDrag(self)
                mime_data = QMimeData()

                # Pass card ID and source info
                mime_data.setText(self.id_api)
                mime_data.setProperty("source", "inventory")
                mime_data.setProperty("nombre_archivo", self.nombre_archivo)
                mime_data.setProperty("idioma", getattr(self, "idioma", "en") or "en")
                mime_data.setProperty("variante", getattr(self, "variante", "Normal") or "Normal")
                drag.setMimeData(mime_data)

                if self.pixmap() and not self.pixmap().isNull():
                    drag.setPixmap(scale_cached_pixmap(self.pixmap(), 80, 112, keep_aspect=True, smooth=True))
                drag.setHotSpot(event.pos())

                drag.exec(Qt.DropAction.CopyAction | Qt.DropAction.MoveAction)
        except Exception as e:
            print(f"Error en DraggableCardLabel mouseMoveEvent: {e}")

    def mouseReleaseEvent(self, event):
        try:
            if self.long_press_timer.isActive():
                self.long_press_timer.stop()
            super().mouseReleaseEvent(event)
        except Exception as e:
            print(f"Error en DraggableCardLabel mouseReleaseEvent: {e}")

    def _on_long_press(self):
        parent_win = self.window()
        pix = self.pixmap()
        idioma = getattr(self, "idioma", None)
        if not idioma and self.id_api:
            try:
                session = SessionLocal()
                c_db = session.query(Cartas).filter(Cartas.id_api == self.id_api).first()
                session.close()
                if c_db and c_db.idioma:
                    idioma = c_db.idioma
            except Exception:
                pass

        card_lang = idioma or language_manager.current_language
        if self.nombre_archivo:
            hi_pix = get_webp_pixmap(
                self.id_api, self.nombre_archivo, card_lang, size=None, variante=getattr(self, "variante", None)
            )
            if not hi_pix:
                hi_pix = get_pixmap_from_zip(self.nombre_archivo, size=(650, 910), id_api=self.id_api)
            if hi_pix:
                pix = hi_pix
        if parent_win and pix and not pix.isNull():
            origin_global = QRect(self.mapToGlobal(QPoint(0, 0)), self.size())
            overlay = CardZoomOverlay(parent_win)
            overlay.show_zoom(
                pix,
                origin_global,
                id_api=self.id_api,
                nombre_archivo=self.nombre_archivo,
                idioma=idioma,
                variante=getattr(self, "variante", None),
            )


class BinderSlot(QLabel):
    def __init__(self, page_index, slot_index, parent=None, binder_view=None, slot_w=120, slot_h=170, card_w=110, card_h=160, binder_type="normal", single_page_mode=False):
        super().__init__(parent)
        self.page_index = page_index
        self.slot_index = slot_index
        self.binder_view = binder_view
        self.binder_type = "toploader" if binder_type == "toploader" else "normal"
        self.single_page_mode = bool(single_page_mode)
        self.id_api = None
        self.nombre_archivo = None
        self.idioma = None
        self.variante = "Normal"
        self.sleeve_color = None
        self.selected = False
        self.slot_w = slot_w
        self.slot_h = slot_h
        self.card_w = card_w
        self.card_h = card_h
        self.drag_start_position = QPoint()
        self.variant_badge = None
        self.lang_badge = None
        self.info_btn = None
        self.sleeve_btn = None
        self.carta_obj = None
        self._source_pixmap = None
        self._is_hovered = False

        self.setFixedSize(slot_w, slot_h)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setAcceptDrops(True)
        self.update_style()

        self.long_press_timer = QTimer(self)
        self.long_press_timer.setSingleShot(True)
        self.long_press_timer.timeout.connect(self._on_long_press)

    def set_selected(self, val: bool):
        if not self.id_api:
            self.selected = False
        else:
            self.selected = val
        self.update_style()
        if self.binder_view and hasattr(self.binder_view, "update_selection_state"):
            self.binder_view.update_selection_state()

    def _on_long_press(self):
        if not self.id_api:
            return
        parent_win = self.window()
        pix = self.pixmap()
        idioma = getattr(self, "idioma", None)
        if not idioma and self.id_api:
            try:
                session = SessionLocal()
                c_db = session.query(Cartas).filter(Cartas.id_api == self.id_api).first()
                session.close()
                if c_db and c_db.idioma:
                    idioma = c_db.idioma
            except Exception:
                pass

        card_lang = idioma or language_manager.current_language
        if self.nombre_archivo:
            hi_pix = get_webp_pixmap(
                self.id_api, self.nombre_archivo, card_lang, size=None, variante=getattr(self, "variante", None)
            )
            if not hi_pix:
                hi_pix = get_pixmap_from_zip(self.nombre_archivo, size=(650, 910), id_api=self.id_api)
            if hi_pix:
                pix = hi_pix
        if parent_win and pix and not pix.isNull():
            origin_global = QRect(self.mapToGlobal(QPoint(0, 0)), self.size())
            overlay = CardZoomOverlay(parent_win)
            overlay.show_zoom(
                pix,
                origin_global,
                id_api=self.id_api,
                nombre_archivo=self.nombre_archivo,
                idioma=idioma,
                variante=getattr(self, "variante", None),
            )

    def update_style(self):
        # Adaptar contraste del bolsillo al color interior de la hoja (Issue #28)
        is_light_page = False
        try:
            p = self.parent()
            if p is not None and hasattr(p, "interior_color") and p.interior_color:
                ic = QColor(p.interior_color)
                if ic.isValid():
                    luma = 0.299 * ic.red() + 0.587 * ic.green() + 0.114 * ic.blue()
                    is_light_page = luma > 155
        except Exception:
            is_light_page = False

        if getattr(self, "binder_type", "normal") == "toploader":
            # En modo TopLoader, paintEvent dibuja la funda de color + paredes rígidas de policarbonato
            self.setContentsMargins(0, 2, 0, 0)
            self.setStyleSheet("QLabel { background-color: transparent; border: none; }")
            if not self.id_api:
                self.selected = False
                self.clear()
            self.update()
            return

        self.setContentsMargins(0, 0, 0, 0)
        if self.id_api:
            sc_obj = QColor(self.sleeve_color) if self.sleeve_color else None
            has_sleeve = bool(sc_obj and sc_obj.isValid())
            if self.selected:
                if has_sleeve:
                    c_top = sc_obj.lighter(110).name()
                    c_mid = sc_obj.name()
                    c_bot = sc_obj.darker(112).name()
                    self.setStyleSheet(f"""
                        QLabel {{
                            background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {c_top}, stop:0.5 {c_mid}, stop:1 {c_bot});
                            border: 3px solid #f43f5e;
                            border-radius: 7px;
                        }}
                    """)
                else:
                    self.setStyleSheet("""
                        QLabel {
                            background-color: rgba(225, 29, 72, 0.28);
                            border: 3px solid #f43f5e;
                            border-radius: 7px;
                        }
                    """)
            elif has_sleeve:
                c_top = sc_obj.lighter(110).name()
                c_mid = sc_obj.name()
                c_bot = sc_obj.darker(112).name()
                b_col = sc_obj.darker(135).name()
                self.setStyleSheet(f"""
                    QLabel {{
                        background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {c_top}, stop:0.5 {c_mid}, stop:1 {c_bot});
                        border: 2px solid {b_col};
                        border-radius: 7px;
                    }}
                """)
            else:
                border_col = "rgba(15, 23, 42, 0.25)" if is_light_page else "rgba(255, 255, 255, 0.22)"
                bg_col = "rgba(15, 23, 42, 0.04)" if is_light_page else "rgba(255, 255, 255, 0.04)"
                self.setStyleSheet(f"""
                    QLabel {{
                        background-color: {bg_col};
                        border: 1.5px solid {border_col};
                        border-radius: 7px;
                    }}
                """)
        else:
            self.selected = False
            if getattr(self, "single_page_mode", False):
                is_dark = bool(load_settings().get("tema_oscuro", False))
                empty_bg = "rgba(255, 255, 255, 0.04)" if is_dark else "rgba(255, 255, 255, 0.48)"
                empty_border = "rgba(244, 143, 177, 0.30)" if is_dark else "rgba(232, 142, 168, 0.52)"
                hover_bg = "rgba(244, 143, 177, 0.14)" if is_dark else "rgba(255, 255, 255, 0.78)"
                self.setStyleSheet(f"""
                    QLabel {{
                        background-color: {empty_bg};
                        border: 1.5px dashed {empty_border};
                        border-radius: 10px;
                    }}
                    QLabel:hover {{
                        background-color: {hover_bg};
                        border: 1.5px dashed #f56b7b;
                    }}
                """)
            else:
                empty_bg = "rgba(15, 23, 42, 0.05)" if is_light_page else "rgba(255, 255, 255, 0.05)"
                empty_border = "rgba(15, 23, 42, 0.28)" if is_light_page else "rgba(255, 255, 255, 0.22)"
                hover_bg = "rgba(244, 143, 177, 0.16)" if is_light_page else "rgba(255, 255, 255, 0.11)"
                self.setStyleSheet(f"""
                    QLabel {{
                        background-color: {empty_bg};
                        border: 1.5px dashed {empty_border};
                        border-radius: 7px;
                    }}
                    QLabel:hover {{
                        background-color: {hover_bg};
                        border: 1.5px dashed rgba(244, 143, 177, 0.85);
                    }}
                """)
            self.clear()

    def _apply_scaled_pixmap(self):
        """Re-escala la imagen fuente guardada al tamaño actual del bolsillo/carta."""
        if not self.id_api or self._source_pixmap is None or self._source_pixmap.isNull():
            return None
        if self.binder_type == "toploader":
            tw = max(40, self.card_w - 6)
            th = max(56, self.card_h - 8)
            scaled_pix = scale_cached_pixmap(self._source_pixmap, tw, th, keep_aspect=True, smooth=True)
        else:
            scaled_pix = scale_cached_pixmap(self._source_pixmap, self.card_w, self.card_h, keep_aspect=True, smooth=True)
        self.setPixmap(scaled_pix)
        return scaled_pix

    def _reposition_badges(self):
        if self.variant_badge:
            self.variant_badge.move(3, 3)
        if self.info_btn:
            self.info_btn.move(max(3, self.slot_w - 26), 3)
        if self.lang_badge:
            bh = self.lang_badge.height()
            self.lang_badge.move(3, max(3, self.slot_h - bh - 3))
        if self.sleeve_btn:
            self.sleeve_btn.move(max(3, self.slot_w - 25), max(3, self.slot_h - 25))

    def set_slot_dimensions(self, slot_w: int, slot_h: int, card_w: int, card_h: int):
        """Actualiza en vivo el tamaño del bolsillo y re-escala la carta sin recargar desde disco."""
        self.slot_w = int(slot_w)
        self.slot_h = int(slot_h)
        self.card_w = int(card_w)
        self.card_h = int(card_h)
        self.setFixedSize(self.slot_w, self.slot_h)
        if self.id_api:
            self._apply_scaled_pixmap()
            self._reposition_badges()
        self.update()

    def set_card(self, id_api, nombre_archivo, pixmap, idioma=None, variante="Normal", carta=None, animate_insert=False, sleeve_color=None):
        self.id_api = id_api
        self.nombre_archivo = nombre_archivo
        self.idioma = idioma
        self.variante = variante or "Normal"
        self.sleeve_color = sleeve_color if (sleeve_color and QColor(sleeve_color).isValid()) else None
        self.carta_obj = carta
        self._source_pixmap = pixmap
        self.selected = False
        scaled_pix = self._apply_scaled_pixmap() if pixmap else None

        # Botón vertical de variante (arriba a la izquierda)
        if not self.variant_badge:
            self.variant_badge = VariantBadgeButton(self.id_api, self.variante, self)
            self.variant_badge.variant_changed.connect(self._on_slot_variant_changed)
        else:
            self.variant_badge.id_api = self.id_api
            self.variant_badge.set_variante(self.variante)

        # Burbuja de información de la carta (arriba a la derecha, Issue #17)
        if self.info_btn:
            self.info_btn.deleteLater()
            self.info_btn = None
        if carta is not None:
            self.info_btn = InfoIconLabel(carta, self)

        # Insignia de idioma (abajo a la izquierda)
        if self.idioma:
            if not self.lang_badge:
                self.lang_badge = LanguageBadgeLabel(self.idioma, self)
            else:
                self.lang_badge.set_idioma(self.idioma)
        elif self.lang_badge:
            self.lang_badge.hide()

        # Botón compacto de color de fondo / sleeve (abajo a la derecha, Issue #78)
        if not self.sleeve_btn:
            self.sleeve_btn = QPushButton(self)
            self.sleeve_btn.setFixedSize(22, 22)
            self.sleeve_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.sleeve_btn.setToolTip(t("Cambiar color de fondo (sleeve)"))
            self.sleeve_btn.clicked.connect(self._open_sleeve_color_menu)
        self._reposition_badges()
        self._refresh_sleeve_btn_style()

        self.apply_details_visibility()
        self.update_style()

        # Animación táctil de inserción en mica (Card Slide-In) al soltar carta
        if animate_insert and scaled_pix and not scaled_pix.isNull():
            from MyQtApp.config import load_settings
            if load_settings().get("animaciones", True):
                if getattr(self, "_slide_overlay", None):
                    try:
                        self._slide_overlay.deleteLater()
                    except Exception:
                        pass
                overlay = CardSlideInOverlay(self, scaled_pix)
                self._slide_overlay = overlay

                def _on_slide_done():
                    self._slide_overlay = None
                    self.apply_details_visibility()

                overlay.animation_finished.connect(_on_slide_done)

    def apply_details_visibility(self):
        """Muestra u oculta variante, info, idioma y botón de color sleeve según 'Ver detalles' (Issues #17, #78)."""
        show_details = bool(self.id_api and getattr(self.binder_view, "show_card_details", False))
        if self.variant_badge:
            if show_details:
                self.variant_badge.show()
                self.variant_badge.raise_()
            else:
                self.variant_badge.hide()
        if self.info_btn:
            if show_details:
                self.info_btn.show()
                self.info_btn.raise_()
            else:
                self.info_btn.hide()
        if self.lang_badge:
            if show_details and self.idioma:
                self.lang_badge.show()
                self.lang_badge.raise_()
            else:
                self.lang_badge.hide()
        if self.sleeve_btn:
            if show_details:
                self.sleeve_btn.show()
                self.sleeve_btn.raise_()
            else:
                self.sleeve_btn.hide()

    def _refresh_sleeve_btn_style(self):
        if not self.sleeve_btn:
            return
        if self.sleeve_color and QColor(self.sleeve_color).isValid():
            sc = QColor(self.sleeve_color)
            luma = 0.299 * sc.red() + 0.587 * sc.green() + 0.114 * sc.blue()
            border = "#0f172a" if luma > 160 else "#ffffff"
            self.sleeve_btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {sc.name()};
                    border: 2px solid {border};
                    border-radius: 11px;
                }}
                QPushButton:hover {{
                    border: 2.5px solid #38bdf8;
                }}
            """)
        else:
            self.sleeve_btn.setStyleSheet("""
                QPushButton {
                    background: qlineargradient(
                        x1:0, y1:0, x2:1, y2:1,
                        stop:0 #f43f5e, stop:0.35 #f59e0b, stop:0.7 #38bdf8, stop:1 #a855f7
                    );
                    border: 2px solid #ffffff;
                    border-radius: 11px;
                }
                QPushButton:hover {
                    border: 2.5px solid #fef08a;
                }
            """)

    def _set_sleeve_color(self, hex_color: str | None):
        normalized = None
        if hex_color:
            c = QColor(hex_color)
            if c.isValid():
                normalized = c.name()
        self.sleeve_color = normalized
        self._refresh_sleeve_btn_style()
        self.update_style()
        self.update()
        if self.binder_view and hasattr(self.binder_view, "update_slot_sleeve_color"):
            self.binder_view.update_slot_sleeve_color(self.page_index, self.slot_index, normalized)

    def _open_sleeve_color_menu(self):
        if not self.id_api:
            return
        menu = QMenu(self)
        pal = menu.palette()
        pal.setColor(QPalette.ColorRole.Window, QColor("#0f172a"))
        pal.setColor(QPalette.ColorRole.Base, QColor("#0f172a"))
        pal.setColor(QPalette.ColorRole.WindowText, QColor("#f8fafc"))
        pal.setColor(QPalette.ColorRole.Text, QColor("#f8fafc"))
        pal.setColor(QPalette.ColorRole.ButtonText, QColor("#f8fafc"))
        pal.setColor(QPalette.ColorRole.Highlight, QColor("#e25b70"))
        pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
        menu.setPalette(pal)
        menu.setStyleSheet("""
            QMenu {
                background-color: #0f172a;
                color: #f8fafc;
                border: 1.5px solid #f29ca4;
                border-radius: 10px;
                padding: 6px;
                font-size: 12px;
            }
            QMenu::item {
                padding: 6px 14px;
                border-radius: 6px;
                color: #f8fafc;
                background-color: transparent;
            }
            QMenu::item:selected {
                background-color: #e25b70;
                color: #ffffff;
            }
            QMenu::item:disabled {
                color: #64748b;
            }
            QMenu::separator {
                height: 1px;
                background: #334155;
                margin: 5px 6px;
            }
        """)

        from MyQtApp.config import load_settings
        saved_custom = load_settings().get("custom_colors", [])
        custom_hexes = [
            hx for hx in (saved_custom if isinstance(saved_custom, list) else [])
            if isinstance(hx, str) and QColor(hx).isValid()
        ]

        if custom_hexes:
            grid_container = QWidget(menu)
            grid_container.setStyleSheet("background: transparent;")
            grid = QGridLayout(grid_container)
            grid.setContentsMargins(6, 4, 6, 4)
            grid.setSpacing(6)

            active_hex = QColor(self.sleeve_color).name().lower() if self.sleeve_color else None
            for idx, hex_code in enumerate(custom_hexes):
                btn = QPushButton(grid_container)
                btn.setFixedSize(24, 24)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                c = QColor(hex_code)
                btn.setToolTip(c.name().upper())
                luma = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
                is_curr = bool(active_hex and active_hex == c.name().lower())
                if is_curr:
                    btn.setText("✓")
                txt_col = "#0f172a" if luma > 160 else "#ffffff"
                bd_col = "#38bdf8" if is_curr else ("rgba(15,23,42,0.45)" if luma > 160 else "rgba(255,255,255,0.45)")
                bd_w = "2.5px" if is_curr else "1.5px"
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background-color: {hex_code};
                        color: {txt_col};
                        font-weight: 800;
                        font-size: 11px;
                        border: {bd_w} solid {bd_col};
                        border-radius: 12px;
                    }}
                    QPushButton:hover {{
                        border: 2.5px solid #ffffff;
                    }}
                """)

                def _pick(_checked=False, hx=hex_code):
                    menu.close()
                    self._set_sleeve_color(hx)

                btn.clicked.connect(_pick)
                grid.addWidget(btn, idx // 4, idx % 4)

            w_act = QWidgetAction(menu)
            w_act.setDefaultWidget(grid_container)
            menu.addAction(w_act)
            menu.addSeparator()
        else:
            empty_lbl = QLabel(t("Sin colores personalizados"), menu)
            empty_lbl.setStyleSheet("color: #94a3b8; font-size: 11px; padding: 4px 10px; background: transparent;")
            w_empty = QWidgetAction(menu)
            w_empty.setDefaultWidget(empty_lbl)
            menu.addAction(w_empty)
            menu.addSeparator()

        act_more = QAction(t("Más colores..."), menu)

        def _pick_custom():
            initial = QColor(self.sleeve_color) if self.sleeve_color else QColor("#2563eb")
            chosen = QColorDialog.getColor(initial, self.window() or self, t("Cambiar color de fondo (sleeve)"))
            if chosen.isValid():
                self._set_sleeve_color(chosen.name())

        act_more.triggered.connect(_pick_custom)
        menu.addAction(act_more)

        act_clear = QAction(t("Quitar fondo"), menu)
        act_clear.setEnabled(bool(self.sleeve_color))
        act_clear.triggered.connect(lambda: self._set_sleeve_color(None))
        menu.addAction(act_clear)

        anchor = self.sleeve_btn.mapToGlobal(QPoint(0, self.sleeve_btn.height() + 2))
        menu.exec(anchor)

    def _on_slot_variant_changed(self, id_api, nueva_variante):
        self.variante = nueva_variante
        if self.binder_view and hasattr(self.binder_view, "update_slot_variant"):
            self.binder_view.update_slot_variant(self.page_index, self.slot_index, nueva_variante)

    def clear_card(self, animate_remove: bool = False):
        old_pix = None
        if animate_remove:
            try:
                from MyQtApp.config import load_settings
                if load_settings().get("animaciones", True) and self.pixmap() and not self.pixmap().isNull():
                    old_pix = self.pixmap().copy()
            except Exception:
                old_pix = None

        self.id_api = None
        self.nombre_archivo = None
        self.idioma = None
        self.variante = "Normal"
        self.sleeve_color = None
        self.carta_obj = None
        self._source_pixmap = None
        self.selected = False
        if self.variant_badge:
            self.variant_badge.hide()
        if self.info_btn:
            self.info_btn.hide()
        if self.lang_badge:
            self.lang_badge.hide()
        if self.sleeve_btn:
            self.sleeve_btn.hide()
        self.clear()
        self.update_style()

        if old_pix is not None and not old_pix.isNull():
            try:
                self._slide_out_overlay = CardSlideInOverlay(self, old_pix, reverse=True)
            except Exception as e:
                print(f"Error en animación de salida de carta: {e}")

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(PAGE_DRAG_MIME):
            p = self.parent()
            if p and hasattr(p, "set_page_drop_hover"):
                p.set_page_drop_hover(True)
            event.acceptProposedAction()
            return
        if event.mimeData().hasText():
            event.accept()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        p = self.parent()
        if p and hasattr(p, "set_page_drop_hover"):
            p.set_page_drop_hover(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        if event.mimeData().hasFormat(PAGE_DRAG_MIME):
            p = self.parent()
            if p and hasattr(p, "set_page_drop_hover"):
                p.set_page_drop_hover(False)
            try:
                src_page = int(bytes(event.mimeData().data(PAGE_DRAG_MIME)).decode("utf-8"))
            except Exception:
                event.ignore()
                return
            if self.binder_view and hasattr(self.binder_view, "swap_pages"):
                self.binder_view.swap_pages(src_page, self.page_index)
            event.acceptProposedAction()
            return
        try:
            card_id = event.mimeData().text()
            source_slot = event.mimeData().property("source_slot")
            nombre_archivo = event.mimeData().property("nombre_archivo")
            idioma = event.mimeData().property("idioma")
            variante = event.mimeData().property("variante") or "Normal"

            if card_id:
                if self.binder_view:
                    self.binder_view.handle_drop(
                        self.page_index,
                        self.slot_index,
                        card_id,
                        source_slot=source_slot,
                        nombre_archivo=nombre_archivo,
                        idioma=idioma,
                        variante=variante,
                    )
                event.accept()
        except Exception as e:
            print(f"Error en BinderSlot dropEvent: {e}")

    # Allow dragging FROM the slot too
    def mousePressEvent(self, event):
        if getattr(self.binder_view, "move_pages_mode", False) and event.button() == Qt.MouseButton.LeftButton:
            p = self.parent()
            if p and hasattr(p, "_begin_page_press"):
                p._begin_page_press(self.mapTo(p, event.position().toPoint()))
                event.accept()
                return
        try:
            if event.button() == Qt.MouseButton.LeftButton and self.id_api:
                self.drag_start_position = event.pos()
                self.long_press_timer.start(260)
        except Exception as e:
            print(f"Error en BinderSlot mousePressEvent: {e}")

    def mouseMoveEvent(self, event):
        if getattr(self.binder_view, "move_pages_mode", False):
            if event.buttons() & Qt.MouseButton.LeftButton:
                p = self.parent()
                if p and hasattr(p, "_handle_page_move"):
                    p._handle_page_move(self.mapTo(p, event.position().toPoint()))
                    event.accept()
                    return
            return
        try:
            if not self.id_api:
                return
            if not (event.buttons() & Qt.MouseButton.LeftButton):
                return
            if (
                getattr(self, "drag_start_position", None)
                and (event.pos() - self.drag_start_position).manhattanLength() >= QApplication.startDragDistance()
            ):
                self.long_press_timer.stop()

                drag = QDrag(self)
                mime_data = QMimeData()
                mime_data.setText(self.id_api)
                mime_data.setProperty("source", "binder")
                mime_data.setProperty("source_slot", f"{self.page_index}_{self.slot_index}")
                mime_data.setProperty("nombre_archivo", self.nombre_archivo)
                mime_data.setProperty("idioma", getattr(self, "idioma", "en") or "en")
                mime_data.setProperty("variante", getattr(self, "variante", "Normal") or "Normal")
                drag.setMimeData(mime_data)

                if self.pixmap() and not self.pixmap().isNull():
                    drag.setPixmap(scale_cached_pixmap(self.pixmap(), 80, 112, keep_aspect=True, smooth=True))
                    drag.setHotSpot(event.pos())

                drag.exec(Qt.DropAction.CopyAction)
        except Exception as e:
            print(f"Error en BinderSlot mouseMoveEvent: {e}")

    def enterEvent(self, event):
        self._is_hovered = True
        if getattr(self, "binder_type", "normal") == "toploader" or getattr(self, "single_page_mode", False):
            self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._is_hovered = False
        if getattr(self, "binder_type", "normal") == "toploader" or getattr(self, "single_page_mode", False):
            self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        if getattr(self, "binder_type", "normal") != "toploader":
            super().paintEvent(event)
            if getattr(self, "single_page_mode", False) and not self.id_api:
                painter = QPainter(self)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                is_dark = bool(load_settings().get("tema_oscuro", False))
                if self._is_hovered:
                    plus_col = QColor("#f56b7b")
                else:
                    plus_col = QColor(244, 143, 177, 155) if is_dark else QColor(232, 134, 162, 195)
                pen = QPen(plus_col, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                cx = self.width() / 2.0
                cy = self.height() / 2.0
                arm = max(6.5, min(14.0, min(self.width(), self.height()) * 0.10))
                painter.drawLine(QPointF(cx - arm, cy), QPointF(cx + arm, cy))
                painter.drawLine(QPointF(cx, cy - arm), QPointF(cx, cy + arm))
                painter.end()
            return

        rect = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        outer_path = QPainterPath()
        outer_path.addRoundedRect(rect, 4.5, 4.5)

        # 1. Capa trasera dentro del estuche: funda mate (sleeve) si fue asignada (Issue #78)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self.id_api and self.sleeve_color:
            sc_obj = QColor(self.sleeve_color)
            if sc_obj.isValid():
                sleeve_rect = rect.adjusted(3.5, 4.5, -3.5, -4.5)
                sgrad = QLinearGradient(sleeve_rect.left(), sleeve_rect.top(), sleeve_rect.left(), sleeve_rect.bottom())
                sgrad.setColorAt(0.0, sc_obj.lighter(110))
                sgrad.setColorAt(0.5, sc_obj)
                sgrad.setColorAt(1.0, sc_obj.darker(112))
                painter.setBrush(sgrad)
                painter.setPen(QPen(sc_obj.darker(135), 1.2))
                painter.drawRoundedRect(sleeve_rect, 3.5, 3.5)
        elif self.id_api:
            painter.setBrush(QColor(15, 23, 42, 42))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(rect.adjusted(3.0, 4.0, -3.0, -4.0), 3.0, 3.0)
        painter.end()

        # 2. Dibujar el QPixmap de la carta centrado encima de la sleeve
        super().paintEvent(event)

        # 3. Estuche rígido acrílico TopLoader encima de la carta (paredes, abertura superior y brillo)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setClipPath(outer_path)

        # Velo sutil de policarbonato transparente azul-hielo
        base_tint = QColor(186, 230, 253, 30 if self._is_hovered and not self.id_api else 18)
        painter.fillRect(rect, base_tint)

        # Paredes gruesas soldadas en lados (3.5px) y base inferior (4.5px)
        wall_col = QColor(186, 230, 253, 88)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(wall_col)
        painter.drawRect(QRectF(rect.left(), rect.top() + 3.0, 3.5, rect.height() - 3.0))
        painter.drawRect(QRectF(rect.right() - 3.5, rect.top() + 3.0, 3.5, rect.height() - 3.0))
        painter.drawRect(QRectF(rect.left(), rect.bottom() - 4.5, rect.width(), 4.5))

        # Labio de carga superior (abertura TopLoader: doble canto recto translucido)
        lip_col = QColor(224, 242, 254, 175)
        painter.setPen(QPen(lip_col, 1.3))
        painter.drawLine(QPointF(rect.left() + 2.0, rect.top() + 0.8), QPointF(rect.right() - 2.0, rect.top() + 0.8))
        painter.setPen(QPen(QColor(255, 255, 255, 130), 1.0))
        painter.drawLine(QPointF(rect.left() + 3.5, rect.top() + 3.6), QPointF(rect.right() - 3.5, rect.top() + 3.6))

        # Línea interna de cavidad
        cavity = rect.adjusted(3.5, 3.8, -3.5, -4.5)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255, 95), 0.9))
        painter.drawRoundedRect(cavity, 2.5, 2.5)

        if not self.id_api:
            dash_col = QColor("#7dd3fc") if self._is_hovered else QColor(186, 230, 253, 105)
            painter.setPen(QPen(dash_col, 1.2, Qt.PenStyle.DashLine))
            painter.drawRoundedRect(cavity.adjusted(3.0, 3.0, -3.0, -3.0), 2.5, 2.5)
            lbl_font = QFont("Segoe UI", 6, QFont.Weight.Bold)
            painter.setFont(lbl_font)
            painter.setPen(QColor(224, 242, 254, 150 if self._is_hovered else 95))
            painter.drawText(rect.adjusted(4, 6, -4, -6), Qt.AlignmentFlag.AlignCenter, "TOPLOADER")

        # Reflejo diagonal especular de acrílico rígido
        glare = QLinearGradient(rect.left(), rect.top(), rect.right() * 0.85, rect.bottom() * 0.75)
        glare.setColorAt(0.0, QColor(255, 255, 255, 34))
        glare.setColorAt(0.32, QColor(255, 255, 255, 12))
        glare.setColorAt(0.55, QColor(255, 255, 255, 0))
        glare.setColorAt(1.0, QColor(255, 255, 255, 14))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glare)
        painter.drawRect(rect)

        painter.setClipping(False)

        # Borde exterior rígido o resaltado de selección
        if self.selected and self.id_api:
            painter.setBrush(QColor(225, 29, 72, 48))
            painter.setPen(QPen(QColor("#f43f5e"), 3.0))
            painter.drawRoundedRect(rect, 4.5, 4.5)
        else:
            ext_col = QColor("#7dd3fc") if self._is_hovered else QColor(147, 197, 253, 175)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(ext_col, 1.4))
            painter.drawRoundedRect(rect, 4.5, 4.5)
        painter.end()

    def mouseReleaseEvent(self, event):
        if getattr(self.binder_view, "move_pages_mode", False) and event.button() == Qt.MouseButton.LeftButton:
            p = self.parent()
            if p and hasattr(p, "_finish_page_release"):
                p._finish_page_release(self.mapTo(p, event.position().toPoint()))
                event.accept()
                return
        if event.button() == Qt.MouseButton.LeftButton:
            if self.long_press_timer.isActive():
                self.long_press_timer.stop()
                if self.id_api:
                    self.set_selected(not self.selected)
        super().mouseReleaseEvent(event)


class BinderPage(QWidget):
    def __init__(
        self,
        page_index,
        binder_view,
        rows,
        cols,
        slot_w,
        slot_h,
        card_w,
        card_h,
        is_left=True,
        interior_color=None,
        binder_type="normal",
        slot_spacing=10,
        page_margin=10,
        single_page_mode=False,
        binding_strip_w=0,
        parent=None,
    ):
        super().__init__(parent)
        self.page_index = page_index
        self.binder_view = binder_view
        self.rows = rows
        self.cols = cols
        self.slot_w = int(slot_w)
        self.slot_h = int(slot_h)
        self.card_w = int(card_w)
        self.card_h = int(card_h)
        self.slot_spacing = int(slot_spacing)
        self.page_margin = int(page_margin)
        self.single_page_mode = bool(single_page_mode)
        self.binding_strip_w = int(binding_strip_w) if self.single_page_mode else 0
        self.is_left = is_left
        self.interior_color = interior_color or "#18181e"
        self.binder_type = "toploader" if binder_type == "toploader" else "normal"
        self._move_mode = False
        self._move_selected = False
        self._page_drop_hover = False
        self._page_drag_start = None

        self.setAcceptDrops(True)

        self.grid_layout = QGridLayout(self)
        self.grid_layout.setSpacing(self.slot_spacing)
        self.grid_layout.setContentsMargins(
            self.page_margin,
            self.page_margin,
            self.page_margin + self.binding_strip_w,
            self.page_margin,
        )

        self.slots = []
        for r in range(rows):
            for c in range(cols):
                slot_idx = r * cols + c
                slot = BinderSlot(
                    page_index,
                    slot_idx,
                    parent=self,
                    binder_view=binder_view,
                    slot_w=self.slot_w,
                    slot_h=self.slot_h,
                    card_w=self.card_w,
                    card_h=self.card_h,
                    binder_type=self.binder_type,
                    single_page_mode=self.single_page_mode,
                )
                self.grid_layout.addWidget(slot, r, c)
                self.slots.append(slot)

        self._apply_page_fixed_size()

        self.page_move_handle = QLabel(f"⇄ {t('Hoja')} {self.page_index + 1} · {t('Arrastrar')}", self)
        self.page_move_handle.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.page_move_handle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.page_move_handle.adjustSize()
        self.page_move_handle.hide()
        self._refresh_move_handle_style()

    def _apply_page_fixed_size(self):
        w = self.cols * self.slot_w + (self.cols - 1) * self.slot_spacing + 2 * self.page_margin + self.binding_strip_w
        h = self.rows * self.slot_h + (self.rows - 1) * self.slot_spacing + 2 * self.page_margin
        self.setFixedSize(w, h)

    def set_slot_dimensions(
        self,
        slot_w: int,
        slot_h: int,
        card_w: int,
        card_h: int,
        slot_spacing: int = 10,
        page_margin: int = 10,
        binding_strip_w: int | None = None,
    ):
        """Redimensiona la hoja y todos sus bolsillos de forma responsiva."""
        self.slot_w = int(slot_w)
        self.slot_h = int(slot_h)
        self.card_w = int(card_w)
        self.card_h = int(card_h)
        self.slot_spacing = int(slot_spacing)
        self.page_margin = int(page_margin)
        if binding_strip_w is not None and self.single_page_mode:
            self.binding_strip_w = int(binding_strip_w)

        self.grid_layout.setSpacing(self.slot_spacing)
        self.grid_layout.setContentsMargins(
            self.page_margin,
            self.page_margin,
            self.page_margin + self.binding_strip_w,
            self.page_margin,
        )
        for slot in self.slots:
            slot.set_slot_dimensions(self.slot_w, self.slot_h, self.card_w, self.card_h)
        self._apply_page_fixed_size()
        self._position_move_handle()
        self.update()

    def _refresh_move_handle_style(self):
        if self._move_selected:
            txt = f"⇄ {t('Hoja')} {self.page_index + 1} ({t('Seleccionada')})"
            bg = "rgba(245, 158, 11, 235)"
            bd = "#fef08a"
        else:
            txt = f"⇄ {t('Hoja')} {self.page_index + 1} · {t('Arrastrar')}"
            bg = "rgba(2, 132, 199, 225)"
            bd = "#bae6fd"
        self.page_move_handle.setText(txt)
        self.page_move_handle.setStyleSheet(f"""
            QLabel {{
                background-color: {bg};
                color: #ffffff;
                border: 1.5px solid {bd};
                border-radius: 10px;
                padding: 3px 12px;
                font-size: 11px;
                font-weight: 800;
            }}
        """)
        self.page_move_handle.adjustSize()
        self._position_move_handle()

    def _position_move_handle(self):
        if hasattr(self, "page_move_handle") and self.page_move_handle:
            hw = self.page_move_handle.width()
            hx = max(6, (self.width() - hw) // 2)
            self.page_move_handle.move(hx, 8)
            self.page_move_handle.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._position_move_handle()

    def set_move_mode(self, enabled: bool, selected: bool = False):
        self._move_mode = bool(enabled)
        self._move_selected = bool(enabled and selected)
        if not self._move_mode:
            self._page_drop_hover = False
            self._page_drag_start = None
            self.page_move_handle.hide()
            self.unsetCursor()
        else:
            self._refresh_move_handle_style()
            self.page_move_handle.show()
            self.page_move_handle.raise_()
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.update()

    def set_page_drop_hover(self, hovering: bool):
        val = bool(hovering)
        if self._page_drop_hover != val:
            self._page_drop_hover = val
            self.update()

    def _begin_page_press(self, pos: QPoint):
        if self._move_mode:
            self._page_drag_start = pos

    def _handle_page_move(self, pos: QPoint):
        if not self._move_mode or self._page_drag_start is None:
            return
        if (pos - self._page_drag_start).manhattanLength() >= QApplication.startDragDistance():
            self._page_drag_start = None
            drag = QDrag(self)
            mime = QMimeData()
            mime.setData(PAGE_DRAG_MIME, str(self.page_index).encode("utf-8"))
            drag.setMimeData(mime)
            pix = self.grab()
            if not pix.isNull():
                thumb = scale_cached_pixmap(pix, 118, 160, keep_aspect=True, smooth=True)
                drag.setPixmap(thumb)
                drag.setHotSpot(QPoint(thumb.width() // 2, thumb.height() // 2))
            drag.exec(Qt.DropAction.MoveAction)

    def _finish_page_release(self, _pos: QPoint):
        if self._move_mode and self._page_drag_start is not None:
            self._page_drag_start = None
            if self.binder_view and hasattr(self.binder_view, "on_page_move_clicked"):
                self.binder_view.on_page_move_clicked(self.page_index)

    def mousePressEvent(self, event):
        if self._move_mode and event.button() == Qt.MouseButton.LeftButton:
            self._begin_page_press(event.position().toPoint())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._move_mode and (event.buttons() & Qt.MouseButton.LeftButton):
            self._handle_page_move(event.position().toPoint())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._move_mode and event.button() == Qt.MouseButton.LeftButton:
            self._finish_page_release(event.position().toPoint())
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(PAGE_DRAG_MIME):
            self.set_page_drop_hover(True)
            event.acceptProposedAction()
            return
        event.ignore()

    def dragLeaveEvent(self, event):
        self.set_page_drop_hover(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self.set_page_drop_hover(False)
        if event.mimeData().hasFormat(PAGE_DRAG_MIME):
            try:
                src_page = int(bytes(event.mimeData().data(PAGE_DRAG_MIME)).decode("utf-8"))
            except Exception:
                event.ignore()
                return
            if self.binder_view and hasattr(self.binder_view, "swap_pages"):
                self.binder_view.swap_pages(src_page, self.page_index)
            event.acceptProposedAction()
            return
        event.ignore()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)

        if getattr(self, "single_page_mode", False):
            is_dark = bool(load_settings().get("tema_oscuro", False))
            radius = 16.0
            clip_path = QPainterPath()
            clip_path.addRoundedRect(rect, radius, radius)

            grad = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.bottom())
            if is_dark:
                grad.setColorAt(0.0, QColor("#251e2c"))
                grad.setColorAt(1.0, QColor("#1b1622"))
                border_col = QColor(244, 143, 177, 56)
                hatch_col = QColor(244, 143, 177, 44)
                seam_col = QColor(244, 143, 177, 65)
            else:
                grad.setColorAt(0.0, QColor("#fcecf1"))
                grad.setColorAt(1.0, QColor("#f9e1e9"))
                border_col = QColor("#f2c8d5")
                hatch_col = QColor(214, 128, 152, 68)
                seam_col = QColor(214, 128, 152, 95)

            painter.fillPath(clip_path, grad)

            # Franja lateral muy sutil de encuadernación en el borde derecho
            strip_w = max(0, int(self.binding_strip_w))
            if strip_w >= 6:
                painter.save()
                painter.setClipPath(clip_path)
                strip_x = rect.right() - strip_w
                strip_bg = QColor(255, 255, 255, 10) if is_dark else QColor(235, 165, 185, 20)
                painter.fillRect(QRectF(strip_x, rect.top(), strip_w + 1.0, rect.height()), strip_bg)

                dot_pen = QPen(QColor(244, 143, 177, 45) if is_dark else QColor(214, 128, 152, 62), 1.1, Qt.PenStyle.DotLine)
                painter.setPen(dot_pen)
                painter.drawLine(QPointF(strip_x, rect.top() + 10.0), QPointF(strip_x, rect.bottom() - 10.0))
                painter.restore()

            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(border_col, 1.4))
            painter.drawRoundedRect(rect, radius, radius)

            if self._page_drop_hover:
                painter.setBrush(QColor(56, 189, 248, 48))
                painter.setPen(QPen(QColor("#38bdf8"), 3.0))
                painter.drawRoundedRect(rect.adjusted(1.5, 1.5, -1.5, -1.5), radius, radius)
            elif self._move_selected:
                painter.setBrush(QColor(245, 158, 11, 26))
                painter.setPen(QPen(QColor("#f59e0b"), 3.0))
                painter.drawRoundedRect(rect.adjusted(1.5, 1.5, -1.5, -1.5), radius, radius)
            elif self._move_mode:
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor(56, 189, 248, 150), 1.8, Qt.PenStyle.DashLine))
                painter.drawRoundedRect(rect.adjusted(1.5, 1.5, -1.5, -1.5), radius, radius)
            painter.end()
            return

        # Base de hoja personalizable estilo Ultra PRO (negro mate por defecto o color elegido)
        base_col = QColor(self.interior_color)
        if not base_col.isValid():
            base_col = QColor(24, 24, 30)
        c_top = base_col.lighter(120)
        c_top.setAlpha(242)
        c_mid = QColor(base_col)
        c_mid.setAlpha(246)
        c_bot = base_col.darker(122)
        c_bot.setAlpha(250)

        luma = 0.299 * base_col.red() + 0.587 * base_col.green() + 0.114 * base_col.blue()
        seam_col = QColor(20, 20, 30, 50) if luma > 155 else QColor(255, 255, 255, 26)
        border_col = QColor(20, 20, 30, 70) if luma > 155 else QColor(255, 255, 255, 40)

        sheet_grad = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.bottom())
        sheet_grad.setColorAt(0.0, c_top)
        sheet_grad.setColorAt(0.5, c_mid)
        sheet_grad.setColorAt(1.0, c_bot)
        painter.setBrush(sheet_grad)
        painter.setPen(QPen(border_col, 1.2))
        painter.drawRoundedRect(rect, 7, 7)

        is_toploader = getattr(self, "binder_type", "normal") == "toploader"
        if is_toploader:
            # Divisiones reforzadas termoselladas de hoja para TopLoader (doble costura acrílica)
            weld_outer = QPen(QColor(147, 197, 253, 85), 2.2)
            weld_inner = QPen(QColor(224, 242, 254, 55), 0.8, Qt.PenStyle.DashLine)
            if self.cols > 1:
                for c in range(1, self.cols):
                    x = rect.left() + (rect.width() * c / self.cols)
                    painter.setPen(weld_outer)
                    painter.drawLine(QPointF(x, rect.top() + 5), QPointF(x, rect.bottom() - 5))
                    painter.setPen(weld_inner)
                    painter.drawLine(QPointF(x, rect.top() + 5), QPointF(x, rect.bottom() - 5))
            if self.rows > 1:
                for r in range(1, self.rows):
                    y = rect.top() + (rect.height() * r / self.rows)
                    painter.setPen(weld_outer)
                    painter.drawLine(QPointF(rect.left() + 5, y), QPointF(rect.right() - 5, y))
                    painter.setPen(weld_inner)
                    painter.drawLine(QPointF(rect.left() + 5, y), QPointF(rect.right() - 5, y))
        else:
            seam_pen = QPen(seam_col, 1.0, Qt.PenStyle.DotLine)
            painter.setPen(seam_pen)
            if self.cols > 1:
                for c in range(1, self.cols):
                    x = rect.left() + (rect.width() * c / self.cols)
                    painter.drawLine(QPointF(x, rect.top() + 6), QPointF(x, rect.bottom() - 6))
            if self.rows > 1:
                for r in range(1, self.rows):
                    y = rect.top() + (rect.height() * r / self.rows)
                    painter.drawLine(QPointF(rect.left() + 6, y), QPointF(rect.right() - 6, y))

        sheen = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.bottom())
        sheen.setColorAt(0.0, QColor(255, 255, 255, 22))
        sheen.setColorAt(0.30, QColor(255, 255, 255, 5))
        sheen.setColorAt(0.55, QColor(255, 255, 255, 14))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(sheen)
        painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 6, 6)

        if is_toploader:
            stamp_rect = QRectF(
                rect.left() + 7 if self.is_left else rect.right() - 63,
                rect.bottom() - 16,
                56,
                11,
            )
            painter.setBrush(QColor(147, 197, 253, 38))
            painter.setPen(QPen(QColor(186, 230, 253, 120), 0.8))
            painter.drawRoundedRect(stamp_rect, 3, 3)
            painter.setFont(QFont("Segoe UI", 5, QFont.Weight.Bold))
            painter.setPen(QColor(224, 242, 254, 170))
            painter.drawText(stamp_rect, Qt.AlignmentFlag.AlignCenter, "TOPLOADER")
        else:
            hx = rect.left() + 12 if self.is_left else rect.right() - 12
            hy = rect.bottom() - 12
            holo = QLinearGradient(hx - 5, hy - 5, hx + 5, hy + 5)
            holo.setColorAt(0.0, QColor(180, 230, 255, 110))
            holo.setColorAt(0.5, QColor(255, 200, 240, 125))
            holo.setColorAt(1.0, QColor(210, 255, 210, 110))
            painter.setBrush(holo)
            painter.setPen(QPen(QColor(255, 255, 255, 90), 0.8))
            painter.drawEllipse(QPointF(hx, hy), 4.5, 4.5)

        if self._page_drop_hover:
            painter.setBrush(QColor(56, 189, 248, 52))
            painter.setPen(QPen(QColor("#38bdf8"), 3.0))
            painter.drawRoundedRect(rect.adjusted(1.5, 1.5, -1.5, -1.5), 7, 7)
        elif self._move_selected:
            painter.setBrush(QColor(245, 158, 11, 28))
            painter.setPen(QPen(QColor("#f59e0b"), 3.0))
            painter.drawRoundedRect(rect.adjusted(1.5, 1.5, -1.5, -1.5), 7, 7)
        elif self._move_mode:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(56, 189, 248, 150), 1.6, Qt.PenStyle.DashLine))
            painter.drawRoundedRect(rect.adjusted(1.5, 1.5, -1.5, -1.5), 7, 7)

    def get_slot(self, slot_index):
        if 0 <= slot_index < len(self.slots):
            return self.slots[slot_index]
        return None


class SinglePageSheetFrame(QWidget):
    """
    Contenedor de Vista Zoom por página individual: renderiza exactamente media carpeta real
    (borde de cuero con costura, grosor de hojas, color interior y anillas en el lomo)
    respetando el tema, color de hojas y tipo (normal/toploader) configurados en el binder.
    """

    def __init__(
        self,
        design: str = "Charizard Fuego",
        color: str = "auto",
        interior_color: str | None = None,
        binder_type: str = "normal",
        is_left: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.design = design
        self.color = color
        self.interior_color = interior_color or "#18181e"
        self.binder_type = "toploader" if binder_type == "toploader" else "normal"
        self.is_left = bool(is_left)
        self.base_color, self.spine_color, self.accent_color = resolve_binder_palette(design, color)
        self.page_widget: BinderPage | None = None

        self.sheet_layout = QHBoxLayout(self)
        self.sheet_layout.setContentsMargins(66, 14, 66, 16)
        self.sheet_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def set_page_widget(self, page_widget: BinderPage):
        self.page_widget = page_widget
        self.sheet_layout.addWidget(page_widget, 0, Qt.AlignmentFlag.AlignCenter)

    def get_frame_rect(self) -> QRectF:
        """Retorna el rectángulo visual de la media carpeta alrededor de la página."""
        if self.page_widget is None or not self.page_widget.isVisible():
            return QRectF()
        pg = QRectF(self.page_widget.geometry())
        outer_pad = 22.0
        spine_pad = 22.0
        if self.is_left:
            return QRectF(pg.left() - outer_pad, pg.top() - 16.0, pg.width() + outer_pad + spine_pad, pg.height() + 34.0)
        return QRectF(pg.left() - spine_pad, pg.top() - 16.0, pg.width() + outer_pad + spine_pad, pg.height() + 34.0)

    def paintEvent(self, event):
        if self.page_widget is None or not self.page_widget.isVisible():
            return
        pg = QRectF(self.page_widget.geometry())
        outer_pad = 24.0
        spine_pad = 22.0
        half_w = pg.width() + outer_pad + spine_pad
        full_h = pg.height() + 34.0
        top_y = pg.top() - 16.0

        if self.is_left:
            # Página izquierda (pares: 2, 4, 6...): borde de cuero a la izquierda, lomo y anillas a la derecha
            board_rect = QRectF(pg.left() - outer_pad, top_y, half_w * 2.0, full_h)
            clip_rect = QRectF(pg.left() - outer_pad - 6.0, top_y - 4.0, half_w + 6.0, full_h + 12.0)
        else:
            # Página derecha (impares: 1, 3, 5...): lomo y anillas a la izquierda, borde de cuero a la derecha
            board_rect = QRectF(pg.left() - spine_pad - half_w, top_y, half_w * 2.0, full_h)
            clip_rect = QRectF(pg.left() - spine_pad, top_y - 4.0, half_w + 6.0, full_h + 12.0)

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setClipRect(clip_rect)
        _paint_binder_board_background(
            painter,
            board_rect,
            self.base_color,
            self.spine_color,
            self.accent_color,
            draw_rings=True,
            hover_corner=None,
            interior_color=self.interior_color,
            binder_type=self.binder_type,
        )
        painter.end()


class FloatingSideNavButton(QPushButton):
    """Botón circular flotante lateral (‹ / ›) para cambiar de página sin tapar cartas."""

    def __init__(self, symbol: str, tooltip_text: str, parent=None):
        super().__init__(symbol, parent)
        self.setFixedSize(42, 42)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tooltip_text)
        self.apply_theme()

    def apply_theme(self):
        is_dark = bool(load_settings().get("tema_oscuro", False))
        if is_dark:
            self.setStyleSheet("""
                QPushButton {
                    background-color: rgba(30, 24, 42, 225);
                    color: #f8fafc;
                    font-size: 20px;
                    font-weight: 700;
                    border: 1.5px solid rgba(244, 143, 177, 0.45);
                    border-radius: 21px;
                    padding-bottom: 2px;
                }
                QPushButton:hover:enabled {
                    background-color: #f56b7b;
                    border-color: #fda4af;
                    color: #ffffff;
                }
                QPushButton:disabled {
                    background-color: rgba(30, 24, 42, 95);
                    border-color: rgba(255, 255, 255, 0.10);
                    color: rgba(255, 255, 255, 0.25);
                }
            """)
        else:
            self.setStyleSheet("""
                QPushButton {
                    background-color: rgba(255, 255, 255, 238);
                    color: #5a2a3a;
                    font-size: 20px;
                    font-weight: 700;
                    border: 1.5px solid #f2b8c3;
                    border-radius: 21px;
                    padding-bottom: 2px;
                }
                QPushButton:hover:enabled {
                    background-color: #f56b7b;
                    border-color: #d44854;
                    color: #ffffff;
                }
                QPushButton:disabled {
                    background-color: rgba(255, 255, 255, 130);
                    border-color: rgba(242, 184, 195, 110);
                    color: rgba(90, 42, 58, 70);
                }
            """)


class BinderInsideCoverWidget(QFrame):
    """
    Cara interior de la tapa delantera del Binder en el primer pliego (Issue #57 y #59).
    Replica el mismo tamaño que BinderPage y permite editar su decoración, color, bolsillo y emblema.
    """

    edit_inside_requested = pyqtSignal()

    def __init__(
        self,
        rows,
        cols,
        slot_w,
        slot_h,
        folder_name="Mi Binder",
        interior_color=None,
        advanced_design=None,
        locked: bool = False,
        slot_spacing: int = 10,
        page_margin: int = 10,
        parent=None,
    ):
        super().__init__(parent)
        self.rows = int(rows)
        self.cols = int(cols)
        self.folder_name = folder_name or "Mi Binder"
        self.interior_color = interior_color or "#18181e"
        self.advanced_design = advanced_design
        self.locked = bool(locked)
        w = self.cols * int(slot_w) + (self.cols - 1) * int(slot_spacing) + 2 * int(page_margin)
        h = self.rows * int(slot_h) + (self.rows - 1) * int(slot_spacing) + 2 * int(page_margin)
        self.setFixedSize(w, h)

        self.btn_edit_inside = QPushButton(t("Editar portada"), self)
        self.btn_edit_inside.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_edit_inside.setToolTip(t("Personalizar el interior de la portada del binder (stickers, color, texto)"))
        self.btn_edit_inside.setStyleSheet("""
            QPushButton {
                background-color: rgba(15, 23, 42, 0.72);
                color: #f8fafc;
                border: 1px solid rgba(255, 255, 255, 0.28);
                border-radius: 8px;
                padding: 4px 10px;
                font-size: 11px;
                font-weight: 700;
            }
            QPushButton:hover {
                background-color: #f56b7b;
                border-color: #ffffff;
                color: #ffffff;
            }
        """)
        self.btn_edit_inside.adjustSize()
        self.btn_edit_inside.move(max(12, w - self.btn_edit_inside.width() - 12), 12)
        self.btn_edit_inside.clicked.connect(self.edit_inside_requested.emit)
        self.btn_edit_inside.setVisible(not self.locked)

    def set_slot_dimensions(
        self,
        slot_w: int,
        slot_h: int,
        slot_spacing: int = 10,
        page_margin: int = 10,
    ):
        """Redimensiona el interior de la portada para igualar el tamaño responsivo de BinderPage."""
        w = self.cols * int(slot_w) + (self.cols - 1) * int(slot_spacing) + 2 * int(page_margin)
        h = self.rows * int(slot_h) + (self.rows - 1) * int(slot_spacing) + 2 * int(page_margin)
        self.setFixedSize(w, h)
        self.btn_edit_inside.move(max(12, w - self.btn_edit_inside.width() - 12), 12)
        self.update()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and not self.locked:
            self.edit_inside_requested.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
            render_inside_cover_surface(
                painter,
                rect,
                self.interior_color,
                self.folder_name,
                advanced_design=self.advanced_design,
                include_advanced=True,
            )
        finally:
            painter.end()
