"""Fachada retrocompatible para el paquete modular `MyQtApp.ui.inventario`."""

from MyQtApp.ui.inventario import (
    GaleriaCartasInventario,
    InventarioCollectionsMixin,
    _split_inv_card_key,
)

__all__ = [
    "GaleriaCartasInventario",
    "InventarioCollectionsMixin",
    "_split_inv_card_key",
]
