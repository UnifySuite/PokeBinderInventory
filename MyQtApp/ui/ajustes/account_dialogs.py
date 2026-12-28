"""Diálogos de gestión de perfil, avatar, contraseña y cuenta en Ajustes."""

import hashlib
import os
from PyQt6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QGridLayout, QLineEdit, QFileDialog, QScrollArea, QMessageBox
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QIcon, QFont

from MyQtApp.i18n import t
from MyQtApp.session import SessionLocal
from MyQtApp.models import Usuarios
from MyQtApp.ui.ajustes.ui_helpers import (
    PRESET_AVATARS,
    resolve_avatar_path,
    _get_circular_avatar,
)


class AvatarPickerDialog(QDialog):
    """Diálogo para seleccionar un avatar Pokémon preset o subir una imagen personalizada."""

    def __init__(self, current_avatar: str | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(t("Seleccionar Avatar de Perfil"))
        self.setFixedSize(560, 520)
        self.selected_path = current_avatar

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)

        header = QLabel(t("Elige un Avatar Pokémon o sube una imagen:"))
        header.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        header.setStyleSheet("color: #a3364a;")
        layout.addWidget(header)

        # ScrollArea para la lista completa de avatares Pokémon
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("""
            QScrollArea {
                border: 1px solid rgba(242, 156, 164, 0.4);
                border-radius: 10px;
                background-color: transparent;
            }
        """)

        grid_widget = QWidget()
        grid = QGridLayout(grid_widget)
        grid.setSpacing(10)
        grid.setContentsMargins(8, 8, 8, 8)

        self.buttons = []
        for idx, (name, path) in enumerate(PRESET_AVATARS):
            r = idx // 4
            c = idx % 4

            btn = QPushButton()
            btn.setFixedSize(92, 92)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(name)

            pix = _get_circular_avatar(path, size=70)
            btn.setIcon(QIcon(pix))
            btn.setIconSize(pix.size())

            is_selected = (self.selected_path == path)
            border_color = "#e25b70" if is_selected else "rgba(242, 156, 164, 0.4)"
            bg_color = "rgba(242, 156, 164, 0.25)" if is_selected else "rgba(255, 255, 255, 0.8)"
            btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {bg_color};
                    border: 2px solid {border_color};
                    border-radius: 12px;
                }}
                QPushButton:hover {{
                    border-color: #e25b70;
                    background-color: rgba(242, 156, 164, 0.35);
                }}
            """)
            btn.clicked.connect(lambda checked, p=path: self._select_preset(p))
            grid.addWidget(btn, r, c)
            self.buttons.append((btn, path))

        scroll.setWidget(grid_widget)
        layout.addWidget(scroll)

        # Botón para cargar archivo personalizado
        custom_layout = QHBoxLayout()
        self.btn_upload = QPushButton(f"📁  {t('Subir Imagen Personalizada...')}")
        self.btn_upload.setProperty("class", "pill")
        self.btn_upload.setFixedHeight(34)
        self.btn_upload.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_upload.clicked.connect(self._choose_custom_file)
        custom_layout.addWidget(self.btn_upload)
        custom_layout.addStretch()
        layout.addLayout(custom_layout)

        # Botones de acción
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)
        btn_layout.addStretch()

        self.btn_cancel = QPushButton(t("Cancelar"))
        self.btn_cancel.setFixedHeight(34)
        self.btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel.clicked.connect(self.reject)

        self.btn_apply = QPushButton(f"✔  {t('Aceptar')}")
        self.btn_apply.setProperty("class", "pill")
        self.btn_apply.setFixedHeight(34)
        self.btn_apply.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_apply.clicked.connect(self.accept)

        btn_layout.addWidget(self.btn_cancel)
        btn_layout.addWidget(self.btn_apply)
        layout.addLayout(btn_layout)

    def _select_preset(self, path: str):
        self.selected_path = path
        for btn, bpath in self.buttons:
            is_selected = (bpath == path)
            border_color = "#e25b70" if is_selected else "rgba(242, 156, 164, 0.4)"
            bg_color = "rgba(242, 156, 164, 0.25)" if is_selected else "rgba(255, 255, 255, 0.8)"
            btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {bg_color};
                    border: 2px solid {border_color};
                    border-radius: 12px;
                }}
                QPushButton:hover {{
                    border-color: #e25b70;
                    background-color: rgba(242, 156, 164, 0.35);
                }}
            """)

    def _choose_custom_file(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            t("Seleccionar Imagen de Avatar"),
            "",
            "Imágenes (*.png *.jpg *.jpeg *.webp *.bmp *.gif)"
        )
        if file_path:
            self.selected_path = file_path
            self.accept()


class EditUsernameDialog(QDialog):
    """Diálogo para cambiar el nombre de usuario (solicita contraseña si la cuenta la tiene)."""

    def __init__(self, username: str, has_password: bool, parent=None):
        super().__init__(parent)
        self.old_username = username
        self.has_password = has_password
        self.new_username = None

        self.setWindowTitle(t("Cambiar Nombre de Usuario"))
        self.setFixedSize(380, 240 if has_password else 180)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        title = QLabel(f"✏️  {t('Cambiar nombre para')} {username}")
        title.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        title.setStyleSheet("color: #a3364a;")
        layout.addWidget(title)

        if has_password:
            layout.addWidget(QLabel(t("Contraseña actual:")))
            self.txt_pwd = QLineEdit()
            self.txt_pwd.setEchoMode(QLineEdit.EchoMode.Password)
            self.txt_pwd.setPlaceholderText(t("Ingresa tu contraseña actual"))
            self.txt_pwd.setFixedHeight(32)
            layout.addWidget(self.txt_pwd)

        layout.addWidget(QLabel(t("Nuevo nombre de usuario:")))
        self.txt_new_name = QLineEdit()
        self.txt_new_name.setText(username)
        self.txt_new_name.setFixedHeight(32)
        layout.addWidget(self.txt_new_name)

        layout.addStretch()

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)
        btn_layout.addStretch()

        self.btn_cancel = QPushButton(t("Cancelar"))
        self.btn_cancel.setFixedHeight(34)
        self.btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel.clicked.connect(self.reject)

        self.btn_save = QPushButton(f"💾  {t('Guardar')}")
        self.btn_save.setProperty("class", "pill")
        self.btn_save.setFixedHeight(34)
        self.btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save.clicked.connect(self.on_save)

        btn_layout.addWidget(self.btn_cancel)
        btn_layout.addWidget(self.btn_save)
        layout.addLayout(btn_layout)

    def on_save(self):
        new_name = self.txt_new_name.text().strip()
        if not new_name:
            QMessageBox.warning(self, "Error", t("El nombre de usuario no puede estar vacío."))
            return

        if new_name == self.old_username:
            self.reject()
            return

        db = SessionLocal()
        try:
            user = db.query(Usuarios).filter(Usuarios.nombre == self.old_username).first()
            if not user:
                QMessageBox.critical(self, "Error", t("Usuario no encontrado."))
                return

            if self.has_password:
                pwd = self.txt_pwd.text().strip()
                pwd_hash = hashlib.sha256(pwd.encode('utf-8')).hexdigest()
                if user.password_hash and pwd_hash != user.password_hash:
                    QMessageBox.warning(self, "Error", t("La contraseña actual es incorrecta."))
                    return

            # Verificar si ya existe otro usuario con ese nuevo nombre
            exist = db.query(Usuarios).filter(Usuarios.nombre.ilike(new_name)).first()
            if exist and exist.id != user.id:
                QMessageBox.warning(self, "Error", t("Ya existe una cuenta con ese nombre de usuario."))
                return

            # Actualizar nombre en cascada para UsuarioCarta, Categoria, Mazo y binder_data.json
            from MyQtApp.models import UsuarioCarta, Categoria, Mazo
            db.query(UsuarioCarta).filter(UsuarioCarta.usuario_nombre == self.old_username).update({"usuario_nombre": new_name})
            db.query(Categoria).filter(Categoria.usuario_nombre == self.old_username).update({"usuario_nombre": new_name})
            db.query(Mazo).filter(Mazo.usuario_nombre == self.old_username).update({"usuario_nombre": new_name})

            user.nombre = new_name
            db.commit()

            # Migrar carpetas/binders en binder_data.json al nuevo nombre de usuario
            try:
                import json
                from MyQtApp.config import BINDER_DATA_FILE
                from MyQtApp.services.binder_store import save_binder_file

                if os.path.exists(BINDER_DATA_FILE):
                    with open(BINDER_DATA_FILE, "r", encoding="utf-8") as bf:
                        bdata = json.load(bf)
                    if isinstance(bdata, dict) and self.old_username in bdata:
                        old_entry = bdata.pop(self.old_username)
                        if new_name in bdata and isinstance(bdata[new_name], dict) and isinstance(old_entry, dict):
                            old_folders = old_entry.get("folders", {})
                            if isinstance(old_folders, dict):
                                bdata[new_name].setdefault("folders", {}).update(old_folders)
                        else:
                            bdata[new_name] = old_entry
                        save_binder_file(BINDER_DATA_FILE, bdata)
            except Exception as b_err:
                print(f"Aviso migrando binder_data.json al renombrar usuario: {b_err}")

            self.new_username = new_name
            from MyQtApp.ui.toast import show_toast
            show_toast(t("Nombre de usuario actualizado con éxito."), "success", 2600)
            self.accept()
        except Exception as e:
            db.rollback()
            QMessageBox.critical(self, "Error", f"Error al cambiar nombre: {e}")
        finally:
            db.close()


class PasswordConfigDialog(QDialog):
    """Diálogo para configurar, cambiar o eliminar la contraseña del perfil."""

    def __init__(self, username: str, has_password: bool, parent=None):
        super().__init__(parent)
        self.username = username
        self.has_password = has_password
        self.remove_requested = False
        self.new_password = None

        self.setWindowTitle(t("Seguridad de la Cuenta"))
        self.setFixedSize(380, 270 if has_password else 220)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        title = QLabel(f"🔐  {t('Contraseña para')} {username}")
        title.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        title.setStyleSheet("color: #a3364a;")
        layout.addWidget(title)

        if has_password:
            layout.addWidget(QLabel(t("Contraseña actual:")))
            self.txt_old_pwd = QLineEdit()
            self.txt_old_pwd.setEchoMode(QLineEdit.EchoMode.Password)
            self.txt_old_pwd.setPlaceholderText(t("Ingresa contraseña actual"))
            self.txt_old_pwd.setFixedHeight(32)
            layout.addWidget(self.txt_old_pwd)

        layout.addWidget(QLabel(t("Nueva contraseña (deja vacío para eliminar):") if has_password else t("Nueva contraseña:")))
        self.txt_new_pwd = QLineEdit()
        self.txt_new_pwd.setEchoMode(QLineEdit.EchoMode.Password)
        self.txt_new_pwd.setPlaceholderText(t("Nueva contraseña"))
        self.txt_new_pwd.setFixedHeight(32)
        layout.addWidget(self.txt_new_pwd)

        layout.addStretch()

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)
        btn_layout.addStretch()

        self.btn_cancel = QPushButton(t("Cancelar"))
        self.btn_cancel.setFixedHeight(34)
        self.btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel.clicked.connect(self.reject)

        self.btn_save = QPushButton(f"💾  {t('Guardar')}")
        self.btn_save.setProperty("class", "pill")
        self.btn_save.setFixedHeight(34)
        self.btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save.clicked.connect(self.on_save)

        btn_layout.addWidget(self.btn_cancel)
        btn_layout.addWidget(self.btn_save)
        layout.addLayout(btn_layout)

    def on_save(self):
        new_pwd = self.txt_new_pwd.text().strip()
        db = SessionLocal()
        try:
            user = db.query(Usuarios).filter(Usuarios.nombre == self.username).first()
            if not user:
                QMessageBox.critical(self, "Error", t("Usuario no encontrado."))
                return

            if self.has_password:
                old_pwd = self.txt_old_pwd.text().strip()
                old_hash = hashlib.sha256(old_pwd.encode('utf-8')).hexdigest()
                if user.password_hash and old_hash != user.password_hash:
                    QMessageBox.warning(self, "Error", t("La contraseña actual es incorrecta."))
                    return

            if not new_pwd:
                user.password_hash = None
                db.commit()
                self.remove_requested = True
                QMessageBox.information(self, t("Éxito"), t("La contraseña ha sido eliminada. La cuenta ahora inicia sesión directamente."))
            else:
                user.password_hash = hashlib.sha256(new_pwd.encode('utf-8')).hexdigest()
                db.commit()
                self.new_password = new_pwd
                QMessageBox.information(self, t("Éxito"), t("Contraseña actualizada con éxito."))

            self.accept()
        except Exception as e:
            db.rollback()
            QMessageBox.critical(self, "Error", f"Error al guardar contraseña: {e}")
        finally:
            db.close()


class DeleteAccountDialog(QDialog):
    """Diálogo con flujo de dos pasos y verificación de contraseña para eliminar la cuenta."""

    def __init__(self, username: str, has_password: bool, parent=None):
        super().__init__(parent)
        self.username = username
        self.has_password = has_password
        self.account_deleted = False

        self.setWindowTitle(t("Eliminar Cuenta"))
        self.setFixedSize(400, 260 if has_password else 200)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        title = QLabel(f"🗑️  {t('Eliminar Cuenta:')} <b>{username}</b>")
        title.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        title.setStyleSheet("color: #d93848;")
        layout.addWidget(title)

        info = QLabel(t("Esta opción eliminará permanentemente tu usuario y tu colección."))
        info.setWordWrap(True)
        info.setStyleSheet("color: #666666; font-size: 11px;")
        layout.addWidget(info)

        if has_password:
            layout.addWidget(QLabel(t("Ingresa tu contraseña para confirmar:")))
            self.txt_pwd = QLineEdit()
            self.txt_pwd.setEchoMode(QLineEdit.EchoMode.Password)
            self.txt_pwd.setPlaceholderText(t("Tu contraseña actual"))
            self.txt_pwd.setFixedHeight(32)
            layout.addWidget(self.txt_pwd)

        layout.addStretch()

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)
        btn_layout.addStretch()

        self.btn_cancel = QPushButton(t("Cancelar"))
        self.btn_cancel.setFixedHeight(34)
        self.btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel.clicked.connect(self.reject)

        self.btn_delete = QPushButton(f"🗑️  {t('Eliminar cuenta')}")
        self.btn_delete.setStyleSheet("""
            QPushButton {
                background-color: #d93848;
                color: white;
                font-weight: bold;
                border-radius: 8px;
                padding: 6px 14px;
            }
            QPushButton:hover {
                background-color: #b82836;
            }
        """)
        self.btn_delete.setFixedHeight(34)
        self.btn_delete.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_delete.clicked.connect(self.on_start_deletion)

        btn_layout.addWidget(self.btn_cancel)
        btn_layout.addWidget(self.btn_delete)
        layout.addLayout(btn_layout)

    def on_start_deletion(self):
        db = SessionLocal()
        try:
            user = db.query(Usuarios).filter(Usuarios.nombre == self.username).first()
            if not user:
                QMessageBox.critical(self, "Error", t("Usuario no encontrado."))
                return

            # Si tiene contraseña, validar primero
            if self.has_password:
                pwd = self.txt_pwd.text().strip()
                if not pwd:
                    QMessageBox.warning(self, "Error", t("Debes ingresar tu contraseña."))
                    return
                pwd_hash = hashlib.sha256(pwd.encode('utf-8')).hexdigest()
                if user.password_hash and pwd_hash != user.password_hash:
                    QMessageBox.warning(self, "Error", t("Contraseña incorrecta."))
                    return

            # Paso 1: Primer diálogo de confirmación
            reply1 = QMessageBox.question(
                self,
                t("Eliminar Cuenta"),
                t("¿Estás seguro de eliminar tu cuenta?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No
            )
            if reply1 != QMessageBox.StandardButton.Yes:
                return

            # Paso 2: Segundo diálogo de confirmación
            from MyQtApp.ui.alerts import ask_custom_buttons_alert
            choice = ask_custom_buttons_alert(
                self,
                t("Confirmación Final"),
                t("Esta acción es irreversible."),
                [("cancel", t("Cancelar")), ("continue", t("Continuar"))],
                kind="warning",
                default_key="cancel",
            )
            if choice != "continue":
                return

            # Proceder con la eliminación del usuario y dependencias
            from MyQtApp.models import UsuarioCarta, Categoria, Mazo, MazoCarta
            # Eliminar cartas en mazos del usuario
            mazos = db.query(Mazo).filter(Mazo.usuario_nombre == self.username).all()
            for m in mazos:
                db.query(MazoCarta).filter(MazoCarta.mazo_id == m.id).delete()
            db.query(Mazo).filter(Mazo.usuario_nombre == self.username).delete()
            db.query(Categoria).filter(Categoria.usuario_nombre == self.username).delete()
            db.query(UsuarioCarta).filter(UsuarioCarta.usuario_nombre == self.username).delete()
            db.delete(user)
            db.commit()

            self.account_deleted = True
            QMessageBox.information(self, t("Cuenta Eliminada"), t("Tu cuenta ha sido eliminada exitosamente."))
            self.accept()

        except Exception as e:
            db.rollback()
            QMessageBox.critical(self, "Error", f"Error al eliminar la cuenta: {e}")
        finally:
            db.close()
