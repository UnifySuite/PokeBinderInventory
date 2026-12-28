"""Motor SQLAlchemy y utilidades optimizadas de conexión SQLite (WAL + busy_timeout + índices)."""

from __future__ import annotations

import sqlite3
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import declarative_base, sessionmaker

from MyQtApp.core.paths import DATABASE_URL, DB_PATH, ensure_user_data_initialized
from MyQtApp.app.backup import ensure_database_integrity_or_recover

ensure_user_data_initialized()
ensure_database_integrity_or_recover()
print(f"Usando base de datos en: {DB_PATH}")

SQLITE_PRAGMAS: tuple[str, ...] = (
    "PRAGMA journal_mode=WAL;",
    "PRAGMA synchronous=NORMAL;",
    "PRAGMA busy_timeout=5000;",
    "PRAGMA temp_store=MEMORY;",
    "PRAGMA cache_size=-64000;",
    "PRAGMA mmap_size=268435456;",
)


def apply_sqlite_pragmas(dbapi_connection, readonly: bool = False) -> None:
    """Aplica los PRAGMAs de rendimiento y concurrencia (WAL + busy_timeout) a una conexión SQLite."""
    cursor = dbapi_connection.cursor()
    try:
        for stmt in SQLITE_PRAGMAS:
            if readonly and "journal_mode" in stmt:
                continue
            try:
                cursor.execute(stmt)
            except Exception:
                pass
    finally:
        cursor.close()


def get_sqlite_connection(
    db_path: str = DB_PATH,
    readonly: bool = False,
    timeout: float = 15.0,
) -> sqlite3.Connection:
    """Abre una conexión directa `sqlite3` configurada con WAL, busy_timeout y caché en memoria."""
    if readonly:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=timeout)
    else:
        conn = sqlite3.connect(db_path, timeout=timeout)
    apply_sqlite_pragmas(conn, readonly=readonly)
    return conn


engine = create_engine(
    DATABASE_URL,
    echo=False,
    connect_args={"timeout": 15, "check_same_thread": False},
)


@event.listens_for(engine, "connect")
def _set_sqlite_pragmas(dbapi_connection, connection_record):
    apply_sqlite_pragmas(dbapi_connection, readonly=False)


def ensure_performance_indexes(target_engine=engine) -> None:
    """Crea índices simples y compuestos de rendimiento si no existen en las tablas principales."""
    index_statements = (
        "CREATE INDEX IF NOT EXISTS idx_cartas_id_api_idioma ON Cartas(id_api, idioma)",
        "CREATE INDEX IF NOT EXISTS idx_cartas_nombre ON Cartas(nombre)",
        "CREATE INDEX IF NOT EXISTS idx_cartas_type ON Cartas(type)",
        "CREATE INDEX IF NOT EXISTS idx_cartas_rarity ON Cartas(rarity)",
        "CREATE INDEX IF NOT EXISTS idx_cartas_idioma ON Cartas(idioma)",
        "CREATE INDEX IF NOT EXISTS idx_cartas_set_id ON Cartas(set_id)",
        "CREATE INDEX IF NOT EXISTS idx_cartas_idioma_nombre ON Cartas(idioma, nombre)",
        "CREATE INDEX IF NOT EXISTS idx_cartas_idioma_set_num ON Cartas(idioma, set_id, number)",
        "CREATE INDEX IF NOT EXISTS idx_usuario_carta_user_card_lang ON usuario_carta(usuario_nombre, carta_id, idioma)",
        "CREATE INDEX IF NOT EXISTS idx_usuario_carta_user_card_lang_var ON usuario_carta(usuario_nombre, carta_id, idioma, variante)",
        "CREATE INDEX IF NOT EXISTS idx_usuario_carta_user_cat ON usuario_carta(usuario_nombre, categoria)",
        "CREATE INDEX IF NOT EXISTS idx_mazocarta_mazo_id ON MazoCarta(mazo_id)",
        "CREATE INDEX IF NOT EXISTS idx_carta_precios_carta_fuente ON carta_precios(carta_id, fuente)",
    )
    try:
        with target_engine.begin() as conn:
            for stmt in index_statements:
                try:
                    conn.execute(text(stmt))
                except Exception:
                    pass
    except Exception:
        pass


ensure_performance_indexes(engine)

SessionLocal = sessionmaker(bind=engine)
Base = declarative_base()
