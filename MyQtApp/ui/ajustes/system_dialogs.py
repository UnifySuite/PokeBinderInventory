"""Diálogos de restauración de respaldos e información del sistema."""

import os
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QListWidget, QListWidgetItem, QMessageBox, QScrollArea, QWidget, QFrame
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont

from MyQtApp.config import MUSIC_TRACK_NAMES
from MyQtApp.i18n import t
from MyQtApp.app.backup import list_backups, restore_database_backup


class RestoreBackupDialog(QDialog):
    """Diálogo modal para listar y seleccionar copias de seguridad a restaurar."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(t("Restaurar Copia de Seguridad"))
        self.setMinimumSize(480, 320)
        self.selected_backup = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        lbl_title = QLabel(t("Selecciona un respaldo para restaurar:"))
        lbl_title.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        lbl_title.setStyleSheet("color: #5a2a3a;")
        layout.addWidget(lbl_title)

        self.list_widget = QListWidget()
        self.list_widget.setStyleSheet("""
            QListWidget {
                border: 1.5px solid rgba(242, 156, 164, 0.5);
                border-radius: 8px;
                padding: 6px;
                background-color: #ffffff;
            }
            QListWidget::item {
                padding: 8px;
                border-bottom: 1px solid #f2f2f2;
                border-radius: 4px;
            }
            QListWidget::item:selected {
                background-color: #f29ca4;
                color: white;
            }
        """)

        backups = list_backups()
        if not backups:
            item = QListWidgetItem(t("No se encontraron respaldos de seguridad."))
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            self.list_widget.addItem(item)
        else:
            for filename, full_path, dt_str in backups:
                item = QListWidgetItem(f"📅  {dt_str}   —   ({filename})")
                item.setData(Qt.ItemDataRole.UserRole, full_path)
                self.list_widget.addItem(item)

        layout.addWidget(self.list_widget)

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)
        btn_layout.addStretch()

        self.btn_cancel = QPushButton(t("Cancelar"))
        self.btn_cancel.setFixedHeight(34)
        self.btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel.clicked.connect(self.reject)

        self.btn_restore = QPushButton(f"↩️ {t('Restaurar')}")
        self.btn_restore.setFixedHeight(34)
        self.btn_restore.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_restore.clicked.connect(self.on_restore)

        btn_layout.addWidget(self.btn_cancel)
        btn_layout.addWidget(self.btn_restore)
        layout.addLayout(btn_layout)

    def on_restore(self):
        curr = self.list_widget.currentItem()
        if not curr:
            return
        path = curr.data(Qt.ItemDataRole.UserRole)
        if not path or not os.path.exists(path):
            QMessageBox.warning(self, "Error", t("No se ha seleccionado una copia válida."))
            return

        reply = QMessageBox.question(
            self,
            t("Confirmar Restauración"),
            t("¿Estás seguro de restaurar este respaldo? Todos los perfiles e inventarios actuales se reemplazarán por esta copia de seguridad."),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.selected_backup = path
            self.accept()


class PokeBinderInfoDialog(QDialog):
    """Ventana informativa con estética de PokeBinder sobre APIs, mercados, música y almacenamiento local."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(t("Información de PokeBinder"))
        self.resize(620, 560)
        self.setStyleSheet("""
            QDialog {
                background-color: #fff5f7;
            }
            QScrollArea {
                background: transparent;
                border: none;
            }
            QFrame#InfoSectionCard {
                background-color: #ffffff;
                border: 1.5px solid #f2c4ce;
                border-radius: 14px;
            }
            QLabel#InfoTitle {
                font-size: 19px;
                font-weight: 800;
                color: #a3364a;
            }
            QLabel#InfoSubtitle {
                font-size: 12px;
                color: #7a4b58;
            }
            QLabel#CardHeading {
                font-size: 13px;
                font-weight: 700;
                color: #a3364a;
                border: none;
                background: transparent;
            }
            QLabel#CardBody {
                font-size: 12px;
                color: #3f2730;
                line-height: 1.45;
                border: none;
                background: transparent;
            }
        """)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 18, 20, 16)
        outer.setSpacing(12)

        lbl_title = QLabel("Información de PokeBinder")
        lbl_title.setObjectName("InfoTitle")
        outer.addWidget(lbl_title)

        lbl_sub = QLabel("Detalles técnicos, fuentes de mercado, audio y privacidad de tu colección.")
        lbl_sub.setObjectName("InfoSubtitle")
        outer.addWidget(lbl_sub)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        content = QWidget()
        content.setStyleSheet("background: transparent;")
        vbox = QVBoxLayout(content)
        vbox.setContentsMargins(0, 2, 6, 4)
        vbox.setSpacing(10)

        def _add_card(heading: str, body_html: str):
            card = QFrame()
            card.setObjectName("InfoSectionCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(14, 12, 14, 12)
            cl.setSpacing(6)
            h = QLabel(heading)
            h.setObjectName("CardHeading")
            cl.addWidget(h)
            b = QLabel(body_html)
            b.setObjectName("CardBody")
            b.setWordWrap(True)
            b.setTextFormat(Qt.TextFormat.RichText)
            cl.addWidget(b)
            vbox.addWidget(card)

        _add_card(
            "¿Qué es una API? (en términos sencillos)",
            "Una <b>API</b> (Interfaz de Programación de Aplicaciones) funciona como un <b>puente digital</b> "
            "o mensajero automático entre PokeBinder y servidores especializados de cartas Pokémon.<br><br>"
            "Cuando consultas una carta o actualizas su precio, la app envía una solicitud rápida por internet "
            "y recibe al instante la imagen oficial y los valores actualizados del mercado, sin que tengas "
            "que buscarlos manualmente página por página."
        )

        _add_card(
            "Fuentes de Cartas e Imágenes",
            "• <b>TCGdex API</b> (api.tcgdex.net): catálogo multilingüe (Español, Inglés, Japonés, Francés, "
            "Portugués y Chino Tradicional) e imágenes optimizadas en formato .webp.<br>"
            "• <b>Pokémon TCG CDN</b> (images.pokemontcg.io): fuente de respaldo automática para asegurar "
            "que las más de 95.000 cartas del catálogo muestren su arte correctamente."
        )

        _add_card(
            "Fuentes de Precios de Mercado",
            "• <b>TCGPlayer</b>: precios de mercado de referencia en dólares estadounidenses (USD).<br>"
            "• <b>TCGMatch</b> (tcgmatch.cl): precios de mercado de referencia en Latinoamérica/Chile, con conversión automática a USD.<br>"
            "• <b>Pokémon TCG API y TCGCSV</b>: fuentes complementarias utilizadas para contrastar valores "
            "de mercado por carta y calcular el valor acumulado de tu colección y binders."
        )

        track_items = [
            f"• <b>Pista {n}</b>: {MUSIC_TRACK_NAMES.get(n, f'Pista {n}')}"
            for n in sorted(MUSIC_TRACK_NAMES.keys())
        ]
        track_list_html = "<br>".join(track_items)
        _add_card(
            "Música y Efectos de Sonido",
            "<b>Pistas de música de fondo disponibles:</b><br>"
            f"{track_list_html}<br><br>"
            "<i>(Seleccionables y regulables desde la sección Audio en Ajustes).</i><br><br>"
            "• <b>Efectos interactivos</b>: sonido de cambio de página y apertura de binder/portamazos "
            "(<i>paginas.wav</i>), inserción de cartas y clics (<i>click.wav</i>) y retroalimentación de botones (<i>hover.wav</i>)."
        )

        _add_card(
            "Almacenamiento Local y Copias de Seguridad",
            "<b>Cada cuenta es local por dispositivo.</b><br><br>"
            "Tu sesión, colección de cartas, carpetas, binders 3D, mazos, portamazos personalizados y ajustes "
            "se guardan exclusivamente en tu propio computador (dentro de <i>%LOCALAPPDATA%\\PokeBinder</i>) "
            "y no se suben automáticamente a ningún servidor externo.<br><br>"
            "Si deseas llevar tu progreso a otro computador o guardarlo en Google Drive o un disco duro, "
            "utiliza el botón <b>Exportar datos</b> en la sección <b>Base de Datos y Respaldos</b> de Ajustes. Luego podrás recuperarlo "
            "en cualquier sesión nueva mediante <b>Importar copia de seguridad</b>."
        )

        vbox.addStretch()
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_close = QPushButton(t("Cerrar"))
        btn_close.setFixedHeight(34)
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.setStyleSheet("""
            QPushButton {
                background-color: #f56b7b;
                color: #ffffff;
                font-weight: 700;
                font-size: 12px;
                border: 1.5px solid #d44854;
                border-radius: 10px;
                padding: 4px 24px;
            }
            QPushButton:hover { background-color: #e05263; }
        """)
        btn_close.clicked.connect(self.accept)
        btn_row.addWidget(btn_close)
        outer.addLayout(btn_row)
