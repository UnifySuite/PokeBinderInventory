"""Diálogo de creación y personalización de Portamazos 3D."""

import os
import shutil
import time
from PyQt6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QScrollArea, QFrame, QMessageBox, QGridLayout, QColorDialog, QFileDialog,
    QComboBox, QTabWidget
)
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtCore import Qt

from MyQtApp.i18n import t
from MyQtApp.ui.BinderCoverWidget import BINDER_DESIGNS, resolve_design_key
from MyQtApp.ui.DeckBoxWidget import DeckBoxWidget, DECK_COVERS_DIR
from MyQtApp.ui.AdvancedCoverStudio import (
    AdvancedCoverStudioDialog, normalize_advanced_design
)

class DeckBoxCustomizeDialog(QDialog):
    """Diálogo con vista previa 3D en tiempo real para crear o personalizar un Portamazos (Predefinidos / Personalizar)."""

    def __init__(
        self,
        title="Crear Nuevo Portamazos",
        name="",
        design="Charizard Fuego",
        color="auto",
        card_count=0,
        custom_image=None,
        advanced_design=None,
        editing=False,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle(t(title))
        self.setFixedSize(640, 420)

        default_design = resolve_design_key(design or list(BINDER_DESIGNS.keys())[0])
        init_color = color or "auto"
        init_custom_image = custom_image or None
        init_advanced = normalize_advanced_design(advanced_design)
        is_custom_initially = bool(
            editing and (init_custom_image or (init_color and str(init_color).lower() not in ("", "auto", "#ffeef2")))
        )

        self._state = {
            "custom_color": init_color if (init_color and str(init_color).lower() not in ("", "auto", "#ffeef2")) else "#1e1b26",
            "custom_image": init_custom_image,
            "advanced_design": init_advanced,
        }
        self._final_values = (name, default_design, init_color, init_custom_image, init_advanced)

        self.setStyleSheet("""
            QDialog { background-color: #fff5f7; }
            QLabel { font-weight: 600; color: #5a2a3a; font-size: 12px; }
            QLineEdit, QComboBox {
                border: 2px solid #f7a8b8;
                border-radius: 9px;
                padding: 6px 10px;
                background: #ffffff;
                color: #3f2730;
                font-size: 12px;
            }
            QLineEdit:focus, QComboBox:focus {
                border-color: #f56b7b;
            }
            QComboBox QAbstractItemView {
                background-color: #0f172a;
                color: #ffffff;
                selection-background-color: #e25b70;
                selection-color: #ffffff;
                border: 1px solid #f29ca4;
                outline: 0;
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

        root = QHBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(18)

        # --- Columna Izquierda: Vista previa 3D física en vivo ---
        preview_panel = QFrame()
        preview_panel.setFixedWidth(218)
        preview_panel.setStyleSheet("""
            QFrame {
                background-color: #ffffff;
                border: 1.5px solid #f2c4ce;
                border-radius: 14px;
            }
        """)
        preview_col = QVBoxLayout(preview_panel)
        preview_col.setContentsMargins(12, 12, 12, 12)
        preview_col.setSpacing(8)

        lbl_prev = QLabel(t("Vista previa 3D"))
        lbl_prev.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_prev.setStyleSheet("font-size: 12px; font-weight: 700; color: #8c5464; border: none; background: transparent;")
        preview_col.addWidget(lbl_prev)

        self.preview_box = DeckBoxWidget(
            name=name or "Mi Mazo",
            design=default_design,
            color=init_color,
            card_count=card_count,
            custom_image=init_custom_image,
            advanced_design=init_advanced,
            parent=preview_panel,
        )
        self.preview_box.setFixedSize(192, 240)
        preview_col.addWidget(self.preview_box, alignment=Qt.AlignmentFlag.AlignCenter)
        preview_col.addStretch()
        root.addWidget(preview_panel)

        # --- Columna Derecha: Formulario con Predefinidos / Personalizar ---
        form_col = QVBoxLayout()
        form_col.setSpacing(8)

        lbl_heading = QLabel(t("Editar Portamazos") if editing else t("Configura tu Portamazos"))
        lbl_heading.setStyleSheet("font-size: 16px; font-weight: 700; color: #5a2a3a;")
        form_col.addWidget(lbl_heading)

        form_col.addWidget(QLabel(t("Nombre del Mazo")))
        self.input_name = QLineEdit(name)
        self.input_name.setPlaceholderText(t("Ej: Charizard ex Competitivo"))
        self.input_name.textChanged.connect(self._update_preview)
        form_col.addWidget(self.input_name)

        # Pestañas: Predefinidos vs Personalizar (Issue #50)
        self.tabs = QTabWidget()

        # -- Tab 1: Predefinidos --
        tab_predef = QWidget()
        tab_predef.setStyleSheet("background: transparent;")
        predef_layout = QVBoxLayout(tab_predef)
        predef_layout.setContentsMargins(10, 10, 10, 10)
        predef_layout.setSpacing(8)

        predef_layout.addWidget(QLabel(t("Diseño predefinido (asigna portada y colores)")))
        self.combo_design = QComboBox()
        for d_key in BINDER_DESIGNS.keys():
            self.combo_design.addItem(d_key, d_key)
        self._style_combo_popup_white_text(self.combo_design)
        idx = self.combo_design.findData(default_design)
        if idx >= 0:
            self.combo_design.setCurrentIndex(idx)
        self.combo_design.currentIndexChanged.connect(self._update_preview)
        predef_layout.addWidget(self.combo_design)

        lbl_predef_hint = QLabel(
            t("Cada diseño aplica automáticamente su color de portamazos e ilustración temática.")
        )
        lbl_predef_hint.setWordWrap(True)
        lbl_predef_hint.setStyleSheet("font-size: 11px; font-weight: 400; color: #8c5464;")
        predef_layout.addWidget(lbl_predef_hint)
        predef_layout.addStretch()
        self.tabs.addTab(tab_predef, t("Predefinidos"))

        # -- Tab 2: Personalizar --
        tab_custom = QWidget()
        tab_custom.setStyleSheet("background: transparent;")
        custom_layout = QVBoxLayout(tab_custom)
        custom_layout.setContentsMargins(10, 10, 10, 10)
        custom_layout.setSpacing(8)

        custom_layout.addWidget(QLabel(t("Color completo del portamazos")))
        self.btn_cover_color = QPushButton()
        self.btn_cover_color.setFixedHeight(32)
        self.btn_cover_color.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cover_color.clicked.connect(self._pick_custom_color)
        custom_layout.addWidget(self.btn_cover_color)

        custom_layout.addWidget(QLabel(t("Imagen de portada (opcional, soporta PNG transparente)")))
        img_row = QHBoxLayout()
        img_row.setSpacing(8)

        self.btn_pick_img = QPushButton(t("Elegir imagen..."))
        self.btn_pick_img.setFixedHeight(32)
        self.btn_pick_img.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_pick_img.setProperty("class", "pill")
        self.btn_pick_img.clicked.connect(self._choose_custom_image)

        self.btn_clear_img = QPushButton(t("Quitar imagen"))
        self.btn_clear_img.setFixedHeight(32)
        self.btn_clear_img.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear_img.setProperty("class", "pill")
        self.btn_clear_img.clicked.connect(self._clear_custom_image)

        img_row.addWidget(self.btn_pick_img, 1)
        img_row.addWidget(self.btn_clear_img)
        custom_layout.addLayout(img_row)

        self.lbl_img_file = QLabel("")
        self.lbl_img_file.setWordWrap(True)
        self.lbl_img_file.setStyleSheet("font-size: 11px; font-weight: 400; color: #703043;")
        custom_layout.addWidget(self.lbl_img_file)
        custom_layout.addStretch()
        self.tabs.addTab(tab_custom, t("Personalizar"))

        if is_custom_initially:
            self.tabs.setCurrentIndex(1)
        self.tabs.currentChanged.connect(lambda _: self._update_preview())
        form_col.addWidget(self.tabs)

        form_col.addStretch()

        btns = QHBoxLayout()
        btn_adv = QPushButton(t("Avanzado"))
        btn_adv.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_adv.setFixedHeight(34)
        btn_adv.setToolTip(t("Personalización avanzada con stickers, figuras, parte trasera y vista 3D"))
        btn_adv.setStyleSheet("""
            QPushButton {
                background: #0ea5e9; color: #ffffff; border: 1.5px solid #0284c7;
                border-radius: 9px; padding: 4px 16px; font-weight: 700;
            }
            QPushButton:hover { background: #0284c7; }
        """)
        btn_adv.clicked.connect(self._open_advanced_studio)
        btns.addWidget(btn_adv)
        btns.addStretch()
        btn_cancel = QPushButton(t("Cancelar"))
        btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cancel.setFixedHeight(34)
        btn_cancel.setStyleSheet("""
            QPushButton {
                background: #ffffff; color: #5a2a3a; border: 1.5px solid #f2b8c3;
                border-radius: 9px; padding: 4px 16px; font-weight: 600;
            }
            QPushButton:hover { background: #ffdfe6; }
        """)
        btn_cancel.clicked.connect(self.reject)

        btn_ok = QPushButton(t("Guardar Cambios") if editing else t("Crear Portamazos"))
        btn_ok.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_ok.setFixedHeight(34)
        btn_ok.setStyleSheet("""
            QPushButton {
                background: #f56b7b; color: #ffffff; border: 1.5px solid #d44854;
                border-radius: 9px; padding: 4px 20px; font-weight: 700;
            }
            QPushButton:hover { background: #e05263; }
        """)
        btn_ok.clicked.connect(self._validate_and_accept)

        btns.addWidget(btn_cancel)
        btns.addWidget(btn_ok)
        form_col.addLayout(btns)

        root.addLayout(form_col, 1)
        self._update_preview()

    @staticmethod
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

    @staticmethod
    def _contrast_text(hex_col: str) -> str:
        c = QColor(hex_col)
        if not c.isValid():
            return "#ffffff"
        luma = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
        return "#1e293b" if luma > 160 else "#ffffff"

    def _pick_custom_color(self):
        initial = QColor(self._state["custom_color"])
        col = QColorDialog.getColor(initial, self, t("Color personalizado del Portamazos"))
        if col.isValid():
            self._state["custom_color"] = col.name()
            self._update_preview()

    def _choose_custom_image(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            t("Seleccionar imagen para portada del Portamazos"),
            "",
            "Imágenes (*.png *.jpg *.jpeg *.webp *.bmp)",
        )
        if file_path and os.path.exists(file_path):
            self._state["custom_image"] = file_path
            self._update_preview()

    def _clear_custom_image(self):
        self._state["custom_image"] = None
        self._update_preview()

    def _open_advanced_studio(self):
        self._update_preview()
        is_custom = self.tabs.currentIndex() == 1
        studio = AdvancedCoverStudioDialog(
            item_type="deck",
            name=self.input_name.text().strip() or "Mi Mazo",
            design_name=self.combo_design.currentData(),
            custom_color=self._state["custom_color"],
            custom_image=self._state["custom_image"] if is_custom else None,
            advanced_design=self._state["advanced_design"],
            face_renderer=self.preview_box.render_face_pixmap,
            parent=self,
        )
        if studio.exec() == QDialog.DialogCode.Accepted:
            self._state["advanced_design"] = studio.get_advanced_design()
            self._update_preview()

    def _update_preview(self):
        is_custom = self.tabs.currentIndex() == 1
        cc = self._state["custom_color"]
        self.btn_cover_color.setText(f"{t('Color del portamazos')}: {cc.upper()}")
        self.btn_cover_color.setStyleSheet(
            f"background-color: {cc}; color: {self._contrast_text(cc)}; "
            f"border: 2px solid #5a2a3a; border-radius: 9px; font-weight: 700;"
        )

        if self._state["custom_image"]:
            self.lbl_img_file.setText(f"{t('Imagen')}: {os.path.basename(self._state['custom_image'])}")
            self.btn_clear_img.setEnabled(True)
        else:
            self.lbl_img_file.setText(t("Sin imagen personalizada (se usará color liso minimalista)"))
            self.btn_clear_img.setEnabled(False)

        if is_custom:
            self.preview_box.set_deck_props(
                name=self.input_name.text().strip() or "Mi Mazo",
                design="Ultra PRO Minimalista",
                color=cc,
                custom_image=self._state["custom_image"],
                advanced_design=self._state["advanced_design"],
            )
        else:
            self.preview_box.set_deck_props(
                name=self.input_name.text().strip() or "Mi Mazo",
                design=self.combo_design.currentData(),
                color="auto",
                custom_image=None,
                advanced_design=self._state["advanced_design"],
            )

    def _validate_and_accept(self):
        nombre = self.input_name.text().strip()
        if not nombre:
            QMessageBox.warning(self, t("Nombre requerido"), t("Ingresa un nombre para el mazo."))
            return

        is_custom = self.tabs.currentIndex() == 1
        final_design = "Ultra PRO Minimalista" if is_custom else self.combo_design.currentData()
        final_color = self._state["custom_color"] if is_custom else "auto"

        # Persistir imagen personalizada en DECK_COVERS_DIR para que no se pierda si mueven el archivo original
        final_custom_image = None
        if is_custom and self._state["custom_image"]:
            src_path = self._state["custom_image"]
            if os.path.isabs(src_path) and os.path.exists(src_path):
                try:
                    os.makedirs(DECK_COVERS_DIR, exist_ok=True)
                    abs_covers = os.path.abspath(DECK_COVERS_DIR)
                    if os.path.abspath(src_path).startswith(abs_covers):
                        final_custom_image = os.path.basename(src_path)
                    else:
                        ext = os.path.splitext(src_path)[1].lower() or ".png"
                        fname = f"deck_cover_{int(time.time() * 1000)}{ext}"
                        shutil.copy2(src_path, os.path.join(DECK_COVERS_DIR, fname))
                        final_custom_image = fname
                except Exception as e:
                    print(f"Error copiando imagen personalizada de portamazos: {e}")
                    final_custom_image = src_path
            else:
                final_custom_image = src_path

        self._final_values = (nombre, final_design, final_color, final_custom_image, self._state["advanced_design"])
        self.accept()

    def get_values(self) -> tuple[str, str, str, str | None, dict]:
        return self._final_values
