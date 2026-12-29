"""
Sincronización integral multi-API del catálogo de cartas y URLs de imágenes de PokeBinder.

Combina 5 APIs / fuentes públicas sin requerir claves privadas:
  1. GitHub PokemonTCG/pokemon-tcg-data (177 sets oficiales EN, 20.7k+ cartas, PokémonTCG + Scrydex URLs)
  2. TCGdex API v2 (6 idiomas: en, es, fr, pt, ja, zh-tw — cartas, nombres de sets reales e imágenes)
  3. Limitless TCG CDN (imágenes nativas ES/FR/PT/EN/JA/Pocket + backfill de sets oficiales faltantes en ES/FR/PT)
  4. TCGCSV / TCGplayer API (Cat 3 EN promos/McDonald's/Trainer Kits/especiales + Cat 85 JP catálogo japonés completo)
  5. Scrydex CDN + Pokémon TCG CDN (resolución de URLs de imagen con mapeo completo de sets y filtro anti-placeholder)

Uso:
  python scripts/sync_full_catalog.py
  python scripts/sync_full_catalog.py --only-seed
  python scripts/sync_full_catalog.py --skip-tcgcsv-jp
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import sqlite3
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

import requests

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from MyQtApp.config import (
    BACKUPS_DIR,
    DB_PATH,
    SEED_DB_PATH,
    TCGDEX_LANG_MAP,
    normalize_lang_code,
)
from MyQtApp.app.card_data_migration import (
    normalize_cards_database,
    sync_catalog_from_seed_db,
)
from MyQtApp.app.getImgs import (
    SET_TO_LIMITLESS_CODE,
    TCGDEX_TO_PTCG_SET_MAP,
    _KNOWN_PLACEHOLDER_MD5S,
    _POCKET_SET_RE,
    _build_limitless_urls,
    _build_scrydex_urls,
    tcgdex_to_pokemontcg_id,
)
from MyQtApp.app.pokemon_generations import populate_generations_in_db

HEADERS = {
    "User-Agent": "PokeBinder/2.4 (https://github.com/UnifySuite/PokeBinderInventory)"
}

_SEALED_KEYWORDS = (
    "booster box",
    "booster pack",
    "booster bundle",
    "elite trainer box",
    "etb",
    "case of",
    "display box",
    "blister",
    "collection box",
    "premium collection",
    "tin ",
    " tin",
    "mini tin",
    "deck box",
    "sleeves",
    "playmat",
    "binder",
    "portfolio",
    "code card",
    "coin ",
    "dice ",
    "acrylic",
    "sticker",
    "theme deck",
    "battle deck",
    "starter deck",
    "build & battle",
    "prerelease kit",
    "gift box",
    "special set",
    "file set",
    "card file",
    "jumbo",
    "oversized",
    "box topper",
    "sealed",
    "pack art",
    "art set",
    "empty ",
)

# Sets oficiales en español que faltan (o están incompletos) en TCGdex ES pero existen en ES/internacional
ES_PRIORITY_BACKFILL_SETS = (
    "sma",      # Hidden Fates Shiny Vault (Sylveon-GX SV76!)
    "sm115",    # Hidden Fates
    "xyp",      # XY Black Star Promos (Sylveon XY04!)
    "xy0",      # Kalos Starter Set
    "dc1",      # Double Crisis
    "col1",     # Call of Legends
    "hgss3",    # Undaunted
    "hgss4",    # Triumphant
    "g1",       # Generations (incompleto en TCGdex ES: 86 vs 117)
    "mep",      # Mega Evolution Promos (incompleto en TCGdex ES)
    "svp",      # Scarlet & Violet Promos (incompleto en TCGdex ES)
    "swshp",    # SWSH Promos (incompleto en TCGdex ES)
    "smp",      # SM Promos (incompleto en TCGdex ES)
    "me55c",    # 30th Celebration: Classic Collection
    "A3a",      # Pocket: Extradimensional Crisis
    "A3b",      # Pocket: Eevee Grove (5 Sylveons!)
    "A4",       # Pocket: Wisdom of Sea and Sky
    "B1",       # Pocket: Mega Rising
    "B2",       # Pocket: B2 (Sylveon ex!)
)

# Grupos especiales de TCGCSV EN (cat 3) que complementan pokemon-tcg-data y TCGdex
TCGCSV_EN_TARGET_GROUPS = {
    24451: ("mep", "Mega Evolution Black Star Promos"),
    22872: ("svp", "Scarlet & Violet Black Star Promos"),
    2545: ("swshp", "SWSH Black Star Promos"),
    1861: ("smp", "SM Black Star Promos"),
    1451: ("xyp", "XY Black Star Promos"),
    23306: ("mcd23", "McDonald's Collection 2023"),
    24163: ("mcd24", "McDonald's Collection 2024"),
    24938: ("mcd26", "McDonald's Collection 2026"),
    24955: ("me7", "Flowing Fists"),
    1532: ("tk-xy-sy", "XY Trainer Kit: Sylveon & Noivern"),
    1533: ("tk-xy-b", "XY Trainer Kit: Bisharp & Wigglytuff"),
    1536: ("tk-xy-latia", "XY Trainer Kit: Latias & Latios"),
    1796: ("tk-xy-p", "XY Trainer Kit: Pikachu Libre & Suicune"),
    2069: ("tk-sm-l", "SM Trainer Kit: Lycanroc & Alolan Raichu"),
    2208: ("tk-sm-s", "SM Trainer Kit: Alolan Sandslash & Alolan Ninetales"),
    23561: ("ttbb24", "Trick or Trade 2024"),
    23266: ("ttbb23", "Trick or Trade 2023"),
    3179: ("ttbb22", "Trick or Trade 2022"),
    1938: ("altp", "Alternate Art Promos"),
    1840: ("deckex", "Deck Exclusives"),
    22880: ("pps", "Prize Pack Series Cards"),
}


def _session_get(url: str, timeout: int = 18) -> requests.Response | None:
    for attempt in range(3):
        try:
            r = requests.get(url, headers=HEADERS, timeout=timeout)
            if r.status_code == 200:
                return r
            if r.status_code in (404, 403, 401):
                return r
        except Exception:
            pass
        time.sleep(0.4 * (attempt + 1))
    return None


def _clean_num(num: str | None) -> str:
    if not num:
        return ""
    s = str(num).strip()
    if "/" in s:
        s = s.split("/", 1)[0].strip()
    s = s.lstrip("#")
    if s.isdigit():
        return s.lstrip("0") or "0"
    return s


def _parse_ptcg_subtypes(subtypes: list[str] | None, supertype: str | None) -> tuple[str, str, str, str]:
    """Extrae (stage, especial_type, trainer, tag) desde los subtipos de pokemon-tcg-data."""
    subs = [str(x).strip() for x in (subtypes or []) if x]
    stage = "Ninguno"
    especial = "Normal"
    trainer = "Ninguno"
    tags = []

    valid_stages = {"Basic", "Stage 1", "Stage 2", "Baby", "Restored"}
    trainer_subs = {
        "Supporter", "Item", "Pokémon Tool", "Stadium", "Technical Machine",
        "Pokémon Tool F", "Rocket's Secret Machine", "Goldenrod Game Corner",
    }
    rulebox_subs = {
        "ex", "EX", "GX", "V", "VMAX", "VSTAR", "V-UNION", "MEGA",
        "BREAK", "Level-Up", "LEGEND", "ACE SPEC", "Radiant", "Prism Star",
        "Restored",
    }
    tag_subs = {
        "Tera", "Ancient", "Future", "Rapid Strike", "Single Strike",
        "Fusion Strike", "Ultra Beast", "Team Plasma", "TAG TEAM", "SP", "Star", "Prime",
    }

    for st in subs:
        if st in valid_stages and stage == "Ninguno":
            stage = st
        elif st in trainer_subs and trainer == "Ninguno":
            trainer = "Pokémon Tool" if st == "Pokémon Tool F" else st
        elif st in tag_subs:
            if st not in tags:
                tags.append(st)
        elif st in rulebox_subs and especial == "Normal":
            especial = st

    if supertype == "Trainer" and trainer == "Ninguno" and subs:
        trainer = subs[0]

    tag_str = ", ".join(tags) if tags else "Desconocido"
    return stage, especial, trainer, tag_str


def _extract_ptcg_price(card: dict) -> float:
    tcg = (card.get("tcgplayer") or {}).get("prices") or {}
    for k in ("holofoil", "normal", "reverseHolofoil", "1stEditionHolofoil", "unlimitedHolofoil"):
        d = tcg.get(k)
        if isinstance(d, dict):
            val = d.get("market") or d.get("mid") or d.get("low")
            if val:
                try:
                    return round(float(val), 2)
                except Exception:
                    pass
    cm = (card.get("cardmarket") or {}).get("prices") or {}
    val = cm.get("averageSellPrice") or cm.get("trendPrice") or cm.get("lowPrice")
    if val:
        try:
            return round(float(val) * 1.08, 2)
        except Exception:
            pass
    return 0.0


def _ensure_schema(conn: sqlite3.Connection):
    cur = conn.cursor()
    cols = {r[1] for r in cur.execute("PRAGMA table_info(Cartas)").fetchall()}
    if "tag" not in cols:
        cur.execute("ALTER TABLE Cartas ADD COLUMN tag VARCHAR DEFAULT 'Desconocido'")
    if "variantes_disponibles" not in cols:
        cur.execute("ALTER TABLE Cartas ADD COLUMN variantes_disponibles VARCHAR DEFAULT 'normal,reverse,holo'")
    if "generacion" not in cols:
        cur.execute("ALTER TABLE Cartas ADD COLUMN generacion VARCHAR")
    if "pokedex_id" not in cols:
        cur.execute("ALTER TABLE Cartas ADD COLUMN pokedex_id INTEGER")
    if "image_url" not in cols:
        cur.execute("ALTER TABLE Cartas ADD COLUMN image_url VARCHAR")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_cartas_id_api ON Cartas(id_api)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_cartas_id_api_idioma ON Cartas(id_api, idioma)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_cartas_set_id ON Cartas(set_id)")
    conn.commit()


# ==============================================================================
# STAGE 1: GitHub PokemonTCG/pokemon-tcg-data (177 sets EN)
# ==============================================================================
def fetch_github_ptcg_data() -> tuple[dict[str, dict], dict[str, str], dict[str, list[dict]]]:
    """
    Descarga todos los sets y cartas de PokemonTCG/pokemon-tcg-data en paralelo.
    Retorna:
      - cards_by_id: {id_lower: normalized_card_dict}
      - set_names: {set_id_lower: set_name}
      - cards_by_set: {set_id_lower: [normalized_card_dict, ...]}
    """
    print("\n[Stage 1] Descargando catálogo completo de GitHub PokemonTCG/pokemon-tcg-data...")
    r = _session_get("https://raw.githubusercontent.com/PokemonTCG/pokemon-tcg-data/master/sets/en.json")
    if not r or r.status_code != 200:
        print("  ⚠️ No se pudo descargar sets/en.json de GitHub.")
        return {}, {}, {}

    sets_list = r.json()
    set_names = {str(s["id"]).lower(): s.get("name", s["id"]) for s in sets_list if s.get("id")}
    print(f"  Encontrados {len(sets_list)} sets en pokemon-tcg-data. Descargando JSONs...")

    def _fetch_set(s_obj):
        sid = s_obj["id"]
        resp = _session_get(
            f"https://raw.githubusercontent.com/PokemonTCG/pokemon-tcg-data/master/cards/en/{sid}.json",
            timeout=20,
        )
        if resp and resp.status_code == 200:
            return sid, s_obj.get("name", sid), resp.json()
        return sid, s_obj.get("name", sid), []

    cards_by_id: dict[str, dict] = {}
    cards_by_set: dict[str, list[dict]] = defaultdict(list)

    with ThreadPoolExecutor(max_workers=16) as ex:
        for sid, sname, raw_cards in ex.map(_fetch_set, sets_list):
            for c in raw_cards:
                cid = c.get("id")
                name = c.get("name")
                if not cid or not name:
                    continue
                types = c.get("types") or []
                ctype = types[0] if types else ("Desconocido" if c.get("supertype") == "Pokémon" else "Desconocido")
                stage, especial, trainer, tag = _parse_ptcg_subtypes(c.get("subtypes"), c.get("supertype"))
                dex_list = c.get("nationalPokedexNumbers") or []
                dex_id = int(dex_list[0]) if dex_list else None
                imgs = c.get("images") or {}
                img_url = imgs.get("small") or imgs.get("large") or None
                rec = {
                    "id_api": cid,
                    "nombre": name,
                    "type": ctype,
                    "price": _extract_ptcg_price(c),
                    "rarity": c.get("rarity") or "Desconocida",
                    "number": str(c.get("number") or "N/A"),
                    "set_id": sid,
                    "set_name": sname,
                    "stage": stage,
                    "especial_type": especial,
                    "trainer": trainer,
                    "edition": "Ninguno",
                    "tag": tag,
                    "pokedex_id": dex_id,
                    "image_url": img_url,
                }
                cards_by_id[cid.lower()] = rec
                cards_by_set[sid.lower()].append(rec)

    print(f"  [OK] Cargadas {len(cards_by_id):,} cartas oficiales desde pokemon-tcg-data.")
    return cards_by_id, set_names, dict(cards_by_set)


def apply_github_ptcg_to_db(conn: sqlite3.Connection, cards_by_id: dict[str, dict]):
    cur = conn.cursor()
    existing_en = {
        r[0].lower(): r[0]
        for r in cur.execute("SELECT id_api FROM Cartas WHERE idioma='en'").fetchall()
    }

    to_insert = []
    to_update = []
    for clow, rec in cards_by_id.items():
        if clow not in existing_en:
            to_insert.append((
                rec["id_api"], "en", rec["nombre"], rec["type"], rec["price"],
                rec["rarity"], rec["number"], rec["set_id"], rec["set_name"],
                rec["stage"], rec["especial_type"], rec["trainer"], rec["edition"],
                rec["tag"], "normal,reverse,holo", None, rec["pokedex_id"], rec["image_url"],
            ))
        else:
            to_update.append((
                rec["set_name"], rec["type"], rec["rarity"], rec["stage"],
                rec["especial_type"], rec["trainer"], rec["tag"], rec["pokedex_id"],
                rec["image_url"], existing_en[clow],
            ))

    if to_insert:
        cur.executemany(
            """
            INSERT OR IGNORE INTO Cartas (
                id_api, idioma, nombre, type, price, rarity, number, set_id, set_name,
                stage, especial_type, trainer, edition, tag, variantes_disponibles,
                generacion, pokedex_id, image_url
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            to_insert,
        )

    if to_update:
        cur.executemany(
            """
            UPDATE Cartas
            SET set_name = CASE WHEN set_name IS NULL OR set_name IN ('', 'N/A', 'TCGDex') THEN ? ELSE set_name END,
                type = CASE WHEN type IS NULL OR type IN ('', 'Desconocido') THEN ? ELSE type END,
                rarity = CASE WHEN rarity IS NULL OR rarity IN ('', 'Desconocida', 'Desconocido') THEN ? ELSE rarity END,
                stage = CASE WHEN stage IS NULL OR stage IN ('', 'Ninguno', 'Desconocido') THEN ? ELSE stage END,
                especial_type = CASE WHEN especial_type IS NULL OR especial_type IN ('', 'Normal', 'Ninguno') THEN ? ELSE especial_type END,
                trainer = CASE WHEN trainer IS NULL OR trainer IN ('', 'Ninguno', 'Desconocido') THEN ? ELSE trainer END,
                tag = CASE WHEN tag IS NULL OR tag IN ('', 'Desconocido', 'Ninguno', 'Normal') THEN ? ELSE tag END,
                pokedex_id = COALESCE(pokedex_id, ?),
                image_url = CASE WHEN image_url IS NULL OR image_url = '' THEN ? ELSE image_url END
            WHERE id_api = ? AND idioma = 'en'
            """,
            to_update,
        )

    conn.commit()
    print(f"  [DB] pokemon-tcg-data EN: +{len(to_insert):,} cartas insertadas, {len(to_update):,} enriquecidas.")


# ==============================================================================
# STAGE 2: TCGdex API v2 (6 idiomas: en, es, fr, pt, ja, zh)
# ==============================================================================
def sync_tcgdex_all_languages(
    conn: sqlite3.Connection,
    ptcg_by_id: dict[str, dict],
) -> dict[str, dict]:
    """
    Sincroniza los 6 idiomas desde TCGdex:
    - Obtiene nombres reales de sets (/sets) eliminando 'TCGDex'.
    - Inserta todas las cartas faltantes (sin crear duplicados nuevos en EN si ya existen bajo ID canónico).
    - Guarda URLs nativas de imagen ({image}/low.webp) y enriquece metadatos con ptcg_by_id.
    Retorna tcgdex_data[lang] = {'sets': {sid: name}, 'cards': [raw_item, ...], 'by_id': {id_lower: item}}.
    """
    print("\n[Stage 2] Sincronizando catálogo TCGdex v2 en los 6 idiomas...")
    cur = conn.cursor()
    tcgdex_data: dict[str, dict] = {}

    for lang in ("en", "es", "fr", "pt", "ja", "zh"):
        tlang = TCGDEX_LANG_MAP[lang]
        r_sets = _session_get(f"https://api.tcgdex.net/v2/{tlang}/sets", timeout=20)
        r_cards = _session_get(f"https://api.tcgdex.net/v2/{tlang}/cards", timeout=30)
        if not r_cards or r_cards.status_code != 200:
            print(f"  ⚠️ Error cargando TCGdex [{lang}]")
            continue

        sets_raw = r_sets.json() if (r_sets and r_sets.status_code == 200) else []
        set_map: dict[str, str] = {}
        for s in sets_raw:
            sid = s.get("id")
            sname = s.get("name")
            if sid and sname:
                set_map[sid] = sname
                set_map[sid.lower()] = sname

        cards_raw = r_cards.json()
        by_id = {}
        for item in cards_raw:
            cid = item.get("id")
            if cid:
                by_id[cid.lower()] = item
        tcgdex_data[lang] = {"sets": set_map, "cards": cards_raw, "by_id": by_id}

        existing_ids = {
            r[0].lower(): r[0]
            for r in cur.execute("SELECT id_api FROM Cartas WHERE idioma=?", (lang,)).fetchall()
        }

        to_insert = []
        to_update = []
        skipped_canon = 0

        for item in cards_raw:
            cid = item.get("id")
            name = item.get("name")
            local_id = str(item.get("localId") or "N/A")
            if not cid or not name:
                continue

            cid_low = cid.lower()
            # Inferir set_id correctamente (nota: en 'tk-xy-sy-15' el set es 'tk-xy-sy', en 'SV-P-070' es 'SV-P')
            if cid.startswith("tk-") and "-" in cid:
                set_id = cid.rsplit("-", 1)[0]
            elif cid.startswith(("SV-P-", "S-P-", "SM-P-", "XY-P-", "BW-P-", "M-P-", "P-A-", "P-B-", "P-C-")):
                set_id = cid.rsplit("-", 1)[0]
            elif "-" in cid:
                set_id = cid.split("-", 1)[0]
            else:
                set_id = "N/A"

            set_name = set_map.get(set_id) or set_map.get(set_id.lower()) or "TCGDex"
            raw_img = item.get("image")
            img_url = f"{raw_img}/low.webp" if raw_img else None

            # Buscar metadatos enriquecidos en pokemon-tcg-data (por id exacto o mapeado canónico)
            ptcg_canon = tcgdex_to_pokemontcg_id(cid).lower()
            meta = ptcg_by_id.get(cid_low) or ptcg_by_id.get(ptcg_canon)

            if meta and set_name == "TCGDex":
                set_name = meta["set_name"]

            if cid_low not in existing_ids:
                # En EN evitar insertar un duplicado si el equivalente canónico ya está (ej. 30th-071 vs me55-71)
                if lang == "en" and ptcg_canon in existing_ids and ptcg_canon != cid_low:
                    skipped_canon += 1
                    # Si el canónico no tiene image_url pero TCGdex sí, transferirle la imagen
                    if img_url:
                        to_update.append((set_name, img_url, existing_ids[ptcg_canon]))
                    continue

                to_insert.append((
                    cid,
                    lang,
                    name,
                    meta["type"] if meta else "Desconocido",
                    meta["price"] if meta else 0.0,
                    meta["rarity"] if meta else "Desconocida",
                    local_id,
                    set_id,
                    set_name,
                    meta["stage"] if meta else "Ninguno",
                    meta["especial_type"] if meta else "Normal",
                    meta["trainer"] if meta else "Ninguno",
                    "Ninguno",
                    meta["tag"] if meta else "Desconocido",
                    "normal,reverse,holo",
                    None,
                    meta["pokedex_id"] if meta else None,
                    img_url,
                ))
            else:
                to_update.append((set_name, img_url, existing_ids[cid_low]))

        if to_insert:
            cur.executemany(
                """
                INSERT OR IGNORE INTO Cartas (
                    id_api, idioma, nombre, type, price, rarity, number, set_id, set_name,
                    stage, especial_type, trainer, edition, tag, variantes_disponibles,
                    generacion, pokedex_id, image_url
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                to_insert,
            )

        if to_update:
            cur.executemany(
                """
                UPDATE Cartas
                SET set_name = CASE WHEN ? != 'TCGDex' AND (set_name IS NULL OR set_name IN ('', 'N/A', 'TCGDex')) THEN ? ELSE set_name END,
                    image_url = CASE WHEN ? IS NOT NULL AND ? != '' THEN ? ELSE image_url END
                WHERE id_api = ? AND idioma = ?
                """,
                [(sn, sn, iu, iu, iu, eid, lang) for (sn, iu, eid) in to_update],
            )

        # También corregir set_name en filas existentes de este idioma usando set_map directamente
        for sid, sname in set_map.items():
            if sid == sid.lower():
                continue
            cur.execute(
                "UPDATE Cartas SET set_name = ? WHERE idioma = ? AND set_id = ? AND (set_name IS NULL OR set_name IN ('', 'N/A', 'TCGDex'))",
                (sname, lang, sid),
            )
            cur.execute(
                "UPDATE Cartas SET set_name = ? WHERE idioma = ? AND lower(set_id) = ? AND (set_name IS NULL OR set_name IN ('', 'N/A', 'TCGDex'))",
                (sname, lang, sid.lower()),
            )

        conn.commit()
        print(
            f"  [{lang}] TCGdex: +{len(to_insert):,} insertadas, {len(to_update):,} actualizadas "
            f"(omitidas por canónico EN: {skipped_canon})"
        )

    return tcgdex_data


# ==============================================================================
# STAGE 3: Backfill de sets oficiales faltantes en ES / FR / PT (Limitless + EN)
# ==============================================================================
def backfill_spanish_and_intl_missing_sets(
    conn: sqlite3.Connection,
    ptcg_by_set: dict[str, list[dict]],
    tcgdex_data: dict[str, dict],
):
    """
    Backfill para sets oficiales que TCGdex ES/FR/PT omitió o dejó incompletos
    (como Hidden Fates Shiny Vault `sma` con Sylveon-GX SV76, `xyp` con Sylveon XY04,
    `g1` Generations, `mep`, `svp`, `swshp`, `smp`, `me55c`, y Pocket `A3b`/`B2`!).
    Asigna URLs nativas en español/francés/portugués de Limitless CDN cuando están disponibles.
    """
    print("\n[Stage 3] Backfill de sets oficiales faltantes en ES / FR / PT...")
    cur = conn.cursor()

    tcgdex_en_cards = tcgdex_data.get("en", {}).get("cards", [])
    tcgdex_en_sets = tcgdex_data.get("en", {}).get("sets", {})
    en_tcgdex_by_set: dict[str, list[dict]] = defaultdict(list)
    for item in tcgdex_en_cards:
        cid = item.get("id") or ""
        if not cid:
            continue
        sid = cid.rsplit("-", 1)[0] if cid.startswith(("tk-", "P-")) else (cid.split("-", 1)[0] if "-" in cid else "N/A")
        en_tcgdex_by_set[sid].append(item)

    # Mapeo de nombres al español para los sets clave
    es_set_name_override = {
        "sma": "Destinos Ocultos (Bóveda Variocolor)",
        "sm115": "Destinos Ocultos",
        "xyp": "Cartas Promo XY",
        "xy0": "Kit de Inicio de Kalos",
        "dc1": "Doble Crisis",
        "col1": "Llamada de las Leyendas",
        "hgss3": "HS—Intrépidos",
        "hgss4": "HS—Triunfadores",
        "g1": "Generaciones",
        "mep": "Cartas Promo Mega Evolution",
        "svp": "Cartas Promo Escarlata y Púrpura",
        "swshp": "Cartas Promo Espada y Escudo",
        "smp": "Cartas Promo Sol y Luna",
        "me55c": "Celebración 30.º Aniversario (Colección Clásica)",
        "A3a": "Crisis Extradimensional (TCG Pocket)",
        "A3b": "Arboleda de Eevee (TCG Pocket)",
        "A4": "Sabiduría del Mar y el Cielo (TCG Pocket)",
        "B1": "Mega Ascenso (TCG Pocket)",
        "B2": "TCG Pocket B2",
    }

    for target_lang in ("es", "fr", "pt"):
        existing_ids = {
            r[0].lower()
            for r in cur.execute("SELECT id_api FROM Cartas WHERE idioma=?", (target_lang,)).fetchall()
        }
        # También mapear (set_id_canon, num_clean) existentes para no duplicar ej. mep-100 vs mep-100
        existing_canon = {
            tcgdex_to_pokemontcg_id(r[0]).lower()
            for r in cur.execute("SELECT id_api FROM Cartas WHERE idioma=?", (target_lang,)).fetchall()
        }

        to_insert = []
        sets_for_lang = ES_PRIORITY_BACKFILL_SETS if target_lang == "es" else (
            "sma", "sm115", "xyp", "g1", "mep", "svp", "swshp", "smp", "me55c", "A3b", "B2"
        )

        for sid in sets_for_lang:
            # 1. Fuente primaria: pokemon-tcg-data (metadatos ricos)
            src_ptcg = ptcg_by_set.get(sid.lower(), [])
            if src_ptcg:
                for rec in src_ptcg:
                    cid = rec["id_api"]
                    clow = cid.lower()
                    canon = tcgdex_to_pokemontcg_id(cid).lower()
                    if clow in existing_ids or canon in existing_canon:
                        continue
                    # Construir URL nativa Limitless (ej. HIF_SV76_R_ES_SM.png) si el set está en Limitless
                    lim_urls = _build_limitless_urls(cid, target_lang, set_id=rec["set_id"], number=rec["number"], hires=False)
                    # Elegir URL Limitless en idioma nativo o fallback a pokemon-tcg-data/Scrydex
                    img_url = lim_urls[0] if lim_urls else rec["image_url"]
                    sname = es_set_name_override.get(sid, rec["set_name"]) if target_lang == "es" else rec["set_name"]
                    to_insert.append((
                        cid, target_lang, rec["nombre"], rec["type"], rec["price"],
                        rec["rarity"], rec["number"], rec["set_id"], sname,
                        rec["stage"], rec["especial_type"], rec["trainer"], rec["edition"],
                        rec["tag"], "normal,reverse,holo", None, rec["pokedex_id"], img_url,
                    ))
                    existing_ids.add(clow)
                    existing_canon.add(canon)

            # 2. Fuente secundaria: TCGdex EN (para Pocket A3b/B2 y promos recientes mep/svp que no están en pokemon-tcg-data)
            src_en = en_tcgdex_by_set.get(sid, [])
            for item in src_en:
                cid = item.get("id")
                name = item.get("name")
                local_id = str(item.get("localId") or "N/A")
                if not cid or not name:
                    continue
                clow = cid.lower()
                canon = tcgdex_to_pokemontcg_id(cid).lower()
                if clow in existing_ids or canon in existing_canon:
                    continue
                raw_img = item.get("image")
                lim_urls = _build_limitless_urls(cid, target_lang, set_id=sid, number=local_id, hires=False)
                if _POCKET_SET_RE.match(sid) and raw_img:
                    img_url = f"{raw_img}/low.webp"
                elif lim_urls:
                    img_url = lim_urls[0]
                elif raw_img:
                    img_url = f"{raw_img}/low.webp"
                else:
                    sc_urls = _build_scrydex_urls(cid, "en", set_id=sid, number=local_id, hires=False)
                    img_url = sc_urls[0] if sc_urls else None

                sname = (
                    es_set_name_override.get(sid)
                    if target_lang == "es" and sid in es_set_name_override
                    else tcgdex_en_sets.get(sid, sid)
                )
                to_insert.append((
                    cid, target_lang, name, "Desconocido", 0.0,
                    "Desconocida", local_id, sid, sname,
                    "Ninguno", "Normal", "Ninguno", "Ninguno",
                    "Desconocido", "normal,reverse,holo", None, None, img_url,
                ))
                existing_ids.add(clow)
                existing_canon.add(canon)

        if to_insert:
            cur.executemany(
                """
                INSERT OR IGNORE INTO Cartas (
                    id_api, idioma, nombre, type, price, rarity, number, set_id, set_name,
                    stage, especial_type, trainer, edition, tag, variantes_disponibles,
                    generacion, pokedex_id, image_url
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                to_insert,
            )
            conn.commit()
        print(f"  [{target_lang}] Backfill sets oficiales faltantes: +{len(to_insert):,} cartas añadidas.")


# ==============================================================================
# STAGE 4: TCGCSV / TCGplayer API (Cat 3 EN especiales + Cat 85 JP completo)
# ==============================================================================
def _is_single_tcgcsv_card(prod: dict) -> tuple[bool, dict[str, str]]:
    """Determina si un producto TCGCSV es una carta suelta real (no producto sellado) y devuelve su extendedData."""
    name = str(prod.get("name") or "").strip()
    if not name:
        return False, {}
    low = name.lower()
    if any(kw in low for kw in _SEALED_KEYWORDS):
        return False, {}
    ext = {}
    for e in prod.get("extendedData") or []:
        k = str(e.get("name") or "").strip().lower()
        v = str(e.get("value") or "").strip()
        if k and v:
            ext[k] = v
    has_card_fields = bool(ext.get("number") or ext.get("rarity") or ext.get("cardtype") or ext.get("card type") or ext.get("stage"))
    if not has_card_fields:
        return False, ext
    return True, ext


def _clean_tcgcsv_card_name(raw_name: str) -> str:
    """Limpia sufijos de número/edición de nombres TCGplayer (ej. 'Sylveon V - 040/069' -> 'Sylveon V')."""
    name = str(raw_name or "").strip()
    # Quitar ' - 040/069', ' - 100 (30th Celebration)', ' (#15 - Non-Holo)'
    name = re.sub(r"\s*-\s*[A-Za-z]*\d+(?:/\d+)?(?:\s*\([^)]*\))?$", "", name).strip()
    name = re.sub(r"\s*\(#\d+[^)]*\)$", "", name).strip()
    return name or raw_name


def _tcgcsv_variant_priority(raw_name: str) -> int:
    """Menor número = variante base preferida (evita elegir Master Ball/Mirror Foil si existe la base)."""
    low = str(raw_name or "").lower()
    if any(k in low for k in ("master ball", "poke ball", "pokeball", "mirror foil", "reverse holo", "stamped", "staff", "prerelease")):
        return 2
    if "(" in low:
        return 1
    return 0


def _best_tcgplayer_img_url(prod: dict) -> str | None:
    pid = prod.get("productId")
    if pid:
        return f"https://tcgplayer-cdn.tcgplayer.com/product/{pid}_in_400x400.jpg"
    return prod.get("imageUrl")


def sync_tcgcsv_en_special_sets(conn: sqlite3.Connection):
    """Sincroniza promos, McDonald's 2023/2024/2026, Trainer Kits y sets especiales desde TCGCSV EN (cat 3)."""
    print("\n[Stage 4A] Sincronizando sets especiales, promos y Trainer Kits desde TCGCSV EN (cat 3)...")
    cur = conn.cursor()

    existing_en_ids = {
        r[0].lower()
        for r in cur.execute("SELECT id_api FROM Cartas WHERE idioma='en'").fetchall()
    }
    existing_set_nums = set()
    missing_img_row_ids_by_set_num: dict[tuple[str, str], list[int]] = defaultdict(list)
    missing_img_row_ids_by_id: dict[str, list[int]] = defaultdict(list)
    for row_id, cid, sid, num, idioma, iurl in cur.execute(
        "SELECT id, id_api, set_id, number, idioma, image_url FROM Cartas"
    ).fetchall():
        cnum_l = _clean_num(num).lower() if num else ""
        if idioma == "en" and sid and cnum_l:
            existing_set_nums.add((sid.lower(), cnum_l))
        if not iurl:
            if sid and cnum_l:
                missing_img_row_ids_by_set_num[(sid.lower(), cnum_l)].append(row_id)
            if cid:
                missing_img_row_ids_by_id[cid.lower()].append(row_id)

    def _fetch_group(item):
        gid, (set_code, set_name) = item
        r = _session_get(f"https://tcgcsv.com/tcgplayer/3/{gid}/products", timeout=20)
        prods = r.json().get("results", []) if (r and r.status_code == 200) else []
        return gid, set_code, set_name, prods

    to_insert = []
    img_row_updates = []  # (img_url, row_id)
    updated_row_ids = set()

    with ThreadPoolExecutor(max_workers=10) as ex:
        for gid, set_code, set_name, prods in ex.map(_fetch_group, TCGCSV_EN_TARGET_GROUPS.items()):
            # Agrupar por número limpio para evitar variantes duplicadas
            by_num: dict[str, list[tuple[int, dict, dict]]] = defaultdict(list)
            for p in prods:
                ok, ext = _is_single_tcgcsv_card(p)
                if not ok:
                    continue
                raw_num = ext.get("number") or ""
                cnum = _clean_num(raw_num)
                if not cnum:
                    continue
                prio = _tcgcsv_variant_priority(p.get("name", ""))
                by_num[cnum.lower()].append((prio, p, ext))

            for cnum_low, candidates in by_num.items():
                candidates.sort(key=lambda x: x[0])
                _prio, prod, ext = candidates[0]
                img_url = _best_tcgplayer_img_url(prod)
                cnum = _clean_num(ext.get("number"))
                clean_name = _clean_tcgcsv_card_name(prod.get("name", ""))

                # Si es Trainer Kit, actualizar image_url de las filas tk-* existentes (en EN/ES/FR/PT)
                if set_code.startswith("tk-") and img_url:
                    for cand_id in (f"{set_code}-{cnum}".lower(), f"{set_code}-{cnum.zfill(2)}".lower()):
                        for rid in missing_img_row_ids_by_id.get(cand_id, ()):
                            if rid not in updated_row_ids:
                                img_row_updates.append((img_url, rid))
                                updated_row_ids.add(rid)
                    continue

                if (set_code.lower(), cnum_low) in existing_set_nums:
                    if img_url:
                        for rid in missing_img_row_ids_by_set_num.get((set_code.lower(), cnum_low), ()):
                            if rid not in updated_row_ids:
                                img_row_updates.append((img_url, rid))
                                updated_row_ids.add(rid)
                    continue

                cid = f"{set_code}-{cnum}"
                if cid.lower() in existing_en_ids:
                    continue

                ctype = ext.get("cardtype") or ext.get("card type") or "Desconocido"
                if ctype in ("Item", "Supporter", "Stadium", "Pokémon Tool", "Trainer"):
                    trainer_val = ctype if ctype != "Trainer" else "Ninguno"
                    ctype_val = "Desconocido"
                else:
                    trainer_val = "Ninguno"
                    ctype_val = ctype

                rarity = ext.get("rarity") or "Promo"
                stage = ext.get("stage") or "Ninguno"

                to_insert.append((
                    cid, "en", clean_name, ctype_val, 0.0,
                    rarity, cnum, set_code, set_name,
                    stage, "Normal", trainer_val, "Ninguno",
                    "Desconocido", "normal,reverse,holo", None, None, img_url,
                ))
                existing_en_ids.add(cid.lower())
                existing_set_nums.add((set_code.lower(), cnum_low))

    if to_insert:
        cur.executemany(
            """
            INSERT OR IGNORE INTO Cartas (
                id_api, idioma, nombre, type, price, rarity, number, set_id, set_name,
                stage, especial_type, trainer, edition, tag, variantes_disponibles,
                generacion, pokedex_id, image_url
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            to_insert,
        )

    if img_row_updates:
        cur.executemany("UPDATE Cartas SET image_url = ? WHERE id = ?", img_row_updates)

    conn.commit()
    print(f"  [DB] TCGCSV EN: +{len(to_insert):,} cartas nuevas (promos/McDonald's/especiales), {len(img_row_updates):,} URLs completadas.")


def sync_tcgcsv_jp_catalog(conn: sqlite3.Connection):
    """
    Sincroniza el catálogo japonés completo desde TCGCSV Cat 85 (Pokemon Japan — 464 grupos!):
    - Completa imágenes faltantes en cartas JA ya existentes desde TCGdex.
    - Inserta cartas japonesas faltantes de sets icónicos que TCGdex JA no tiene
      (ej. S6a Eevee Heroes, CP3 PokéKyun Collection, SV8a extras, M1..M7, promos JP, etc.).
    """
    print("\n[Stage 4B] Sincronizando catálogo japonés completo desde TCGCSV JP (cat 85)...")
    r_groups = _session_get("https://tcgcsv.com/tcgplayer/85/groups", timeout=20)
    if not r_groups or r_groups.status_code != 200:
        print("  ⚠️ No se pudieron obtener grupos TCGCSV JP.")
        return

    groups = r_groups.json().get("results", [])
    print(f"  Encontrados {len(groups)} grupos japoneses en TCGCSV. Descargando productos en paralelo...")

    cur = conn.cursor()
    existing_ja_ids = {
        r[0].lower()
        for r in cur.execute("SELECT id_api FROM Cartas WHERE idioma='ja'").fetchall()
    }
    # Mapear (set_id_lower, clean_num_lower) -> id_api existente en JA para enriquecer sin duplicar
    existing_ja_set_num: dict[tuple[str, str], str] = {}
    for cid, sid, num in cur.execute("SELECT id_api, set_id, number FROM Cartas WHERE idioma='ja'").fetchall():
        if sid and num:
            existing_ja_set_num[(sid.lower(), _clean_num(num).lower())] = cid

    def _fetch_jp_group(g):
        gid = g["groupId"]
        r = _session_get(f"https://tcgcsv.com/tcgplayer/85/{gid}/products", timeout=20)
        prods = r.json().get("results", []) if (r and r.status_code == 200) else []
        return g, prods

    to_insert = []
    img_updates = []  # (img_url, rarity, ctype, set_name, id_api)
    processed = 0

    with ThreadPoolExecutor(max_workers=16) as ex:
        futures = [ex.submit(_fetch_jp_group, g) for g in groups]
        for fut in as_completed(futures):
            processed += 1
            if processed % 100 == 0 or processed == len(groups):
                print(f"    Progreso TCGCSV JP: {processed}/{len(groups)} grupos...")
            g, prods = fut.result()
            if not prods:
                continue

            gname = str(g.get("name") or "").strip()
            abbr = str(g.get("abbreviation") or "").strip()
            # Extraer código de set japonés limpio (ej. "S6a: Eevee Heroes" -> "S6a")
            set_code = abbr
            if not set_code and ":" in gname:
                cand = gname.split(":", 1)[0].strip()
                if len(cand) <= 12 and re.match(r"^[A-Za-z0-9_+.-]+$", cand):
                    set_code = cand
            if not set_code:
                set_code = f"jp{g['groupId']}"

            # Normalizar set_code equivalente en TCGdex (ej. SM1+ -> SM1p)
            set_code_alt = set_code.replace("+", "p")

            by_num: dict[str, list[tuple[int, dict, dict]]] = defaultdict(list)
            for p in prods:
                ok, ext = _is_single_tcgcsv_card(p)
                if not ok:
                    continue
                cnum = _clean_num(ext.get("number"))
                if not cnum:
                    continue
                prio = _tcgcsv_variant_priority(p.get("name", ""))
                by_num[cnum.lower()].append((prio, p, ext))

            for cnum_low, candidates in by_num.items():
                candidates.sort(key=lambda x: x[0])
                _prio, prod, ext = candidates[0]
                img_url = _best_tcgplayer_img_url(prod)
                cnum = _clean_num(ext.get("number"))
                clean_name = _clean_tcgcsv_card_name(prod.get("name", ""))
                rarity = ext.get("rarity") or "Desconocida"
                ctype = ext.get("cardtype") or ext.get("card type") or "Desconocido"
                if ctype in ("Item", "Supporter", "Stadium", "Pokémon Tool", "Trainer"):
                    trainer_val = ctype if ctype != "Trainer" else "Ninguno"
                    ctype_val = "Desconocido"
                else:
                    trainer_val = "Ninguno"
                    ctype_val = ctype

                # ¿Ya existe en JA desde TCGdex?
                matched_id = (
                    existing_ja_set_num.get((set_code.lower(), cnum_low))
                    or existing_ja_set_num.get((set_code_alt.lower(), cnum_low))
                )
                if matched_id:
                    if img_url:
                        img_updates.append((img_url, rarity, ctype_val, gname, matched_id))
                    continue

                cid = f"{set_code}-{cnum.zfill(3) if cnum.isdigit() else cnum}"
                if cid.lower() in existing_ja_ids:
                    continue

                stage = ext.get("stage") or "Ninguno"
                to_insert.append((
                    cid, "ja", clean_name, ctype_val, 0.0,
                    rarity, cnum, set_code, gname,
                    stage, "Normal", trainer_val, "Ninguno",
                    "Desconocido", "normal,reverse,holo", None, None, img_url,
                ))
                existing_ja_ids.add(cid.lower())
                existing_ja_set_num[(set_code.lower(), cnum_low)] = cid

    if to_insert:
        cur.executemany(
            """
            INSERT OR IGNORE INTO Cartas (
                id_api, idioma, nombre, type, price, rarity, number, set_id, set_name,
                stage, especial_type, trainer, edition, tag, variantes_disponibles,
                generacion, pokedex_id, image_url
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            to_insert,
        )

    if img_updates:
        cur.executemany(
            """
            UPDATE Cartas
            SET image_url = CASE WHEN image_url IS NULL OR image_url = '' THEN ? ELSE image_url END,
                rarity = CASE WHEN rarity IS NULL OR rarity IN ('', 'Desconocida', 'Desconocido') THEN ? ELSE rarity END,
                type = CASE WHEN type IS NULL OR type IN ('', 'Desconocido') THEN ? ELSE type END,
                set_name = CASE WHEN set_name IS NULL OR set_name IN ('', 'N/A', 'TCGDex') THEN ? ELSE set_name END
            WHERE id_api = ? AND idioma = 'ja'
            """,
            img_updates,
        )

    conn.commit()
    print(f"  [DB] TCGCSV JP: +{len(to_insert):,} cartas japonesas insertadas, {len(img_updates):,} enriquecidas con imagen/metadatos.")


# ==============================================================================
# STAGE 5: Enriquecimiento cruzado de metadatos y resolución masiva de image_url
# ==============================================================================
def enrich_cross_language_metadata_and_image_urls(
    conn: sqlite3.Connection,
    ptcg_by_id: dict[str, dict],
    tcgdex_data: dict[str, dict],
):
    """
    1. Propaga metadatos (type, rarity, stage, especial_type, trainer, tag, pokedex_id, set_name)
       desde pokemon-tcg-data hacia TODOS los idiomas usando mapeo canónico de IDs
       (ej. sv08.5-040 en ES recibe los datos de sv8pt5-40 de pokemon-tcg-data).
    2. Rellena image_url faltante en TODA la BD usando la cascada determinística:
       Limitless nativo (ES/FR/PT/EN/JA/Pocket) -> Scrydex (EN/JA) -> PokemonTCG -> TCGdex EN.
    """
    print("\n[Stage 5] Enriqueciendo metadatos cruzados y rellenando image_url faltantes...")
    cur = conn.cursor()

    tcgdex_en_imgs = {}
    for item in tcgdex_data.get("en", {}).get("cards", []):
        if item.get("id") and item.get("image"):
            tcgdex_en_imgs[item["id"].lower()] = f"{item['image']}/low.webp"

    rows = cur.execute(
        """
        SELECT id, id_api, idioma, set_id, number, set_name, type, rarity, stage,
               especial_type, trainer, tag, pokedex_id, image_url
        FROM Cartas
        """
    ).fetchall()

    meta_updates = []
    img_updates = []

    for row in rows:
        row_id, id_api, idioma, set_id, number, set_name, ctype, rarity, stage, esp, trn, tag, dex, img_url = row
        lang = normalize_lang_code(idioma or "en")
        cid_low = str(id_api or "").lower()
        ptcg_canon = tcgdex_to_pokemontcg_id(id_api).lower()
        # Solo propagar metadatos desde pokemon-tcg-data (EN) hacia idiomas occidentales que comparten numeración
        meta = (
            (ptcg_by_id.get(cid_low) or ptcg_by_id.get(ptcg_canon))
            if lang in ("en", "es", "fr", "pt")
            else None
        )

        # 1. Enriquecimiento de metadatos faltantes
        if meta:
            new_sn = meta["set_name"] if (not set_name or set_name in ("", "N/A", "TCGDex")) else set_name
            new_ty = meta["type"] if (not ctype or ctype in ("", "Desconocido")) else ctype
            new_ra = meta["rarity"] if (not rarity or rarity in ("", "Desconocida", "Desconocido")) else rarity
            new_st = meta["stage"] if (not stage or stage in ("", "Ninguno", "Desconocido")) else stage
            new_es = meta["especial_type"] if (not esp or esp in ("", "Normal", "Ninguno")) else esp
            new_tr = meta["trainer"] if (not trn or trn in ("", "Ninguno", "Desconocido")) else trn
            new_tg = meta["tag"] if (not tag or tag in ("", "Desconocido", "Ninguno", "Normal")) else tag
            new_dx = dex if dex is not None else meta["pokedex_id"]
            if (new_sn, new_ty, new_ra, new_st, new_es, new_tr, new_tg, new_dx) != (
                set_name, ctype, rarity, stage, esp, trn, tag, dex
            ):
                meta_updates.append((new_sn, new_ty, new_ra, new_st, new_es, new_tr, new_tg, new_dx, row_id))

        # 2. Relleno determinístico de image_url faltante (y corrección de URLs zh hacia sets asiáticos)
        needs_img = (not img_url) or (
            lang == "zh" and img_url.startswith("https://images.scrydex.com/pokemon/") and "_ja-" not in img_url
        )
        if needs_img:
            resolved_url = None
            # a) Si el set está en Limitless (nativo ES/FR/PT/EN/JA/ZH/Pocket)
            lim_urls = _build_limitless_urls(id_api, lang, set_id=set_id, number=number, hires=False)
            if lang in ("es", "fr", "pt") and lim_urls:
                resolved_url = lim_urls[0]
            elif lang in ("ja", "zh") and lim_urls:
                resolved_url = lim_urls[0]
            elif meta and meta.get("image_url"):
                resolved_url = meta["image_url"]
            elif cid_low in tcgdex_en_imgs:
                resolved_url = tcgdex_en_imgs[cid_low]
            elif lim_urls:
                resolved_url = lim_urls[0]
            else:
                sc_urls = _build_scrydex_urls(id_api, lang, set_id=set_id, number=number, hires=False)
                if sc_urls:
                    resolved_url = sc_urls[0]

            if resolved_url:
                img_updates.append((resolved_url, row_id))

    if meta_updates:
        cur.executemany(
            """
            UPDATE Cartas
            SET set_name=?, type=?, rarity=?, stage=?, especial_type=?, trainer=?, tag=?, pokedex_id=?
            WHERE id=?
            """,
            meta_updates,
        )

    if img_updates:
        cur.executemany("UPDATE Cartas SET image_url=? WHERE id=?", img_updates)

    conn.commit()
    print(f"  [DB] Metadatos enriquecidos en {len(meta_updates):,} filas | image_url rellenadas en {len(img_updates):,} filas.")


def print_db_summary(db_path: str, label: str):
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    tot = cur.execute("SELECT COUNT(*) FROM Cartas").fetchone()[0]
    with_img = cur.execute("SELECT COUNT(*) FROM Cartas WHERE image_url IS NOT NULL AND image_url != ''").fetchone()[0]
    by_lang = cur.execute(
        """
        SELECT idioma, COUNT(*),
               SUM(CASE WHEN image_url IS NOT NULL AND image_url != '' THEN 1 ELSE 0 END),
               SUM(CASE WHEN set_name = 'TCGDex' THEN 1 ELSE 0 END)
        FROM Cartas GROUP BY idioma ORDER BY COUNT(*) DESC
        """
    ).fetchall()
    sylv = cur.execute(
        """
        SELECT idioma, COUNT(*),
               SUM(CASE WHEN image_url IS NOT NULL AND image_url != '' THEN 1 ELSE 0 END)
        FROM Cartas
        WHERE lower(nombre) LIKE '%sylveon%' OR lower(nombre) LIKE '%nymphali%'
           OR nombre LIKE '%ニンフィア%' OR nombre LIKE '%仙子伊布%'
        GROUP BY idioma ORDER BY idioma
        """
    ).fetchall()
    conn.close()

    print(f"\n=== RESUMEN {label} ({db_path}) ===")
    print(f"  Total cartas: {tot:,} | Con image_url: {with_img:,} ({round(with_img/tot*100, 2) if tot else 0}%)")
    for lang, cnt, img_c, tcg_c in by_lang:
        print(f"    [{lang}] cartas={cnt:6,} | image_url={img_c:6,} ({img_c/cnt*100:5.1f}%) | set_name='TCGDex': {tcg_c:5,}")
    print("  Sylveons por idioma (idioma, total, con_image_url):", sylv)


def main():
    parser = argparse.ArgumentParser(description="Sincronización multi-API completa del catálogo PokeBinder.")
    parser.add_argument("--only-seed", action="store_true", help="Actualizar únicamente PokeDatabase.db del repositorio.")
    parser.add_argument("--skip-tcgcsv-jp", action="store_true", help="Omitir descarga de catálogo japonés TCGCSV cat 85.")
    args = parser.parse_args()

    t0 = time.perf_counter()
    print(f"=== PokeBinder Full Multi-API Catalog Sync ===")
    print(f"  SEED_DB_PATH: {SEED_DB_PATH}")
    print(f"  USER_DB_PATH: {DB_PATH}")

    # Backup preventivo de la BD de usuario antes de tocar nada
    if not args.only_seed and os.path.exists(DB_PATH):
        os.makedirs(BACKUPS_DIR, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        bkp = os.path.join(BACKUPS_DIR, f"PokeDatabase_backup_presync_{ts}.db")
        shutil.copy2(DB_PATH, bkp)
        print(f"  [Backup] Respaldo de seguridad creado en: {bkp}")

    # Trabajamos sobre SEED_DB_PATH y luego sincronizamos no-destructivamente a DB_PATH
    conn = sqlite3.connect(SEED_DB_PATH)
    _ensure_schema(conn)

    # Stage 1: GitHub pokemon-tcg-data
    ptcg_by_id, _set_names, ptcg_by_set = fetch_github_ptcg_data()
    if ptcg_by_id:
        apply_github_ptcg_to_db(conn, ptcg_by_id)

    # Stage 2: TCGdex v2 (6 idiomas)
    tcgdex_data = sync_tcgdex_all_languages(conn, ptcg_by_id)

    # Stage 3: Backfill sets oficiales faltantes en ES / FR / PT
    backfill_spanish_and_intl_missing_sets(conn, ptcg_by_set, tcgdex_data)

    # Stage 4A: TCGCSV EN (promos, McDonald's, Trainer Kits, especiales)
    sync_tcgcsv_en_special_sets(conn)

    # Stage 4B: TCGCSV JP (catálogo japonés completo)
    if not args.skip_tcgcsv_jp:
        sync_tcgcsv_jp_catalog(conn)

    # Stage 5: Enriquecimiento cruzado de metadatos e image_url
    enrich_cross_language_metadata_and_image_urls(conn, ptcg_by_id, tcgdex_data)
    conn.close()

    # Normalización final + generaciones/Pokédex en SEED_DB_PATH
    print("\n[Stage 6] Ejecutando normalización SQL y detección de generaciones/Pokédex en SEED_DB...")
    norm_res = normalize_cards_database(SEED_DB_PATH, force=True)
    gen_upd, gen_tot = populate_generations_in_db(SEED_DB_PATH, force=True)
    print(f"  Normalización SEED: {norm_res.get('total_updates', 0):,} ajustes | Generaciones: {gen_upd:,} actualizadas ({gen_tot:,} total)")

    print_db_summary(SEED_DB_PATH, "SEED_DB")

    # Fusionar no-destructivamente hacia la BD activa del usuario (%LOCALAPPDATA%\PokeBinder\PokeDatabase.db)
    if not args.only_seed and os.path.exists(DB_PATH) and os.path.abspath(DB_PATH) != os.path.abspath(SEED_DB_PATH):
        print("\n[Stage 7] Fusionando catálogo actualizado hacia USER_DB (preservando usuarios y colecciones)...")
        sync_res = sync_catalog_from_seed_db(SEED_DB_PATH, DB_PATH)
        print(f"  Merge USER_DB: {sync_res}")
        norm_u = normalize_cards_database(DB_PATH, force=True)
        gen_u, gen_u_tot = populate_generations_in_db(DB_PATH, force=True)
        print(f"  Normalización USER_DB: {norm_u.get('total_updates', 0):,} ajustes | Generaciones: {gen_u:,} ({gen_u_tot:,} total)")
        print_db_summary(DB_PATH, "USER_DB")

    elapsed = round(time.perf_counter() - t0, 1)
    print(f"\n[COMPLETADO] Sincronización multi-API terminada en {elapsed}s.")


if __name__ == "__main__":
    main()
