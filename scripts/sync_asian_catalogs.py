"""
Sincronización integral de catálogos asiáticos (Chino Simplificado zh-cn, Japonés oficial ja
y Chino Tradicional oficial zh) + enriquecimiento Pokédex multilingüe para PokeBinder.

Fuentes abiertas utilizadas:
  1. duanxr/PTCG-CHS-Datasets (247 colecciones / ~24.5k cartas oficiales de Chino Simplificado
     incluyendo CS, CSM, CSV y Gem Packs CBB1C-CBB7C con imágenes PNG oficiales)
  2. lisiyi9680/simplified-chinese-pokemon-tcg-set-codes (nombres oficiales en inglés de 156 sets CHS)
  3. type-null/PTCG-database data_jp (329 sets / ~24k cartas oficiales de pokemon-card.com con escaneos HD)
  4. type-null/PTCG-database data_tc (134 sets / ~14.5k cartas oficiales de asia.pokemon-card.com/tw)
  5. PokeAPI pokemon_species_names.csv (1.025 especies en EN/ES/FR/JA/ZH-Hans/ZH-Hant para Pokédex y búsqueda cruzada)

Uso:
  python scripts/sync_asian_catalogs.py
"""

from __future__ import annotations

import argparse
import csv
import glob
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from datetime import datetime

import requests

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from MyQtApp.config import BACKUPS_DIR, DB_PATH, SEED_DB_PATH, normalize_lang_code
from MyQtApp.app.card_data_migration import (
    normalize_cards_database,
    sync_catalog_from_seed_db,
)
from MyQtApp.app.pokemon_generations import (
    DEX_ID_TO_GENERATION,
    populate_generations_in_db,
)

HEADERS = {
    "User-Agent": "PokeBinder/2.4 (https://github.com/UnifySuite/PokeBinderInventory)"
}

CHS_ATTR_MAP = {
    "1": "Grass", "2": "Fire", "3": "Water", "4": "Lightning",
    "5": "Psychic", "6": "Fighting", "7": "Darkness", "8": "Metal",
    "9": "Fairy", "10": "Dragon", "11": "Colorless",
}

CHS_TRAINER_MAP = {
    "1": "Item",
    "2": "Supporter",
    "3": "Stadium",
    "4": "Pokémon Tool",
}

CHS_POKEMON_TYPE_ESPECIAL = {
    "11": "ex",
    "1": "V",
    "2": "VMAX",
    "3": "VSTAR",
    "4": "GX",
    "7": "Radiant",
    "8": "V-UNION",
}

CHS_SPECIAL_CARD_TAG = {
    "1": "Single Strike",
    "2": "Rapid Strike",
    "3": "Fusion Strike",
    "5": "TAG TEAM",
    "6": "Tera",
    "7": "Ancient",
    "8": "Future",
}

CHS_RARITY_MAP = {
    "C": "Common",
    "●": "Common",
    "U": "Uncommon",
    "◆": "Uncommon",
    "R": "Rare",
    "★": "Rare",
    "RR": "Double Rare",
    "★★": "Double Rare",
    "RRR": "Rare Holo VMAX",
    "SR": "Ultra Rare",
    "SSR": "Shiny Ultra Rare",
    "S": "Shiny Rare",
    "AR": "Illustration Rare",
    "★★★": "Illustration Rare",
    "SAR": "Special Illustration Rare",
    "UR": "Hyper Rare",
    "HR": "Rare Rainbow",
    "CHR": "Trainer Gallery Rare Holo",
    "CSR": "Rare Ultra",
    "K": "Radiant Rare",
    "A": "Amazing Rare",
    "PR": "Promo",
    "ACE": "ACE SPEC Rare",
}

JP_RARITY_MAP = {
    "rare_c_c": "Common", "rare_c": "Common", "c": "Common",
    "rare_u_c": "Uncommon", "rare_u": "Uncommon", "u": "Uncommon",
    "rare_r_c": "Rare", "rare_r": "Rare", "r": "Rare",
    "rare_rr_c": "Double Rare", "rare_rr": "Double Rare", "rr": "Double Rare",
    "rare_rrr_c": "Rare Holo VMAX", "rare_rrr": "Rare Holo VMAX", "rrr": "Rare Holo VMAX",
    "rare_sr_c": "Ultra Rare", "rare_sr": "Ultra Rare", "sr": "Ultra Rare",
    "rare_ssr_c": "Shiny Ultra Rare", "rare_ssr": "Shiny Ultra Rare", "ssr": "Shiny Ultra Rare",
    "rare_s_c": "Shiny Rare", "rare_s": "Shiny Rare", "s": "Shiny Rare",
    "rare_ar_c": "Illustration Rare", "rare_ar": "Illustration Rare", "ar": "Illustration Rare",
    "rare_sar_c": "Special Illustration Rare", "rare_sar": "Special Illustration Rare", "sar": "Special Illustration Rare",
    "rare_ur_c": "Hyper Rare", "rare_ur": "Hyper Rare", "ur": "Hyper Rare",
    "rare_hr_c": "Rare Rainbow", "rare_hr": "Rare Rainbow", "hr": "Rare Rainbow",
    "rare_chr_c": "Trainer Gallery Rare Holo", "rare_chr": "Trainer Gallery Rare Holo",
    "rare_csr_c": "Rare Ultra", "rare_csr": "Rare Ultra",
    "rare_k_c": "Radiant Rare", "rare_k": "Radiant Rare",
    "rare_a_c": "Amazing Rare", "rare_a": "Amazing Rare",
    "rare_ace_c": "ACE SPEC Rare", "rare_ace": "ACE SPEC Rare",
    "rare_pr_c": "Promo", "rare_pr": "Promo", "promo": "Promo",
}

JP_STAGE_MAP = {
    "たね": "Basic", "Basic": "Basic", "基礎": "Basic", "基础": "Basic",
    "1 進化": "Stage 1", "1進化": "Stage 1", "Stage 1": "Stage 1", "1階進化": "Stage 1", "1阶进化": "Stage 1",
    "2 進化": "Stage 2", "2進化": "Stage 2", "Stage 2": "Stage 2", "2階進化": "Stage 2", "2阶进化": "Stage 2",
}


def _clean_num(num: str | None) -> str:
    if not num:
        return ""
    s = str(num).strip()
    if "/" in s:
        s = s.split("/", 1)[0].strip()
    s = s.lstrip("#").replace(" ", "")
    if s.isdigit():
        return s.lstrip("0") or "0"
    return s


def _parse_int(val) -> int | None:
    if val is None:
        return None
    m = re.search(r"\d+", str(val))
    if not m:
        return None
    n = int(m.group(0))
    return n if 1 <= n <= 1025 else None


def _ensure_schema(conn: sqlite3.Connection):
    cur = conn.cursor()
    cols = {r[1] for r in cur.execute("PRAGMA table_info(Cartas)").fetchall()}
    for col, ddl in [
        ("tag", "VARCHAR DEFAULT 'Desconocido'"),
        ("variantes_disponibles", "VARCHAR DEFAULT 'normal,reverse,holo'"),
        ("generacion", "VARCHAR"),
        ("pokedex_id", "INTEGER"),
        ("image_url", "VARCHAR"),
    ]:
        if col not in cols:
            cur.execute(f"ALTER TABLE Cartas ADD COLUMN {col} {ddl}")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_cartas_id_api_idioma ON Cartas(id_api, idioma)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_cartas_pokedex_id ON Cartas(pokedex_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_cartas_set_id ON Cartas(set_id)")
    conn.commit()


# ==============================================================================
# STAGE A: Chino Simplificado (zh-cn) desde duanxr/PTCG-CHS-Datasets
# ==============================================================================
def _load_chs_english_set_names() -> dict[str, str]:
    mapping = {}
    try:
        r = requests.get(
            "https://raw.githubusercontent.com/lisiyi9680/simplified-chinese-pokemon-tcg-set-codes/main/sets.json",
            headers=HEADERS,
            timeout=15,
        )
        if r.status_code == 200:
            for item in r.json().get("sets") or []:
                code = str(item.get("set_code") or "").strip().upper()
                en_name = str(item.get("en_name") or "").strip()
                if code and en_name:
                    mapping[code] = en_name
    except Exception as e:
        print(f"  ⚠️ No se pudo cargar sets.json de nombres EN para CHS: {e}")
    return mapping


def sync_simplified_chinese_duanxr(conn: sqlite3.Connection, chs_json_path: str | None = None):
    print("\n[Stage A] Sincronizando catálogo completo de Chino Simplificado (zh-cn) desde duanxr/PTCG-CHS-Datasets...")
    if chs_json_path and os.path.exists(chs_json_path):
        print(f"  Leyendo caché local: {chs_json_path}")
        with open(chs_json_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    else:
        print("  Descargando ptcg_chs_infos.json (~28 MB)...")
        r = requests.get(
            "https://raw.githubusercontent.com/duanxr/PTCG-CHS-Datasets/main/ptcg_chs_infos.json",
            headers=HEADERS,
            timeout=90,
        )
        r.raise_for_status()
        data = r.json()

    en_set_names = _load_chs_english_set_names()
    print(f"  Cargados {len(en_set_names)} nombres EN de sets CHS desde lisiyi9680.")

    cur = conn.cursor()
    existing = {
        r[0].lower()
        for r in cur.execute("SELECT id_api FROM Cartas WHERE idioma='zh-cn'").fetchall()
    }

    cols = data.get("collections") or []
    to_insert = []
    to_update = []
    used_ids = set(existing)

    for col in cols:
        col_id = str(col.get("id") or "")
        ccode = str(col.get("commodityCode") or "").strip() or f"chs{col_id}"
        raw_sname = str(col.get("name") or ccode).strip()
        en_alias = en_set_names.get(ccode.upper())
        set_name = f"{raw_sname} ({en_alias})" if (en_alias and en_alias.lower() not in raw_sname.lower()) else raw_sname

        cards = col.get("cards") or []
        for idx, card in enumerate(cards):
            name = str(card.get("name") or "").strip()
            if not name:
                continue
            card_uid = str(card.get("id") or idx)
            det = card.get("details") or {}
            raw_num = str(det.get("collectionNumber") or str(idx + 1)).strip()
            num_slug = re.sub(r"[^A-Za-z0-9]+", "", raw_num.split("/", 1)[0]).strip() or card_uid

            cand_id = f"{ccode}-{num_slug}"
            if cand_id.lower() in used_ids:
                cand_id = f"{ccode}-{num_slug}_{card_uid}"
            if cand_id.lower() in used_ids:
                cand_id = f"{ccode}-{card_uid}_{idx}"

            img_rel = str(card.get("image") or "").lstrip("/")
            img_url = f"https://raw.githubusercontent.com/duanxr/PTCG-CHS-Datasets/main/{img_rel}" if img_rel else None

            ctype = CHS_ATTR_MAP.get(str(det.get("attribute") or ""), "Desconocido")
            evolve_txt = str(det.get("evolveText") or "").strip()
            stage = JP_STAGE_MAP.get(evolve_txt, "Ninguno")

            especial = CHS_POKEMON_TYPE_ESPECIAL.get(str(card.get("pokemonType") or ""), "Normal")
            if especial == "Normal":
                if evolve_txt == "M进化":
                    especial = "MEGA"
                elif evolve_txt == "BREAK进化":
                    especial = "BREAK"
                elif evolve_txt == "LV.X":
                    especial = "Level-Up"
                elif evolve_txt == "传说":
                    especial = "LEGEND"
                elif name.endswith("ex"):
                    especial = "ex"
                elif name.endswith("VMAX"):
                    especial = "VMAX"
                elif name.endswith("VSTAR"):
                    especial = "VSTAR"
                elif name.endswith("GX"):
                    especial = "GX"
                elif name.endswith("V"):
                    especial = "V"

            trainer = CHS_TRAINER_MAP.get(str(card.get("trainerType") or det.get("trainerType") or ""), "Ninguno")
            if trainer == "Ninguno" and str(card.get("cardType") or "") == "2":
                trainer = "Item"

            tags = []
            sc_code = str(card.get("specialCard") or det.get("specialCard") or "")
            if sc_code in CHS_SPECIAL_CARD_TAG:
                tags.append(CHS_SPECIAL_CARD_TAG[sc_code])
            elif sc_code == "4":
                especial = "Prism Star"
            elif sc_code == "9":
                especial = "ACE SPEC"
            if str(card.get("pokemonType") or "") == "5":
                tags.append("Ultra Beast")
            tag_str = ", ".join(tags) if tags else "Desconocido"

            raw_rar = str(det.get("rarityText") or "").strip()
            if raw_rar in CHS_RARITY_MAP:
                rarity = CHS_RARITY_MAP[raw_rar]
            elif raw_rar == "无标记":
                rarity = "Promo" if ("-P" in raw_num.upper() or "礼盒" in raw_sname) else "Common"
            elif raw_rar:
                rarity = raw_rar
            else:
                rarity = "Desconocida"

            dex_id = _parse_int(det.get("pokedexCode"))
            if dex_id is None:
                yc = str(card.get("yorenCode") or "")
                if yc.startswith("P") and yc[1:].isdigit():
                    dex_id = _parse_int(yc[1:])
            gen = DEX_ID_TO_GENERATION.get(dex_id) if dex_id else None

            if cand_id.lower() in existing:
                to_update.append((set_name, ctype, rarity, stage, especial, trainer, tag_str, dex_id, gen, img_url, cand_id))
            else:
                to_insert.append((
                    cand_id, "zh-cn", name, ctype, 0.0, rarity, raw_num,
                    ccode, set_name, stage, especial, trainer, "Ninguno",
                    tag_str, "normal,reverse,holo", gen, dex_id, img_url,
                ))
                used_ids.add(cand_id.lower())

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
            SET set_name=?, type=?, rarity=?, stage=?, especial_type=?, trainer=?,
                tag=?, pokedex_id=COALESCE(pokedex_id, ?), generacion=COALESCE(generacion, ?),
                image_url=COALESCE(?, image_url)
            WHERE id_api=? AND idioma='zh-cn'
            """,
            to_update,
        )
    conn.commit()
    print(f"  [DB] Chino Simplificado (zh-cn): +{len(to_insert):,} cartas insertadas ({len(cols)} colecciones), {len(to_update):,} actualizadas.")


# ==============================================================================
# STAGE B: Japonés oficial (ja) y Chino Tradicional oficial (zh) desde type-null/PTCG-database
# ==============================================================================
def _fetch_limitless_jp_set_names() -> dict[str, str]:
    names = {}
    try:
        r = requests.get("https://limitlesstcg.com/cards/jp", headers=HEADERS, timeout=15)
        if r.status_code == 200:
            for row in re.findall(r"<tr[^>]*>(.*?)</tr>", r.text, flags=re.S):
                m = re.search(r'href="/cards/jp/([A-Za-z0-9_+-]+)"', row)
                if not m:
                    continue
                code = m.group(1)
                tds = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", td)).strip() for td in re.findall(r"<td[^>]*>(.*?)</td>", row, flags=re.S)]
                if tds:
                    nm = tds[0]
                    if nm.endswith(" " + code):
                        nm = nm[: -len(code) - 1].strip()
                    nm = nm.replace("&amp;", "&").replace("&#039;", "'")
                    names[code.lower()] = f"{code}: {nm}" if nm else code
    except Exception:
        pass
    return names


def _ensure_ptcg_db_dir(ptcg_db_dir: str | None) -> tuple[str, bool]:
    if ptcg_db_dir and os.path.isdir(os.path.join(ptcg_db_dir, "data_jp")):
        return ptcg_db_dir, False
    tmp_dir = tempfile.mkdtemp(prefix="ptcg_db_")
    print(f"  Clonando sparse data_jp y data_tc de type-null/PTCG-database en {tmp_dir}...")
    subprocess.run(
        ["git", "clone", "--depth", "1", "--filter=blob:none", "--sparse",
         "https://github.com/type-null/PTCG-database.git", tmp_dir],
        check=True,
    )
    subprocess.run(["git", "-C", tmp_dir, "sparse-checkout", "set", "data_jp", "data_tc"], check=True)
    return tmp_dir, True


def _infer_especial_and_trainer_asian(name: str, card_type: str, stage_raw: str, rule_box: str | None) -> tuple[str, str]:
    especial = "Normal"
    trainer = "Ninguno"
    ct = str(card_type or "").lower()
    if any(k in ct for k in ("supporter", "サポート", "支援者")):
        trainer = "Supporter"
    elif any(k in ct for k in ("stadium", "スタジアム", "競技場")):
        trainer = "Stadium"
    elif any(k in ct for k in ("tool", "どうぐ", "道具")):
        trainer = "Pokémon Tool"
    elif any(k in ct for k in ("item", "グッズ", "物品", "trainer", "トレーナーズ")):
        trainer = "Item"

    rb = str(rule_box or "")
    n = str(name or "")
    if n.endswith("VMAX") or "VMAX" in rb:
        especial = "VMAX"
    elif n.endswith("VSTAR") or "VSTAR" in rb:
        especial = "VSTAR"
    elif n.endswith("V-UNION") or "V-UNION" in rb:
        especial = "V-UNION"
    elif n.endswith("GX") or "GX" in rb:
        especial = "GX"
    elif n.endswith("ex") or "【ex】" in rb or "ポケモンex" in rb:
        especial = "ex"
    elif n.endswith("EX") or "EX" in rb:
        especial = "EX"
    elif n.endswith("V") or "ポケモンV" in rb:
        especial = "V"
    elif "ACE SPEC" in rb or "ACE SPEC" in ct:
        especial = "ACE SPEC"
    elif "かがやく" in n or "光輝" in n:
        especial = "Radiant"
    return especial, trainer


def sync_type_null_jp_and_tc(conn: sqlite3.Connection, ptcg_db_dir: str | None = None):
    print("\n[Stage B] Sincronizando sets oficiales JP (329 sets) y TW (134 sets) desde type-null/PTCG-database...")
    repo_dir, should_cleanup = _ensure_ptcg_db_dir(ptcg_db_dir)
    jp_set_names = _fetch_limitless_jp_set_names()
    cur = conn.cursor()

    try:
        # --- B1: Oficial Japonés (ja) ---
        existing_ja_ids = {
            r[0].lower(): r[0]
            for r in cur.execute("SELECT id_api FROM Cartas WHERE idioma='ja'").fetchall()
        }
        existing_ja_by_sn: dict[tuple[str, str], tuple[int, str]] = {}
        for rid, cid, sid, num, iurl in cur.execute(
            "SELECT id, id_api, set_id, number, image_url FROM Cartas WHERE idioma='ja'"
        ).fetchall():
            if sid and num:
                existing_ja_by_sn[(sid.lower(), _clean_num(num).lower())] = (rid, iurl or "")

        jp_files = glob.glob(os.path.join(repo_dir, "data_jp", "*", "*.json"))
        print(f"  Procesando {len(jp_files):,} archivos oficiales de data_jp (pokemon-card.com)...")

        jp_inserts = []
        jp_updates = []
        seen_jp_sn = set()

        for fp in jp_files:
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    d = json.load(f)
            except Exception:
                continue
            name = str(d.get("name") or "").strip()
            if not name:
                continue
            set_code = str(d.get("set_name") or os.path.basename(os.path.dirname(fp))).strip()
            raw_num = str(d.get("number") or "").strip()
            jp_id = str(d.get("jp_id") or os.path.splitext(os.path.basename(fp))[0]).strip()
            cnum = _clean_num(raw_num)
            img_url = str(d.get("img") or "").strip() or None

            types_list = d.get("types") or []
            if isinstance(types_list, str):
                types_list = [types_list]
            ctype = str(types_list[0]).strip() if types_list else "Desconocido"
            ctype = {"Electric": "Lightning", "Dark": "Darkness", "Steel": "Metal"}.get(ctype, ctype)

            stage = JP_STAGE_MAP.get(str(d.get("stage") or "").strip(), "Ninguno")
            especial, trainer = _infer_especial_and_trainer_asian(
                name, d.get("card_type") or "", d.get("stage") or "", d.get("rule_box")
            )
            raw_rar = str(d.get("rarity") or "").strip().lower()
            rarity = JP_RARITY_MAP.get(raw_rar, "Promo" if "-P" in set_code.upper() else "Desconocida")
            dex_id = _parse_int(d.get("pokedex_number"))
            gen = DEX_ID_TO_GENERATION.get(dex_id) if dex_id else None
            sname = jp_set_names.get(set_code.lower(), set_code)

            sn_key = (set_code.lower(), cnum.lower()) if cnum else None
            # Si ya existe en JA por (set_code, num), enriquecer y actualizar imagen oficial
            if sn_key and sn_key in existing_ja_by_sn:
                rid, old_url = existing_ja_by_sn[sn_key]
                # Preferir pokemon-card.com oficial si el viejo era vacío o Limitless/Scrydex genérico
                new_url = img_url if (img_url and (not old_url or "pokemon-card.com" not in old_url)) else old_url
                jp_updates.append((ctype, rarity, stage, especial, trainer, dex_id, gen, new_url, rid))
                continue

            # Evitar insertar variantes duplicadas dentro del mismo set no-promo
            is_promo_set = set_code.upper().endswith("-P") or set_code.upper() in ("P", "PROMO", "XY-P", "SM-P", "S-P", "SV-P", "M-P")
            if sn_key and not is_promo_set:
                if sn_key in seen_jp_sn:
                    continue
                seen_jp_sn.add(sn_key)

            num_tok = raw_num if raw_num else jp_id
            cid = f"{set_code}-{num_tok}"
            if cid.lower() in existing_ja_ids:
                cid = f"{set_code}-{num_tok}_{jp_id}"
            if cid.lower() in existing_ja_ids:
                continue

            jp_inserts.append((
                cid, "ja", name, ctype, 0.0, rarity, num_tok,
                set_code, sname, stage, especial, trainer, "Ninguno",
                "Desconocido", "normal,reverse,holo", gen, dex_id, img_url,
            ))
            existing_ja_ids[cid.lower()] = cid
            if sn_key:
                existing_ja_by_sn[sn_key] = (-1, img_url or "")

        if jp_inserts:
            cur.executemany(
                """
                INSERT OR IGNORE INTO Cartas (
                    id_api, idioma, nombre, type, price, rarity, number, set_id, set_name,
                    stage, especial_type, trainer, edition, tag, variantes_disponibles,
                    generacion, pokedex_id, image_url
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                jp_inserts,
            )
        valid_jp_updates = [u for u in jp_updates if u[-1] > 0]
        if valid_jp_updates:
            cur.executemany(
                """
                UPDATE Cartas
                SET type = CASE WHEN type IS NULL OR type IN ('', 'Desconocido') THEN ? ELSE type END,
                    rarity = CASE WHEN rarity IS NULL OR rarity IN ('', 'Desconocida', 'Desconocido') THEN ? ELSE rarity END,
                    stage = CASE WHEN stage IS NULL OR stage IN ('', 'Ninguno', 'Desconocido') THEN ? ELSE stage END,
                    especial_type = CASE WHEN especial_type IS NULL OR especial_type IN ('', 'Normal', 'Ninguno') THEN ? ELSE especial_type END,
                    trainer = CASE WHEN trainer IS NULL OR trainer IN ('', 'Ninguno', 'Desconocido') THEN ? ELSE trainer END,
                    pokedex_id = COALESCE(?, pokedex_id),
                    generacion = COALESCE(?, generacion),
                    image_url = COALESCE(?, image_url)
                WHERE id = ?
                """,
                valid_jp_updates,
            )
        conn.commit()
        print(f"  [DB] Japonés oficial (ja): +{len(jp_inserts):,} cartas nuevas insertadas, {len(valid_jp_updates):,} enriquecidas con pokemon-card.com.")

        # --- B2: Oficial Chino Tradicional (zh) ---
        existing_zh_ids = {
            r[0].lower(): r[0]
            for r in cur.execute("SELECT id_api FROM Cartas WHERE idioma='zh'").fetchall()
        }
        existing_zh_by_sn: dict[tuple[str, str], int] = {}
        for rid, cid, sid, num in cur.execute(
            "SELECT id, id_api, set_id, number FROM Cartas WHERE idioma='zh'"
        ).fetchall():
            if sid and num:
                existing_zh_by_sn[(sid.lower(), _clean_num(num).lower())] = rid

        tc_files = sorted(glob.glob(os.path.join(repo_dir, "data_tc", "*", "*.json")))
        print(f"  Procesando {len(tc_files):,} archivos oficiales de data_tc (asia.pokemon-card.com/tw)...")

        tc_inserts = []
        tc_updates = []
        seen_tc_sn = set()

        for fp in tc_files:
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    d = json.load(f)
            except Exception:
                continue
            name = str(d.get("name") or "").strip()
            if not name:
                continue
            set_code = str(d.get("set_name") or os.path.basename(os.path.dirname(fp))).strip()
            set_full = str(d.get("set_full_name") or set_code).strip()
            raw_num = str(d.get("number") or os.path.splitext(os.path.basename(fp))[0]).strip()
            cnum = _clean_num(raw_num)
            img_url = str(d.get("img") or "").strip() or None

            sn_key = (set_code.lower(), cnum.lower()) if cnum else None
            if sn_key and sn_key in seen_tc_sn:
                continue
            if sn_key:
                seen_tc_sn.add(sn_key)

            types_list = d.get("types") or []
            if isinstance(types_list, str):
                types_list = [types_list]
            ctype = str(types_list[0]).strip() if types_list else "Desconocido"
            ctype = {"Electric": "Lightning", "Dark": "Darkness", "Steel": "Metal"}.get(ctype, ctype)

            stage = JP_STAGE_MAP.get(str(d.get("stage") or "").strip(), "Ninguno")
            especial, trainer = _infer_especial_and_trainer_asian(
                name, d.get("card_type") or "", d.get("stage") or "", d.get("rule_box")
            )
            dex_id = _parse_int(d.get("pokedex_number"))
            gen = DEX_ID_TO_GENERATION.get(dex_id) if dex_id else None

            if sn_key and sn_key in existing_zh_by_sn:
                rid = existing_zh_by_sn[sn_key]
                tc_updates.append((set_full, ctype, stage, especial, trainer, dex_id, gen, img_url, rid))
                continue

            cid = f"{set_code}-{raw_num}"
            if cid.lower() in existing_zh_ids:
                continue

            tc_inserts.append((
                cid, "zh", name, ctype, 0.0, "Desconocida", raw_num,
                set_code, set_full, stage, especial, trainer, "Ninguno",
                "Desconocido", "normal,reverse,holo", gen, dex_id, img_url,
            ))
            existing_zh_ids[cid.lower()] = cid

        if tc_inserts:
            cur.executemany(
                """
                INSERT OR IGNORE INTO Cartas (
                    id_api, idioma, nombre, type, price, rarity, number, set_id, set_name,
                    stage, especial_type, trainer, edition, tag, variantes_disponibles,
                    generacion, pokedex_id, image_url
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                tc_inserts,
            )
        if tc_updates:
            cur.executemany(
                """
                UPDATE Cartas
                SET set_name = CASE WHEN set_name IS NULL OR set_name IN ('', 'N/A', 'TCGDex') THEN ? ELSE set_name END,
                    type = CASE WHEN type IS NULL OR type IN ('', 'Desconocido') THEN ? ELSE type END,
                    stage = CASE WHEN stage IS NULL OR stage IN ('', 'Ninguno', 'Desconocido') THEN ? ELSE stage END,
                    especial_type = CASE WHEN especial_type IS NULL OR especial_type IN ('', 'Normal', 'Ninguno') THEN ? ELSE especial_type END,
                    trainer = CASE WHEN trainer IS NULL OR trainer IN ('', 'Ninguno', 'Desconocido') THEN ? ELSE trainer END,
                    pokedex_id = COALESCE(?, pokedex_id),
                    generacion = COALESCE(?, generacion),
                    image_url = COALESCE(?, image_url)
                WHERE id = ?
                """,
                tc_updates,
            )
        conn.commit()
        print(f"  [DB] Chino Tradicional oficial (zh): +{len(tc_inserts):,} cartas nuevas insertadas, {len(tc_updates):,} actualizadas con escaneos oficiales TW.")
    finally:
        if should_cleanup and os.path.isdir(repo_dir):
            shutil.rmtree(repo_dir, ignore_errors=True)


# ==============================================================================
# STAGE C: Enriquecimiento Pokédex multilingüe vía PokeAPI (1-1025 en 8 idiomas)
# ==============================================================================
def backfill_multilingual_pokedex_ids(conn: sqlite3.Connection):
    print("\n[Stage C] Enriqueciendo pokedex_id y generacion multilingüe (JA/ZH-CN/ZH-TW/FR/ES/EN) vía PokeAPI...")
    r = requests.get(
        "https://raw.githubusercontent.com/PokeAPI/pokeapi/master/data/v2/csv/pokemon_species_names.csv",
        headers=HEADERS,
        timeout=20,
    )
    if r.status_code != 200:
        print("  ⚠️ No se pudo descargar pokemon_species_names.csv")
        return

    # Mapear nombre nativo (longitud descendente) -> dex_id
    cjk_names: list[tuple[str, int]] = []
    latin_names: dict[str, int] = {}

    reader = csv.DictReader(io.StringIO(r.text))
    seen_cjk = set()
    for row in reader:
        try:
            dex_id = int(row["pokemon_species_id"])
            lang_id = int(row["local_language_id"])
            nm = str(row["name"] or "").strip()
        except Exception:
            continue
        if not nm or not (1 <= dex_id <= 1025):
            continue
        if lang_id in (1, 4, 11, 12):  # JA, ZH-Hant, JA-Hrkt, ZH-Hans
            if nm not in seen_cjk:
                seen_cjk.add(nm)
                cjk_names.append((nm, dex_id))
        elif lang_id in (5, 6, 7, 8, 9):  # FR, DE, ES, IT, EN
            latin_names[nm.lower()] = dex_id

    # Ordenar nombres CJK de mayor a menor longitud para evitar falsos parciales (ej. ミュウツー antes de ミュウ)
    cjk_names.sort(key=lambda x: -len(x[0]))
    cjk_exact = {nm: dex for nm, dex in cjk_names}

    cur = conn.cursor()
    rows = cur.execute(
        "SELECT id, idioma, nombre, trainer FROM Cartas WHERE pokedex_id IS NULL OR generacion IS NULL"
    ).fetchall()

    updates = []
    for rid, idioma, nombre, trainer in rows:
        if not nombre:
            continue
        if trainer and trainer not in ("Ninguno", "Desconocido", ""):
            continue
        nm_clean = str(nombre).strip()
        dex = None

        if idioma in ("ja", "zh", "zh-cn"):
            # Limpiar sufijos ex / GX / V / VMAX / VSTAR
            stripped = re.sub(r"(?:\s*(?:VMAX|VSTAR|V-UNION|GX|EX|ex|V))+$", "", nm_clean).strip()
            dex = cjk_exact.get(nm_clean) or cjk_exact.get(stripped)
            if dex is None:
                for cand_nm, cand_dex in cjk_names:
                    if len(cand_nm) >= 2 and cand_nm in nm_clean:
                        dex = cand_dex
                        break
        if dex is None:
            low = nm_clean.lower()
            dex = latin_names.get(low)
            if dex is None:
                for tok in re.split(r"[\s\-&/]+", low):
                    if len(tok) >= 4 and tok in latin_names:
                        dex = latin_names[tok]
                        break

        if dex is not None:
            gen = DEX_ID_TO_GENERATION.get(dex)
            updates.append((dex, gen, rid))

    if updates:
        cur.executemany(
            "UPDATE Cartas SET pokedex_id = COALESCE(pokedex_id, ?), generacion = COALESCE(generacion, ?) WHERE id = ?",
            updates,
        )
        conn.commit()
    print(f"  [DB] Pokédex/Generación multilingüe completada en {len(updates):,} cartas adicionales.")


def print_summary(db_path: str, label: str):
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    tot = cur.execute("SELECT COUNT(*) FROM Cartas").fetchone()[0]
    with_img = cur.execute("SELECT COUNT(*) FROM Cartas WHERE image_url IS NOT NULL AND image_url != ''").fetchone()[0]
    with_dex = cur.execute("SELECT COUNT(*) FROM Cartas WHERE pokedex_id IS NOT NULL").fetchone()[0]
    by_lang = cur.execute(
        """
        SELECT idioma, COUNT(*),
               SUM(CASE WHEN image_url IS NOT NULL AND image_url != '' THEN 1 ELSE 0 END),
               SUM(CASE WHEN pokedex_id IS NOT NULL THEN 1 ELSE 0 END),
               COUNT(DISTINCT set_id)
        FROM Cartas GROUP BY idioma ORDER BY COUNT(*) DESC
        """
    ).fetchall()
    sylv = cur.execute(
        """
        SELECT idioma, COUNT(*)
        FROM Cartas
        WHERE pokedex_id = 700
           OR lower(nombre) LIKE '%sylveon%' OR lower(nombre) LIKE '%nymphali%'
           OR nombre LIKE '%ニンフィア%' OR nombre LIKE '%仙子伊布%'
        GROUP BY idioma ORDER BY idioma
        """
    ).fetchall()
    conn.close()

    print(f"\n=== RESUMEN {label} ({db_path}) ===")
    print(f"  Total cartas: {tot:,} | Con image_url: {with_img:,} ({with_img/tot*100:.2f}%) | Con pokedex_id: {with_dex:,}")
    for lang, cnt, img_c, dex_c, sets_c in by_lang:
        print(f"    [{lang:5s}] cartas={cnt:6,} | sets={sets_c:3d} | img_url={img_c:6,} ({img_c/cnt*100:5.1f}%) | pokedex={dex_c:6,}")
    print("  Sylveons por idioma:", sylv)


def main():
    parser = argparse.ArgumentParser(description="Sincroniza catálogos asiáticos (zh-cn, ja oficial, zh oficial) en PokeBinder.")
    parser.add_argument("--chs-json", type=str, default=None, help="Ruta local cacheada de ptcg_chs_infos.json.")
    parser.add_argument("--ptcg-db-dir", type=str, default=None, help="Ruta local del checkout sparse de type-null/PTCG-database.")
    parser.add_argument("--only-seed", action="store_true", help="Actualizar solo PokeDatabase.db del repositorio.")
    args = parser.parse_args()

    t0 = time.perf_counter()
    print("=== PokeBinder Asian Catalogs Sync (CHS zh-cn + JP oficial + TW oficial) ===")

    if not args.only_seed and os.path.exists(DB_PATH):
        os.makedirs(BACKUPS_DIR, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        bkp = os.path.join(BACKUPS_DIR, f"PokeDatabase_backup_preasian_{ts}.db")
        shutil.copy2(DB_PATH, bkp)
        print(f"  [Backup] Respaldo creado en: {bkp}")

    conn = sqlite3.connect(SEED_DB_PATH)
    _ensure_schema(conn)

    sync_simplified_chinese_duanxr(conn, chs_json_path=args.chs_json)
    sync_type_null_jp_and_tc(conn, ptcg_db_dir=args.ptcg_db_dir)
    backfill_multilingual_pokedex_ids(conn)
    conn.close()

    print("\n[Stage D] Normalizando SEED_DB y propagando generaciones...")
    norm_s = normalize_cards_database(SEED_DB_PATH, force=True)
    gen_u, gen_t = populate_generations_in_db(SEED_DB_PATH, force=False)
    print(f"  SEED_DB: norm={norm_s.get('total_updates', 0):,} | gen_new={gen_u:,} ({gen_t:,} total)")
    print_summary(SEED_DB_PATH, "SEED_DB")

    if not args.only_seed and os.path.exists(DB_PATH) and os.path.abspath(DB_PATH) != os.path.abspath(SEED_DB_PATH):
        print("\n[Stage E] Fusionando catálogo asiático hacia USER_DB (preservando cuentas y colecciones)...")
        mres = sync_catalog_from_seed_db(SEED_DB_PATH, DB_PATH)
        print(f"  Merge USER_DB: {mres}")
        normalize_cards_database(DB_PATH, force=True)
        populate_generations_in_db(DB_PATH, force=False)
        print_summary(DB_PATH, "USER_DB")

    print(f"\n[COMPLETADO] Sincronización asiática terminada en {time.perf_counter() - t0:.1f}s.")


if __name__ == "__main__":
    main()
