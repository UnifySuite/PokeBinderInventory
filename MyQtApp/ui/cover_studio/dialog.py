"""Diálogo principal del Estudio Avanzado de Personalización de Portadas."""

from __future__ import annotations

import copy
import os
import shutil
import uuid

from PyQt6.QtCore import Qt, QSize, QRectF
from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QComboBox, QSlider, QSpinBox, QLineEdit, QColorDialog, QFileDialog,
    QListWidget, QListWidgetItem, QFrame, QScrollArea, QGridLayout,
    QSizePolicy, QMessageBox, QButtonGroup
)

from MyQtApp.i18n import t
from MyQtApp.ui.cover_studio.rendering import (
    CUSTOM_STICKERS_DIR,
    POKEMON_STICKER_FILES,
    SHAPE_PRESETS,
    STICKER_PRESETS,
    _render_palette_icon,
    normalize_advanced_design,
    render_advanced_elements,
    render_inside_cover_surface,
)
from MyQtApp.ui.cover_studio.viewer_3d import (
    Interactive3DViewerDialog,
    _EditableCoverCanvas,
)


class AdvancedCoverStudioDialog(QDialog):
    """
    Estudio Avanzado de Personalización para Binder o Portamazos:
    - Edición independiente de Cara Delantera y Cara Trasera
    - Stickers Pokémon vectoriales, stickers de arte Pokémon y stickers PNG personalizados
    - Figuras geométricas para componer diseños creativos y texto personalizado
    - Control de color, borde, rotación, opacidad, orden de capas y Vista 3D en tiempo real
    """

    def __init__(
        self,
        item_type: str = "binder",
        name: str = "Mi Diseño",
        design_name: str = "Charizard Fuego",
        custom_color: str = "auto",
        custom_image: str | None = None,
        advanced_design: dict | None = None,
        face_renderer=None,
        initial_face: str = "front",
        interior_color: str | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self._item_type = item_type
        self._name = name or ("Mi Binder" if item_type == "binder" else "Mi Mazo")
        self._design_name = design_name
        self._custom_color = custom_color
        self._custom_image = custom_image
        self._face_renderer = face_renderer
        self._interior_color = interior_color or "#18181e"
        self._adv = normalize_advanced_design(advanced_design)
        self._face = "front"
        self._selected_idx = -1

        title_lbl = t("Estudio Avanzado de Binder") if item_type == "binder" else t("Estudio Avanzado de Portamazos")
        self.setWindowTitle(title_lbl)
        self.setMinimumSize(1130, 680)
        self.resize(1200, 720)
        self.setStyleSheet("""
            QDialog {
                background-color: #fff6f8;
                color: #3f2730;
            }
            QFrame#StudioSidePanel {
                background-color: #ffffff;
                border: 1.5px solid #f2c4ce;
                border-radius: 12px;
            }
            QLabel { color: #5a2a3a; font-weight: 600; border: none; background: transparent; }
            QPushButton {
                background-color: #ffffff;
                color: #5a2a3a;
                border: 1.5px solid #f2b8c3;
                border-radius: 8px;
                padding: 5px 10px;
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #ffe4eb;
                border-color: #f56b7b;
            }
            QPushButton:checked {
                background-color: #f56b7b;
                color: #ffffff;
                border-color: #e11d48;
            }
            QPushButton#VisualPaletteBtn {
                background-color: #fff9fa;
                border: 1.5px solid #f2c4ce;
                border-radius: 10px;
                padding: 4px;
            }
            QPushButton#VisualPaletteBtn:hover {
                background-color: #ffe4eb;
                border-color: #f56b7b;
            }
            QListWidget, QLineEdit, QSpinBox {
                background-color: #ffffff;
                color: #3f2730;
                border: 1.5px solid #f2b8c3;
                border-radius: 7px;
                padding: 4px;
            }
        """)

        root = QHBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(14)

        # --- Columna Izquierda: Paleta Visual de Stickers, Figuras y Texto ---
        left_panel = QFrame()
        left_panel.setObjectName("StudioSidePanel")
        left_panel.setFixedWidth(256)
        left_lay = QVBoxLayout(left_panel)
        left_lay.setContentsMargins(10, 10, 10, 10)
        left_lay.setSpacing(8)

        lbl_pal = QLabel(t("Stickers y Figuras"))
        lbl_pal.setStyleSheet("font-size: 13px; font-weight: 700; border: none;")
        left_lay.addWidget(lbl_pal)

        scroll_pal = QScrollArea()
        scroll_pal.setWidgetResizable(True)
        scroll_pal.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll_pal.setStyleSheet("QScrollArea { border: none; background: transparent; }")
        pal_inner = QWidget()
        pal_inner.setObjectName("StudioPalInner")
        pal_inner.setStyleSheet("QWidget#StudioPalInner { background-color: #ffffff; border: none; }")
        pal_vbox = QVBoxLayout(pal_inner)
        pal_vbox.setContentsMargins(0, 0, 6, 0)
        pal_vbox.setSpacing(8)

        self._palette_sticker_buttons: list[QPushButton] = []
        self._palette_image_buttons: list[QPushButton] = []
        self._palette_shape_buttons: list[QPushButton] = []

        # Stickers vectoriales (cuadrícula visual 3 columnas)
        lbl_st = QLabel(t("Stickers Pokémon"))
        lbl_st.setStyleSheet("font-size: 11px; color: #8c5464; border: none;")
        pal_vbox.addWidget(lbl_st)
        grid_st = QGridLayout()
        grid_st.setSpacing(6)
        for i, (key, label, col) in enumerate(STICKER_PRESETS):
            b = QPushButton("")
            b.setObjectName("VisualPaletteBtn")
            b.setFixedSize(60, 52)
            b.setIcon(_render_palette_icon("sticker", key, col, size=40))
            b.setIconSize(QSize(36, 36))
            b.setToolTip(t(label))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda ch, k=key, c=col: self._add_element({
                "id": uuid.uuid4().hex[:8],
                "kind": "sticker",
                "key": k,
                "x": 0.5, "y": 0.45,
                "w": 0.24, "h": 0.24,
                "rotation": 0,
                "color": c,
                "border_color": "#ffffff",
                "border_width": 2,
                "opacity": 1.0,
            }))
            grid_st.addWidget(b, i // 3, i % 3)
            self._palette_sticker_buttons.append(b)
        pal_vbox.addLayout(grid_st)

        # Stickers de ilustraciones Pokémon (cuadrícula visual 3 columnas)
        lbl_pk = QLabel(t("Ilustraciones Pokémon"))
        lbl_pk.setStyleSheet("font-size: 11px; color: #8c5464; border: none;")
        pal_vbox.addWidget(lbl_pk)
        grid_pk = QGridLayout()
        grid_pk.setSpacing(6)
        for i, (fname, label) in enumerate(POKEMON_STICKER_FILES):
            ico = _render_palette_icon("image", fname, size=48)
            b = QPushButton("" if not ico.isNull() else label)
            b.setObjectName("VisualPaletteBtn")
            b.setFixedSize(60, 58)
            if not ico.isNull():
                b.setIcon(ico)
                b.setIconSize(QSize(44, 44))
            b.setToolTip(label)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda ch, fn=fname: self._add_element({
                "id": uuid.uuid4().hex[:8],
                "kind": "image",
                "image_path": fn,
                "x": 0.5, "y": 0.45,
                "w": 0.34, "h": 0.34,
                "rotation": 0,
                "color": "#ffffff",
                "border_color": "#ffffff",
                "border_width": 0,
                "opacity": 1.0,
            }))
            grid_pk.addWidget(b, i // 3, i % 3)
            self._palette_image_buttons.append(b)
        pal_vbox.addLayout(grid_pk)

        btn_custom_sticker = QPushButton(t("+ Imagen Propia"))
        btn_custom_sticker.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_custom_sticker.clicked.connect(self._add_custom_image_sticker)
        pal_vbox.addWidget(btn_custom_sticker)

        # Figuras geométricas (cuadrícula visual 3 columnas)
        lbl_sh = QLabel(t("Figuras para Formas"))
        lbl_sh.setStyleSheet("font-size: 11px; color: #8c5464; border: none;")
        pal_vbox.addWidget(lbl_sh)
        grid_sh = QGridLayout()
        grid_sh.setSpacing(6)
        for i, (key, label) in enumerate(SHAPE_PRESETS):
            b = QPushButton("")
            b.setObjectName("VisualPaletteBtn")
            b.setFixedSize(60, 52)
            b.setIcon(_render_palette_icon("shape", key, "#f59e0b", size=40))
            b.setIconSize(QSize(36, 36))
            b.setToolTip(t(label))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda ch, k=key: self._add_element({
                "id": uuid.uuid4().hex[:8],
                "kind": "shape",
                "key": k,
                "x": 0.5, "y": 0.48,
                "w": 0.65 if k == "stripe" else (0.78 if k == "frame" else 0.26),
                "h": 0.16 if k == "stripe" else (0.82 if k == "frame" else 0.26),
                "rotation": -12 if k == "stripe" else 0,
                "color": "#f59e0b",
                "border_color": "#ffffff",
                "border_width": 2,
                "opacity": 0.9,
            }))
            grid_sh.addWidget(b, i // 3, i % 3)
            self._palette_shape_buttons.append(b)
        pal_vbox.addLayout(grid_sh)

        # Texto personalizado
        btn_add_text = QPushButton(t("+ Agregar Texto"))
        btn_add_text.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add_text.clicked.connect(lambda: self._add_element({
            "id": uuid.uuid4().hex[:8],
            "kind": "text",
            "text": self._name,
            "x": 0.5, "y": 0.22,
            "w": 0.72, "h": 0.14,
            "rotation": 0,
            "color": "#ffffff",
            "border_color": "#0f172a",
            "border_width": 2,
            "opacity": 1.0,
        }))
        pal_vbox.addWidget(btn_add_text)
        pal_vbox.addStretch()

        scroll_pal.setWidget(pal_inner)
        left_lay.addWidget(scroll_pal, stretch=1)
        root.addWidget(left_panel)

        # --- Columna Central: Switch Delantera/Trasera/Portada + Canvas + Botón Vista 3D ---
        center_col = QVBoxLayout()
        center_col.setSpacing(10)

        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)
        self.btn_face_front = QPushButton(t("Delantera"))
        self.btn_face_front.setCheckable(True)
        self.btn_face_front.setChecked(True)
        self.btn_face_front.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)

        self.btn_face_back = QPushButton(t("Trasera"))
        self.btn_face_back.setCheckable(True)
        self.btn_face_back.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)

        face_group = QButtonGroup(self)
        face_group.setExclusive(True)
        face_group.addButton(self.btn_face_front)
        face_group.addButton(self.btn_face_back)
        self.btn_face_front.clicked.connect(lambda: self._switch_face("front"))
        self.btn_face_back.clicked.connect(lambda: self._switch_face("back"))

        self.btn_face_inside = None
        if item_type == "binder":
            self.btn_face_inside = QPushButton(t("Portada"))
            self.btn_face_inside.setCheckable(True)
            self.btn_face_inside.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
            face_group.addButton(self.btn_face_inside)
            self.btn_face_inside.clicked.connect(lambda: self._switch_face("inside"))

        btn_3d = QPushButton(t("Vista 3D"))
        btn_3d.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        btn_3d.setStyleSheet(
            "background-color: #0ea5e9; color: #ffffff; border-color: #0284c7; font-weight: 700;"
        )
        btn_3d.clicked.connect(self._open_3d_preview)

        top_bar.addWidget(self.btn_face_front)
        top_bar.addWidget(self.btn_face_back)
        if self.btn_face_inside is not None:
            top_bar.addWidget(self.btn_face_inside)
        top_bar.addStretch()
        top_bar.addWidget(btn_3d)
        center_col.addLayout(top_bar)

        # Barra de controles específicos para la cara interior de portada (Issue #59)
        self.inside_controls_bar = QWidget()
        inside_lay = QHBoxLayout(self.inside_controls_bar)
        inside_lay.setContentsMargins(0, 0, 0, 0)
        inside_lay.setSpacing(6)

        self.btn_inside_color = QPushButton(t("Color Interior"))
        self.btn_inside_color.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.btn_inside_color.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_inside_color.clicked.connect(self._pick_inside_color)
        inside_lay.addWidget(self.btn_inside_color)

        self.btn_toggle_pocket = QPushButton(t("Bolsillo"))
        self.btn_toggle_pocket.setCheckable(True)
        self.btn_toggle_pocket.setChecked(self._adv.get("inside_show_pocket", True))
        self.btn_toggle_pocket.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.btn_toggle_pocket.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle_pocket.toggled.connect(self._on_inside_pocket_toggled)
        inside_lay.addWidget(self.btn_toggle_pocket)

        self.btn_toggle_title = QPushButton(t("Emblema"))
        self.btn_toggle_title.setCheckable(True)
        self.btn_toggle_title.setChecked(self._adv.get("inside_show_title", True))
        self.btn_toggle_title.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.btn_toggle_title.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle_title.toggled.connect(self._on_inside_title_toggled)
        inside_lay.addWidget(self.btn_toggle_title)

        self.txt_inside_title = QLineEdit()
        self.txt_inside_title.setPlaceholderText(t("Título interior (opcional)..."))
        self.txt_inside_title.setText(self._adv.get("inside_title") or "")
        self.txt_inside_title.textChanged.connect(self._on_inside_title_text_changed)
        inside_lay.addWidget(self.txt_inside_title, stretch=1)

        self.inside_controls_bar.setVisible(False)
        center_col.addWidget(self.inside_controls_bar)

        self.canvas = _EditableCoverCanvas(self._provide_preview, self)
        self.canvas.selection_changed.connect(self._on_canvas_selection)
        self.canvas.elements_modified.connect(self._sync_inspector_from_selection)
        center_col.addWidget(self.canvas, stretch=1)

        hint = QLabel(t("Arrastra para mover • Usa el círculo azul para redimensionar"))
        hint.setWordWrap(True)
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setStyleSheet("font-size: 11px; color: #8c5464;")
        center_col.addWidget(hint)
        root.addLayout(center_col, stretch=1)

        # --- Columna Derecha: Capas, Inspector y Guardar ---
        right_panel = QFrame()
        right_panel.setObjectName("StudioSidePanel")
        right_panel.setFixedWidth(325)
        right_lay = QVBoxLayout(right_panel)
        right_lay.setContentsMargins(10, 10, 10, 10)
        right_lay.setSpacing(8)

        lbl_layers = QLabel(t("Capas de esta cara"))
        lbl_layers.setStyleSheet("font-size: 13px; font-weight: 700; border: none;")
        right_lay.addWidget(lbl_layers)

        self.layer_list = QListWidget()
        self.layer_list.setFixedHeight(130)
        self.layer_list.currentRowChanged.connect(self._on_layer_row_changed)
        right_lay.addWidget(self.layer_list)

        layer_btns = QHBoxLayout()
        layer_btns.setSpacing(5)
        btn_up = QPushButton("▲")
        btn_up.setFixedWidth(30)
        btn_up.setStyleSheet("padding: 5px 2px;")
        btn_up.setToolTip(t("Subir capa"))
        btn_up.clicked.connect(lambda: self._move_layer(1))
        btn_dn = QPushButton("▼")
        btn_dn.setFixedWidth(30)
        btn_dn.setStyleSheet("padding: 5px 2px;")
        btn_dn.setToolTip(t("Bajar capa"))
        btn_dn.clicked.connect(lambda: self._move_layer(-1))
        btn_dup = QPushButton(t("Duplicar"))
        btn_dup.setStyleSheet("padding: 5px 6px;")
        btn_dup.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        btn_dup.clicked.connect(self._duplicate_selected)
        btn_del = QPushButton(t("Eliminar"))
        btn_del.setStyleSheet("padding: 5px 6px;")
        btn_del.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        btn_del.clicked.connect(self._delete_selected)
        layer_btns.addWidget(btn_up)
        layer_btns.addWidget(btn_dn)
        layer_btns.addWidget(btn_dup, 1)
        layer_btns.addWidget(btn_del, 1)
        right_lay.addLayout(layer_btns)

        # Propiedades del elemento seleccionado
        lbl_props = QLabel(t("Propiedades del elemento"))
        lbl_props.setStyleSheet("font-size: 12px; font-weight: 700; border: none;")
        right_lay.addWidget(lbl_props)

        self.txt_el_text = QLineEdit()
        self.txt_el_text.setPlaceholderText(t("Texto..."))
        self.txt_el_text.textChanged.connect(self._on_text_edited)
        right_lay.addWidget(self.txt_el_text)

        col_row = QHBoxLayout()
        self.btn_el_color = QPushButton(t("Color"))
        self.btn_el_color.clicked.connect(self._pick_element_color)
        self.btn_el_border = QPushButton(t("Borde"))
        self.btn_el_border.clicked.connect(self._pick_element_border)
        col_row.addWidget(self.btn_el_color)
        col_row.addWidget(self.btn_el_border)
        right_lay.addLayout(col_row)

        rot_row = QHBoxLayout()
        rot_row.addWidget(QLabel(t("Rotación:")))
        self.slider_rot = QSlider(Qt.Orientation.Horizontal)
        self.slider_rot.setRange(-180, 180)
        self.slider_rot.valueChanged.connect(self._on_rot_changed)
        self.lbl_rot_val = QLabel("0°")
        self.lbl_rot_val.setFixedWidth(36)
        rot_row.addWidget(self.slider_rot)
        rot_row.addWidget(self.lbl_rot_val)
        right_lay.addLayout(rot_row)

        size_row = QHBoxLayout()
        size_row.addWidget(QLabel(t("Tamaño:")))
        self.slider_size = QSlider(Qt.Orientation.Horizontal)
        self.slider_size.setRange(6, 95)
        self.slider_size.valueChanged.connect(self._on_size_changed)
        size_row.addWidget(self.slider_size)
        right_lay.addLayout(size_row)

        op_row = QHBoxLayout()
        op_row.addWidget(QLabel(t("Opacidad:")))
        self.slider_op = QSlider(Qt.Orientation.Horizontal)
        self.slider_op.setRange(15, 100)
        self.slider_op.setValue(100)
        self.slider_op.valueChanged.connect(self._on_opacity_changed)
        op_row.addWidget(self.slider_op)
        right_lay.addLayout(op_row)

        right_lay.addStretch()

        btn_clear_face = QPushButton(t("Limpiar esta cara"))
        btn_clear_face.clicked.connect(self._clear_current_face)
        right_lay.addWidget(btn_clear_face)

        actions_row = QHBoxLayout()
        btn_cancel = QPushButton(t("Cancelar"))
        btn_cancel.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        btn_cancel.clicked.connect(self.reject)
        btn_ok = QPushButton(t("Aplicar"))
        btn_ok.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        btn_ok.setStyleSheet(
            "background-color: #f56b7b; color: #ffffff; border-color: #e11d48; font-weight: 700;"
        )
        btn_ok.clicked.connect(self.accept)
        actions_row.addWidget(btn_cancel, 1)
        actions_row.addWidget(btn_ok, 1)
        right_lay.addLayout(actions_row)

        root.addWidget(right_panel)

        if initial_face == "inside" and self.btn_face_inside is not None:
            self.btn_face_inside.setChecked(True)
            self._face = "inside"
            self.inside_controls_bar.setVisible(True)
        elif initial_face == "back":
            self.btn_face_back.setChecked(True)
            self._face = "back"

        self._refresh_canvas_and_layers()

    def _current_list(self) -> list[dict]:
        return self._adv.setdefault(self._face, [])

    def _provide_preview(self, req: str, *args):
        if req == "is_binder":
            return self._item_type == "binder"
        if req == "base_face_pixmap":
            face, w, h = args
            if face == "inside":
                pix = QPixmap(max(16, int(w)), max(16, int(h)))
                pix.fill(Qt.GlobalColor.transparent)
                p = QPainter(pix)
                try:
                    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                    render_inside_cover_surface(
                        p,
                        QRectF(0.0, 0.0, float(pix.width()), float(pix.height())),
                        self._interior_color,
                        self._name,
                        advanced_design=self._adv,
                        include_advanced=True,
                    )
                finally:
                    p.end()
                return pix
            if self._face_renderer:
                return self._face_renderer(
                    face, w, h, self._adv.get("back_color"),
                    include_advanced=True, adv_override=self._adv,
                )
            pix = QPixmap(w, h)
            pix.fill(QColor("#1e293b"))
            p = QPainter(pix)
            try:
                p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                render_advanced_elements(
                    p,
                    QRectF(0.0, 0.0, float(pix.width()), float(pix.height())),
                    self._adv.get(face, []),
                )
            finally:
                p.end()
            return pix
        return None

    def _switch_face(self, face: str):
        self._face = face
        self._selected_idx = -1
        if hasattr(self, "inside_controls_bar"):
            self.inside_controls_bar.setVisible(face == "inside" and self._item_type == "binder")
        self._refresh_canvas_and_layers()

    def _pick_inside_color(self):
        init = QColor(self._adv.get("inside_color") or self._interior_color or "#18181e")
        c = QColorDialog.getColor(init, self, t("Color de interior de portada"))
        if c.isValid():
            self._adv["inside_color"] = c.name()
            self.canvas.update()

    def _on_inside_pocket_toggled(self, checked: bool):
        self._adv["inside_show_pocket"] = bool(checked)
        self.canvas.update()

    def _on_inside_title_toggled(self, checked: bool):
        self._adv["inside_show_title"] = bool(checked)
        self.canvas.update()

    def _on_inside_title_text_changed(self, txt: str):
        clean = txt.strip()
        self._adv["inside_title"] = clean if clean else None
        self.canvas.update()

    def _add_element(self, el: dict):
        lst = self._current_list()
        lst.append(el)
        self._selected_idx = len(lst) - 1
        self._refresh_canvas_and_layers()

    def _add_custom_image_sticker(self):
        fpath, _ = QFileDialog.getOpenFileName(
            self,
            t("Seleccionar imagen para Sticker"),
            "",
            "Imágenes (*.png *.webp *.jpg *.jpeg)"
        )
        if not fpath or not os.path.exists(fpath):
            return
        os.makedirs(CUSTOM_STICKERS_DIR, exist_ok=True)
        ext = os.path.splitext(fpath)[1].lower() or ".png"
        dest_name = f"sticker_{uuid.uuid4().hex[:10]}{ext}"
        dest_path = os.path.join(CUSTOM_STICKERS_DIR, dest_name)
        try:
            shutil.copy2(fpath, dest_path)
            stored = dest_name
        except Exception:
            stored = fpath
        self._add_element({
            "id": uuid.uuid4().hex[:8],
            "kind": "image",
            "image_path": stored,
            "x": 0.5, "y": 0.45,
            "w": 0.28, "h": 0.28,
            "rotation": 0,
            "color": "#ffffff",
            "border_color": "#ffffff",
            "border_width": 0,
            "opacity": 1.0,
        })

    def _pick_back_color(self):
        init = QColor(self._adv.get("back_color") or "#1e293b")
        c = QColorDialog.getColor(init, self, t("Color de la parte trasera"))
        if c.isValid():
            self._adv["back_color"] = c.name()
            if self._face != "back":
                self.btn_face_back.setChecked(True)
                self._switch_face("back")
            else:
                self.canvas.update()

    def _refresh_canvas_and_layers(self):
        lst = self._current_list()
        self.layer_list.blockSignals(True)
        self.layer_list.clear()
        for i, el in enumerate(lst):
            kind = el.get("kind", "sticker")
            label = el.get("text") if kind == "text" else (
                os.path.basename(el.get("image_path", "")) if kind == "image" else el.get("key", kind)
            )
            self.layer_list.addItem(f"{i + 1}. {kind.title()}: {label}")
        if 0 <= self._selected_idx < len(lst):
            self.layer_list.setCurrentRow(self._selected_idx)
        self.layer_list.blockSignals(False)

        self.canvas.set_state(self._face, lst, self._selected_idx)
        self._sync_inspector_from_selection()

    def _on_canvas_selection(self, idx: int):
        self._selected_idx = idx
        self.layer_list.blockSignals(True)
        self.layer_list.setCurrentRow(idx if idx >= 0 else -1)
        self.layer_list.blockSignals(False)
        self._sync_inspector_from_selection()

    def _on_layer_row_changed(self, row: int):
        self._selected_idx = row
        self.canvas.set_state(self._face, self._current_list(), self._selected_idx)
        self._sync_inspector_from_selection()

    def _sync_inspector_from_selection(self):
        lst = self._current_list()
        has_sel = 0 <= self._selected_idx < len(lst)
        for w in (self.btn_el_color, self.btn_el_border, self.slider_rot, self.slider_size, self.slider_op):
            w.setEnabled(has_sel)
        if not has_sel:
            self.txt_el_text.setEnabled(False)
            return

        el = lst[self._selected_idx]
        is_text = el.get("kind") == "text"
        self.txt_el_text.setEnabled(is_text)
        self.txt_el_text.blockSignals(True)
        self.txt_el_text.setText(el.get("text", "") if is_text else "")
        self.txt_el_text.blockSignals(False)

        rot = int(el.get("rotation", 0))
        self.slider_rot.blockSignals(True)
        self.slider_rot.setValue(rot)
        self.slider_rot.blockSignals(False)
        self.lbl_rot_val.setText(f"{rot}°")

        sz = int(max(el.get("w", 0.22), el.get("h", 0.22)) * 100)
        self.slider_size.blockSignals(True)
        self.slider_size.setValue(max(6, min(95, sz)))
        self.slider_size.blockSignals(False)

        op = int(float(el.get("opacity", 1.0)) * 100)
        self.slider_op.blockSignals(True)
        self.slider_op.setValue(max(15, min(100, op)))
        self.slider_op.blockSignals(False)

    def _selected_el(self) -> dict | None:
        lst = self._current_list()
        if 0 <= self._selected_idx < len(lst):
            return lst[self._selected_idx]
        return None

    def _on_text_edited(self, txt: str):
        el = self._selected_el()
        if el and el.get("kind") == "text":
            el["text"] = txt
            self.canvas.update()
            if 0 <= self._selected_idx < self.layer_list.count():
                self.layer_list.item(self._selected_idx).setText(f"{self._selected_idx + 1}. Text: {txt}")

    def _pick_element_color(self):
        el = self._selected_el()
        if not el:
            return
        c = QColorDialog.getColor(QColor(el.get("color", "#fbbf24")), self, t("Color del elemento"))
        if c.isValid():
            el["color"] = c.name()
            self.canvas.update()

    def _pick_element_border(self):
        el = self._selected_el()
        if not el:
            return
        c = QColorDialog.getColor(QColor(el.get("border_color", "#ffffff")), self, t("Color del borde"))
        if c.isValid():
            el["border_color"] = c.name()
            self.canvas.update()

    def _on_rot_changed(self, val: int):
        el = self._selected_el()
        if el:
            el["rotation"] = val
            self.lbl_rot_val.setText(f"{val}°")
            self.canvas.update()

    def _on_size_changed(self, val: int):
        el = self._selected_el()
        if el:
            ratio = float(el.get("h", 0.22)) / max(0.01, float(el.get("w", 0.22)))
            nw = val / 100.0
            nh = max(0.06, min(0.95, nw * ratio))
            el["w"] = nw
            el["h"] = nh
            self.canvas.update()

    def _on_opacity_changed(self, val: int):
        el = self._selected_el()
        if el:
            el["opacity"] = val / 100.0
            self.canvas.update()

    def _move_layer(self, direction: int):
        lst = self._current_list()
        idx = self._selected_idx
        new_idx = idx + direction
        if 0 <= idx < len(lst) and 0 <= new_idx < len(lst):
            lst[idx], lst[new_idx] = lst[new_idx], lst[idx]
            self._selected_idx = new_idx
            self._refresh_canvas_and_layers()

    def _duplicate_selected(self):
        el = self._selected_el()
        if not el:
            return
        dup = copy.deepcopy(el)
        dup["id"] = uuid.uuid4().hex[:8]
        dup["x"] = min(0.92, float(dup.get("x", 0.5)) + 0.05)
        dup["y"] = min(0.92, float(dup.get("y", 0.5)) + 0.05)
        self._add_element(dup)

    def _delete_selected(self):
        lst = self._current_list()
        if 0 <= self._selected_idx < len(lst):
            lst.pop(self._selected_idx)
            self._selected_idx = min(self._selected_idx, len(lst) - 1)
            self._refresh_canvas_and_layers()

    def _clear_current_face(self):
        self._adv[self._face] = []
        self._selected_idx = -1
        self._refresh_canvas_and_layers()

    def _open_3d_preview(self):
        if not self._face_renderer:
            return
        front_pix = self._face_renderer("front", 360, 480, self._adv.get("back_color"), include_advanced=True, adv_override=self._adv)
        back_pix = self._face_renderer("back", 360, 480, self._adv.get("back_color"), include_advanced=True, adv_override=self._adv)
        dlg = Interactive3DViewerDialog(
            title=self._name,
            front_pixmap=front_pix,
            back_pixmap=back_pix,
            item_type=self._item_type,
            parent=self,
        )
        dlg.exec()

    def get_advanced_design(self) -> dict:
        return copy.deepcopy(self._adv)
