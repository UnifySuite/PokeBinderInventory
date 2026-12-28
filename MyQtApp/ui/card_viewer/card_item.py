"""Tarjeta interactiva de grilla (CardItemWidget) y etiqueta clickable con brillo y zoom 3D."""

from PyQt6.QtCore import (
    QEasingCurve,
    QParallelAnimationGroup,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    QTimer,
    Qt,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PyQt6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from MyQtApp.app.getImgs import (
    get_hd_pixmap,
    get_pixmap_from_zip,
    get_variant_image_url,
    get_webp_pixmap,
)
from MyQtApp.config import (
    VARIANT_COLOR_MAP,
    normalize_variant_name,
    parse_card_variants,
)
from MyQtApp.i18n import language_manager
from MyQtApp.ui.card_viewer.badges import (
    LanguageBadgeLabel,
    VariantBadgeButton,
    VariantTagLabel,
)
from MyQtApp.ui.card_viewer.detail_dialog import InfoIconLabel
from MyQtApp.ui.card_viewer.zoom_overlay import CardZoomOverlay


class ClickableLabel(QLabel):
    clicked = pyqtSignal(object, str)

    def __init__(self, id_carta, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.id_carta = id_carta
        self.seleccionada = False
        self._press_pos = None
        self._press_timer = QTimer(self)
        self._press_timer.setSingleShot(True)
        self._press_timer.timeout.connect(self._on_long_press)
        self._is_long_press = False
        self._hovered = False
        self._hover_nx = 0.5
        self._hover_ny = 0.5
        self._variante = "Normal"
        self._has_distinct_variant_scan = False
        self.setMouseTracking(True)

    def set_variant_visual(self, variante: str, has_distinct_scan: bool = False):
        self._variante = normalize_variant_name(variante)
        self._has_distinct_variant_scan = bool(has_distinct_scan)
        self.update()

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        try:
            if event.button() == Qt.MouseButton.LeftButton:
                self._is_long_press = False
                self._press_pos = event.pos()
                self._press_timer.start(450)
            super().mousePressEvent(event)
        except Exception as e:
            print(f"Error en mousePressEvent: {e}")

    def mouseMoveEvent(self, event):
        try:
            w = max(1, self.width())
            h = max(1, self.height())
            self._hovered = True
            self._hover_nx = max(0.0, min(1.0, event.position().x() / w))
            self._hover_ny = max(0.0, min(1.0, event.position().y() / h))
            self.update()
            if self._press_timer.isActive() and self._press_pos is not None:
                if (event.pos() - self._press_pos).manhattanLength() > 10:
                    self._press_timer.stop()
            super().mouseMoveEvent(event)
        except Exception as e:
            print(f"Error en mouseMoveEvent: {e}")

    def paintEvent(self, event):
        super().paintEvent(event)
        var_name = getattr(self, "_variante", "Normal")
        has_scan = getattr(self, "_has_distinct_variant_scan", False)
        needs_foil_cue = var_name != "Normal" and not has_scan
        if not self._hovered and not needs_foil_cue:
            return
        w = float(self.width())
        h = float(self.height())
        if w <= 4.0 or h <= 4.0:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0.0, 0.0, w, h), 6.0, 6.0)
        painter.setClipPath(clip)

        if needs_foil_cue:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Screen)
            if var_name in ("Holográfica Reverse", "Cracked Ice Holo", "Confetti Holo", "Pokeball", "Masterball"):
                rev_rect = QRectF(w * 0.06, h * 0.50, w * 0.88, h * 0.43)
                g = QLinearGradient(rev_rect.topLeft(), rev_rect.bottomRight())
                g.setColorAt(0.0, QColor(148, 163, 184, 34))
                g.setColorAt(0.45, QColor(255, 255, 255, 52))
                g.setColorAt(1.0, QColor(125, 211, 252, 34))
                painter.setBrush(g)
                painter.drawRoundedRect(rev_rect, 4.0, 4.0)
                if var_name in ("Pokeball", "Masterball"):
                    bcx, bcy = w * 0.50, h * 0.69
                    br = min(w, h) * 0.19
                    accent = QColor(232, 121, 249, 76) if var_name == "Masterball" else QColor(248, 113, 113, 72)
                    painter.setPen(QPen(accent, max(1.2, w * 0.014)))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawEllipse(QPointF(bcx, bcy), br, br)
                    painter.drawLine(QPointF(bcx - br, bcy), QPointF(bcx - br * 0.34, bcy))
                    painter.drawLine(QPointF(bcx + br * 0.34, bcy), QPointF(bcx + br, bcy))
                    painter.drawEllipse(QPointF(bcx, bcy), br * 0.32, br * 0.32)
            elif var_name in ("Holográfica", "Cosmo Holo", "1ª Edición"):
                art_rect = QRectF(w * 0.08, h * 0.12, w * 0.84, h * 0.38)
                g = QLinearGradient(art_rect.topLeft(), art_rect.bottomRight())
                g.setColorAt(0.0, QColor(125, 211, 252, 32))
                g.setColorAt(0.5, QColor(244, 114, 182, 36))
                g.setColorAt(1.0, QColor(253, 224, 71, 32))
                painter.setBrush(g)
                painter.drawRoundedRect(art_rect, 3.0, 3.0)
            elif var_name == "Full Art":
                g = QLinearGradient(0.0, 0.0, w, h)
                g.setColorAt(0.0, QColor(125, 211, 252, 24))
                g.setColorAt(0.5, QColor(232, 121, 249, 28))
                g.setColorAt(1.0, QColor(253, 224, 71, 24))
                painter.setBrush(g)
                painter.drawRect(QRectF(0.0, 0.0, w, h))

        if self._hovered:
            gx = self._hover_nx * w
            gy = self._hover_ny * h
            glare = QRadialGradient(gx, gy, max(w, h) * 0.72)
            glare.setColorAt(0.0, QColor(255, 255, 255, 110))
            glare.setColorAt(0.35, QColor(255, 255, 255, 54))
            glare.setColorAt(0.68, QColor(255, 255, 255, 18))
            glare.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Overlay)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(glare)
            painter.drawRect(QRectF(0.0, 0.0, w, h))

            vinfo = VARIANT_COLOR_MAP.get(var_name, VARIANT_COLOR_MAP["Normal"])
            rim_col = QColor(vinfo["border"]) if var_name != "Normal" else QColor(255, 255, 255)
            rim_col.setAlpha(125 if var_name != "Normal" else 95)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Screen)
            painter.setPen(QPen(rim_col, 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(0.75, 0.75, w - 1.5, h - 1.5), 6.0, 6.0)
        painter.end()

    def mouseReleaseEvent(self, event):
        try:
            if event.button() == Qt.MouseButton.LeftButton:
                if self._press_timer.isActive():
                    self._press_timer.stop()
                    self.ejecutar_animacion_burbuja()
                    self.clicked.emit(self, self.id_carta)
                elif self._is_long_press:
                    self._is_long_press = False
            super().mouseReleaseEvent(event)
        except Exception as e:
            print(f"Error en mouseReleaseEvent: {e}")

    def _on_long_press(self):
        self._is_long_press = True
        parent_win = self.window()
        if not parent_win:
            return

        pix = self.pixmap()
        nombre_archivo = None
        set_id = None
        number = None
        idioma = None
        rarity = None
        especial_type = None
        variante = None
        tag = None
        stage = None
        trainer = None

        if self.id_carta:
            parent_widget = self.parent()
            carta_obj = getattr(parent_widget, "carta", None) if parent_widget else None
            variante = getattr(parent_widget, "variante", None) if parent_widget else None
            if not variante and parent_widget and getattr(parent_widget, "variant_badge", None):
                variante = getattr(parent_widget.variant_badge, "variante_actual", None)
            nombre = getattr(carta_obj, "nombre", None)
            idioma = getattr(carta_obj, "idioma", None)
            rarity = getattr(carta_obj, "rarity", None)
            especial_type = getattr(carta_obj, "especial_type", None)
            tag = getattr(carta_obj, "tag", None)
            stage = getattr(carta_obj, "stage", None)
            trainer = getattr(carta_obj, "trainer", None)
            if nombre:
                nombre_archivo = nombre.lower().replace(" ", "_")
                set_id = getattr(carta_obj, "set_id", None)
                number = getattr(carta_obj, "number", None)
                card_lang = idioma or language_manager.current_language
                hi_pix = get_hd_pixmap(self.id_carta, nombre, card_lang, size=None, variante=variante)
                if not hi_pix:
                    hi_pix = get_webp_pixmap(self.id_carta, nombre, card_lang, size=None, variante=variante)
                if not hi_pix:
                    hi_pix = get_pixmap_from_zip(nombre_archivo, size=(650, 910), id_api=self.id_carta)
                if hi_pix:
                    pix = hi_pix

        if pix and not pix.isNull():
            origin_global = QRect(self.mapToGlobal(QPoint(0, 0)), self.size())
            overlay = CardZoomOverlay(parent_win)
            overlay.show_zoom(
                pix,
                origin_global,
                id_api=self.id_carta,
                nombre_archivo=nombre_archivo,
                set_id=set_id,
                number=number,
                idioma=idioma,
                rarity=rarity,
                especial_type=especial_type,
                variante=variante,
                tag=tag,
                stage=stage,
                trainer=trainer,
            )

    def ejecutar_animacion_burbuja(self):
        parent = self.window()
        if not parent:
            return

        burbuja = QWidget(parent)
        burbuja.setStyleSheet("""
            background-color: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5,
                stop:0 rgba(255, 255, 255, 220),
                stop:0.5 rgba(243, 200, 209, 130),
                stop:0.8 rgba(255, 182, 193, 60),
                stop:1 rgba(255, 255, 255, 0));
            border: 2px solid rgba(255, 255, 255, 200);
            border-radius: 999px;
        """)

        pos_global = self.mapTo(parent, QPoint(0, 0))
        w = self.width()
        h = self.height()
        centro = QPoint(pos_global.x() + w // 2, pos_global.y() + h // 2)

        tam_inicial = 8
        r_inicial = QRect(centro.x() - tam_inicial // 2, centro.y() - tam_inicial // 2, tam_inicial, tam_inicial)
        burbuja.setGeometry(r_inicial)
        burbuja.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        burbuja.show()

        opacidad = QGraphicsOpacityEffect(burbuja)
        burbuja.setGraphicsEffect(opacidad)

        tam_final = max(w, h) + 30
        r_final = QRect(centro.x() - tam_final // 2, centro.y() - tam_final // 2, tam_final, tam_final)

        anim_geom = QPropertyAnimation(burbuja, b"geometry", self)
        anim_geom.setDuration(350)
        anim_geom.setStartValue(r_inicial)
        anim_geom.setEndValue(r_final)
        anim_geom.setEasingCurve(QEasingCurve.Type.OutQuad)

        anim_opac = QPropertyAnimation(opacidad, b"opacity", self)
        anim_opac.setDuration(350)
        anim_opac.setStartValue(1.0)
        anim_opac.setEndValue(0.0)
        anim_opac.setEasingCurve(QEasingCurve.Type.InQuad)

        grupo = QParallelAnimationGroup(self)
        grupo.addAnimation(anim_geom)
        grupo.addAnimation(anim_opac)

        if not hasattr(self, "_burbujas_activas"):
            self._burbujas_activas = []
        item_ref = (burbuja, opacidad, grupo)
        self._burbujas_activas.append(item_ref)

        def limpiar():
            burbuja.deleteLater()
            if item_ref in self._burbujas_activas:
                self._burbujas_activas.remove(item_ref)

        grupo.finished.connect(limpiar)
        grupo.start()


class CardItemWidget(QWidget):
    copy_qty_changed = pyqtSignal(str, int)

    def __init__(
        self,
        carta,
        pixmap,
        size,
        variante="Normal",
        owned_qty=None,
        parent=None,
        card_key=None,
        interactive_variant=True,
    ):
        super().__init__(parent)
        self.carta = carta
        self.id_api = getattr(carta, "id_api", None)
        self.idioma = getattr(carta, "idioma", None) or language_manager.current_language
        self.variante = normalize_variant_name(variante)
        self.card_key = card_key or f"{self.id_api}:{self.idioma}:{self.variante}"
        self._copy_qty = 1
        self._min_copy_qty = 1
        self.setFixedSize(size[0], size[1])

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.image_label = ClickableLabel(self.id_api, self)
        self.image_label.card_key = self.card_key
        self.image_label.set_variant_visual(
            self.variante,
            has_distinct_scan=bool(get_variant_image_url(self.id_api, self.idioma, self.variante)),
        )
        self.image_label.setScaledContents(True)
        self.image_label.setPixmap(pixmap)
        self.image_label.setFixedSize(size[0], size[1])
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.image_label)

        allowed_vars = parse_card_variants(
            getattr(carta, "variantes_disponibles", None),
            rarity=getattr(carta, "rarity", None),
            especial_type=getattr(carta, "especial_type", None),
            idioma=self.idioma,
            set_id=getattr(carta, "set_id", None),
        )

        self.variant_badge = VariantBadgeButton(
            self.id_api,
            self.variante,
            self,
            allowed_variants=allowed_vars,
            interactive=interactive_variant,
        )
        self.variant_badge.variant_changed.connect(self._on_item_variant_changed)
        self.variant_badge.move(3, 3)
        self.variant_badge.raise_()

        self.owned_badge = None
        if owned_qty is not None:
            qty_val = max(1, int(owned_qty))
            self.owned_badge = QLabel(f"x{qty_val}", self)
            self.owned_badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            self.owned_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.owned_badge.setStyleSheet("""
                QLabel {
                    background-color: rgba(15, 23, 42, 0.86);
                    color: #ffffff;
                    font-size: 10px;
                    font-weight: 800;
                    border: 1.5px solid #f7a8b8;
                    border-radius: 8px;
                    padding: 1px 6px;
                }
            """)
            self.owned_badge.adjustSize()
            ox = max(24, (size[0] - self.owned_badge.width()) // 2)
            self.owned_badge.move(ox, 3)
            self.owned_badge.raise_()

        self.info_btn = InfoIconLabel(carta, self)
        self.info_btn.move(size[0] - 26, 3)
        self.info_btn.raise_()

        self.lang_badge = LanguageBadgeLabel(self.idioma, self)
        badge_h = self.lang_badge.height()
        self.lang_badge.move(3, size[1] - badge_h - 3)
        self.lang_badge.raise_()

        self.variant_tag = VariantTagLabel(self.variante, card_w=size[0], parent=self)
        self.variant_tag.move(3, max(43, size[1] - badge_h - self.variant_tag.height() - 5))
        self.variant_tag.raise_()

        from MyQtApp.ui.FilterVisualBar import RaritySymbolBadge

        self.rarity_badge = RaritySymbolBadge(getattr(carta, "rarity", None), self)
        self.rarity_badge.move(size[0] - self.rarity_badge.width() - 3, size[1] - self.rarity_badge.height() - 3)
        self.rarity_badge.raise_()

        self.copy_stepper = QFrame(self)
        self.copy_stepper.setStyleSheet("""
            QFrame {
                background-color: rgba(15, 23, 42, 0.90);
                border: 1.5px solid #00cccc;
                border-radius: 9px;
            }
        """)
        st_lay = QHBoxLayout(self.copy_stepper)
        st_lay.setContentsMargins(3, 2, 3, 2)
        st_lay.setSpacing(2)

        btn_st_style = """
            QPushButton {
                background-color: #f56b7b;
                color: #ffffff;
                border: none;
                border-radius: 5px;
                font-size: 12px;
                font-weight: 800;
                padding: 0px;
            }
            QPushButton:hover {
                background-color: #e11d48;
            }
        """
        self.btn_copy_minus = QPushButton("-", self.copy_stepper)
        self.btn_copy_minus.setFixedSize(20, 20)
        self.btn_copy_minus.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy_minus.setStyleSheet(btn_st_style)
        self.btn_copy_minus.clicked.connect(lambda: self._adjust_copy_qty(-1))

        self.lbl_copy_qty = QLabel("1", self.copy_stepper)
        self.lbl_copy_qty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_copy_qty.setMinimumWidth(20)
        self.lbl_copy_qty.setStyleSheet(
            "color: #ffffff; font-size: 11px; font-weight: 800; border: none; background: transparent;"
        )

        self.btn_copy_plus = QPushButton("+", self.copy_stepper)
        self.btn_copy_plus.setFixedSize(20, 20)
        self.btn_copy_plus.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy_plus.setStyleSheet(btn_st_style)
        self.btn_copy_plus.clicked.connect(lambda: self._adjust_copy_qty(1))

        st_lay.addWidget(self.btn_copy_minus)
        st_lay.addWidget(self.lbl_copy_qty)
        st_lay.addWidget(self.btn_copy_plus)
        self.copy_stepper.adjustSize()
        sx = max(2, (size[0] - self.copy_stepper.width()) // 2)
        sy = max(24, size[1] - self.copy_stepper.height() - 24)
        self.copy_stepper.move(sx, sy)
        self.copy_stepper.hide()

    def _on_item_variant_changed(self, _id_api: str, nueva_variante: str):
        self.variante = normalize_variant_name(nueva_variante)
        if hasattr(self, "variant_tag") and self.variant_tag:
            self.variant_tag.set_variante(self.variante)
            badge_h = self.lang_badge.height() if hasattr(self, "lang_badge") else 18
            self.variant_tag.move(3, max(43, self.height() - badge_h - self.variant_tag.height() - 5))
        if hasattr(self, "image_label") and self.image_label:
            self.image_label.set_variant_visual(
                self.variante,
                has_distinct_scan=bool(get_variant_image_url(self.id_api, self.idioma, self.variante)),
            )

    def _adjust_copy_qty(self, delta: int):
        min_q = getattr(self, "_min_copy_qty", 1)
        new_qty = max(min_q, min(99, int(self._copy_qty) + int(delta)))
        if new_qty == self._copy_qty:
            return
        self._copy_qty = new_qty
        self.lbl_copy_qty.setText(str(new_qty))
        self.copy_qty_changed.emit(self.card_key, new_qty)

    def set_selection_stepper(self, visible: bool, qty: int = 1, min_qty: int = 1):
        """Muestra u oculta el selector de copias (- / qty / +) según el estado seleccionado."""
        self._min_copy_qty = int(min_qty)
        raw_qty = self._min_copy_qty if qty is None else int(qty)
        self._copy_qty = max(self._min_copy_qty, min(99, raw_qty))
        self.lbl_copy_qty.setText(str(self._copy_qty))
        self.copy_stepper.setVisible(bool(visible))
        if visible:
            self.copy_stepper.raise_()

    def update_owned_badge(self, qty: int, modified: bool = False):
        """Actualiza la insignia xN de copias poseídas (resaltándola si tiene cambios sin guardar)."""
        if self.owned_badge is None:
            return
        qty_val = max(0, int(qty or 0))
        self.owned_badge.setText(f"x{qty_val}")
        border_col = "#00cccc" if modified else "#f7a8b8"
        text_col = "#5eead4" if (modified and qty_val > 0) else ("#fda4af" if qty_val == 0 else "#ffffff")
        self.owned_badge.setStyleSheet(f"""
            QLabel {{
                background-color: rgba(15, 23, 42, 0.90);
                color: {text_col};
                font-size: 10px;
                font-weight: 800;
                border: 1.5px solid {border_col};
                border-radius: 8px;
                padding: 1px 6px;
            }}
        """)
        self.owned_badge.adjustSize()
        ox = max(24, (self.width() - self.owned_badge.width()) // 2)
        self.owned_badge.move(ox, 3)
        self.owned_badge.raise_()

    def set_card_pixmap(self, pixmap: QPixmap):
        """Actualiza la imagen de la carta en vivo (usado tras descarga asíncrona .webp)."""
        if pixmap and not pixmap.isNull():
            self.image_label.setPixmap(pixmap)
            self.variant_badge.raise_()
            if self.owned_badge is not None and not self.owned_badge.isHidden():
                self.owned_badge.raise_()
            self.info_btn.raise_()
            self.lang_badge.raise_()
            if hasattr(self, "variant_tag") and self.variant_tag:
                self.variant_tag.raise_()
            if hasattr(self, "rarity_badge") and self.rarity_badge:
                self.rarity_badge.raise_()
            if not self.copy_stepper.isHidden():
                self.copy_stepper.raise_()

    def _reposition_overlays(self, w: int, h: int):
        self.variant_badge.move(3, 3)
        self.info_btn.move(w - 26, 3)
        badge_h = self.lang_badge.height()
        self.lang_badge.move(3, h - badge_h - 3)
        self.variant_tag.move(3, max(43, h - badge_h - self.variant_tag.height() - 5))
        self.rarity_badge.move(w - self.rarity_badge.width() - 3, h - self.rarity_badge.height() - 3)
        sx = max(2, (w - self.copy_stepper.width()) // 2)
        sy = max(24, h - self.copy_stepper.height() - 24)
        self.copy_stepper.move(sx, sy)
        if self.owned_badge is not None:
            self.owned_badge.adjustSize()
            ox = max(24, (w - self.owned_badge.width()) // 2)
            self.owned_badge.move(ox, 3)

    def rebind(
        self,
        carta,
        pixmap: QPixmap,
        size: tuple[int, int],
        variante: str = "Normal",
        owned_qty=None,
        card_key: str | None = None,
        interactive_variant: bool = True,
    ):
        """Revincula este CardItemWidget a otra carta sin destruir ni recrear sub-widgets."""
        w, h = int(size[0]), int(size[1])
        self.carta = carta
        self.id_api = getattr(carta, "id_api", None)
        self.idioma = getattr(carta, "idioma", None) or language_manager.current_language
        self.variante = normalize_variant_name(variante)
        self.card_key = card_key or f"{self.id_api}:{self.idioma}:{self.variante}"
        self._copy_qty = 1
        self._min_copy_qty = 1

        if self.width() != w or self.height() != h:
            self.setFixedSize(w, h)
            self.image_label.setFixedSize(w, h)

        self.image_label.id_carta = self.id_api
        self.image_label.card_key = self.card_key
        self.image_label._hovered = False
        self.image_label.set_variant_visual(
            self.variante,
            has_distinct_scan=bool(get_variant_image_url(self.id_api, self.idioma, self.variante)),
        )
        self.image_label.setPixmap(pixmap)

        allowed_vars = parse_card_variants(
            getattr(carta, "variantes_disponibles", None),
            rarity=getattr(carta, "rarity", None),
            especial_type=getattr(carta, "especial_type", None),
            idioma=self.idioma,
            set_id=getattr(carta, "set_id", None),
        )
        self.variant_badge.rebind(
            self.id_api,
            self.variante,
            allowed_variants=allowed_vars,
            interactive=interactive_variant,
        )

        if owned_qty is not None:
            if self.owned_badge is None:
                self.owned_badge = QLabel(self)
                self.owned_badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                self.owned_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.owned_badge.show()
            self.update_owned_badge(max(1, int(owned_qty)), modified=False)
        elif self.owned_badge is not None:
            self.owned_badge.hide()

        self.info_btn.set_carta(carta)
        self.lang_badge.set_idioma(self.idioma)
        self.variant_tag.set_variante(self.variante, card_w=w)
        self.rarity_badge.set_rarity(getattr(carta, "rarity", None))
        self.copy_stepper.hide()
        self._reposition_overlays(w, h)
        self.set_card_pixmap(pixmap)

    def release_visual_resources(self):
        """Libera el QPixmap retenido cuando el widget queda inactivo en el pool."""
        self.carta = None
        self.image_label.setPixmap(QPixmap())
        self.image_label._hovered = False
        self.copy_stepper.hide()
