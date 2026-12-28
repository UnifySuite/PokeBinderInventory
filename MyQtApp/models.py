"""Fachada de compatibilidad hacia atrás; los modelos ORM viven en MyQtApp.data.models."""

from MyQtApp.data.models import (
    Base,
    CartaPrecio,
    CartaVarianteImagen,
    Cartas,
    Categoria,
    Mazo,
    MazoCarta,
    UsuarioCarta,
    Usuarios,
    engine,
)

__all__ = [
    "engine",
    "Base",
    "Usuarios",
    "Cartas",
    "UsuarioCarta",
    "Categoria",
    "Mazo",
    "MazoCarta",
    "CartaPrecio",
    "CartaVarianteImagen",
]
