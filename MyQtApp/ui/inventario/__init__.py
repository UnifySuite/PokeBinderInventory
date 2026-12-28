"""Paquete modularizado de la vista de Inventario / Colección."""

from MyQtApp.ui.inventario.collections_mixin import InventarioCollectionsMixin
from MyQtApp.ui.inventario.view import GaleriaCartasInventario, _split_inv_card_key

__all__ = [
    "InventarioCollectionsMixin",
    "GaleriaCartasInventario",
    "_split_inv_card_key",
]
