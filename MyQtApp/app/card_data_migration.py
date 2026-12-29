"""Migración y normalización transaccional de metadatos de cartas en SQLite (Tareas #71, #72)."""

from __future__ import annotations

import os
import sqlite3
import time
from typing import Any

CARD_DATA_MIGRATION_VERSION = 77

VALID_STAGES = ("Basic", "Stage 1", "Stage 2", "Baby", "Restored", "Ninguno")

VALID_TAGS = (
    "Tera",
    "Ancient",
    "Future",
    "Rapid Strike",
    "Single Strike",
    "Fusion Strike",
    "Ultra Beast",
    "Team Plasma",
    "TAG TEAM",
    "SP",
    "Star",
    "Prime",
)

STAGE_TRAINER_SUBTYPES = (
    "Supporter",
    "Item",
    "Pokémon Tool",
    "Pokémon Tool F",
    "Stadium",
    "Technical Machine",
    "Rocket's Secret Machine",
    "Goldenrod Game Corner",
)

STAGE_MECHANICS_SUBTYPES = (
    "VMAX",
    "VSTAR",
    "MEGA",
    "Level-Up",
    "BREAK",
    "V-UNION",
    "LEGEND",
    "Single Strike",
    "Rapid Strike",
    "Fusion Strike",
)

TRAINER_RULE_BOX_VALUES = (
    "ex",
    "GX",
    "Ultra Beast",
    "Single Strike",
    "Rapid Strike",
    "Future",
    "Ancient",
    "Team Plasma",
    "Tera",
    "Fusion Strike",
    "ACE SPEC",
)

ESPECIAL_TRAINER_VALUES = (
    "Supporter",
    "Item",
    "Pokémon Tool",
    "Special",
)


def _needs_migration(cur: sqlite3.Cursor, current_version: int) -> bool:
    """Verifica instantáneamente si la base de datos requiere normalización."""
    if current_version < CARD_DATA_MIGRATION_VERSION:
        return True
    cols = {row[1] for row in cur.execute("PRAGMA table_info(Cartas)").fetchall()}
    if "tag" not in cols:
        return True
    return False


def normalize_cards_database(db_path: str, force: bool = False) -> dict[str, Any]:
    """
    Corrige y normaliza las columnas `stage`, `trainer`, `especial_type`, `type`, `rarity` y `edition`
    de la tabla `Cartas`, y propaga metadatos desde `idioma='en'` al resto de idiomas por `id_api`.

    Es idempotente y se ejecuta en una única transacción SQL rápida (< 2 segundos).
    """
    t0 = time.perf_counter()
    result: dict[str, Any] = {
        "db_path": db_path,
        "exists": bool(db_path and os.path.exists(db_path)),
        "applied": False,
        "user_version": 0,
        "updates": {},
        "total_updates": 0,
        "elapsed_ms": 0.0,
    }

    if not result["exists"]:
        return result

    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()

        table_exists = cur.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='Cartas'"
        ).fetchone()
        if not table_exists:
            return result

        current_version = int(cur.execute("PRAGMA user_version").fetchone()[0] or 0)
        result["user_version"] = current_version

        if not force and not _needs_migration(cur, current_version):
            result["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
            return result

        updates: dict[str, int] = {}

        # 0. Asegurar columna `tag`, `image_url`, índice y valor por defecto 'Desconocido'
        cols = {row[1] for row in cur.execute("PRAGMA table_info(Cartas)").fetchall()}
        if "tag" not in cols:
            cur.execute("ALTER TABLE Cartas ADD COLUMN tag VARCHAR DEFAULT 'Desconocido'")
        if "image_url" not in cols:
            cur.execute("ALTER TABLE Cartas ADD COLUMN image_url VARCHAR")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_cartas_tag ON Cartas(tag)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_cartas_id_api_idioma ON Cartas(id_api, idioma)")

        cur.execute(
            """
            UPDATE Cartas
            SET tag = 'Desconocido'
            WHERE tag IS NULL OR TRIM(tag) = '' OR tag IN ('Ninguno', 'Normal')
            """
        )
        updates["tag_initialized"] = max(0, cur.rowcount)

        # 1. En `trainer`: mover valores que son Rule Box / Especial a `especial_type`
        #    (si `especial_type` está en 'Normal' / None / 'Ninguno') y normalizar 'Desconocido' / None -> 'Ninguno'.
        cur.execute(
            """
            UPDATE Cartas
            SET especial_type = CASE
                    WHEN especial_type IS NULL OR TRIM(especial_type) = '' OR especial_type IN ('Normal', 'Ninguno')
                    THEN trainer
                    ELSE especial_type
                END,
                trainer = 'Ninguno'
            WHERE trainer IN (
                'ex', 'GX', 'Ultra Beast', 'Single Strike', 'Rapid Strike',
                'Future', 'Ancient', 'Team Plasma', 'Tera', 'Fusion Strike', 'ACE SPEC'
            )
            """
        )
        updates["trainer_rulebox_to_especial"] = max(0, cur.rowcount)

        cur.execute(
            """
            UPDATE Cartas
            SET trainer = 'Ninguno'
            WHERE trainer IS NULL OR TRIM(trainer) = '' OR trainer = 'Desconocido'
            """
        )
        updates["trainer_unknown_to_ninguno"] = max(0, cur.rowcount)

        # 2. En `stage`: mover subtipos de Entrenador a `trainer` (con normalización) y poner stage = 'Ninguno'.
        cur.execute(
            """
            UPDATE Cartas
            SET trainer = CASE stage
                    WHEN 'Pokémon Tool F' THEN 'Pokémon Tool'
                    WHEN 'Rocket''s Secret Machine' THEN 'Technical Machine'
                    WHEN 'Goldenrod Game Corner' THEN 'Stadium'
                    ELSE stage
                END,
                stage = 'Ninguno'
            WHERE stage IN (
                'Supporter', 'Item', 'Pokémon Tool', 'Pokémon Tool F',
                'Stadium', 'Technical Machine', 'Rocket''s Secret Machine', 'Goldenrod Game Corner'
            )
            """
        )
        updates["stage_trainer_to_trainer"] = max(0, cur.rowcount)

        # 3. En `especial_type`: mover subtipos de Entrenador ('Supporter', 'Item', 'Pokémon Tool', 'Special')
        #    a `trainer` (salvo 'Special' que queda con su trainer y pasa a 'Normal') y poner especial_type = 'Normal'.
        cur.execute(
            """
            UPDATE Cartas
            SET trainer = CASE
                    WHEN especial_type = 'Special' THEN trainer
                    WHEN trainer = 'Pokémon Tool' AND especial_type = 'Item' THEN trainer
                    ELSE especial_type
                END,
                especial_type = 'Normal'
            WHERE especial_type IN ('Supporter', 'Item', 'Pokémon Tool', 'Special')
            """
        )
        updates["especial_trainer_to_trainer"] = max(0, cur.rowcount)

        cur.execute(
            """
            UPDATE Cartas
            SET especial_type = 'Normal'
            WHERE especial_type IS NULL OR TRIM(especial_type) = '' OR especial_type = 'Ninguno'
            """
        )
        updates["especial_null_to_normal"] = max(0, cur.rowcount)

        # 4. En `stage`: mover mecánicas / Rule Box a `especial_type`
        #    (si `especial_type` es 'Normal', 'Ninguno', None o 'V') y poner stage = 'Ninguno'.
        cur.execute(
            """
            UPDATE Cartas
            SET especial_type = CASE
                    WHEN especial_type IS NULL OR TRIM(especial_type) = '' OR especial_type IN ('Normal', 'Ninguno', 'V')
                    THEN stage
                    ELSE especial_type
                END,
                stage = 'Ninguno'
            WHERE stage IN (
                'VMAX', 'VSTAR', 'MEGA', 'Level-Up', 'BREAK', 'V-UNION',
                'LEGEND', 'Single Strike', 'Rapid Strike', 'Fusion Strike'
            )
            """
        )
        updates["stage_mechanics_to_especial"] = max(0, cur.rowcount)

        # 5. En `stage`: subtipo de energía 'Special' y cualquier valor fuera de etapas válidas -> 'Ninguno'.
        cur.execute(
            """
            UPDATE Cartas
            SET stage = 'Ninguno'
            WHERE stage IS NULL
               OR stage NOT IN ('Basic', 'Stage 1', 'Stage 2', 'Baby', 'Restored', 'Ninguno')
            """
        )
        updates["stage_invalid_to_ninguno"] = max(0, cur.rowcount)

        # 5b. Extraer Tags desde `especial_type` y `edition`, restaurando Rule Box real en `especial_type` (v73)
        tag_placeholders = ",".join("?" for _ in VALID_TAGS)
        cur.execute(
            f"""
            UPDATE Cartas
            SET tag = CASE
                    WHEN edition IN ({tag_placeholders}) AND edition != especial_type
                    THEN especial_type || ', ' || edition
                    ELSE especial_type
                END,
                especial_type = CASE
                    WHEN nombre LIKE '% VMAX' OR nombre LIKE '% V-MAX' THEN 'VMAX'
                    WHEN nombre LIKE '% VSTAR' THEN 'VSTAR'
                    WHEN nombre LIKE '% V-UNION' THEN 'V-UNION'
                    WHEN nombre LIKE '%-GX' OR nombre LIKE '% GX' THEN 'GX'
                    WHEN SUBSTR(nombre, -3) IN ('-EX', ' EX') THEN 'EX'
                    WHEN SUBSTR(nombre, -3) IN ('-ex', ' ex') THEN 'ex'
                    WHEN SUBSTR(nombre, -2) = ' V' THEN 'V'
                    ELSE 'Normal'
                END
            WHERE especial_type IN ({tag_placeholders})
            """,
            VALID_TAGS + VALID_TAGS,
        )
        updates["tags_from_especial_type"] = max(0, cur.rowcount)

        cur.execute(
            f"""
            UPDATE Cartas
            SET tag = CASE
                    WHEN tag IS NULL OR TRIM(tag) = '' OR tag IN ('Desconocido', 'Ninguno', 'Normal')
                    THEN edition
                    WHEN instr(tag, edition) = 0
                    THEN tag || ', ' || edition
                    ELSE tag
                END
            WHERE edition IN ({tag_placeholders})
            """,
            VALID_TAGS,
        )
        updates["tags_from_edition"] = max(0, cur.rowcount)

        cur.execute(
            f"""
            UPDATE Cartas
            SET edition = 'Ninguno'
            WHERE edition IN ({tag_placeholders})
            """,
            VALID_TAGS,
        )
        updates["edition_tags_cleared"] = max(0, cur.rowcount)

        # 6. Por sufijo del nombre (`nombre`): asegurar VMAX, VSTAR y V-UNION en `especial_type`.
        cur.execute(
            """
            UPDATE Cartas
            SET especial_type = 'VMAX'
            WHERE (nombre LIKE '% VMAX' OR nombre LIKE '% V-MAX')
              AND (especial_type IS NULL OR especial_type != 'VMAX')
            """
        )
        vmax_by_name = max(0, cur.rowcount)

        cur.execute(
            """
            UPDATE Cartas
            SET especial_type = 'VSTAR'
            WHERE nombre LIKE '% VSTAR'
              AND (especial_type IS NULL OR especial_type != 'VSTAR')
            """
        )
        vstar_by_name = max(0, cur.rowcount)

        cur.execute(
            """
            UPDATE Cartas
            SET especial_type = 'V-UNION'
            WHERE nombre LIKE '% V-UNION'
              AND (especial_type IS NULL OR especial_type != 'V-UNION')
            """
        )
        vunion_by_name = max(0, cur.rowcount)
        updates["especial_by_name_suffix"] = vmax_by_name + vstar_by_name + vunion_by_name

        # 7. En `type`: normalizar 'Electric' -> 'Lightning', 'Dark' -> 'Darkness', 'Steel' -> 'Metal'.
        cur.execute(
            """
            UPDATE Cartas
            SET type = CASE type
                WHEN 'Electric' THEN 'Lightning'
                WHEN 'Dark' THEN 'Darkness'
                WHEN 'Steel' THEN 'Metal'
                ELSE type
            END
            WHERE type IN ('Electric', 'Dark', 'Steel')
            """
        )
        updates["type_normalized"] = max(0, cur.rowcount)

        # 8. Propagación multilingüe por `id_api` desde `idioma='en'` SOLO hacia idiomas occidentales
        #    (es/fr/pt) que comparten numeración de sets. Los sets asiáticos (ja/zh/zh-cn) tienen
        #    numeración distinta y no deben heredar metadatos por colisión de id_api.
        cur.execute("CREATE INDEX IF NOT EXISTS idx_cartas_id_api ON Cartas(id_api)")

        cur.execute(
            """
            UPDATE Cartas
            SET type = CASE
                    WHEN (Cartas.type IS NULL OR Cartas.type IN ('', 'Desconocido'))
                         AND en.type IS NOT NULL AND en.type NOT IN ('', 'Desconocido')
                    THEN en.type
                    ELSE Cartas.type
                END,
                rarity = CASE
                    WHEN (Cartas.rarity IS NULL OR Cartas.rarity IN ('', 'Desconocida', 'Desconocido'))
                         AND en.rarity IS NOT NULL AND en.rarity NOT IN ('', 'Desconocida', 'Desconocido')
                    THEN en.rarity
                    ELSE Cartas.rarity
                END,
                stage = CASE
                    WHEN (Cartas.stage IS NULL OR Cartas.stage IN ('', 'Ninguno', 'Desconocido'))
                         AND en.stage IS NOT NULL AND en.stage NOT IN ('', 'Ninguno', 'Desconocido')
                    THEN en.stage
                    ELSE Cartas.stage
                END,
                trainer = CASE
                    WHEN (Cartas.trainer IS NULL OR Cartas.trainer IN ('', 'Ninguno', 'Desconocido'))
                         AND en.trainer IS NOT NULL AND en.trainer NOT IN ('', 'Ninguno', 'Desconocido')
                    THEN en.trainer
                    ELSE Cartas.trainer
                END,
                especial_type = CASE
                    WHEN (Cartas.especial_type IS NULL OR Cartas.especial_type IN ('', 'Normal', 'Ninguno', 'Desconocido'))
                         AND en.especial_type IS NOT NULL AND en.especial_type NOT IN ('', 'Normal', 'Ninguno', 'Desconocido')
                    THEN en.especial_type
                    ELSE Cartas.especial_type
                END,
                edition = CASE
                    WHEN (Cartas.edition IS NULL OR Cartas.edition IN ('', 'Ninguno', 'Desconocido'))
                         AND en.edition IS NOT NULL AND en.edition NOT IN ('', 'Ninguno', 'Desconocido')
                    THEN en.edition
                    ELSE Cartas.edition
                END,
                tag = CASE
                    WHEN (Cartas.tag IS NULL OR TRIM(Cartas.tag) = '' OR Cartas.tag IN ('Desconocido', 'Ninguno', 'Normal'))
                         AND en.tag IS NOT NULL AND TRIM(en.tag) != '' AND en.tag NOT IN ('Desconocido', 'Ninguno', 'Normal')
                    THEN en.tag
                    ELSE Cartas.tag
                END
            FROM Cartas AS en
            WHERE en.id_api = Cartas.id_api
              AND en.idioma = 'en'
              AND Cartas.idioma IN ('es', 'fr', 'pt')
              AND (
                  ((Cartas.type IS NULL OR Cartas.type IN ('', 'Desconocido'))
                   AND en.type IS NOT NULL AND en.type NOT IN ('', 'Desconocido'))
                  OR ((Cartas.rarity IS NULL OR Cartas.rarity IN ('', 'Desconocida', 'Desconocido'))
                      AND en.rarity IS NOT NULL AND en.rarity NOT IN ('', 'Desconocida', 'Desconocido'))
                  OR ((Cartas.stage IS NULL OR Cartas.stage IN ('', 'Ninguno', 'Desconocido'))
                      AND en.stage IS NOT NULL AND en.stage NOT IN ('', 'Ninguno', 'Desconocido'))
                  OR ((Cartas.trainer IS NULL OR Cartas.trainer IN ('', 'Ninguno', 'Desconocido'))
                      AND en.trainer IS NOT NULL AND en.trainer NOT IN ('', 'Ninguno', 'Desconocido'))
                  OR ((Cartas.especial_type IS NULL OR Cartas.especial_type IN ('', 'Normal', 'Ninguno', 'Desconocido'))
                      AND en.especial_type IS NOT NULL AND en.especial_type NOT IN ('', 'Normal', 'Ninguno', 'Desconocido'))
                  OR ((Cartas.edition IS NULL OR Cartas.edition IN ('', 'Ninguno', 'Desconocido'))
                      AND en.edition IS NOT NULL AND en.edition NOT IN ('', 'Ninguno', 'Desconocido'))
                  OR ((Cartas.tag IS NULL OR TRIM(Cartas.tag) = '' OR Cartas.tag IN ('Desconocido', 'Ninguno', 'Normal'))
                      AND en.tag IS NOT NULL AND TRIM(en.tag) != '' AND en.tag NOT IN ('Desconocido', 'Ninguno', 'Normal'))
              )
            """
        )
        updates["multilingual_propagated"] = max(0, cur.rowcount)

        # 9. Limpiar stage / pokedex_id / generacion erróneos en cartas de Entrenador y Energía (v75)
        has_pokedex_col = "pokedex_id" in cols
        has_gen_col = "generacion" in cols
        if has_pokedex_col and has_gen_col:
            cur.execute(
                """
                UPDATE Cartas
                SET stage = 'Ninguno',
                    pokedex_id = NULL,
                    generacion = NULL
                WHERE (
                    (trainer IS NOT NULL AND TRIM(trainer) != '' AND trainer NOT IN ('Ninguno', 'Desconocido', 'Normal'))
                    OR nombre LIKE '%エネルギー%'
                    OR nombre LIKE '%能量%'
                    OR lower(nombre) LIKE '% energy'
                    OR lower(nombre) LIKE 'energía %'
                    OR lower(nombre) LIKE 'énergie %'
                )
                  AND (stage != 'Ninguno' OR pokedex_id IS NOT NULL OR generacion IS NOT NULL)
                """
            )
            updates["non_pokemon_cleared"] = max(0, cur.rowcount)

        new_version = max(current_version, CARD_DATA_MIGRATION_VERSION)
        cur.execute(f"PRAGMA user_version = {new_version}")
        conn.commit()

        result["applied"] = True
        result["user_version"] = new_version
        result["updates"] = updates
        result["total_updates"] = sum(updates.values())
        result["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
        return result
    finally:
        conn.close()


def sync_catalog_from_seed_db(seed_db_path: str, user_db_path: str) -> dict[str, Any]:
    """
    Fusiona de forma no destructiva las cartas nuevas, metadatos faltantes y URLs de imagen
    desde `seed_db_path` (catálogo empaquetado actualizado) hacia `user_db_path` (%LOCALAPPDATA%),
    sin modificar jamás Usuarios, colecciones (usuario_carta), categorías ni mazos.
    """
    t0 = time.perf_counter()
    res: dict[str, Any] = {
        "applied": False,
        "inserted": 0,
        "updated_meta": 0,
        "updated_images": 0,
        "elapsed_ms": 0.0,
    }
    if not seed_db_path or not user_db_path:
        return res
    if not os.path.exists(seed_db_path) or not os.path.exists(user_db_path):
        return res
    if os.path.abspath(seed_db_path) == os.path.abspath(user_db_path):
        return res

    conn = sqlite3.connect(user_db_path)
    try:
        cur = conn.cursor()
        has_cartas = cur.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='Cartas'"
        ).fetchone()
        if not has_cartas:
            return res

        # Asegurar columna image_url en destino
        dst_cols = {row[1] for row in cur.execute("PRAGMA table_info(Cartas)").fetchall()}
        if "image_url" not in dst_cols:
            cur.execute("ALTER TABLE Cartas ADD COLUMN image_url VARCHAR")
            dst_cols.add("image_url")
        if "tag" not in dst_cols:
            cur.execute("ALTER TABLE Cartas ADD COLUMN tag VARCHAR DEFAULT 'Desconocido'")
            dst_cols.add("tag")
        if "generacion" not in dst_cols:
            cur.execute("ALTER TABLE Cartas ADD COLUMN generacion VARCHAR")
            dst_cols.add("generacion")
        if "pokedex_id" not in dst_cols:
            cur.execute("ALTER TABLE Cartas ADD COLUMN pokedex_id INTEGER")
            dst_cols.add("pokedex_id")

        cur.execute("ATTACH DATABASE ? AS seed_db", (seed_db_path,))
        try:
            seed_has_cartas = cur.execute(
                "SELECT 1 FROM seed_db.sqlite_master WHERE type='table' AND name='Cartas'"
            ).fetchone()
            if not seed_has_cartas:
                return res

            seed_cols = {row[1] for row in cur.execute("PRAGMA seed_db.table_info(Cartas)").fetchall()}
            seed_cnt = int(cur.execute("SELECT COUNT(*) FROM seed_db.Cartas").fetchone()[0] or 0)
            dst_cnt = int(cur.execute("SELECT COUNT(*) FROM main.Cartas").fetchone()[0] or 0)
            seed_img_cnt = (
                int(cur.execute("SELECT COUNT(*) FROM seed_db.Cartas WHERE image_url IS NOT NULL AND image_url != ''").fetchone()[0] or 0)
                if "image_url" in seed_cols
                else 0
            )
            dst_img_cnt = int(cur.execute("SELECT COUNT(*) FROM main.Cartas WHERE image_url IS NOT NULL AND image_url != ''").fetchone()[0] or 0)
            seed_tcgdex_cnt = int(cur.execute("SELECT COUNT(*) FROM seed_db.Cartas WHERE set_name = 'TCGDex'").fetchone()[0] or 0)
            dst_tcgdex_cnt = int(cur.execute("SELECT COUNT(*) FROM main.Cartas WHERE set_name = 'TCGDex'").fetchone()[0] or 0)

            # Asegurar tabla de imágenes por variante en destino y comparar conteo
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS carta_variante_imagenes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    id_api VARCHAR NOT NULL,
                    idioma VARCHAR NOT NULL DEFAULT 'en',
                    variante VARCHAR NOT NULL,
                    image_url VARCHAR NOT NULL,
                    UNIQUE (id_api, idioma, variante)
                )
                """
            )
            seed_has_var_tbl = bool(
                cur.execute(
                    "SELECT 1 FROM seed_db.sqlite_master WHERE type='table' AND name='carta_variante_imagenes'"
                ).fetchone()
            )
            seed_var_cnt = (
                int(cur.execute("SELECT COUNT(*) FROM seed_db.carta_variante_imagenes").fetchone()[0] or 0)
                if seed_has_var_tbl
                else 0
            )
            dst_var_cnt = int(cur.execute("SELECT COUNT(*) FROM main.carta_variante_imagenes").fetchone()[0] or 0)

            seed_legacy_vars = (
                int(cur.execute("SELECT COUNT(*) FROM seed_db.Cartas WHERE variantes_disponibles = 'normal,reverse,holo'").fetchone()[0] or 0)
                if "variantes_disponibles" in seed_cols
                else 0
            )
            dst_legacy_vars = (
                int(cur.execute("SELECT COUNT(*) FROM main.Cartas WHERE variantes_disponibles = 'normal,reverse,holo'").fetchone()[0] or 0)
                if "variantes_disponibles" in dst_cols
                else 0
            )

            seed_user_ver = int(cur.execute("PRAGMA seed_db.user_version").fetchone()[0] or 0)
            dst_user_ver = int(cur.execute("PRAGMA main.user_version").fetchone()[0] or 0)

            # Salida rápida (< 5 ms) si el catálogo de usuario ya está sincronizado con la misma versión
            if (
                seed_user_ver <= dst_user_ver
                and seed_cnt == dst_cnt
                and seed_img_cnt == dst_img_cnt
                and seed_tcgdex_cnt >= dst_tcgdex_cnt
                and seed_var_cnt == dst_var_cnt
                and dst_legacy_vars <= seed_legacy_vars
            ):
                res["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
                return res

            if seed_has_var_tbl:
                cur.execute("DELETE FROM main.carta_variante_imagenes")
                if seed_var_cnt > 0:
                    cur.execute(
                        """
                        INSERT OR REPLACE INTO main.carta_variante_imagenes (id_api, idioma, variante, image_url)
                        SELECT id_api, idioma, variante, image_url FROM seed_db.carta_variante_imagenes
                        """
                    )
                    res["inserted_variants"] = max(0, cur.rowcount)

            # Purgar filas obsoletas/duplicadas eliminadas del catálogo semilla que NO estén en colecciones ni mazos
            has_uc_tbl = bool(
                cur.execute("SELECT 1 FROM main.sqlite_master WHERE type='table' AND name='usuario_carta'").fetchone()
            )
            has_mc_tbl = bool(
                cur.execute("SELECT 1 FROM main.sqlite_master WHERE type='table' AND name='MazoCarta'").fetchone()
            )
            guard_clauses = []
            if has_uc_tbl:
                guard_clauses.append(
                    "NOT EXISTS (SELECT 1 FROM main.usuario_carta AS uc "
                    "WHERE uc.carta_id = main.Cartas.id_api "
                    "AND COALESCE(uc.idioma, 'es') = COALESCE(main.Cartas.idioma, 'es'))"
                )
            if has_mc_tbl:
                guard_clauses.append(
                    "NOT EXISTS (SELECT 1 FROM main.MazoCarta AS mc "
                    "WHERE mc.id_api = main.Cartas.id_api "
                    "AND COALESCE(mc.idioma, 'es') = COALESCE(main.Cartas.idioma, 'es'))"
                )
            guard_sql = (" AND " + " AND ".join(guard_clauses)) if guard_clauses else ""
            cur.execute(
                f"""
                DELETE FROM main.Cartas
                WHERE NOT EXISTS (
                    SELECT 1 FROM seed_db.Cartas AS s
                    WHERE s.id_api = main.Cartas.id_api
                      AND COALESCE(s.idioma, 'es') = COALESCE(main.Cartas.idioma, 'es')
                ){guard_sql}
                """
            )
            res["deleted_obsolete"] = max(0, cur.rowcount)

            common_cols = [
                c for c in (
                    "id_api", "idioma", "nombre", "type", "price", "rarity", "number",
                    "set_id", "set_name", "stage", "especial_type", "trainer", "edition",
                    "tag", "variantes_disponibles", "generacion", "pokedex_id", "image_url",
                )
                if c in dst_cols and c in seed_cols
            ]
            cols_sql = ", ".join(common_cols)
            cur.execute(
                f"INSERT OR IGNORE INTO main.Cartas ({cols_sql}) SELECT {cols_sql} FROM seed_db.Cartas"
            )
            res["inserted"] = max(0, cur.rowcount)

            # Enriquecer / sincronizar image_url desde seed_db cuando haya cambiado o haya sido depurada
            if "image_url" in seed_cols:
                cur.execute(
                    """
                    UPDATE main.Cartas
                    SET image_url = s.image_url
                    FROM seed_db.Cartas AS s
                    WHERE s.id_api = main.Cartas.id_api
                      AND COALESCE(s.idioma, 'es') = COALESCE(main.Cartas.idioma, 'es')
                      AND COALESCE(main.Cartas.image_url, '') != COALESCE(s.image_url, '')
                    """
                )
                res["updated_images"] = max(0, cur.rowcount)

            # Enriquecer y sincronizar metadatos corregidos desde seed_db
            cur.execute(
                """
                UPDATE main.Cartas
                SET nombre = CASE
                        WHEN s.nombre IS NOT NULL AND s.nombre != ''
                        THEN s.nombre ELSE main.Cartas.nombre END,
                    set_id = CASE
                        WHEN s.set_id IS NOT NULL AND s.set_id != ''
                        THEN s.set_id ELSE main.Cartas.set_id END,
                    set_name = CASE
                        WHEN (main.Cartas.set_name IS NULL OR main.Cartas.set_name IN ('', 'N/A', 'TCGDex'))
                             AND s.set_name IS NOT NULL AND s.set_name NOT IN ('', 'N/A', 'TCGDex')
                        THEN s.set_name ELSE main.Cartas.set_name END,
                    type = CASE
                        WHEN (main.Cartas.type IS NULL OR main.Cartas.type IN ('', 'Desconocido'))
                             AND s.type IS NOT NULL AND s.type NOT IN ('', 'Desconocido')
                        THEN s.type ELSE main.Cartas.type END,
                    rarity = CASE
                        WHEN (main.Cartas.rarity IS NULL OR main.Cartas.rarity IN ('', 'Desconocida', 'Desconocido'))
                             AND s.rarity IS NOT NULL AND s.rarity NOT IN ('', 'Desconocida', 'Desconocido')
                        THEN s.rarity ELSE main.Cartas.rarity END,
                    stage = CASE
                        WHEN s.stage = 'Ninguno'
                             AND s.pokedex_id IS NULL
                             AND (main.Cartas.pokedex_id IS NOT NULL OR main.Cartas.stage != 'Ninguno')
                        THEN 'Ninguno'
                        WHEN (main.Cartas.stage IS NULL OR main.Cartas.stage IN ('', 'Ninguno', 'Desconocido'))
                             AND s.stage IS NOT NULL AND s.stage NOT IN ('', 'Ninguno', 'Desconocido')
                        THEN s.stage ELSE main.Cartas.stage END,
                    especial_type = CASE
                        WHEN (main.Cartas.especial_type IS NULL OR main.Cartas.especial_type IN ('', 'Normal', 'Ninguno'))
                             AND s.especial_type IS NOT NULL AND s.especial_type NOT IN ('', 'Normal', 'Ninguno')
                        THEN s.especial_type ELSE main.Cartas.especial_type END,
                    trainer = CASE
                        WHEN s.trainer IS NOT NULL AND s.trainer != ''
                        THEN s.trainer ELSE main.Cartas.trainer END,
                    generacion = s.generacion,
                    pokedex_id = s.pokedex_id,
                    variantes_disponibles = CASE
                        WHEN s.variantes_disponibles IS NOT NULL AND s.variantes_disponibles != ''
                        THEN s.variantes_disponibles
                        ELSE main.Cartas.variantes_disponibles
                    END
                FROM seed_db.Cartas AS s
                WHERE s.id_api = main.Cartas.id_api
                  AND COALESCE(s.idioma, 'es') = COALESCE(main.Cartas.idioma, 'es')
                  AND (
                      COALESCE(main.Cartas.nombre, '') != COALESCE(s.nombre, '')
                      OR COALESCE(main.Cartas.set_id, '') != COALESCE(s.set_id, '')
                      OR ((main.Cartas.set_name IS NULL OR main.Cartas.set_name IN ('', 'N/A', 'TCGDex'))
                          AND s.set_name IS NOT NULL AND s.set_name NOT IN ('', 'N/A', 'TCGDex'))
                      OR ((main.Cartas.type IS NULL OR main.Cartas.type IN ('', 'Desconocido'))
                          AND s.type IS NOT NULL AND s.type NOT IN ('', 'Desconocido'))
                      OR ((main.Cartas.rarity IS NULL OR main.Cartas.rarity IN ('', 'Desconocida', 'Desconocido'))
                          AND s.rarity IS NOT NULL AND s.rarity NOT IN ('', 'Desconocida', 'Desconocido'))
                      OR COALESCE(main.Cartas.trainer, '') != COALESCE(s.trainer, '')
                      OR COALESCE(main.Cartas.pokedex_id, -1) != COALESCE(s.pokedex_id, -1)
                      OR COALESCE(main.Cartas.generacion, '') != COALESCE(s.generacion, '')
                      OR COALESCE(main.Cartas.variantes_disponibles, '') != COALESCE(s.variantes_disponibles, '')
                  )
                """
            )
            res["updated_meta"] = max(0, cur.rowcount)

            conn.commit()
            res["applied"] = True
        finally:
            try:
                cur.execute("DETACH DATABASE seed_db")
            except Exception:
                pass

        res["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
        return res
    except Exception as e:
        print(f"Error fusionando catálogo desde semilla: {e}")
        return res
    finally:
        conn.close()
