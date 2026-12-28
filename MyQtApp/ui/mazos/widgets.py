"""Widgets interactivos de cartas y zona Drag and Drop para el editor de Mazos."""

import json
from PyQt6.QtWidgets import (
    QFrame, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QApplication
)
from PyQt6.QtGui import QPixmap, QDrag
from PyQt6.QtCore import Qt, QPoint, QRect, QMimeData, pyqtSignal

from MyQtApp.app.getImgs import (
    get_webp_pixmap, get_pixmap_from_zip, get_card_placeholder_pixmap
)
from MyQtApp.i18n import t, language_manager
from MyQtApp.ui.CardWidget import CardZoomOverlay
from MyQtApp.ui.pixmap_cache import scale_cached_pixmap

class DeckCardTileWidget(QFrame):
    """
    Tarjeta visual compacta de una carta dentro del Mazo (cuadrícula superior hasta 20 cols x 2 filas).
    Muestra la carta, badge de cantidad, botones - / + para copias y X para quitar del mazo.
    """
    quantity_changed = pyqtSignal()
    removed = pyqtSignal(str)  # card_key

    def __init__(self, card_data: dict, quantity: int = 1, parent=None):
        super().__init__(parent)
        self.card_data = card_data
        self.card_key = f"{card_data.get('id_api')}:{card_data.get('idioma', 'es')}"
        self._quantity = max(1, int(quantity))

        self.setFixedSize(78, 118)
        self.setStyleSheet("""
            DeckCardTileWidget {
                background-color: rgba(15, 23, 42, 0.88);
                border: 1.5px solid rgba(247, 168, 184, 0.45);
                border-radius: 8px;
            }
            DeckCardTileWidget:hover {
                border-color: #f56b7b;
            }
        """)

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(3, 3, 3, 3)
        vbox.setSpacing(2)

        # Imagen de la carta
        self.lbl_img = QLabel(self)
        self.lbl_img.setFixedSize(70, 90)
        self.lbl_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_img.setScaledContents(True)
        self.lbl_img.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lbl_img.setToolTip(f"{card_data.get('nombre', 'Carta')} ({card_data.get('edition', '')})")

        lang = card_data.get("idioma", "es")
        id_api = card_data.get("id_api")
        nombre = card_data.get("nombre", "")

        pix = get_webp_pixmap(id_api, nombre, lang, size=(70, 90))
        if not pix:
            pix = get_pixmap_from_zip(nombre, size=(70, 90), id_api=id_api)
        if not pix or pix.isNull():
            pix = get_card_placeholder_pixmap((70, 90), nombre)
        self.lbl_img.setPixmap(pix)
        vbox.addWidget(self.lbl_img, alignment=Qt.AlignmentFlag.AlignCenter)

        # Badge flotante de copias sobre la esquina superior izquierda
        self.lbl_qty_badge = QLabel(f"x{self._quantity}", self)
        self.lbl_qty_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_qty_badge.setFixedSize(26, 17)
        self.lbl_qty_badge.move(4, 4)
        self.lbl_qty_badge.setStyleSheet("""
            QLabel {
                background-color: rgba(15, 23, 42, 225);
                color: #fde047;
                font-size: 10px;
                font-weight: 800;
                border: 1px solid #f59e0b;
                border-radius: 6px;
            }
        """)
        self.lbl_qty_badge.raise_()

        # Botón flotante X arriba a la derecha para quitar del mazo
        self.btn_remove = QPushButton("X", self)
        self.btn_remove.setFixedSize(18, 18)
        self.btn_remove.move(self.width() - 21, 3)
        self.btn_remove.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_remove.setToolTip(t("Quitar carta del mazo"))
        self.btn_remove.setStyleSheet("""
            QPushButton {
                background-color: rgba(220, 38, 38, 220);
                color: #ffffff;
                font-size: 9px;
                font-weight: 800;
                border: 1px solid #fca5a5;
                border-radius: 9px;
                padding: 0;
            }
            QPushButton:hover {
                background-color: #ef4444;
            }
        """)
        self.btn_remove.clicked.connect(lambda: self.removed.emit(self.card_key))
        self.btn_remove.raise_()

        # Barra inferior compacta: -  N  +
        ctrl_row = QHBoxLayout()
        ctrl_row.setContentsMargins(0, 0, 0, 0)
        ctrl_row.setSpacing(2)

        btn_style = """
            QPushButton {
                background-color: #334155;
                color: #ffffff;
                font-size: 11px;
                font-weight: 800;
                border: none;
                border-radius: 4px;
                padding: 0;
            }
            QPushButton:hover { background-color: #f56b7b; }
        """

        btn_minus = QPushButton("-", self)
        btn_minus.setFixedSize(20, 18)
        btn_minus.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_minus.setStyleSheet(btn_style)
        btn_minus.clicked.connect(self.decrement)

        self.lbl_qty_small = QLabel(str(self._quantity), self)
        self.lbl_qty_small.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_qty_small.setStyleSheet("color: #f8fafc; font-size: 10px; font-weight: 700; border: none; background: transparent;")

        btn_plus = QPushButton("+", self)
        btn_plus.setFixedSize(20, 18)
        btn_plus.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_plus.setStyleSheet(btn_style)
        btn_plus.clicked.connect(self.increment)

        ctrl_row.addWidget(btn_minus)
        ctrl_row.addWidget(self.lbl_qty_small, 1)
        ctrl_row.addWidget(btn_plus)
        vbox.addLayout(ctrl_row)

    def set_quantity(self, qty: int):
        self._quantity = max(1, min(99, int(qty)))
        self.lbl_qty_badge.setText(f"x{self._quantity}")
        self.lbl_qty_small.setText(str(self._quantity))
        self.quantity_changed.emit()

    def increment(self):
        if self._quantity < 99:
            self.set_quantity(self._quantity + 1)

    def decrement(self):
        if self._quantity <= 1:
            self.removed.emit(self.card_key)
        else:
            self.set_quantity(self._quantity - 1)

    def get_quantity(self) -> int:
        return self._quantity

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._open_zoom()
            return
        super().mouseDoubleClickEvent(event)

    def _open_zoom(self):
        parent_win = self.window()
        if not parent_win:
            return
        id_api = self.card_data.get("id_api")
        nombre = self.card_data.get("nombre", "")
        lang = self.card_data.get("idioma") or language_manager.current_language
        pix = get_webp_pixmap(id_api, nombre, lang, size=(450, 630))
        if not pix:
            pix = get_pixmap_from_zip(nombre, size=(450, 630), id_api=id_api)
        if not pix or pix.isNull():
            pix = self.lbl_img.pixmap()
        if pix and not pix.isNull():
            origin_global = QRect(self.mapToGlobal(QPoint(0, 0)), self.size())
            overlay = CardZoomOverlay(parent_win)
            overlay.show_zoom(pix, origin_global, id_api=id_api, nombre_archivo=nombre.lower().replace(" ", "_"), idioma=lang)


class DeckDropZoneFrame(QFrame):
    """Zona superior receptora de Drag & Drop para las cartas del mazo (hasta 20 columnas x 2 filas)."""
    card_dropped = pyqtSignal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setObjectName("DeckDropZone")
        self._set_highlight(False)

    def _set_highlight(self, active: bool):
        if active:
            self.setStyleSheet("""
                QFrame#DeckDropZone {
                    background-color: rgba(30, 41, 59, 0.92);
                    border: 2px dashed #f56b7b;
                    border-radius: 12px;
                }
            """)
        else:
            self.setStyleSheet("""
                QFrame#DeckDropZone {
                    background-color: rgba(15, 23, 42, 0.80);
                    border: 1.5px solid #f2c4ce;
                    border-radius: 12px;
                }
            """)

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat("application/x-pokebinder-deckcard"):
            self._set_highlight(True)
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self._set_highlight(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self._set_highlight(False)
        raw = event.mimeData().data("application/x-pokebinder-deckcard")
        if raw:
            try:
                card_data = json.loads(bytes(raw).decode("utf-8"))
                self.card_dropped.emit(card_data)
                event.acceptProposedAction()
                return
            except Exception as e:
                print(f"Error procesando drop de carta en mazo: {e}")
        event.ignore()


class DraggableCollectionCardWidget(QFrame):
    """Carta navegable de la colección del usuario; se puede arrastrar al mazo o agregar con clic/+."""
    quick_add_requested = pyqtSignal(dict)

    def __init__(self, card_data: dict, pixmap: QPixmap, in_deck_qty: int = 0, card_size=(100, 142), parent=None):
        super().__init__(parent)
        self.card_data = card_data
        self.card_key = f"{card_data.get('id_api')}:{card_data.get('idioma', 'es')}"
        self.card_size = card_size
        self._drag_start = QPoint()

        cw, ch = card_size
        self.setFixedSize(cw + 8, ch + 10)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setStyleSheet("""
            DraggableCollectionCardWidget {
                background-color: #ffffff;
                border: 1.5px solid #f2c4ce;
                border-radius: 9px;
            }
            DraggableCollectionCardWidget:hover {
                border: 2px solid #f56b7b;
                background-color: #fff5f7;
            }
        """)

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(4, 4, 4, 4)
        vbox.setSpacing(0)

        self.lbl_img = QLabel(self)
        self.lbl_img.setFixedSize(cw, ch)
        self.lbl_img.setScaledContents(True)
        self.lbl_img.setPixmap(pixmap)
        self.lbl_img.setToolTip(
            f"{card_data.get('nombre', 'Carta')} | {card_data.get('edition', '')}\n"
            f"Arrastra al mazo o haz doble clic para agregar"
        )
        vbox.addWidget(self.lbl_img, alignment=Qt.AlignmentFlag.AlignCenter)

        # Indicador de cuántas copias de esta carta ya están en el mazo
        self.lbl_in_deck = QLabel("", self)
        self.lbl_in_deck.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_in_deck.setFixedSize(30, 18)
        self.lbl_in_deck.move(5, 5)
        self.lbl_in_deck.setStyleSheet("""
            QLabel {
                background-color: rgba(16, 185, 129, 230);
                color: #ffffff;
                font-size: 10px;
                font-weight: 800;
                border: 1px solid #a7f3d0;
                border-radius: 7px;
            }
        """)
        self.set_in_deck_qty(in_deck_qty)

        # Botón rápido + abajo a la derecha
        self.btn_add = QPushButton("+", self)
        self.btn_add.setFixedSize(22, 22)
        self.btn_add.move(self.width() - 26, self.height() - 26)
        self.btn_add.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_add.setToolTip(t("Agregar copia al mazo"))
        self.btn_add.setStyleSheet("""
            QPushButton {
                background-color: #f56b7b;
                color: #ffffff;
                font-size: 13px;
                font-weight: 800;
                border: 1.5px solid #ffffff;
                border-radius: 11px;
                padding: 0;
            }
            QPushButton:hover {
                background-color: #d44854;
            }
        """)
        self.btn_add.clicked.connect(lambda: self.quick_add_requested.emit(self.card_data))
        self.btn_add.raise_()

    def set_card_pixmap(self, pixmap: QPixmap):
        if pixmap and not pixmap.isNull():
            cw, ch = self.card_size
            self.lbl_img.setPixmap(
                scale_cached_pixmap(pixmap, cw, ch, keep_aspect=True, smooth=True)
            )
            self.lbl_in_deck.raise_()
            self.btn_add.raise_()

    def set_in_deck_qty(self, qty: int):
        if qty > 0:
            self.lbl_in_deck.setText(f"x{qty}")
            self.lbl_in_deck.show()
            self.lbl_in_deck.raise_()
        else:
            self.lbl_in_deck.hide()

    def rebind(self, card_data: dict, pixmap: QPixmap, in_deck_qty: int = 0, card_size=(100, 142)):
        """Revincula el widget reciclado del pool a otra carta sin recrear controles Qt."""
        self.card_data = card_data
        self.card_key = f"{card_data.get('id_api')}:{card_data.get('idioma', 'es')}"
        cw, ch = card_size
        if self.card_size != (cw, ch):
            self.card_size = (cw, ch)
            self.setFixedSize(cw + 8, ch + 10)
            self.lbl_img.setFixedSize(cw, ch)
            self.btn_add.move(self.width() - 26, self.height() - 26)
        self.lbl_img.setPixmap(pixmap)
        self.lbl_img.setToolTip(
            f"{card_data.get('nombre', 'Carta')} | {card_data.get('edition', '')}\n"
            f"Arrastra al mazo o haz doble clic para agregar"
        )
        self.set_in_deck_qty(in_deck_qty)
        self.btn_add.raise_()

    def release_visual_resources(self):
        """Libera el QPixmap retenido cuando el slot queda oculto en el pool."""
        self.card_data = {}
        self.lbl_img.setPixmap(QPixmap())
        self.lbl_in_deck.hide()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start = event.pos()
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.quick_add_requested.emit(self.card_data)
            return
        super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self, event):
        if not (event.buttons() & Qt.MouseButton.LeftButton):
            return
        if (event.pos() - self._drag_start).manhattanLength() >= QApplication.startDragDistance():
            drag = QDrag(self)
            mime = QMimeData()
            payload = json.dumps(self.card_data, ensure_ascii=False).encode("utf-8")
            mime.setData("application/x-pokebinder-deckcard", payload)
            drag.setMimeData(mime)
            pix = self.lbl_img.pixmap()
            if pix and not pix.isNull():
                scaled = scale_cached_pixmap(pix, 76, 106, keep_aspect=True, smooth=True)
                drag.setPixmap(scaled)
                drag.setHotSpot(QPoint(scaled.width() // 2, scaled.height() // 2))
            drag.exec(Qt.DropAction.CopyAction)
