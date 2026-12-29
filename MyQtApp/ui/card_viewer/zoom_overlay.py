"""Visor interactivo 3D de cartas y overlay de zoom a pantalla completa."""

import os
from PyQt6.QtCore import (
    QDateTime,
    QEasingCurve,
    QEvent,
    QParallelAnimationGroup,
    QPoint,
    QPropertyAnimation,
    QRect,
    QRectF,
    QTimer,
    Qt,
    pyqtProperty,
)
from PyQt6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPixmap, QTransform
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from MyQtApp.app.getImgs import (
    HDImageDownloaderThread,
    get_available_variant_images,
    get_hd_pixmap,
)
from MyQtApp.config import EXE_DIR, ICONS_DIR
from MyQtApp.i18n import language_manager
from MyQtApp.models import Cartas
from MyQtApp.session import SessionLocal
from MyQtApp.ui.card_holo_effects import (
    HOLO_PROFILES,
    paint_card_holo_effect,
    resolve_holo_profile,
)
from MyQtApp.ui.card_holo_masks import (
    HoloMaskWorker,
    get_etch_normal_map,
    get_initial_foil_mask,
    get_profile_zone_tooltip,
)
from MyQtApp.ui.card_viewer.gl_card_renderer import (
    CardGLCanvas,
    is_gpu_renderer_allowed,
)
from MyQtApp.ui.card_viewer.threads import _track_detached_thread
from MyQtApp.ui.pixmap_cache import get_cached_pixmap, scale_cached_pixmap


class InteractiveCard3DWidget(QWidget):
    """Widget de carta 3D física con canto de grosor, brillo espectral prismático y física de inercia."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet("background: transparent; border: none;")

        self._front_pixmap = QPixmap()
        self._back_pixmap = QPixmap()
        self._load_back_pixmap()

        self._rot_x = 0.0
        self._rot_y = 0.0
        self._target_rot_x = 0.0
        self._target_rot_y = 0.0
        self._flip_angle = 0.0

        self._card_w = 340
        self._card_h = 476
        self._padding = 80
        self._is_dragging = False
        self._holo_profile = resolve_holo_profile(None)
        self._foil_mask: QImage | None = None
        self._etch_map = None
        self._mask_cache_key: str = ""
        self._mask_req_seq: int = 0
        self._card_meta: dict = {}
        self._is_hd_pixmap: bool = False

        # Renderizador GPU OpenGL offscreen (sin QOpenGLWidget hijo: cero parpadeo y transparencia alfa real)
        self._gl_canvas: CardGLCanvas | None = None
        self._gl_failed: bool = False
        if is_gpu_renderer_allowed():
            try:
                self._gl_canvas = CardGLCanvas()
                self._gl_canvas.set_card_dimensions(self._card_w, self._card_h)
                if not self._back_pixmap.isNull():
                    self._gl_canvas.set_back_pixmap(self._back_pixmap)
                self._gl_canvas.set_profile(self._current_profile_key())
            except Exception:
                self._gl_canvas = None
                self._gl_failed = True

        self._physics_timer = QTimer(self)
        self._physics_timer.setInterval(16)
        self._physics_timer.timeout.connect(self._update_physics)
        self._physics_timer.start()

    def _current_profile_key(self) -> str:
        if isinstance(self._holo_profile, dict):
            return self._holo_profile.get("profile", "matte_none")
        return "matte_none"

    def _use_gpu_renderer(self) -> bool:
        return self._gl_canvas is not None and not self._gl_failed

    def is_using_gpu_shaders(self) -> bool:
        """Indica si el renderizador GPU GLSL offscreen está activo y compilado."""
        return (
            self._gl_canvas is not None
            and not self._gl_failed
            and self._gl_canvas.is_gpu_ready()
        )

    def _request_repaint(self):
        if self._gl_canvas is not None and not self._gl_failed:
            self._gl_canvas.set_angles(self._rot_x, self._rot_y, self._flip_angle)
        self.update()

    def closeEvent(self, event):
        if self._gl_canvas is not None:
            self._gl_canvas.cleanup()
        super().closeEvent(event)

    def _load_back_pixmap(self):
        candidate_paths = [
            os.path.join(ICONS_DIR, "carta.jpg"),
            os.path.join(ICONS_DIR, "carta.png"),
            os.path.join(EXE_DIR, "assets", "card_back.png"),
        ]
        for path in candidate_paths:
            if os.path.exists(path):
                pix = get_cached_pixmap(path)
                if pix and not pix.isNull():
                    self._back_pixmap = pix
                    return

    def set_card_size(self, w: int, h: int):
        self._card_w = int(w)
        self._card_h = int(h)
        self._padding = max(80, int(max(self._card_w, self._card_h) * 0.16))
        self.setFixedSize(self._card_w + self._padding * 2, self._card_h + self._padding * 2)
        if self._gl_canvas is not None:
            self._gl_canvas.set_card_dimensions(self._card_w, self._card_h)
        self._request_repaint()

    @pyqtProperty(float)
    def flipAngle(self):
        return self._flip_angle

    @flipAngle.setter
    def flipAngle(self, val):
        self._flip_angle = float(val)
        self._request_repaint()

    def set_front_pixmap(self, pixmap: QPixmap, is_hd: bool = False):
        self._front_pixmap = pixmap
        self._is_hd_pixmap = bool(is_hd)
        if self._gl_canvas is not None:
            self._gl_canvas.set_front_pixmap(pixmap)
        self._refresh_foil_mask()
        self._request_repaint()

    def set_card_metadata(
        self,
        rarity=None,
        especial_type=None,
        variante=None,
        tag=None,
        id_api=None,
        idioma=None,
        stage=None,
        trainer=None,
        set_id=None,
    ):
        """Actualiza el perfil holográfico 3D y la máscara física según los metadatos de la carta."""
        self._holo_profile = resolve_holo_profile(
            rarity=rarity,
            especial_type=especial_type,
            variante=variante,
            tag=tag,
        )
        self._card_meta = {
            "rarity": rarity,
            "especial_type": especial_type,
            "variante": variante,
            "tag": tag,
            "id_api": id_api,
            "idioma": idioma,
            "stage": stage,
            "trainer": trainer,
            "set_id": set_id,
        }
        self._refresh_foil_mask()
        if self._gl_canvas is not None:
            self._gl_canvas.set_profile(self._current_profile_key())
        self._request_repaint()

    def _sync_gl_masks(self):
        if self._gl_canvas is not None:
            self._gl_canvas.set_profile(self._current_profile_key())
            self._gl_canvas.set_foil_mask(self._foil_mask)
            self._gl_canvas.set_etch_map(self._etch_map)

    def _refresh_foil_mask(self):
        """Obtiene la máscara Nivel-1 o de caché y lanza refinamiento IA en segundo plano si aplica."""
        self._mask_req_seq += 1
        req_seq = self._mask_req_seq

        profile_key = (
            self._holo_profile.get("profile", "matte_none")
            if isinstance(self._holo_profile, dict)
            else "matte_none"
        )
        if profile_key == "matte_none" or self._front_pixmap is None or self._front_pixmap.isNull():
            self._foil_mask = None
            self._etch_map = None
            self._mask_cache_key = ""
            self._sync_gl_masks()
            return

        meta = self._card_meta
        self._etch_map = get_etch_normal_map(
            self._front_pixmap,
            id_api=meta.get("id_api"),
            idioma=meta.get("idioma"),
            profile_key=profile_key,
            is_hd=self._is_hd_pixmap,
        )
        mask_qimg, is_final, cache_key = get_initial_foil_mask(
            self._front_pixmap,
            id_api=meta.get("id_api"),
            idioma=meta.get("idioma"),
            profile_key=profile_key,
            rarity=meta.get("rarity"),
            especial_type=meta.get("especial_type"),
            stage=meta.get("stage"),
            set_id=meta.get("set_id"),
            is_hd=self._is_hd_pixmap,
        )
        self._foil_mask = mask_qimg
        self._mask_cache_key = cache_key
        self._sync_gl_masks()

        if not is_final and mask_qimg is not None:
            front_qimg = self._front_pixmap.toImage().copy()
            worker = HoloMaskWorker(
                front_qimg,
                cache_key=cache_key,
                id_api=meta.get("id_api"),
                idioma=meta.get("idioma"),
                profile_key=profile_key,
                rarity=meta.get("rarity"),
                especial_type=meta.get("especial_type"),
                stage=meta.get("stage"),
                set_id=meta.get("set_id"),
                is_hd=self._is_hd_pixmap,
                parent=None,
            )

            def _on_mask_ready(ready_key: str, refined_mask: QImage, seq: int = req_seq):
                try:
                    if (
                        seq == self._mask_req_seq
                        and ready_key == self._mask_cache_key
                        and refined_mask is not None
                        and not refined_mask.isNull()
                    ):
                        self._foil_mask = refined_mask
                        if self._gl_canvas is not None:
                            self._gl_canvas.set_foil_mask(refined_mask)
                        self._request_repaint()
                except RuntimeError:
                    pass

            worker.mask_ready.connect(_on_mask_ready)
            _track_detached_thread(worker)
            worker.start()

    def flip_card(self):
        target = 180.0 if self._flip_angle < 90.0 else 0.0
        self.anim_flip = QPropertyAnimation(self, b"flipAngle", self)
        self.anim_flip.setDuration(600)
        self.anim_flip.setStartValue(self._flip_angle)
        self.anim_flip.setEndValue(target)
        self.anim_flip.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.anim_flip.start()

    def set_override_profile(self, profile_key: str | None):
        """Permite previsualizar en vivo cualquier acabado holográfico/relieve en el visor 3D."""
        if not profile_key:
            meta = self._card_meta
            self._holo_profile = resolve_holo_profile(
                rarity=meta.get("rarity"),
                especial_type=meta.get("especial_type"),
                variante=meta.get("variante"),
                tag=meta.get("tag"),
            )
        else:
            info = HOLO_PROFILES.get(profile_key)
            if info:
                self._holo_profile = dict(info)
        self._refresh_foil_mask()
        self._request_repaint()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._is_dragging = True
            self._update_tilt_target(event.pos(), max_deg=34.0)

    def mouseMoveEvent(self, event):
        if self._is_dragging:
            self._update_tilt_target(event.pos(), max_deg=34.0)
        else:
            self._update_tilt_target(event.pos(), max_deg=15.0)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._is_dragging = False
            self._update_tilt_target(event.pos(), max_deg=15.0)

    def leaveEvent(self, event):
        if not self._is_dragging:
            self._target_rot_x = 0.0
            self._target_rot_y = 0.0
        super().leaveEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.flip_card()

    def _update_tilt_target(self, pos: QPoint, max_deg: float = 34.0):
        w = max(1, self.width())
        h = max(1, self.height())

        nx = max(-1.0, min(1.0, (pos.x() - w / 2.0) / (w / 2.0)))
        ny = max(-1.0, min(1.0, (pos.y() - h / 2.0) / (h / 2.0)))

        self._target_rot_y = nx * max_deg
        self._target_rot_x = -ny * max_deg

    def _update_physics(self):
        diff_x = self._target_rot_x - self._rot_x
        diff_y = self._target_rot_y - self._rot_y

        if abs(diff_x) > 0.01 or abs(diff_y) > 0.01:
            self._rot_x += diff_x * 0.20
            self._rot_y += diff_y * 0.20
            self._request_repaint()
        elif self._rot_x != self._target_rot_x or self._rot_y != self._target_rot_y:
            self._rot_x = self._target_rot_x
            self._rot_y = self._target_rot_y
            self._request_repaint()

    def paintEvent(self, event):
        # 1. Intentar renderizado GPU GLSL offscreen (alfa real transparente, cero parpadeo)
        if self._use_gpu_renderer():
            self._gl_canvas.set_angles(self._rot_x, self._rot_y, self._flip_angle)
            gpu_img = self._gl_canvas.render_frame(
                self.width(), self.height(), dpr=self.devicePixelRatioF()
            )
            if gpu_img is not None and not gpu_img.isNull():
                painter = QPainter(self)
                painter.drawImage(0, 0, gpu_img)
                return
            if self._gl_canvas.last_error():
                self._gl_failed = True

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        current_flip = self._flip_angle % 360
        is_back = 90.0 <= current_flip <= 270.0

        pix = self._back_pixmap if is_back else self._front_pixmap
        if not pix or pix.isNull():
            return

        w = float(self.width())
        h = float(self.height())
        cw = float(self._card_w)
        ch = float(self._card_h)
        cx = (w - cw) / 2.0
        cy = (h - ch) / 2.0

        effective_flip = current_flip if not is_back else (current_flip - 180.0)

        # 1. SOMBRA PROYECTADA DINÁMICA (Sin bordes duros)
        shadow_dx = -self._rot_y * 0.75 + 10.0
        shadow_dy = self._rot_x * 0.75 + 16.0

        shadow_transform = QTransform()
        shadow_transform.translate(w / 2.0 + shadow_dx, h / 2.0 + shadow_dy)
        shadow_transform.rotate((self._rot_y + effective_flip) * 0.9, Qt.Axis.YAxis)
        shadow_transform.rotate(self._rot_x * 0.9, Qt.Axis.XAxis)
        shadow_transform.setMatrix(
            shadow_transform.m11(), shadow_transform.m12(), shadow_transform.m13(),
            shadow_transform.m21(), shadow_transform.m22(), shadow_transform.m23(),
            shadow_transform.m31(), shadow_transform.m32(), shadow_transform.m33() - 0.0012,
        )
        shadow_transform.translate(-w / 2.0, -h / 2.0)

        outer_radius = max(16.0, cw * 0.047)
        inner_radius = max(14.0, cw * 0.043)

        painter.setTransform(shadow_transform)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 150))
        painter.drawRoundedRect(QRectF(cx, cy, cw, ch), outer_radius, outer_radius)

        # 2. CANTO FÍSICO 3D (Grosor lateral de cartón)
        thickness = 5.0
        for i in range(int(thickness), 0, -1):
            edge_dx = (self._rot_y / 34.0) * i * 0.85
            edge_dy = (-self._rot_x / 34.0) * i * 0.85

            edge_transform = QTransform()
            edge_transform.translate(w / 2.0 + edge_dx, h / 2.0 + edge_dy)
            edge_transform.rotate(self._rot_y + effective_flip, Qt.Axis.YAxis)
            edge_transform.rotate(self._rot_x, Qt.Axis.XAxis)
            edge_transform.setMatrix(
                edge_transform.m11(), edge_transform.m12(), edge_transform.m13(),
                edge_transform.m21(), edge_transform.m22(), edge_transform.m23(),
                edge_transform.m31(), edge_transform.m32(), edge_transform.m33() - 0.0012,
            )
            edge_transform.translate(-w / 2.0, -h / 2.0)

            painter.setTransform(edge_transform)
            edge_color = QColor(230, 235, 245) if not is_back else QColor(35, 25, 55)
            painter.setBrush(edge_color)
            painter.setPen(QPen(QColor(15, 23, 42, 140), 1))
            painter.drawRoundedRect(QRectF(cx, cy, cw, ch), outer_radius, outer_radius)

        # 3. CARTA 3D PRINCIPAL CON RECORTE REDONDEADO PERFECTO
        card_transform = QTransform()
        card_transform.translate(w / 2.0, h / 2.0)
        card_transform.rotate(self._rot_y + effective_flip, Qt.Axis.YAxis)
        card_transform.rotate(self._rot_x, Qt.Axis.XAxis)
        card_transform.setMatrix(
            card_transform.m11(), card_transform.m12(), card_transform.m13(),
            card_transform.m21(), card_transform.m22(), card_transform.m23(),
            card_transform.m31(), card_transform.m32(), card_transform.m33() - 0.0012,
        )
        card_transform.translate(-w / 2.0, -h / 2.0)

        painter.setTransform(card_transform)

        clip_path = QPainterPath()
        clip_path.addRoundedRect(QRectF(cx, cy, cw, ch), inner_radius, inner_radius)

        painter.save()
        painter.setClipPath(clip_path)
        scaled_pix = scale_cached_pixmap(pix, int(cw), int(ch), keep_aspect=False, smooth=True)
        painter.drawPixmap(int(cx), int(cy), scaled_pix)
        painter.restore()

        border_pen = QPen(QColor(255, 255, 255, 180), 2)
        painter.setPen(border_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(cx, cy, cw, ch), inner_radius, inner_radius)

        # 4. CAPA HOLOGRÁFICA SELECTIVA + RELIEVE FÍSICO GRABADO (ETCH)
        if not is_back:
            paint_card_holo_effect(
                painter,
                clip_path,
                QRectF(cx, cy, cw, ch),
                self._rot_x,
                self._rot_y,
                self._holo_profile,
                foil_mask=self._foil_mask,
                etch_map=self._etch_map,
            )


class CardZoomOverlay(QWidget):
    """Overlay de pantalla completa con manipulación interactiva 3D."""

    def __init__(self, parent_window):
        super().__init__(parent_window)
        self.parent_window = parent_window
        self.setObjectName("CardZoomOverlay")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setGeometry(parent_window.rect())

        self._bg_alpha = 0
        self.setStyleSheet("QWidget#CardZoomOverlay { background-color: rgba(8, 12, 20, 0); }")

        self.card_3d = InteractiveCard3DWidget(self)

        self.controls_widget = QWidget(self)
        self.controls_widget.setStyleSheet("""
            QWidget {
                background-color: rgba(15, 23, 42, 220);
                border: 1.5px solid rgba(255, 255, 255, 0.2);
                border-radius: 20px;
            }
            QPushButton {
                background-color: rgba(30, 41, 59, 230);
                color: #f8fafc;
                font-weight: bold;
                font-size: 13px;
                border: 1px solid rgba(255, 255, 255, 0.25);
                border-radius: 12px;
                padding: 6px 16px;
            }
            QPushButton:hover {
                background-color: #0284c7;
                border-color: #38bdf8;
            }
            QLabel {
                color: #94a3b8;
                font-size: 12px;
            }
        """)
        controls_layout = QHBoxLayout(self.controls_widget)
        controls_layout.setContentsMargins(12, 6, 12, 6)
        controls_layout.setSpacing(12)

        self.btn_flip = QPushButton("🔄 Voltear Carta", self.controls_widget)
        self.btn_flip.clicked.connect(self.card_3d.flip_card)
        controls_layout.addWidget(self.btn_flip)

        self.effect_badge = QLabel("Efecto: Mate (Sin holo)", self.controls_widget)
        self.effect_badge.setObjectName("EffectBadge")
        controls_layout.addWidget(self.effect_badge)
        self._update_effect_badge(self.card_3d._holo_profile)

        self.hint_label = QLabel(
            "💡 Mueve el cursor o arrastra para inclinar en 3D • Doble clic para voltear",
            self.controls_widget,
        )
        controls_layout.addWidget(self.hint_label)

        self.btn_close = QPushButton("❌ Cerrar", self.controls_widget)
        self.btn_close.clicked.connect(self.close_zoom)
        controls_layout.addWidget(self.btn_close)

        self.controls_widget.adjustSize()

        self._preview_options = [
            ("auto", "Auto", None, None),
            ("rare_holo", "Holo", "rare_holo", "Holográfica"),
            ("reverse_holo", "Reverse", "reverse_holo", "Holográfica Reverse"),
            ("pokeball_holo", "Poké Ball", "pokeball_holo", "Pokeball"),
            ("masterball_holo", "Master Ball", "masterball_holo", "Masterball"),
            ("full_art_etched", "Full Art", "full_art_etched", "Full Art"),
            ("special_illustration_rare", "SIR Relieve", "special_illustration_rare", None),
            ("gold_secret", "Oro 24K", "gold_secret", None),
            ("cosmo_holo", "Cosmo", "cosmo_holo", "Cosmo Holo"),
        ]
        self._active_preview_key = "auto"
        self._available_variant_scans: dict[str, str] = {}
        self._zoom_ctx: dict = {}
        self._preview_buttons: dict[str, QPushButton] = {}

        self.variant_bar = QWidget(self)
        self.variant_bar.setStyleSheet("""
            QWidget {
                background-color: rgba(15, 23, 42, 210);
                border: 1px solid rgba(255, 255, 255, 0.18);
                border-radius: 15px;
            }
        """)
        vb_lay = QHBoxLayout(self.variant_bar)
        vb_lay.setContentsMargins(8, 4, 8, 4)
        vb_lay.setSpacing(5)
        for key, label, prof_key, var_name in self._preview_options:
            pbtn = QPushButton(label, self.variant_bar)
            pbtn.setCursor(Qt.CursorShape.PointingHandCursor)
            pbtn.setFixedHeight(24)
            pbtn.clicked.connect(
                lambda ch=False, k=key, pk=prof_key, vn=var_name: self._on_preview_pill_clicked(k, pk, vn)
            )
            vb_lay.addWidget(pbtn)
            self._preview_buttons[key] = pbtn
        self.variant_bar.adjustSize()
        self._refresh_preview_pills_style()
        self.variant_bar.hide()

        self.lbl_loading = QLabel("⏳ Cargando carta en HD...", self)
        self.lbl_loading.setStyleSheet("""
            QLabel {
                background-color: rgba(14, 165, 233, 0.90);
                color: #ffffff;
                font-weight: bold;
                font-size: 13px;
                border: 1.5px solid rgba(255, 255, 255, 0.4);
                border-radius: 14px;
                padding: 6px 18px;
            }
        """)
        self.lbl_loading.adjustSize()
        self.lbl_loading.hide()

        self._closing = False
        self.origin_rect = QRect()
        self.target_rect = QRect()
        self._opened_timestamp = 0
        self._current_id_api = None

        if self.parent_window:
            self.parent_window.installEventFilter(self)

        self.hide()

    def eventFilter(self, obj, event):
        if (
            obj is self.parent_window
            and event.type() == QEvent.Type.Resize
            and not self._closing
            and self.isVisible()
        ):
            self.setGeometry(self.parent_window.rect())
            self.target_rect = self._compute_zoom_layout()
            anim_running = (
                hasattr(self, "group_in")
                and self.group_in is not None
                and self.group_in.state() == QParallelAnimationGroup.State.Running
            )
            if anim_running and hasattr(self, "anim_geom_in") and self.anim_geom_in is not None:
                self.anim_geom_in.setEndValue(self.target_rect)
            else:
                self.card_3d.setGeometry(self.target_rect)
        return super().eventFilter(obj, event)

    def _compute_zoom_layout(self) -> QRect:
        """Calcula tamaño responsivo grande para la carta 3D y posiciona la barra de controles."""
        self.controls_widget.adjustSize()

        ctrl_w = min(max(200, self.width() - 20), self.controls_widget.sizeHint().width())
        ctrl_h = self.controls_widget.sizeHint().height()

        gap_card_to_ctrl = 14
        top_margin = 18
        bottom_margin = 14
        bars_block_h = gap_card_to_ctrl + ctrl_h

        avail_h = max(260, self.height() - bars_block_h - top_margin - bottom_margin)
        avail_w = max(200, self.width() - 96)

        card_ratio = 2.5 / 3.5
        max_h = min(int(avail_h * 0.96), 940)
        max_w = int(round(max_h * card_ratio))
        if max_w > avail_w:
            max_w = int(avail_w)
            max_h = int(round(max_w / card_ratio))

        max_w = max(180, max_w)
        max_h = max(252, max_h)

        self.card_3d.set_card_size(max_w, max_h)
        pad = self.card_3d._padding
        total_w = self.card_3d.width()
        total_h = self.card_3d.height()

        group_h = max_h + bars_block_h
        visual_card_top = max(top_margin, (self.height() - group_h) // 2)
        visual_card_left = (self.width() - max_w) // 2

        target_rect = QRect(visual_card_left - pad, visual_card_top - pad, total_w, total_h)

        ctrl_y = visual_card_top + max_h + gap_card_to_ctrl
        if ctrl_y + ctrl_h > self.height() - bottom_margin:
            ctrl_y = self.height() - ctrl_h - bottom_margin

        self.variant_bar.hide()
        self.controls_widget.setGeometry((self.width() - ctrl_w) // 2, ctrl_y, ctrl_w, ctrl_h)
        self.controls_widget.raise_()

        if hasattr(self, "lbl_loading") and self.lbl_loading:
            self.lbl_loading.adjustSize()
            lbl_w = self.lbl_loading.width()
            lbl_h = self.lbl_loading.height()
            self.lbl_loading.setGeometry((self.width() - lbl_w) // 2, 16, lbl_w, lbl_h)
            self.lbl_loading.raise_()

        return target_rect

    @pyqtProperty(int)
    def bgAlpha(self):
        return self._bg_alpha

    @bgAlpha.setter
    def bgAlpha(self, val):
        self._bg_alpha = int(val)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        if self._bg_alpha > 0:
            painter.fillRect(self.rect(), QColor(8, 12, 20, self._bg_alpha))
        super().paintEvent(event)

    def _refresh_preview_pills_style(self):
        for key, label, _pk, var_name in self._preview_options:
            btn = self._preview_buttons.get(key)
            if not btn:
                continue
            has_real_scan = bool(var_name and var_name in self._available_variant_scans)
            btn.setText(f"● {label}" if has_real_scan else label)
            if has_real_scan:
                btn.setToolTip(f"Incluye escaneo real de variante ({label}) + relieve 3D")
            else:
                btn.setToolTip(f"Previsualizar acabado 3D: {label}")
            is_active = key == self._active_preview_key
            if is_active:
                btn.setStyleSheet("""
                    QPushButton {
                        background-color: #f56b7b;
                        color: #ffffff;
                        font-size: 11px;
                        font-weight: 800;
                        border: 1.5px solid #fda4af;
                        border-radius: 10px;
                        padding: 0px 9px;
                    }
                """)
            elif has_real_scan:
                btn.setStyleSheet("""
                    QPushButton {
                        background-color: rgba(14, 165, 233, 0.25);
                        color: #bae6fd;
                        font-size: 11px;
                        font-weight: 700;
                        border: 1px solid rgba(56, 189, 248, 0.65);
                        border-radius: 10px;
                        padding: 0px 9px;
                    }
                    QPushButton:hover {
                        background-color: rgba(14, 165, 233, 0.45);
                        color: #ffffff;
                    }
                """)
            else:
                btn.setStyleSheet("""
                    QPushButton {
                        background-color: rgba(30, 41, 59, 0.85);
                        color: #cbd5e1;
                        font-size: 11px;
                        font-weight: 600;
                        border: 1px solid rgba(255, 255, 255, 0.16);
                        border-radius: 10px;
                        padding: 0px 9px;
                    }
                    QPushButton:hover {
                        background-color: rgba(51, 65, 85, 0.95);
                        color: #ffffff;
                        border-color: rgba(245, 107, 123, 0.7);
                    }
                """)

    def _on_preview_pill_clicked(self, key: str, profile_key: str | None, var_name: str | None):
        if self._closing:
            return
        self._active_preview_key = key
        self.card_3d.set_override_profile(profile_key)
        self._update_effect_badge(self.card_3d._holo_profile)
        self.controls_widget.adjustSize()
        ctrl_w = min(max(200, self.width() - 20), self.controls_widget.sizeHint().width())
        ctrl_h = self.controls_widget.sizeHint().height()
        self.controls_widget.setGeometry((self.width() - ctrl_w) // 2, self.controls_widget.y(), ctrl_w, ctrl_h)
        self._refresh_preview_pills_style()

        ctx = self._zoom_ctx
        id_api = ctx.get("id_api")
        if not id_api:
            return
        target_var = ctx.get("variante") if key == "auto" else var_name
        has_scan = bool(target_var and target_var in self._available_variant_scans)
        desired_scan = target_var if has_scan else None
        prev_scan = getattr(self, "_showing_variant_scan", None)
        if desired_scan != prev_scan or (key == "auto" and prev_scan is not None):
            self._showing_variant_scan = desired_scan
            card_lang = ctx.get("idioma") or language_manager.current_language
            nombre_archivo = ctx.get("nombre_archivo")
            local_hd = get_hd_pixmap(id_api, nombre_archivo, card_lang, variante=desired_scan)
            if local_hd and not local_hd.isNull():
                self.card_3d.set_front_pixmap(local_hd, is_hd=True)
                return
            self._start_hd_download(
                id_api,
                set_id=ctx.get("set_id"),
                number=ctx.get("number"),
                nombre_archivo=nombre_archivo,
                card_lang=card_lang,
                variante=desired_scan,
            )

    def _start_hd_download(self, id_api, set_id, number, nombre_archivo, card_lang, variante=None):
        if hasattr(self, "lbl_loading"):
            self.lbl_loading.setText("⏳ Cargando carta en HD...")
            self.lbl_loading.adjustSize()
            lbl_w = self.lbl_loading.width()
            lbl_h = self.lbl_loading.height()
            self.lbl_loading.setGeometry((self.width() - lbl_w) // 2, 20, lbl_w, lbl_h)
            self.lbl_loading.show()

        if hasattr(self, "hd_thread") and self.hd_thread:
            try:
                self.hd_thread.image_loaded.disconnect()
            except Exception:
                pass

        self.hd_thread = HDImageDownloaderThread(
            id_api,
            set_id=set_id,
            number=number,
            nombre_archivo=nombre_archivo,
            idioma=card_lang,
            variante=variante,
            parent=None,
        )
        self.hd_thread.image_loaded.connect(self._on_hd_loaded)
        self.hd_thread.finished.connect(self._on_hd_finished)
        _track_detached_thread(self.hd_thread)
        self.hd_thread.start()

    def _update_effect_badge(self, profile_info: dict):
        if not hasattr(self, "effect_badge") or not profile_info:
            return
        prof = profile_info.get("profile", "matte_none")
        label = profile_info.get("label", "Mate (Sin holo)")
        accent = profile_info.get("accent", "#94a3b8")
        c = QColor(accent)
        if not c.isValid():
            c = QColor("#94a3b8")
        if prof == "matte_none":
            self.effect_badge.setText(f"Efecto: {label}")
            text_col = "#cbd5e1"
            bg_alpha = 28
            border_alpha = 110
        else:
            self.effect_badge.setText(f"✨ Efecto: {label}")
            text_col = c.lighter(120).name()
            bg_alpha = 42
            border_alpha = 185
        self.effect_badge.setStyleSheet(
            f"QLabel#EffectBadge {{"
            f" background-color: rgba({c.red()}, {c.green()}, {c.blue()}, {bg_alpha});"
            f" color: {text_col};"
            f" border: 1px solid rgba({c.red()}, {c.green()}, {c.blue()}, {border_alpha});"
            f" border-radius: 10px;"
            f" padding: 3px 10px;"
            f" font-size: 11px;"
            f" font-weight: 700;"
            f"}}"
        )
        self.effect_badge.setToolTip(get_profile_zone_tooltip(prof))
        self.effect_badge.adjustSize()

    @staticmethod
    def _fetch_card_zoom_metadata(
        id_api: str,
        idioma: str | None,
        rarity,
        especial_type,
        tag,
        stage=None,
        trainer=None,
        set_id=None,
    ):
        """Consulta defensivamente idioma, rareza, rule-box, tag, etapa, entrenador y set desde SQLite."""
        session = None
        try:
            session = SessionLocal()
            try:
                q = session.query(Cartas).filter(Cartas.id_api == id_api)
                c_db = q.filter(Cartas.idioma == idioma).first() if idioma else None
                if c_db is None:
                    c_db = q.first()
                if c_db is not None:
                    if not idioma and getattr(c_db, "idioma", None):
                        idioma = c_db.idioma
                    if rarity is None:
                        rarity = getattr(c_db, "rarity", None)
                    if especial_type is None:
                        especial_type = getattr(c_db, "especial_type", None)
                    if tag is None:
                        tag = getattr(c_db, "tag", None)
                    if stage is None:
                        stage = getattr(c_db, "stage", None)
                    if trainer is None:
                        trainer = getattr(c_db, "trainer", None)
                    if not set_id and getattr(c_db, "set_id", None):
                        set_id = c_db.set_id
            except Exception:
                q_cols = session.query(
                    Cartas.idioma, Cartas.rarity, Cartas.especial_type,
                    Cartas.stage, Cartas.trainer, Cartas.set_id,
                ).filter(Cartas.id_api == id_api)
                row = q_cols.filter(Cartas.idioma == idioma).first() if idioma else None
                if row is None:
                    row = q_cols.first()
                if row is not None:
                    if not idioma and row[0]:
                        idioma = row[0]
                    if rarity is None:
                        rarity = row[1]
                    if especial_type is None:
                        especial_type = row[2]
                    if stage is None:
                        stage = row[3]
                    if trainer is None:
                        trainer = row[4]
                    if not set_id and row[5]:
                        set_id = row[5]
        except Exception:
            pass
        finally:
            if session is not None:
                try:
                    session.close()
                except Exception:
                    pass
        return idioma, rarity, especial_type, tag, stage, trainer, set_id

    def show_zoom(
        self,
        pixmap: QPixmap,
        origin_global_rect: QRect,
        id_api: str = None,
        nombre_archivo: str = None,
        set_id: str = None,
        number: str = None,
        idioma: str = None,
        rarity: str = None,
        especial_type: str = None,
        variante: str = None,
        tag: str = None,
        stage: str = None,
        trainer: str = None,
    ):
        if not self.parent_window or pixmap.isNull():
            return

        if id_api and (
            not idioma
            or rarity is None
            or especial_type is None
            or tag is None
            or stage is None
            or trainer is None
            or not set_id
        ):
            idioma, rarity, especial_type, tag, stage, trainer, set_id = self._fetch_card_zoom_metadata(
                id_api, idioma, rarity, especial_type, tag, stage, trainer, set_id
            )

        self._current_id_api = id_api
        self._opened_timestamp = QDateTime.currentMSecsSinceEpoch()
        self._closing = False
        self.setGeometry(self.parent_window.rect())
        self.show()
        self.raise_()

        self.lbl_loading.setText("⏳ Cargando carta en HD...")
        self.lbl_loading.adjustSize()
        lbl_w = self.lbl_loading.width()
        lbl_h = self.lbl_loading.height()
        self.lbl_loading.setGeometry((self.width() - lbl_w) // 2, 16, lbl_w, lbl_h)
        self.lbl_loading.show()

        card_lang = idioma or language_manager.current_language
        self._zoom_ctx = {
            "id_api": id_api,
            "nombre_archivo": nombre_archivo,
            "set_id": set_id,
            "number": number,
            "idioma": card_lang,
            "variante": variante,
        }
        self._active_preview_key = "auto"
        self._available_variant_scans = get_available_variant_images(id_api, card_lang) if id_api else {}
        self._showing_variant_scan = variante if (variante and variante in self._available_variant_scans) else None
        self._refresh_preview_pills_style()

        existing_hd = get_hd_pixmap(id_api, nombre_archivo, card_lang, variante=variante) if id_api else None
        has_local_hd = bool(existing_hd and not existing_hd.isNull())

        self.card_3d.set_card_metadata(
            rarity=rarity,
            especial_type=especial_type,
            variante=variante,
            tag=tag,
            id_api=id_api,
            idioma=card_lang,
            stage=stage,
            trainer=trainer,
            set_id=set_id,
        )
        self._update_effect_badge(self.card_3d._holo_profile)
        self.card_3d.set_front_pixmap(existing_hd if has_local_hd else pixmap, is_hd=has_local_hd)

        top_left = self.mapFromGlobal(origin_global_rect.topLeft())
        self.origin_rect = QRect(top_left, origin_global_rect.size())

        self.target_rect = self._compute_zoom_layout()

        self.card_3d.setGeometry(self.origin_rect)
        self.bgAlpha = 0

        self.anim_geom_in = QPropertyAnimation(self.card_3d, b"geometry", self)
        self.anim_geom_in.setDuration(320)
        self.anim_geom_in.setStartValue(self.origin_rect)
        self.anim_geom_in.setEndValue(self.target_rect)
        self.anim_geom_in.setEasingCurve(QEasingCurve.Type.OutCubic)

        self.anim_bg_in = QPropertyAnimation(self, b"bgAlpha", self)
        self.anim_bg_in.setDuration(300)
        self.anim_bg_in.setStartValue(0)
        self.anim_bg_in.setEndValue(225)
        self.anim_bg_in.setEasingCurve(QEasingCurve.Type.OutCubic)

        self.group_in = QParallelAnimationGroup(self)
        self.group_in.addAnimation(self.anim_geom_in)
        self.group_in.addAnimation(self.anim_bg_in)

        def on_in_finished():
            if not self._closing:
                self.bgAlpha = 225
                self.card_3d.setGeometry(self.target_rect)

        self.group_in.finished.connect(on_in_finished)
        self.group_in.start()

        if id_api:
            if has_local_hd:
                if hasattr(self, "lbl_loading"):
                    self.lbl_loading.hide()
            else:
                self._start_hd_download(
                    id_api,
                    set_id=set_id,
                    number=number,
                    nombre_archivo=nombre_archivo,
                    card_lang=card_lang,
                    variante=variante,
                )

    def _on_hd_loaded(self, hd_image, returned_id_api: str):
        if self._closing or returned_id_api != self._current_id_api or hd_image is None:
            return
        if isinstance(hd_image, QImage):
            if hd_image.isNull():
                return
            hd_pixmap = QPixmap.fromImage(hd_image)
        else:
            hd_pixmap = hd_image
        if not hd_pixmap or hd_pixmap.isNull():
            return

        self.card_3d.set_front_pixmap(hd_pixmap, is_hd=True)
        if hasattr(self, "lbl_loading"):
            self.lbl_loading.hide()

    def _on_hd_finished(self):
        if not self._closing and hasattr(self, "lbl_loading"):
            self.lbl_loading.hide()

    def mousePressEvent(self, event):
        if (QDateTime.currentMSecsSinceEpoch() - self._opened_timestamp) < 350:
            return
        if (
            self.card_3d.geometry().contains(event.pos())
            or self.controls_widget.geometry().contains(event.pos())
            or (self.variant_bar.isVisible() and self.variant_bar.geometry().contains(event.pos()))
        ):
            return
        self.close_zoom()

    def close_zoom(self):
        if self._closing:
            return
        self._closing = True

        if hasattr(self, "lbl_loading"):
            self.lbl_loading.hide()

        if hasattr(self, "hd_thread") and self.hd_thread:
            try:
                self.hd_thread.image_loaded.disconnect()
            except Exception:
                pass

        if hasattr(self, "group_in") and self.group_in:
            self.group_in.stop()

        self.anim_geom_out = QPropertyAnimation(self.card_3d, b"geometry", self)
        self.anim_geom_out.setDuration(380)
        self.anim_geom_out.setStartValue(self.card_3d.geometry())
        self.anim_geom_out.setEndValue(self.origin_rect)
        self.anim_geom_out.setEasingCurve(QEasingCurve.Type.OutCubic)

        self.anim_bg_out = QPropertyAnimation(self, b"bgAlpha", self)
        self.anim_bg_out.setDuration(380)
        self.anim_bg_out.setStartValue(self.bgAlpha)
        self.anim_bg_out.setEndValue(0)
        self.anim_bg_out.setEasingCurve(QEasingCurve.Type.OutCubic)

        self.group_out = QParallelAnimationGroup(self)
        self.group_out.addAnimation(self.anim_geom_out)
        self.group_out.addAnimation(self.anim_bg_out)

        def al_completar():
            try:
                if self.card_3d and self.card_3d._gl_canvas is not None:
                    self.card_3d._gl_canvas.cleanup()
            except Exception:
                pass
            try:
                if self.parent_window:
                    self.parent_window.removeEventFilter(self)
            except Exception:
                pass
            self.hide()
            self.deleteLater()

        self.group_out.finished.connect(al_completar)
        self.group_out.start()
