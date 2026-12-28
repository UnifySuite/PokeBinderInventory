"""Tarjetas de la estantería de Mis Binders, menú contextual y visor 3D del binder."""

from __future__ import annotations

from PyQt6.QtCore import QPoint, QTimer, Qt
from PyQt6.QtGui import QAction, QColor, QPalette
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QVBoxLayout

from MyQtApp.app.price_updater import format_price, get_active_currency
from MyQtApp.i18n import t
from MyQtApp.ui.AdvancedCoverStudio import (
    Interactive3DViewerDialog,
    normalize_advanced_design,
)
from MyQtApp.ui.BinderCoverWidget import BinderCoverWidget, resolve_design_key
from MyQtApp.ui.binder.pricing_bar import format_source_total


def create_folder_card_widget(binder_view, f_id: str, f_data: dict) -> QFrame:
    """Crea la tarjeta visual de un Binder con portada física realista Ultra PRO y menú '...'."""
    name = f_data.get("name", "Carpeta")
    color = f_data.get("color", "auto")
    design = resolve_design_key(f_data.get("design", "Charizard Fuego"))
    mode = f_data.get("mode", "3x3")
    custom_image = f_data.get("custom_image") or None
    locked = bool(f_data.get("locked", False))
    binder_type = "toploader" if f_data.get("binder_type") == "toploader" else "normal"

    cards_dict = f_data.get("cards", {}).get(mode, {})
    cant_cartas = len(cards_dict)

    frame = QFrame()
    frame.setFixedSize(218, 305)
    frame.setCursor(Qt.CursorShape.PointingHandCursor)
    frame.setStyleSheet("""
        QFrame {
            background-color: #ffffff;
            border: 1.5px solid #f2c4ce;
            border-radius: 16px;
        }
        QFrame:hover {
            border: 2px solid #f56b7b;
            background-color: #fff9fa;
        }
    """)

    layout = QVBoxLayout(frame)
    layout.setContentsMargins(10, 10, 10, 10)
    layout.setSpacing(6)

    cover = BinderCoverWidget(
        name=name,
        design=design,
        color=color,
        mode=mode,
        custom_image=custom_image,
        locked=locked,
        advanced_design=f_data.get("advanced_design"),
        binder_type=binder_type,
        parent=frame,
    )
    cover.setFixedSize(196, 212)
    binder_view._folder_cover_widgets[f_id] = cover
    layout.addWidget(cover, alignment=Qt.AlignmentFlag.AlignHCenter)

    price_res = binder_view.calcular_precios_carpeta(f_data)
    src_map = price_res["sources"]
    active_curr = get_active_currency()
    tcgmatch_info = src_map.get("TCGMatch")
    total_cards = price_res["total_cards"]
    if tcgmatch_info and (
        float(tcgmatch_info.get("orig") or 0) > 0
        or float(tcgmatch_info.get("usd") or 0) > 0
    ):
        val_txt = format_source_total(tcgmatch_info, active_curr)
        price_summary_txt = f"TCGMatch: {val_txt}"
        price_tooltip = (
            f"TCGMatch\n"
            f"Valor total: {val_txt}\n"
            f"Cartas cotizadas: {tcgmatch_info['priced_count']}/{total_cards}"
        )
    else:
        zero_txt = format_price(0.0, "USD", target_currency=active_curr, include_code=True)
        price_summary_txt = f"TCGMatch: {zero_txt}"
        price_tooltip = (
            f"TCGMatch\n"
            f"Sin cartas cotizadas aún (0/{total_cards})\n"
            f"Abre el binder y presiona 'Cotizar Mercado'"
        )

    lbl_folder_val = QLabel(price_summary_txt)
    lbl_folder_val.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lbl_folder_val.setToolTip(price_tooltip)
    lbl_folder_val.setStyleSheet(
        "QLabel { background-color: #eff6ff; color: #1d4ed8; border: 1px solid #93c5fd; "
        "border-radius: 7px; padding: 3px 6px; font-size: 10px; font-weight: 700; }"
        "QLabel:hover { background-color: #dbeafe; border-color: #1d4ed8; }"
    )
    layout.addWidget(lbl_folder_val)

    bottom_row = QHBoxLayout()
    bottom_row.setContentsMargins(2, 0, 2, 0)
    bottom_row.setSpacing(6)

    mode_badge = f"{mode} · TopLoader" if binder_type == "toploader" else mode
    lbl_count = QLabel(f"{cant_cartas} cartas  |  {mode_badge}")
    lbl_count.setStyleSheet("font-size: 11px; font-weight: 600; color: #703043; border: none; background: transparent;")
    bottom_row.addWidget(lbl_count)
    bottom_row.addStretch()

    btn_more = QPushButton("...")
    btn_more.setFixedSize(30, 24)
    btn_more.setCursor(Qt.CursorShape.PointingHandCursor)
    btn_more.setToolTip(t("Opciones del binder"))
    btn_more.setStyleSheet("""
        QPushButton {
            background: #fff0f4;
            color: #703043;
            border: 1.5px solid #f2c4ce;
            border-radius: 7px;
            font-size: 13px;
            font-weight: 800;
            padding: 0 0 4px 0;
        }
        QPushButton:hover {
            background: #f7a8b8;
            color: #ffffff;
            border-color: #f56b7b;
        }
    """)
    btn_more.clicked.connect(
        lambda ch=False, target_id=f_id, anchor=btn_more: binder_view._abrir_menu_carpeta(target_id, anchor)
    )
    bottom_row.addWidget(btn_more)

    layout.addLayout(bottom_row)

    long_press_timer = QTimer(frame)
    long_press_timer.setSingleShot(True)
    press_state = {"triggered": False}

    def on_long_press():
        press_state["triggered"] = True
        binder_view._abrir_vista_3d_binder(f_id)

    long_press_timer.timeout.connect(on_long_press)

    def on_enter(event):
        cover.set_hovered(True)
        QFrame.enterEvent(frame, event)

    def on_leave(event):
        long_press_timer.stop()
        cover.set_hovered(False)
        QFrame.leaveEvent(frame, event)

    def on_frame_press(event):
        if event.button() == Qt.MouseButton.LeftButton:
            press_state["triggered"] = False
            long_press_timer.start(450)

    def on_frame_release(event):
        if event.button() == Qt.MouseButton.LeftButton:
            was_long = press_state["triggered"]
            long_press_timer.stop()
            if not was_long and frame.rect().contains(event.pos()):
                binder_view.abrir_carpeta(f_id, origin_widget=cover)

    frame.enterEvent = on_enter
    frame.leaveEvent = on_leave
    frame.mousePressEvent = on_frame_press
    frame.mouseReleaseEvent = on_frame_release
    frame.setToolTip(t("Clic para abrir  •  Mantén pulsado para ver en 3D"))

    return frame


def open_folder_context_menu(binder_view, folder_id: str, anchor_btn: QPushButton) -> None:
    """Despliega el menú contextual '...' con acciones sobre el binder."""
    folders = binder_view.get_user_folders()
    f_data = folders.get(folder_id)
    if not f_data:
        return
    name = f_data.get("name", "Carpeta")
    is_locked = bool(f_data.get("locked", False))

    menu = QMenu(binder_view)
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
            border-radius: 8px;
            padding: 4px;
            font-size: 12px;
        }
        QMenu::item {
            padding: 6px 18px 6px 12px;
            border-radius: 5px;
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
            margin: 4px 8px;
        }
    """)

    act_lock = QAction(t("Desbloquear") if is_locked else t("Bloquear"), menu)
    act_lock.triggered.connect(lambda: binder_view._toggle_bloquear_carpeta(folder_id))
    menu.addAction(act_lock)

    act_edit = QAction(t("Editar"), menu)
    act_edit.setEnabled(not is_locked)
    act_edit.triggered.connect(lambda: binder_view.abrir_dialogo_editar_carpeta(folder_id))
    menu.addAction(act_edit)

    act_3d = QAction(t("Ver en 3D"), menu)
    act_3d.triggered.connect(lambda: binder_view._abrir_vista_3d_binder(folder_id))
    menu.addAction(act_3d)

    act_dup = QAction(t("Duplicar"), menu)
    act_dup.triggered.connect(lambda: binder_view._duplicar_carpeta(folder_id))
    menu.addAction(act_dup)

    menu.addSeparator()

    act_print = QAction(t("Imprimir"), menu)
    act_print.triggered.connect(lambda: binder_view.open_binder_in_print_requested.emit(folder_id, "print"))
    menu.addAction(act_print)

    menu.addSeparator()

    act_del = QAction(t("Eliminar"), menu)
    act_del.setEnabled(not is_locked)
    act_del.triggered.connect(lambda: binder_view._eliminar_carpeta_directa(folder_id, name))
    menu.addAction(act_del)

    menu.exec(anchor_btn.mapToGlobal(QPoint(0, anchor_btn.height() + 2)))


def open_binder_3d_viewer(binder_view, folder_id: str) -> None:
    """Abre el Binder completo en el visor interactivo 3D (Issue #52)."""
    folders = binder_view.get_user_folders()
    f_data = folders.get(folder_id)
    if not f_data:
        return
    name = f_data.get("name", "Mi Binder")
    design = resolve_design_key(f_data.get("design", "Charizard Fuego"))
    color = f_data.get("color", "auto")
    mode = f_data.get("mode", "3x3")
    custom_image = f_data.get("custom_image") or None
    locked = bool(f_data.get("locked", False))
    adv = normalize_advanced_design(f_data.get("advanced_design"))
    b_type = "toploader" if f_data.get("binder_type") == "toploader" else "normal"

    temp_cover = BinderCoverWidget(
        name=name,
        design=design,
        color=color,
        mode=mode,
        custom_image=custom_image,
        locked=locked,
        advanced_design=adv,
        binder_type=b_type,
    )
    _cfg, _base, spine_col, _strap, _a1, _a2 = temp_cover._effective_colors()
    front_pix = temp_cover.render_face_pixmap("front", 380, 500, adv.get("back_color"), include_advanced=True)
    back_pix = temp_cover.render_face_pixmap("back", 380, 500, adv.get("back_color"), include_advanced=True)
    dlg = Interactive3DViewerDialog(
        title=name,
        front_pixmap=front_pix,
        back_pixmap=back_pix,
        spine_color=spine_col.name(),
        edge_color="#e2e8f0",
        item_type="binder",
        parent=binder_view,
    )
    dlg.exec()
