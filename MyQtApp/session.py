"""Fachada de compatibilidad hacia atrás; la implementación vive en MyQtApp.data.session."""

from MyQtApp.data.session import (
    Base,
    SQLITE_PRAGMAS,
    SessionLocal,
    apply_sqlite_pragmas,
    engine,
    ensure_performance_indexes,
    get_sqlite_connection,
)

__all__ = [
    "SQLITE_PRAGMAS",
    "apply_sqlite_pragmas",
    "get_sqlite_connection",
    "engine",
    "SessionLocal",
    "Base",
    "ensure_performance_indexes",
]
