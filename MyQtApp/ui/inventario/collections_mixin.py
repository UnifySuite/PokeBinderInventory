"""Mixin de gestión de carpetas/colecciones para la vista de Inventario."""

from PyQt6.QtWidgets import (
    QWidget, QLabel, QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton,
    QDialog, QInputDialog, QMessageBox, QMenu, QComboBox
)
from PyQt6.QtGui import QAction, QColor, QPalette
from PyQt6.QtCore import Qt, QPoint
from sqlalchemy import and_, func

from MyQtApp.models import UsuarioCarta
from MyQtApp.ui.toast import show_toast
from MyQtApp.config import normalize_variant_name
from MyQtApp.i18n import t, language_manager


def _split_inv_card_key(key: str, default_lang: str = "es") -> tuple[str, str | None, str | None]:
    """Descompone 'id_api:idioma:variante' de forma retrocompatible."""
    parts = str(key or "").split(":", 2)
    if len(parts) == 3:
        return parts[0], (parts[1] or default_lang), normalize_variant_name(parts[2])
    if len(parts) == 2:
        return parts[0], (parts[1] or default_lang), None
    return parts[0], None, None


class InventarioCollectionsMixin:
    """Provee la barra de pastillas de colecciones y sus acciones CRUD/asignación."""

    def cargar_categorias_combo(self):
        """Refresca las pastillas interactivas de carpetas de la colección."""
        from MyQtApp.app.db_services import obtener_categorias_usuario
        cats = obtener_categorias_usuario(self.nombre_usuario)
        if self.carpeta_activa and self.carpeta_activa not in cats:
            self.carpeta_activa = None

        while self.carpetas_pills_layout.count():
            item = self.carpetas_pills_layout.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()

        def _make_pill(label_text, cat_value):
            btn = QPushButton(label_text)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedHeight(24)
            is_active = (self.carpeta_activa == cat_value)
            if is_active:
                btn.setStyleSheet("""
                    QPushButton {
                        background-color: #f56b7b;
                        color: #ffffff;
                        font-weight: 700;
                        font-size: 11px;
                        border: 1.5px solid #e05263;
                        border-radius: 10px;
                        padding: 1px 12px;
                    }
                """)
            else:
                btn.setStyleSheet("""
                    QPushButton {
                        background-color: #ffffff;
                        color: #5a2a3a;
                        font-weight: 600;
                        font-size: 11px;
                        border: 1.5px solid #f2b8c3;
                        border-radius: 10px;
                        padding: 1px 12px;
                    }
                    QPushButton:hover {
                        background-color: #ffdfe6;
                        border-color: #f56b7b;
                    }
                """)
            btn.clicked.connect(lambda ch, val=cat_value: self._seleccionar_carpeta_pill(val))
            return btn

        self.carpetas_pills_layout.addWidget(_make_pill(t("Todas"), None))
        for cat in cats:
            self.carpetas_pills_layout.addWidget(_make_pill(cat, cat))
        self.carpetas_pills_layout.addStretch()

        # Habilitar botones solo si estamos en una colección creada por el usuario (Issues #32 y #33)
        en_coleccion_propia = bool(self.carpeta_activa)
        if hasattr(self, "btn_eliminar_col"):
            self.btn_eliminar_col.setEnabled(en_coleccion_propia)
        if hasattr(self, "btn_quitar_col"):
            self.btn_quitar_col.setEnabled(en_coleccion_propia)

    def _seleccionar_carpeta_pill(self, cat_value):
        if self.carpeta_activa == cat_value:
            return
        self.carpeta_activa = cat_value
        self.cargar_categorias_combo()
        self.actualizar_valor_total()
        self.reset_page_and_actualizar()

    def _mostrar_menu_opciones_coleccion(self):
        """Despliega el menú con las 4 opciones de colección (Issue #40): Nuevo, Asignar, Quitar, Eliminar."""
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

        act_nuevo = QAction(t("Nuevo"), menu)
        act_nuevo.setToolTip("¿Desea crear una nueva colección?")
        act_nuevo.triggered.connect(self.abrir_creador_categorias)
        menu.addAction(act_nuevo)

        act_asignar = QAction(t("Asignar"), menu)
        act_asignar.setToolTip("¿Desea asignar a otra colección?")
        act_asignar.triggered.connect(self.asignar_cartas_a_coleccion)
        menu.addAction(act_asignar)

        act_quitar = QAction(t("Quitar"), menu)
        act_quitar.setToolTip("¿Desea quitar de la colección?")
        act_quitar.setEnabled(bool(self.carpeta_activa))
        act_quitar.triggered.connect(self.quitar_cartas_de_coleccion)
        menu.addAction(act_quitar)

        menu.addSeparator()

        act_eliminar = QAction(t("Eliminar"), menu)
        act_eliminar.setToolTip("¿Desea eliminar de todas las colecciones?")
        act_eliminar.triggered.connect(self.opcion_eliminar_coleccion)
        menu.addAction(act_eliminar)

        menu.exec(self.btn_opciones_col.mapToGlobal(QPoint(0, self.btn_opciones_col.height() + 2)))

    def abrir_creador_categorias(self):
        """Diálogo limpio para crear una nueva colección (Issue #33 y #40)."""
        from MyQtApp.app.db_services import crear_categoria_usuario
        dlg = QDialog(self)
        dlg.setWindowTitle(t("Nueva Colección"))
        dlg.setFixedSize(380, 185)
        dlg.setStyleSheet("""
            QDialog {
                background-color: #fff5f7;
            }
            QLabel {
                font-weight: 600;
                color: #5a2a3a;
                font-size: 13px;
            }
            QLineEdit {
                border: 2px solid #f7a8b8;
                border-radius: 10px;
                padding: 7px 10px;
                background-color: #ffffff;
                color: #5a2a3a;
                font-size: 13px;
            }
            QLineEdit:focus {
                border-color: #f56b7b;
            }
        """)

        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(10)

        lbl_head = QLabel(t("¿Desea crear una nueva colección?"))
        lbl_head.setStyleSheet("font-size: 15px; font-weight: 700; color: #5a2a3a;")
        layout.addWidget(lbl_head)

        txt_nueva = QLineEdit()
        txt_nueva.setPlaceholderText(t("Nombre de colección (ej: Favoritas, Kalos, Charizards...)"))
        layout.addWidget(txt_nueva)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        btn_cerrar = QPushButton(t("Cancelar"))
        btn_cerrar.setFixedHeight(34)
        btn_cerrar.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cerrar.setStyleSheet("""
            QPushButton {
                background-color: #ffffff;
                color: #703043;
                border: 2px solid #f2c4ce;
                border-radius: 10px;
                font-weight: 600;
            }
            QPushButton:hover { background-color: #ffeef2; }
        """)
        btn_cerrar.clicked.connect(dlg.reject)

        btn_crear = QPushButton(t("Crear Colección"))
        btn_crear.setFixedHeight(34)
        btn_crear.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_crear.setStyleSheet("""
            QPushButton {
                background-color: #f7a8b8;
                color: #ffffff;
                font-weight: 700;
                font-size: 13px;
                border: 2px solid #f29ca4;
                border-radius: 10px;
            }
            QPushButton:hover {
                background-color: #f56b7b;
                border-color: #f5475c;
            }
        """)

        def on_crear():
            nombre = txt_nueva.text().strip()
            if not nombre:
                QMessageBox.warning(dlg, t("Aviso"), t("Ingresa un nombre para la colección."))
                return
            if crear_categoria_usuario(self.nombre_usuario, nombre):
                self.carpeta_activa = nombre
                self.cargar_categorias_combo()
                self.actualizar_valor_total()
                self.reset_page_and_actualizar()
                show_toast(f"Colección '{nombre}' creada", "success")
                dlg.accept()
            else:
                QMessageBox.warning(dlg, t("Aviso"), t("Ya existe una colección con ese nombre."))

        btn_crear.clicked.connect(on_crear)
        txt_nueva.returnPressed.connect(on_crear)

        btn_row.addWidget(btn_cerrar)
        btn_row.addWidget(btn_crear)
        layout.addStretch()
        layout.addLayout(btn_row)

        dlg.exec()

    def _confirmar_dialogo_continuar(self, titulo: str, mensaje: str) -> bool:
        """Diálogo de confirmación con botones Cancelar y Continuar."""
        from MyQtApp.ui.alerts import ask_custom_buttons_alert
        choice = ask_custom_buttons_alert(
            self,
            titulo,
            mensaje,
            [("cancel", t("Cancelar")), ("continue", t("Continuar"))],
            kind="warning",
            default_key="cancel",
        )
        return choice == "continue"

    def eliminar_coleccion_activa(self):
        """Elimina la colección en la que el usuario está posicionado con doble advertencia (Issue #33)."""
        if not self.carpeta_activa:
            return
        nombre = self.carpeta_activa

        # 1ª confirmación
        if not self._confirmar_dialogo_continuar(
            t("Eliminar Colección"),
            f"¿Estás seguro de que deseas eliminar la colección '{nombre}'?\n"
            f"(Las cartas seguirán disponibles en la colección 'Todas')."
        ):
            return

        # 2ª advertencia irreversible
        if not self._confirmar_dialogo_continuar(
            t("Advertencia"),
            f"Esta acción es irreversible.\n¿Deseas continuar y eliminar permanentemente la colección '{nombre}'?"
        ):
            return

        from MyQtApp.app.db_services import eliminar_categoria_usuario
        eliminar_categoria_usuario(self.nombre_usuario, nombre)
        self.carpeta_activa = None
        self.cargar_categorias_combo()
        self.actualizar_valor_total()
        self.reset_page_and_actualizar()
        show_toast(f"Colección '{nombre}' eliminada", "info")

    def opcion_eliminar_coleccion(self):
        """Acción 'Eliminar' del menú de opciones de colección (Issue #40: '¿desea eliminar de todas las colecciones?')."""
        if self.cartas_seleccionadas:
            cartas = self.get_cartas_seleccionadas()
            if not self._confirmar_dialogo_continuar(
                t("Eliminar"),
                f"{t('¿Desea eliminar de todas las colecciones?')}\n\n"
                f"Se eliminarán {len(cartas)} carta(s) seleccionada(s) de tu inventario."
            ):
                return
            from MyQtApp.app.db_services import eliminar_cartas_usuario
            eliminados = eliminar_cartas_usuario(self.nombre_usuario, cartas)
            deleted_keys = [
                f"{c.get('id_api')}:{c.get('idioma') or language_manager.current_language}:{normalize_variant_name(c.get('variante'))}"
                for c in cartas if isinstance(c, dict) and c.get("id_api")
            ]
            self.clear_pending_quantities(deleted_keys)
            self.limpiar_seleccion()
            self.actualizar_valor_total()
            self.reset_page_and_actualizar()
            if eliminados:
                show_toast(f"{eliminados} carta(s) eliminada(s) de todas las colecciones", "info")
            return

        if self.carpeta_activa:
            self.eliminar_coleccion_activa()
        else:
            show_toast("Selecciona al menos una carta para eliminar de todas las colecciones (o elige una colección).", "warning", 2600)

    def asignar_cartas_a_coleccion(self):
        """Asigna las cartas seleccionadas en la vista actual a una colección creada por el usuario (Issue #32 y #40)."""
        if not self.cartas_seleccionadas:
            show_toast("Selecciona al menos una carta para asignar a otra colección.", "warning", 2200)
            return

        from MyQtApp.app.db_services import obtener_categorias_usuario
        cats = obtener_categorias_usuario(self.nombre_usuario)
        if not cats:
            show_toast("Primero crea una colección desde Opciones -> Nuevo.", "info", 2500)
            return

        dlg = QDialog(self)
        dlg.setWindowTitle(t("Asignar a colección"))
        dlg.setFixedSize(370, 195)
        dlg.setStyleSheet("""
            QDialog { background-color: #fff5f7; }
            QLabel { font-weight: 600; color: #5a2a3a; font-size: 13px; }
            QComboBox {
                border: 2px solid #f7a8b8; border-radius: 10px;
                padding: 6px 10px; background-color: #ffffff; color: #5a2a3a; font-size: 13px;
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
        """)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(10)
        lbl_q = QLabel(t("¿Desea asignar a otra colección?"))
        lbl_q.setStyleSheet("font-size: 15px; font-weight: 700; color: #5a2a3a;")
        lay.addWidget(lbl_q)
        lay.addWidget(QLabel(t("Elige la colección de destino:")))
        combo = QComboBox()
        for c in cats:
            combo.addItem(c, c)
        view = combo.view()
        if view is not None:
            pal = view.palette()
            pal.setColor(QPalette.ColorRole.Base, QColor("#0f172a"))
            pal.setColor(QPalette.ColorRole.Window, QColor("#0f172a"))
            pal.setColor(QPalette.ColorRole.Text, QColor("#ffffff"))
            pal.setColor(QPalette.ColorRole.WindowText, QColor("#ffffff"))
            pal.setColor(QPalette.ColorRole.Highlight, QColor("#e25b70"))
            pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
            view.setPalette(pal)
        for i in range(combo.count()):
            combo.setItemData(i, QColor("#ffffff"), Qt.ItemDataRole.ForegroundRole)
        lay.addWidget(combo)

        brow = QHBoxLayout()
        btn_c = QPushButton(t("Cancelar"))
        btn_c.setFixedHeight(34)
        btn_c.clicked.connect(dlg.reject)
        btn_ok = QPushButton(t("Asignar"))
        btn_ok.setFixedHeight(34)
        btn_ok.setStyleSheet("background-color: #f56b7b; color: white; font-weight: 700; border-radius: 9px; padding: 2px 14px;")
        btn_ok.clicked.connect(dlg.accept)
        brow.addWidget(btn_c)
        brow.addWidget(btn_ok)
        lay.addStretch()
        lay.addLayout(brow)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        destino = combo.currentData()
        actualizadas = 0
        try:
            for key in list(self.cartas_seleccionadas):
                id_api, lang, var_name = _split_inv_card_key(key, language_manager.current_language)
                q = self.session.query(UsuarioCarta).filter(
                    UsuarioCarta.usuario_nombre == self.nombre_usuario,
                    UsuarioCarta.carta_id == id_api,
                )
                if lang:
                    q = q.filter(func.coalesce(UsuarioCarta.idioma, "es") == lang)
                if var_name:
                    q = q.filter(func.coalesce(UsuarioCarta.variante, "Normal") == var_name)
                rel = q.first()
                if rel:
                    rel.categoria = destino
                    actualizadas += 1
            self.session.commit()
        except Exception as e:
            self.session.rollback()
            print(f"Error asignando cartas a colección: {e}")

        self.limpiar_seleccion()
        self.actualizar_valor_total()
        self.reset_page_and_actualizar()
        show_toast(f"{actualizadas} carta(s) asignada(s) a '{destino}'", "success")

    def quitar_cartas_de_coleccion(self):
        """Quita las cartas seleccionadas de la colección actual (seguirán existiendo en 'Todas') (Issue #32 y #40)."""
        if not self.carpeta_activa:
            show_toast("Posiciónate en una colección específica para quitar cartas de ella.", "warning", 2200)
            return
        if not self.cartas_seleccionadas:
            show_toast("Selecciona al menos una carta para quitar de esta colección.", "warning", 2200)
            return

        if not self._confirmar_dialogo_continuar(
            t("Quitar de colección"),
            f"{t('¿Desea quitar de la colección?')}\n\n"
            f"Se quitarán {len(self.cartas_seleccionadas)} carta(s) de '{self.carpeta_activa}' (seguirán en 'Todas')."
        ):
            return

        actualizadas = 0
        try:
            for key in list(self.cartas_seleccionadas):
                id_api, lang, var_name = _split_inv_card_key(key, language_manager.current_language)
                q = self.session.query(UsuarioCarta).filter(
                    UsuarioCarta.usuario_nombre == self.nombre_usuario,
                    UsuarioCarta.carta_id == id_api,
                    UsuarioCarta.categoria == self.carpeta_activa,
                )
                if lang:
                    q = q.filter(func.coalesce(UsuarioCarta.idioma, "es") == lang)
                if var_name:
                    q = q.filter(func.coalesce(UsuarioCarta.variante, "Normal") == var_name)
                rel = q.first()
                if rel:
                    rel.categoria = None
                    actualizadas += 1
            self.session.commit()
        except Exception as e:
            self.session.rollback()
            print(f"Error quitando cartas de colección: {e}")

        col_name = self.carpeta_activa
        self.limpiar_seleccion()
        self.actualizar_valor_total()
        self.reset_page_and_actualizar()
        show_toast(f"{actualizadas} carta(s) quitada(s) de '{col_name}'", "info")
