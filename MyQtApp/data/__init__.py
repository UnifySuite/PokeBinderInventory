"""Capa Data: motor SQLite/SQLAlchemy, modelos ORM, evolución de esquema y repositorios."""

from MyQtApp.data.session import (
    Base,
    SQLITE_PRAGMAS,
    SessionLocal,
    apply_sqlite_pragmas,
    engine,
    ensure_performance_indexes,
    get_sqlite_connection,
)
from MyQtApp.data.models import (
    CartaPrecio,
    CartaVarianteImagen,
    Cartas,
    Categoria,
    Mazo,
    MazoCarta,
    UsuarioCarta,
    Usuarios,
)
from MyQtApp.data.schema import (
    ensure_db_schema_up_to_date,
    initialize_database,
)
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
    "SQLITE_PRAGMAS",
    "apply_sqlite_pragmas",
    "get_sqlite_connection",
    "engine",
    "SessionLocal",
    "Base",
    "ensure_performance_indexes",
    "Usuarios",
    "Cartas",
    "UsuarioCarta",
    "Categoria",
    "Mazo",
    "MazoCarta",
    "CartaPrecio",
    "CartaVarianteImagen",
    "ensure_db_schema_up_to_date",
    "initialize_database",
    "agregar_cartas_usuario",
    "obtener_categorias_usuario",
    "crear_categoria_usuario",
    "eliminar_categoria_usuario",
    "eliminar_cartas_usuario",
    "actualizar_cantidades_usuario",
    "obtener_cartas_usuario",
]
