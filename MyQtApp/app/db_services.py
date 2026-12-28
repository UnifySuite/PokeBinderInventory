"""Fachada de compatibilidad hacia atrás; la implementación vive en MyQtApp.data.repositories."""

from MyQtApp.data.repositories import (
    actualizar_cantidades_usuario,
    agregar_cartas_usuario,
    crear_categoria_usuario,
    eliminar_cartas_usuario,
    eliminar_categoria_usuario,
    obtener_cartas_usuario,
    obtener_categorias_usuario,
)

__all__ = [
    "agregar_cartas_usuario",
    "obtener_categorias_usuario",
    "crear_categoria_usuario",
    "eliminar_categoria_usuario",
    "eliminar_cartas_usuario",
    "actualizar_cantidades_usuario",
    "obtener_cartas_usuario",
]
