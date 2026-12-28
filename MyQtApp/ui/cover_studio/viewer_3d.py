"""Lienzo editable de portada y visor interactivo 3D de Binders y Portamazos."""

from __future__ import annotations

import copy
import math
from PyQt6.QtCore import Qt, QRectF, QPointF, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QPainter, QPainterPath, QColor, QLinearGradient, QRadialGradient,
    QPen, QBrush, QFont, QPixmap, QPolygonF, QTransform, QImage
)
from PyQt6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy
)

from MyQtApp.i18n import t
from MyQtApp.ui.cover_studio.rendering import (
    normalize_advanced_design,
    render_advanced_elements,
    render_back_cover_surface,
    render_inside_cover_surface,
)


class _EditableCoverCanvas(QWidget):
    """Lienzo interactivo para arrastrar, escalar y seleccionar stickers/figuras."""
    selection_changed = pyqtSignal(int)
    elements_modified = pyqtSignal()

    def __init__(self, preview_provider, parent=None):
        super().__init__(parent)
        self._preview_provider = preview_provider
        self._face = "front"
        self._elements: list[dict] = []
        self._selected_idx = -1
        self._drag_mode = None  # "move" | "resize"
        self._drag_start = QPointF()
        self._orig_el = None
        self.setMinimumSize(320, 420)
        self.setMouseTracking(True)

    def set_state(self, face: str, elements: list[dict], selected_idx: int = -1):
        self._face = face
        self._elements = elements
        self._selected_idx = selected_idx if 0 <= selected_idx < len(elements) else -1
        self.update()

    def _cover_rect(self) -> QRectF:
        pad = 14.0
        avail_w = max(80.0, self.width() - pad * 2)
        avail_h = max(80.0, self.height() - pad * 2)
        ratio = 0.75 if self._preview_provider("is_binder") else 0.82
        if avail_w / avail_h > ratio:
            ch = avail_h
            cw = ch * ratio
        else:
            cw = avail_w
            ch = cw / ratio
        return QRectF((self.width() - cw) / 2.0, (self.height() - ch) / 2.0, cw, ch)

    def _el_rect(self, el: dict, cr: QRectF) -> QRectF:
        cx = cr.left() + float(el.get("x", 0.5)) * cr.width()
        cy = cr.top() + float(el.get("y", 0.5)) * cr.height()
        ew = max(14.0, float(el.get("w", 0.22)) * cr.width())
        eh = max(14.0, float(el.get("h", 0.22)) * cr.height())
        return QRectF(cx - ew / 2.0, cy - eh / 2.0, ew, eh)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        painter.fillRect(self.rect(), QColor("#f8ecf0"))
        cr = self._cover_rect()

        base_pix = self._preview_provider(
            "base_face_pixmap",
            self._face,
            int(cr.width()),
            int(cr.height()),
        )
        if base_pix and not base_pix.isNull():
            painter.drawPixmap(cr.topLeft(), base_pix)
        else:
            render_advanced_elements(painter, cr, self._elements)

        if 0 <= self._selected_idx < len(self._elements):
            sel_rect = self._el_rect(self._elements[self._selected_idx], cr)
            painter.setPen(QPen(QColor("#06b6d4"), 2.0, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(sel_rect)
            handle = QRectF(sel_rect.right() - 6, sel_rect.bottom() - 6, 12, 12)
            painter.setPen(QPen(QColor("#ffffff"), 1.5))
            painter.setBrush(QColor("#06b6d4"))
            painter.drawEllipse(handle)

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pos = QPointF(event.position())
        cr = self._cover_rect()

        if 0 <= self._selected_idx < len(self._elements):
            sr = self._el_rect(self._elements[self._selected_idx], cr)
            handle = QRectF(sr.right() - 9, sr.bottom() - 9, 18, 18)
            if handle.contains(pos):
                self._drag_mode = "resize"
                self._drag_start = pos
                self._orig_el = copy.deepcopy(self._elements[self._selected_idx])
                return

        hit = -1
        for i in range(len(self._elements) - 1, -1, -1):
            if self._el_rect(self._elements[i], cr).contains(pos):
                hit = i
                break

        self._selected_idx = hit
        self.selection_changed.emit(hit)
        if hit >= 0:
            self._drag_mode = "move"
            self._drag_start = pos
            self._orig_el = copy.deepcopy(self._elements[hit])
        self.update()

    def mouseMoveEvent(self, event):
        if not self._drag_mode or self._orig_el is None or not (0 <= self._selected_idx < len(self._elements)):
            return
        pos = QPointF(event.position())
        cr = self._cover_rect()
        dx = (pos.x() - self._drag_start.x()) / max(1.0, cr.width())
        dy = (pos.y() - self._drag_start.y()) / max(1.0, cr.height())
        el = self._elements[self._selected_idx]

        if self._drag_mode == "move":
            el["x"] = max(0.05, min(0.95, float(self._orig_el.get("x", 0.5)) + dx))
            el["y"] = max(0.05, min(0.95, float(self._orig_el.get("y", 0.5)) + dy))
        elif self._drag_mode == "resize":
            delta = max(dx, dy) if abs(dx) >= abs(dy) else dy
            new_w = max(0.06, min(0.95, float(self._orig_el.get("w", 0.22)) + delta * 1.4))
            new_h = max(0.06, min(0.95, float(self._orig_el.get("h", 0.22)) + delta * 1.4))
            el["w"] = new_w
            el["h"] = new_h

        self.update()
        self.elements_modified.emit()

    def mouseReleaseEvent(self, event):
        self._drag_mode = None
        self._orig_el = None


class Interactive3DViewerDialog(QDialog):
    """
    Visor 3D interactivo (rotación libre 360° con el ratón) para inspeccionar
    el Binder o Portamazos completo (frente, lomo, hojas/grosor y parte trasera).
    """

    def __init__(
        self,
        title: str,
        front_pixmap: QPixmap,
        back_pixmap: QPixmap,
        spine_color: str = "#18181b",
        edge_color: str = "#e2e8f0",
        item_type: str = "binder",
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle(f"{t('Vista 3D')} — {title}")
        self.setMinimumSize(640, 620)
        self.resize(720, 680)
        self._front = front_pixmap
        self._back = back_pixmap
        self._spine_col = QColor(spine_color) if QColor(spine_color).isValid() else QColor("#18181b")
        self._edge_col = QColor(edge_color) if QColor(edge_color).isValid() else QColor("#e2e8f0")
        self._item_type = item_type

        self._yaw = -22.0   # grados (-180..180)
        self._pitch = 8.0   # grados (-35..35)
        self._auto_spin = False

        self.setStyleSheet("""
            QDialog {
                background-color: #0f172a;
                color: #f8fafc;
            }
            QPushButton {
                background-color: #1e293b;
                color: #f8fafc;
                border: 1px solid #334155;
                border-radius: 8px;
                padding: 6px 14px;
                font-weight: 600;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #334155;
                border-color: #f56b7b;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)

        hdr = QHBoxLayout()
        lbl_t = QLabel(f"{title}  •  {t('Arrastra para rotar 360° en 3D')}")
        lbl_t.setStyleSheet("font-size: 14px; font-weight: 700; color: #f8fafc;")
        hdr.addWidget(lbl_t)
        hdr.addStretch()
        layout.addLayout(hdr)

        self.canvas = _Viewer3DCanvas(self)
        self.canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout.addWidget(self.canvas, stretch=1)

        controls = QHBoxLayout()
        controls.setSpacing(8)

        btn_front = QPushButton(t("Frente"))
        btn_front.clicked.connect(lambda: self.set_angles(-15.0, 6.0))
        btn_spine = QPushButton(t("Lomo"))
        btn_spine.clicked.connect(lambda: self.set_angles(-88.0, 4.0))
        btn_back = QPushButton(t("Atrás"))
        btn_back.clicked.connect(lambda: self.set_angles(168.0, 6.0))
        self.btn_spin = QPushButton(t("Auto-girar"))
        self.btn_spin.setCheckable(True)
        self.btn_spin.toggled.connect(self._toggle_spin)
        btn_close = QPushButton(t("Cerrar"))
        btn_close.setStyleSheet("background-color: #f56b7b; border-color: #e11d48; color: #ffffff;")
        btn_close.clicked.connect(self.accept)

        controls.addWidget(btn_front)
        controls.addWidget(btn_spine)
        controls.addWidget(btn_back)
        controls.addWidget(self.btn_spin)
        controls.addStretch()
        controls.addWidget(btn_close)
        layout.addLayout(controls)

        self._spin_timer = QTimer(self)
        self._spin_timer.setInterval(30)
        self._spin_timer.timeout.connect(self._on_spin_tick)

    def set_angles(self, yaw: float, pitch: float):
        self._yaw = yaw
        self._pitch = max(-35.0, min(35.0, pitch))
        self.canvas.update()

    def _toggle_spin(self, checked: bool):
        self._auto_spin = checked
        if checked:
            self._spin_timer.start()
        else:
            self._spin_timer.stop()

    def _on_spin_tick(self):
        self._yaw = (self._yaw + 1.4 + 180.0) % 360.0 - 180.0
        self.canvas.update()


class _Viewer3DCanvas(QWidget):
    def __init__(self, viewer: Interactive3DViewerDialog):
        super().__init__(viewer)
        self._viewer = viewer
        self._last_pos = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._last_pos = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self._last_pos is not None:
            delta = event.position() - self._last_pos
            self._last_pos = event.position()
            yaw = self._viewer._yaw + delta.x() * 0.65
            while yaw > 180.0:
                yaw -= 360.0
            while yaw < -180.0:
                yaw += 360.0
            self._viewer._yaw = yaw
            self._viewer._pitch = max(-35.0, min(35.0, self._viewer._pitch - delta.y() * 0.4))
            self.update()

    def mouseReleaseEvent(self, event):
        self._last_pos = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        w, h = float(self.width()), float(self.height())
        bg = QRadialGradient(w * 0.5, h * 0.45, max(w, h) * 0.65)
        bg.setColorAt(0.0, QColor("#1e293b"))
        bg.setColorAt(1.0, QColor("#0b1120"))
        painter.fillRect(self.rect(), bg)

        yaw = math.radians(self._viewer._yaw)
        pitch = math.radians(self._viewer._pitch)

        half_w = min(w, h) * (0.24 if self._viewer._item_type == "binder" else 0.25)
        half_h = half_w * (1.33 if self._viewer._item_type == "binder" else 1.22)
        half_d = half_w * (0.19 if self._viewer._item_type == "binder" else 0.46)

        # 8 vértices de caja 3D centrada
        pts_3d = [
            (-half_w, -half_h,  half_d),  # 0 Front TL
            ( half_w, -half_h,  half_d),  # 1 Front TR
            ( half_w,  half_h,  half_d),  # 2 Front BR
            (-half_w,  half_h,  half_d),  # 3 Front BL
            (-half_w, -half_h, -half_d),  # 4 Back TL
            ( half_w, -half_h, -half_d),  # 5 Back TR
            ( half_w,  half_h, -half_d),  # 6 Back BR
            (-half_w,  half_h, -half_d),  # 7 Back BL
        ]

        cy_a, sy_a = math.cos(yaw), math.sin(yaw)
        cp_a, sp_a = math.cos(pitch), math.sin(pitch)
        cam_dist = half_w * 6.5

        proj = []
        rot_z = []
        for x, y, z in pts_3d:
            # Rotación Y (yaw)
            rx = x * cy_a + z * sy_a
            rz = -x * sy_a + z * cy_a
            # Rotación X (pitch)
            ry = y * cp_a - rz * sp_a
            rz2 = y * sp_a + rz * cp_a
            scale = cam_dist / (cam_dist - rz2)
            proj.append(QPointF(w * 0.5 + rx * scale, h * 0.5 + ry * scale))
            rot_z.append(rz2)

        # Sombra base suave
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 95))
        painter.drawEllipse(QPointF(w * 0.5, h * 0.5 + half_h + 26), half_w * 1.15, 18.0)

        # Caras: (indices, tipo, color/pixmap)
        faces = [
            ((0, 1, 2, 3), "front", None),
            ((5, 4, 7, 6), "back", None),
            ((4, 0, 3, 7), "left", self._viewer._spine_col),
            ((1, 5, 6, 2), "right", self._viewer._edge_col),
            ((4, 5, 1, 0), "top", self._viewer._spine_col.lighter(115)),
            ((3, 2, 6, 7), "bottom", self._viewer._spine_col.darker(120)),
        ]

        def face_normal_z(idxs):
            p0, p1, p2 = proj[idxs[0]], proj[idxs[1]], proj[idxs[2]]
            return (p1.x() - p0.x()) * (p2.y() - p0.y()) - (p1.y() - p0.y()) * (p2.x() - p0.x())

        def face_depth(idxs):
            return sum(rot_z[i] for i in idxs) / 4.0

        visible_faces = [f for f in faces if face_normal_z(f[0]) > 0]
        visible_faces.sort(key=lambda f: face_depth(f[0]))

        for idxs, ftype, col in visible_faces:
            quad = QPolygonF([proj[i] for i in idxs])
            if ftype in ("front", "back"):
                pix = self._viewer._front if ftype == "front" else self._viewer._back
                if pix and not pix.isNull():
                    src_poly = QPolygonF([
                        QPointF(0, 0),
                        QPointF(pix.width(), 0),
                        QPointF(pix.width(), pix.height()),
                        QPointF(0, pix.height()),
                    ])
                    tr = QTransform()
                    if QTransform.quadToQuad(src_poly, quad, tr):
                        painter.save()
                        painter.setTransform(tr, True)
                        painter.drawPixmap(0, 0, pix)
                        painter.restore()
                        painter.setPen(QPen(QColor(255, 255, 255, 50), 1.0))
                        painter.setBrush(Qt.BrushStyle.NoBrush)
                        painter.drawPolygon(quad)
                        continue
            painter.setPen(QPen(QColor(15, 23, 42, 160), 1.0))
            painter.setBrush(col)
            painter.drawPolygon(quad)
            if ftype == "right" and self._viewer._item_type == "binder":
                # Líneas simulando páginas apiladas en el borde derecho
                painter.setPen(QPen(QColor(100, 116, 139, 130), 1.0))
                for t_frac in (0.25, 0.5, 0.75):
                    a = QPointF(
                        proj[idxs[0]].x() + (proj[idxs[1]].x() - proj[idxs[0]].x()) * t_frac,
                        proj[idxs[0]].y() + (proj[idxs[1]].y() - proj[idxs[0]].y()) * t_frac,
                    )
                    b = QPointF(
                        proj[idxs[3]].x() + (proj[idxs[2]].x() - proj[idxs[3]].x()) * t_frac,
                        proj[idxs[3]].y() + (proj[idxs[2]].y() - proj[idxs[3]].y()) * t_frac,
                    )
                    painter.drawLine(a, b)
