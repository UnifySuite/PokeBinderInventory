"""Diálogos de creación, edición y administración de carpetas/binders."""

from __future__ import annotations

import os
import shutil
import time

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import (
    QColorDialog,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from MyQtApp.i18n import t
from MyQtApp.ui.AdvancedCoverStudio import (
    AdvancedCoverStudioDialog,
    normalize_advanced_design,
)
from MyQtApp.ui.BinderCoverWidget import (
    BINDER_COVERS_DIR,
    BINDER_DESIGNS,
    BinderCoverWidget,
    get_design_default_interior_color,
    resolve_design_key,
)
from MyQtApp.ui.binder.constants import BINDER_MODES, BINDER_MODE_ORDER
from MyQtApp.ui.toast import show_toast


def _style_combo_popup_white_text(cb: QComboBox):
    view = cb.view()
    if view is not None:
        pal = view.palette()
        pal.setColor(QPalette.ColorRole.Base, QColor("#0f172a"))
        pal.setColor(QPalette.ColorRole.Window, QColor("#0f172a"))
        pal.setColor(QPalette.ColorRole.Text, QColor("#ffffff"))
        pal.setColor(QPalette.ColorRole.WindowText, QColor("#ffffff"))
        pal.setColor(QPalette.ColorRole.ButtonText, QColor("#ffffff"))
        pal.setColor(QPalette.ColorRole.Highlight, QColor("#e25b70"))
        pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
        view.setPalette(pal)
    for i in range(cb.count()):
        cb.setItemData(i, QColor("#ffffff"), Qt.ItemDataRole.ForegroundRole)


def _contrast_text(hex_col: str) -> str:
    c = QColor(hex_col)
    if not c.isValid():
        return "#ffffff"
    luma = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
    return "#1e293b" if luma > 160 else "#ffffff"


def open_binder_editor_dialog(binder_view, edit_folder_id: str | None = None) -> None:
    """Abre el diálogo unificado para crear o editar un Binder con vista previa 3D en vivo."""
    folders = binder_view.get_user_folders()
    editing = edit_folder_id is not None and edit_folder_id in folders
    existing = folders.get(edit_folder_id, {}) if editing else {}

    dlg = QDialog(binder_view)
    dlg.setWindowTitle(t("Editar Binder") if editing else t("Crear Nuevo Binder"))
    dlg.setFixedSize(660, 520)
    dlg.setStyleSheet("""
        QDialog {
            background-color: #fff5f7;
        }
        QLabel {
            font-weight: 600;
            color: #5a2a3a;
            font-size: 12px;
        }
        QLineEdit, QComboBox {
            border: 2px solid #f7a8b8;
            border-radius: 10px;
            padding: 6px 10px;
            background-color: #ffffff;
            color: #5a2a3a;
            font-size: 13px;
        }
        QComboBox QAbstractItemView {
            background-color: #0f172a;
            color: #ffffff;
            selection-background-color: #e25b70;
            selection-color: #ffffff;
            border: 1.5px solid #f7a8b8;
            outline: none;
        }
        QComboBox QAbstractItemView::item {
            color: #ffffff;
            background-color: #0f172a;
            padding: 6px 10px;
        }
        QComboBox QAbstractItemView::item:selected {
            background-color: #e25b70;
            color: #ffffff;
        }
        QLineEdit:focus, QComboBox:focus {
            border-color: #f56b7b;
        }
        QTabWidget::pane {
            border: 1.5px solid #f2c4ce;
            border-radius: 10px;
            background-color: #ffffff;
            padding: 6px;
        }
        QTabBar::tab {
            background-color: #ffeef2;
            color: #703043;
            border: 1.5px solid #f2c4ce;
            border-bottom: none;
            border-top-left-radius: 8px;
            border-top-right-radius: 8px;
            padding: 6px 16px;
            font-weight: 700;
            font-size: 12px;
            margin-right: 4px;
        }
        QTabBar::tab:selected {
            background-color: #f56b7b;
            color: #ffffff;
            border-color: #e25b70;
        }
    """)

    outer_layout = QHBoxLayout(dlg)
    outer_layout.setContentsMargins(20, 18, 20, 18)
    outer_layout.setSpacing(18)

    default_design = resolve_design_key(existing.get("design", list(BINDER_DESIGNS.keys())[0]))
    init_name = existing.get("name", "") if editing else ""
    init_mode = existing.get("mode", "3x3") if editing else "3x3"
    init_binder_type = "toploader" if (editing and existing.get("binder_type") == "toploader") else "normal"
    init_color = existing.get("color", "auto") if editing else "auto"
    init_custom_image = existing.get("custom_image") if editing else None
    init_advanced = normalize_advanced_design(existing.get("advanced_design") if editing else None)
    init_interior = (
        existing.get("interior_color")
        if editing and existing.get("interior_color")
        else get_design_default_interior_color(default_design)
    )
    is_custom_initially = bool(
        editing and (init_custom_image or (init_color and init_color not in ("", "auto", "#ffeef2")))
    )

    # --- Columna Izquierda: Vista previa física en vivo + muestra de color interior ---
    preview_panel = QFrame()
    preview_panel.setFixedWidth(218)
    preview_panel.setStyleSheet("""
        QFrame {
            background-color: #ffffff;
            border: 1.5px solid #f2c4ce;
            border-radius: 14px;
        }
    """)
    preview_layout = QVBoxLayout(preview_panel)
    preview_layout.setContentsMargins(12, 12, 12, 12)
    preview_layout.setSpacing(8)

    lbl_prev_title = QLabel(t("Vista Previa"))
    lbl_prev_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lbl_prev_title.setStyleSheet("font-size: 12px; font-weight: 700; color: #8c5464; border: none; background: transparent;")
    preview_layout.addWidget(lbl_prev_title)

    live_preview = BinderCoverWidget(
        name=init_name or "Mi Binder",
        design=default_design,
        color=init_color,
        mode=init_mode,
        custom_image=init_custom_image,
        advanced_design=init_advanced,
        binder_type=init_binder_type,
        parent=preview_panel,
    )
    live_preview.setFixedSize(190, 246)
    preview_layout.addWidget(live_preview, alignment=Qt.AlignmentFlag.AlignCenter)

    lbl_int_prev_title = QLabel(t("Color interior de hojas"))
    lbl_int_prev_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lbl_int_prev_title.setStyleSheet("font-size: 11px; font-weight: 600; color: #8c5464; border: none; background: transparent;")
    preview_layout.addWidget(lbl_int_prev_title)

    interior_swatch = QLabel()
    interior_swatch.setFixedHeight(32)
    interior_swatch.setAlignment(Qt.AlignmentFlag.AlignCenter)
    preview_layout.addWidget(interior_swatch)
    preview_layout.addStretch()

    outer_layout.addWidget(preview_panel)

    # --- Columna Derecha: Formulario ---
    form_layout = QVBoxLayout()
    form_layout.setSpacing(8)

    lbl_heading = QLabel(t("Editar Binder") if editing else t("Configura tu Binder"))
    lbl_heading.setStyleSheet("font-size: 16px; font-weight: 700; color: #5a2a3a;")
    form_layout.addWidget(lbl_heading)

    row_top = QHBoxLayout()
    row_top.setSpacing(10)

    col_name = QVBoxLayout()
    col_name.setSpacing(4)
    col_name.addWidget(QLabel(t("Nombre de la carpeta")))
    txt_nombre = QLineEdit()
    txt_nombre.setText(init_name)
    txt_nombre.setPlaceholderText(t("Ej: Charizards, Set 151, Intercambios..."))
    col_name.addWidget(txt_nombre)
    row_top.addLayout(col_name, 2)

    col_mode = QVBoxLayout()
    col_mode.setSpacing(4)
    col_mode.addWidget(QLabel(t("Bolsillos")))
    combo_tamano = QComboBox()
    combo_tamano.addItems(BINDER_MODE_ORDER)
    _style_combo_popup_white_text(combo_tamano)
    idx_m = combo_tamano.findText(init_mode)
    if idx_m >= 0:
        combo_tamano.setCurrentIndex(idx_m)
    col_mode.addWidget(combo_tamano)
    row_top.addLayout(col_mode, 1)

    form_layout.addLayout(row_top)

    type_row = QHBoxLayout()
    type_row.setSpacing(8)
    type_row.addWidget(QLabel(t("Tipo de Binder")))
    btn_type_normal = QPushButton(t("Normal"))
    btn_type_toploader = QPushButton(t("TopLoader"))
    for tb in (btn_type_normal, btn_type_toploader):
        tb.setFixedHeight(28)
        tb.setCursor(Qt.CursorShape.PointingHandCursor)
    type_row.addWidget(btn_type_normal, 1)
    type_row.addWidget(btn_type_toploader, 1)
    form_layout.addLayout(type_row)

    state = {
        "custom_color": init_color if (init_color and init_color not in ("auto", "#ffeef2")) else "#1e1b26",
        "custom_image": init_custom_image,
        "interior_color": init_interior,
        "interior_overridden": bool(editing and existing.get("interior_color")),
        "advanced_design": init_advanced,
        "binder_type": init_binder_type,
    }

    tabs = QTabWidget()

    tab_predef = QWidget()
    tab_predef.setStyleSheet("background: transparent;")
    predef_layout = QVBoxLayout(tab_predef)
    predef_layout.setContentsMargins(10, 10, 10, 10)
    predef_layout.setSpacing(8)

    predef_layout.addWidget(QLabel(t("Diseño predefinido (asigna portada, color e interior)")))
    combo_diseno = QComboBox()
    combo_diseno.addItems(list(BINDER_DESIGNS.keys()))
    _style_combo_popup_white_text(combo_diseno)
    idx_d = combo_diseno.findText(default_design)
    if idx_d >= 0:
        combo_diseno.setCurrentIndex(idx_d)
    predef_layout.addWidget(combo_diseno)

    lbl_predef_hint = QLabel(
        t("Cada diseño aplica automáticamente su color de carpeta, ilustración y color interior recomendado.")
    )
    lbl_predef_hint.setWordWrap(True)
    lbl_predef_hint.setStyleSheet("font-size: 11px; font-weight: 400; color: #8c5464;")
    predef_layout.addWidget(lbl_predef_hint)
    predef_layout.addStretch()
    tabs.addTab(tab_predef, t("Predefinidos"))

    tab_custom = QWidget()
    tab_custom.setStyleSheet("background: transparent;")
    custom_layout = QVBoxLayout(tab_custom)
    custom_layout.setContentsMargins(10, 10, 10, 10)
    custom_layout.setSpacing(8)

    custom_layout.addWidget(QLabel(t("Color completo de la carpeta")))
    btn_cover_color = QPushButton()
    btn_cover_color.setFixedHeight(32)
    btn_cover_color.setCursor(Qt.CursorShape.PointingHandCursor)
    custom_layout.addWidget(btn_cover_color)

    custom_layout.addWidget(QLabel(t("Imagen de portada (opcional, soporta PNG transparente)")))
    img_row = QHBoxLayout()
    img_row.setSpacing(8)
    btn_pick_img = QPushButton(t("Elegir imagen..."))
    btn_pick_img.setFixedHeight(32)
    btn_pick_img.setCursor(Qt.CursorShape.PointingHandCursor)
    btn_pick_img.setProperty("class", "pill")

    btn_clear_img = QPushButton(t("Quitar imagen"))
    btn_clear_img.setFixedHeight(32)
    btn_clear_img.setCursor(Qt.CursorShape.PointingHandCursor)
    btn_clear_img.setProperty("class", "pill")

    img_row.addWidget(btn_pick_img, 1)
    img_row.addWidget(btn_clear_img)
    custom_layout.addLayout(img_row)

    lbl_img_file = QLabel("")
    lbl_img_file.setStyleSheet("font-size: 11px; font-weight: 400; color: #703043;")
    custom_layout.addWidget(lbl_img_file)
    custom_layout.addStretch()
    tabs.addTab(tab_custom, t("Personalizar"))

    if is_custom_initially:
        tabs.setCurrentIndex(1)

    form_layout.addWidget(tabs)

    form_layout.addWidget(QLabel(t("Color del interior del binder (fondo de las páginas)")))
    int_row = QHBoxLayout()
    int_row.setSpacing(8)
    btn_interior_color = QPushButton()
    btn_interior_color.setFixedHeight(32)
    btn_interior_color.setCursor(Qt.CursorShape.PointingHandCursor)

    btn_reset_interior = QPushButton(t("Por defecto"))
    btn_reset_interior.setFixedHeight(32)
    btn_reset_interior.setCursor(Qt.CursorShape.PointingHandCursor)
    btn_reset_interior.setProperty("class", "pill")

    int_row.addWidget(btn_interior_color, 1)
    int_row.addWidget(btn_reset_interior)
    form_layout.addLayout(int_row)

    def refresh_ui():
        is_custom = tabs.currentIndex() == 1
        cur_design = combo_diseno.currentText()
        if not state["interior_overridden"] and not is_custom:
            state["interior_color"] = get_design_default_interior_color(cur_design)

        cc = state["custom_color"]
        btn_cover_color.setText(f"{t('Color de carpeta')}: {cc.upper()}")
        btn_cover_color.setStyleSheet(
            f"background-color: {cc}; color: {_contrast_text(cc)}; "
            f"border: 2px solid #5a2a3a; border-radius: 9px; font-weight: 700;"
        )

        if state["custom_image"]:
            lbl_img_file.setText(f"{t('Imagen')}: {os.path.basename(state['custom_image'])}")
            btn_clear_img.setEnabled(True)
        else:
            lbl_img_file.setText(t("Sin imagen personalizada (se usará color liso minimalista)"))
            btn_clear_img.setEnabled(False)

        ic = state["interior_color"]
        ic_txt = _contrast_text(ic)
        btn_interior_color.setText(f"{t('Interior')}: {ic.upper()}")
        btn_interior_color.setStyleSheet(
            f"background-color: {ic}; color: {ic_txt}; "
            f"border: 2px solid #5a2a3a; border-radius: 9px; font-weight: 700;"
        )
        interior_swatch.setText(ic.upper())
        interior_swatch.setStyleSheet(
            f"background-color: {ic}; color: {ic_txt}; "
            f"border: 1.5px solid #cbd5e1; border-radius: 8px; font-size: 11px; font-weight: 700;"
        )

        is_tl = state["binder_type"] == "toploader"
        btn_type_normal.setStyleSheet(
            "QPushButton { background-color: #f56b7b; color: #ffffff; border: 2px solid #e25b70; "
            "border-radius: 9px; font-weight: 700; font-size: 12px; }"
            if not is_tl else
            "QPushButton { background-color: #ffffff; color: #703043; border: 1.5px solid #f2c4ce; "
            "border-radius: 9px; font-weight: 600; font-size: 12px; }"
            "QPushButton:hover { background-color: #ffeef2; }"
        )
        btn_type_toploader.setStyleSheet(
            "QPushButton { background-color: #0284c7; color: #ffffff; border: 2px solid #38bdf8; "
            "border-radius: 9px; font-weight: 700; font-size: 12px; }"
            if is_tl else
            "QPushButton { background-color: #ffffff; color: #0369a1; border: 1.5px solid #bae6fd; "
            "border-radius: 9px; font-weight: 600; font-size: 12px; }"
            "QPushButton:hover { background-color: #e0f2fe; }"
        )

        if is_custom:
            live_preview.set_binder_props(
                name=txt_nombre.text().strip() or "Mi Binder",
                design="Ultra PRO Minimalista",
                color=state["custom_color"],
                mode=combo_tamano.currentText(),
                custom_image=state["custom_image"],
                advanced_design=state["advanced_design"],
                binder_type=state["binder_type"],
            )
        else:
            live_preview.set_binder_props(
                name=txt_nombre.text().strip() or "Mi Binder",
                design=cur_design,
                color="auto",
                mode=combo_tamano.currentText(),
                custom_image=None,
                advanced_design=state["advanced_design"],
                binder_type=state["binder_type"],
            )

    def choose_cover_color():
        initial = QColor(state["custom_color"])
        c = QColorDialog.getColor(initial, dlg, t("Color de portada"))
        if c.isValid():
            state["custom_color"] = c.name()
            refresh_ui()

    def choose_custom_image():
        file_path, _ = QFileDialog.getOpenFileName(
            dlg,
            t("Seleccionar imagen para portada del Binder"),
            "",
            "Imágenes (*.png *.jpg *.jpeg *.webp *.bmp)",
        )
        if file_path and os.path.exists(file_path):
            state["custom_image"] = file_path
            refresh_ui()

    def clear_custom_image():
        state["custom_image"] = None
        refresh_ui()

    def choose_interior_color():
        initial = QColor(state["interior_color"])
        c = QColorDialog.getColor(initial, dlg, t("Color del interior del binder"))
        if c.isValid():
            state["interior_color"] = c.name()
            state["interior_overridden"] = True
            refresh_ui()

    def reset_interior_color():
        state["interior_overridden"] = False
        state["interior_color"] = (
            "#18181e" if tabs.currentIndex() == 1
            else get_design_default_interior_color(combo_diseno.currentText())
        )
        refresh_ui()

    def set_binder_type(new_type: str):
        state["binder_type"] = "toploader" if new_type == "toploader" else "normal"
        refresh_ui()

    btn_type_normal.clicked.connect(lambda: set_binder_type("normal"))
    btn_type_toploader.clicked.connect(lambda: set_binder_type("toploader"))
    btn_cover_color.clicked.connect(choose_cover_color)
    btn_pick_img.clicked.connect(choose_custom_image)
    btn_clear_img.clicked.connect(clear_custom_image)
    btn_interior_color.clicked.connect(choose_interior_color)
    btn_reset_interior.clicked.connect(reset_interior_color)
    txt_nombre.textChanged.connect(lambda _: refresh_ui())
    combo_diseno.currentTextChanged.connect(lambda _: refresh_ui())
    combo_tamano.currentTextChanged.connect(lambda _: refresh_ui())
    tabs.currentChanged.connect(lambda _: refresh_ui())

    refresh_ui()
    form_layout.addStretch()

    btn_row = QHBoxLayout()
    btn_row.setSpacing(10)

    def open_advanced_studio():
        refresh_ui()
        studio = AdvancedCoverStudioDialog(
            item_type="binder",
            name=txt_nombre.text().strip() or "Mi Binder",
            design_name=combo_diseno.currentText(),
            custom_color=state["custom_color"],
            custom_image=state["custom_image"] if tabs.currentIndex() == 1 else None,
            advanced_design=state["advanced_design"],
            face_renderer=live_preview.render_face_pixmap,
            interior_color=state["interior_color"],
            parent=dlg,
        )
        if studio.exec() == QDialog.DialogCode.Accepted:
            state["advanced_design"] = studio.get_advanced_design()
            refresh_ui()

    btn_advanced = QPushButton(t("Avanzado"))
    btn_advanced.setFixedHeight(36)
    btn_advanced.setCursor(Qt.CursorShape.PointingHandCursor)
    btn_advanced.setToolTip(t("Personalización avanzada con stickers, figuras, parte trasera y vista 3D"))
    btn_advanced.setStyleSheet("""
        QPushButton {
            background-color: #0ea5e9;
            color: #ffffff;
            border: 2px solid #0284c7;
            border-radius: 10px;
            padding: 4px 16px;
            font-weight: 700;
        }
        QPushButton:hover {
            background-color: #0284c7;
        }
    """)
    btn_advanced.clicked.connect(open_advanced_studio)

    btn_cancel = QPushButton(t("Cancelar"))
    btn_cancel.setFixedHeight(36)
    btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
    btn_cancel.setStyleSheet("""
        QPushButton {
            background-color: #ffffff;
            color: #703043;
            border: 2px solid #f2c4ce;
            border-radius: 10px;
            padding: 4px 16px;
            font-weight: 600;
        }
        QPushButton:hover { background-color: #ffeef2; }
    """)
    btn_cancel.clicked.connect(dlg.reject)

    btn_save = QPushButton(t("Guardar Cambios") if editing else t("Crear Carpeta"))
    btn_save.setFixedHeight(36)
    btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
    btn_save.setStyleSheet("""
        QPushButton {
            background-color: #f7a8b8;
            color: #ffffff;
            border: 2px solid #f29ca4;
            border-radius: 10px;
            padding: 4px 20px;
            font-weight: 700;
        }
        QPushButton:hover {
            background-color: #f56b7b;
            border-color: #f5475c;
        }
    """)

    def on_save():
        nombre = txt_nombre.text().strip()
        if not nombre:
            QMessageBox.warning(dlg, t("Aviso"), t("Debes ingresar un nombre para la carpeta."))
            return

        is_custom = tabs.currentIndex() == 1
        final_design = "Ultra PRO Minimalista" if is_custom else combo_diseno.currentText()
        final_color = state["custom_color"] if is_custom else "auto"
        final_interior = state["interior_color"]
        final_mode = combo_tamano.currentText()

        final_custom_image = None
        if is_custom and state["custom_image"]:
            src_path = state["custom_image"]
            if os.path.isabs(src_path) and os.path.exists(src_path):
                try:
                    os.makedirs(BINDER_COVERS_DIR, exist_ok=True)
                    abs_covers = os.path.abspath(BINDER_COVERS_DIR)
                    if os.path.abspath(src_path).startswith(abs_covers):
                        final_custom_image = os.path.basename(src_path)
                    else:
                        ext = os.path.splitext(src_path)[1].lower() or ".png"
                        fname = f"cover_{int(time.time() * 1000)}{ext}"
                        shutil.copy2(src_path, os.path.join(BINDER_COVERS_DIR, fname))
                        final_custom_image = fname
                except Exception as e:
                    print(f"Error copiando imagen personalizada de binder: {e}")
                    final_custom_image = src_path
            else:
                final_custom_image = src_path

        if editing:
            f_obj = folders[edit_folder_id]
            old_mode = f_obj.get("mode", "3x3")
            f_obj["name"] = nombre
            f_obj["design"] = final_design
            f_obj["color"] = final_color
            f_obj["custom_image"] = final_custom_image
            f_obj["interior_color"] = final_interior
            f_obj["mode"] = final_mode
            f_obj["binder_type"] = state["binder_type"]
            f_obj["advanced_design"] = state["advanced_design"]
            f_obj.setdefault("cards", {m_key: {} for m_key in BINDER_MODES})
            for m_key in BINDER_MODES:
                f_obj["cards"].setdefault(m_key, {})

            if old_mode != final_mode:
                binder_view._reflow_folder_cards_for_mode(f_obj, old_mode, final_mode)

            binder_view.save_binder_data()
            binder_view.render_folders_grid()
            binder_view.update_folder_combo()

            if (
                binder_view.current_folder_id == edit_folder_id
                and binder_view.main_stack.currentWidget() == binder_view.binder_pages_widget
            ):
                binder_view.current_mode = final_mode
                if old_mode != final_mode:
                    binder_view.current_spread_index = 0
                    if hasattr(binder_view, "selected_slot"):
                        binder_view.selected_slot = None
                    if hasattr(binder_view, "btn_quitar"):
                        binder_view.btn_quitar.setEnabled(False)
                binder_view.update_spread(direction=0)
                binder_view.actualizar_resumen_precios_binder()

            show_toast(f"{t('Binder actualizado')}: {nombre}", "success")
            dlg.accept()
        else:
            new_id = f"folder_{int(time.time() * 1000)}"
            folders[new_id] = {
                "name": nombre,
                "color": final_color,
                "design": final_design,
                "custom_image": final_custom_image,
                "interior_color": final_interior,
                "advanced_design": state["advanced_design"],
                "locked": False,
                "mode": final_mode,
                "binder_type": state["binder_type"],
                "cards": {m_key: {} for m_key in BINDER_MODES},
            }
            binder_view.save_binder_data()
            binder_view.current_folder_id = new_id
            binder_view.current_mode = final_mode
            binder_view.current_spread_index = 0
            binder_view.render_folders_grid()
            show_toast(f"Carpeta '{nombre}' creada con éxito", "info")
            dlg.accept()
            binder_view.abrir_carpeta(new_id)

    btn_save.clicked.connect(on_save)
    btn_row.addWidget(btn_advanced)
    btn_row.addStretch()
    btn_row.addWidget(btn_cancel)
    btn_row.addWidget(btn_save)
    form_layout.addLayout(btn_row)

    outer_layout.addLayout(form_layout, 1)
    dlg.exec()


def open_manage_folders_dialog(binder_view) -> None:
    """Abre el diálogo rápido de administración/eliminación de carpetas."""
    dlg = QDialog(binder_view)
    dlg.setWindowTitle(t("Administrar Carpetas"))
    dlg.setFixedSize(360, 240)
    dlg.setStyleSheet("""
        QDialog {
            background-color: #fff5f7;
        }
        QLabel {
            font-weight: 600;
            color: #5a2a3a;
            font-size: 12px;
        }
        QComboBox {
            border: 2px solid #f7a8b8;
            border-radius: 10px;
            padding: 6px;
            background-color: white;
        }
    """)

    layout = QVBoxLayout(dlg)
    layout.setContentsMargins(20, 20, 20, 20)
    layout.setSpacing(12)

    layout.addWidget(QLabel(t("Selecciona una carpeta para eliminar:")))
    combo = QComboBox()
    folders = binder_view.get_user_folders()
    for f_id, f_data in folders.items():
        combo.addItem(f_data.get("name", f_id), f_id)
    layout.addWidget(combo)

    btn_del = QPushButton(t("Eliminar Carpeta"))
    btn_del.setStyleSheet("""
        QPushButton {
            background-color: #fee2e2;
            color: #dc2626;
            border: 1.5px solid #fca5a5;
            font-weight: bold;
            border-radius: 10px;
            padding: 6px;
        }
        QPushButton:hover {
            background-color: #fecaca;
            border-color: #ef4444;
        }
    """)
    btn_del.setFixedHeight(34)
    btn_del.setCursor(Qt.CursorShape.PointingHandCursor)

    def on_eliminar():
        if combo.count() <= 0:
            return
        target_id = combo.currentData()
        target_name = combo.currentText()
        resp = QMessageBox.question(
            dlg,
            t("Confirmar Eliminación"),
            f"{t('¿Seguro que deseas eliminar la carpeta')} '{target_name}'? {t('Las cartas que contenía dejarán de estar asignadas a este binder (seguirán en tu colección general).')}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if resp == QMessageBox.StandardButton.Yes:
            if target_id in folders:
                del folders[target_id]
            binder_view.save_binder_data()
            if binder_view.current_folder_id == target_id:
                binder_view.current_folder_id = next(iter(folders.keys())) if folders else None
            show_toast(t("Carpeta eliminada"), "info")
            binder_view.render_folders_grid()
            binder_view.inventory.update_usage_badges()
            dlg.accept()
            if not folders or not binder_view.current_folder_id:
                binder_view.mostrar_vista_carpetas()
            else:
                binder_view.update_folder_combo()
                binder_view.update_spread(direction=0)

    btn_del.clicked.connect(on_eliminar)
    layout.addWidget(btn_del)

    btn_close = QPushButton(t("Cerrar"))
    btn_close.setProperty("class", "pill")
    btn_close.setFixedHeight(32)
    btn_close.clicked.connect(dlg.accept)
    layout.addStretch()
    layout.addWidget(btn_close)

    dlg.exec()
