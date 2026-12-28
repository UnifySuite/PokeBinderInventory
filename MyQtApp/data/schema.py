"""Inicialización de tablas, evolución de esquema SQLite y sincronización desde seed DB."""

from __future__ import annotations

import os

from MyQtApp.core.paths import DB_PATH, SEED_DB_PATH
from MyQtApp.data.models import Base
from MyQtApp.data.session import engine, ensure_performance_indexes, get_sqlite_connection


def ensure_db_schema_up_to_date(db_path: str = DB_PATH) -> None:
    """Asegura que columnas, índices y tablas auxiliares existan y sincroniza catálogo seed."""
    if not db_path or not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = get_sqlite_connection(db_path)
        cur = conn.cursor()

        cur.execute("PRAGMA table_info(usuario_carta)")
        cols = [row[1] for row in cur.fetchall()]
        if "variante" not in cols:
            cur.execute("ALTER TABLE usuario_carta ADD COLUMN variante VARCHAR DEFAULT 'Normal'")
        if "idioma" not in cols:
            cur.execute("ALTER TABLE usuario_carta ADD COLUMN idioma VARCHAR DEFAULT 'es'")
        if "categoria" not in cols:
            cur.execute("ALTER TABLE usuario_carta ADD COLUMN categoria VARCHAR")
        if "cantidad" not in cols:
            cur.execute("ALTER TABLE usuario_carta ADD COLUMN cantidad INTEGER NOT NULL DEFAULT 1")

        cur.execute("PRAGMA table_info(Cartas)")
        cols_cartas = [row[1] for row in cur.fetchall()]
        if "variantes_disponibles" not in cols_cartas:
            cur.execute("ALTER TABLE Cartas ADD COLUMN variantes_disponibles VARCHAR DEFAULT 'normal,reverse,holo'")
        if "generacion" not in cols_cartas:
            cur.execute("ALTER TABLE Cartas ADD COLUMN generacion VARCHAR")
        if "pokedex_id" not in cols_cartas:
            cur.execute("ALTER TABLE Cartas ADD COLUMN pokedex_id INTEGER")
        if "tag" not in cols_cartas:
            cur.execute("ALTER TABLE Cartas ADD COLUMN tag VARCHAR DEFAULT 'Desconocido'")
        if "image_url" not in cols_cartas:
            cur.execute("ALTER TABLE Cartas ADD COLUMN image_url VARCHAR")

        cur.execute("CREATE INDEX IF NOT EXISTS idx_cartas_generacion ON Cartas(generacion)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_cartas_pokedex_id ON Cartas(pokedex_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_cartas_tag ON Cartas(tag)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_cartas_set_id ON Cartas(set_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_cartas_id_api_idioma ON Cartas(id_api, idioma)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_cartas_idioma_nombre ON Cartas(idioma, nombre)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_cartas_idioma_set_num ON Cartas(idioma, set_id, number)")
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_usuario_carta_user_card_lang_var "
            "ON usuario_carta(usuario_nombre, carta_id, idioma, variante)"
        )

        cur.execute("""
            CREATE TABLE IF NOT EXISTS carta_precios (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                carta_id VARCHAR NOT NULL,
                fuente VARCHAR NOT NULL,
                moneda VARCHAR NOT NULL DEFAULT 'USD',
                precio_usd FLOAT NOT NULL DEFAULT 0.0,
                precio_original FLOAT NOT NULL DEFAULT 0.0,
                precio_low FLOAT,
                precio_mid FLOAT,
                precio_high FLOAT,
                variante VARCHAR DEFAULT 'market',
                actualizado_en VARCHAR,
                UNIQUE (carta_id, fuente)
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS ix_carta_precios_carta_id ON carta_precios (carta_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_carta_precios_carta_fuente ON carta_precios (carta_id, fuente)")

        cur.execute("""
            CREATE TABLE IF NOT EXISTS carta_variante_imagenes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                id_api VARCHAR NOT NULL,
                idioma VARCHAR NOT NULL DEFAULT 'en',
                variante VARCHAR NOT NULL,
                image_url VARCHAR NOT NULL,
                UNIQUE (id_api, idioma, variante)
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS ix_carta_var_img_lookup ON carta_variante_imagenes (id_api, idioma)")

        conn.commit()
        conn.close()
        conn = None

        from MyQtApp.app.card_data_migration import normalize_cards_database, sync_catalog_from_seed_db

        sync_catalog_from_seed_db(SEED_DB_PATH, db_path)
        normalize_cards_database(db_path)

        from MyQtApp.app.pokemon_generations import populate_generations_in_db

        populate_generations_in_db(db_path, force=False)
    except Exception as e:
        print(f"Error asegurando esquema DB: {e}")
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def initialize_database() -> None:
    """Crea tablas ORM con autorrecuperación ante daño previo y aplica migraciones de esquema."""
    try:
        Base.metadata.create_all(bind=engine)
    except Exception as db_err:
        print(f"⚠️ Error al inicializar BD ({db_err}); intentando autorrecuperación desde respaldo...")
        try:
            engine.dispose()
        except Exception:
            pass
        from MyQtApp.app.backup import ensure_database_integrity_or_recover

        ensure_database_integrity_or_recover()
        Base.metadata.create_all(bind=engine)
    ensure_performance_indexes(engine)
    ensure_db_schema_up_to_date(DB_PATH)
