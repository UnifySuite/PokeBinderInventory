"""
Auditoría y reparación integral de consistencia del catálogo de PokeBinder:
  1. Corrige cartas Pokémon asiáticas falsamente etiquetadas como Trainer por colisiones antiguas.
  2. Verifica todas las URLs de `carta_variante_imagenes` contra TCGCSV (Cat 3 EN + Cat 85 JP)
     eliminando escaneos de cartas distintas (ej. pps-74 Lunatone en Sylveon V, pps-75 Solrock en Sylveon VMAX,
     deckex, ttbb24, sv6pt5 energías, y copias JP->ZH).
  3. Recalcula `Cartas.variantes_disponibles` en sets multi-serie (`pps`, `deckex`, `ttbb*`, `altp`)
     y cartas afectadas por variantes eliminadas.
  4. Corrige `Cartas.image_url` con colisiones de `productId` en TCGplayer (Trainer Kits `tk-*`,
     `SM10`/`SM12` JA, `SV-P` ZH) y colisiones de sets en `pokemon-card.com` (`mG` vs `MG`,
     `svAM`/`svAW`, `sA`, `XY`).
  5. Revalida `pokedex_id`, `generacion` y `stage` de las 158,944 cartas contra PokeAPI (1-1025).
  6. Sincroniza `SEED_DB` -> `USER_DB` (%LOCALAPPDATA%) y elimina archivos locales cacheados obsoletos.

Uso:
  python scripts/fix_pokedex_ids.py
"""

from __future__ import annotations

import csv
import hashlib
import io
import os
import re
import shutil
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import requests

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from MyQtApp.app.card_data_migration import (
    normalize_cards_database,
    sync_catalog_from_seed_db,
)
from MyQtApp.app.getImgs import tcgdex_to_pokemontcg_id
from MyQtApp.app.pokemon_generations import (
    DEX_ID_TO_GENERATION,
    _is_energy_card_name,
    _is_trainer_value,
    detect_card_info,
    populate_generations_in_db,
)
from MyQtApp.config import (
    BACKUPS_DIR,
    DB_PATH,
    IMAGES_DIR,
    IMAGES_HD_DIR,
    IMAGES_WEBP_DIR,
    SEED_DB_PATH,
    VARIANT_DISPLAY_ORDER,
    infer_fallback_variants,
    normalize_variant_name,
)

HEADERS = {
    "User-Agent": "PokeBinder/2.4 (https://github.com/UnifySuite/PokeBinderInventory)"
}

EXTRA_CJK_NAMES: dict[str, int] = {
    "多边兽2型": 233, "多邊獸2型": 233, "多边兽II": 233, "多邊獸II": 233, "3D龍2": 233,
    "多边兽Z": 474, "多邊獸Z": 474, "多边兽乙型": 474, "多邊獸乙型": 474, "3D龍Z": 474,
    "多边兽": 137, "多邊獸": 137, "3D龍": 137,
    "谜拟Q": 778, "謎擬Q": 778, "谜拟丘": 778, "謎擬丘": 778,
    "属性：空": 772, "屬性：空": 772, "属性:空": 772, "屬性:空": 772,
    "魔墙人偶": 122, "魔牆人偶": 122, "吸盤魔偶": 122,
    "踏冰人偶": 866,
    "大葱鸭": 83, "大蔥鴨": 83,
    "凤王": 250, "鳳王": 250,
    "尼多兰": 29, "尼多蘭": 29, "尼多朗": 32,
    "花蓓蓓": 669,
    "仙子精靈": 700, "仙子精灵": 700,
    "ポリゴン2": 233, "ポリゴン２": 233, "ポリゴンZ": 474, "ポリゴンＺ": 474,
    "ニドラン♀": 29, "ニドラン♂": 32,
    "タイプ：ヌル": 772, "タイプ:ヌル": 772,
    "フラベベ": 669, "ホウオウ": 250,
}

_NON_POKEMON_ITEM_KEYWORDS = (
    "spirit link",
    "rotom bike",
    "rotom phone",
    "rotom dex",
    "ソウルリンク",
    "精神連結",
    "精神连接",
    "スマホロトム",
    "ロトムじてんしゃ",
    "ダートじてんしゃ",
)

MULTI_SERIES_NUMBER_COLLISION_SETS = {
    "pps", "deckex", "ttbb22", "ttbb23", "ttbb24", "altp",
    "tk-xy-sy", "tk-xy-b", "tk-xy-latia", "tk-xy-latio", "tk-xy-p", "tk-sm-l", "tk-sm-s",
}

TRAINER_KIT_GROUPS = {
    "tk-xy-sy": 1532,
    "tk-xy-b": 1533,
    "tk-xy-latia": 1536,
    "tk-xy-p": 1796,
    "tk-sm-l": 2069,
    "tk-sm-s": 2208,
}

PID_RE = re.compile(r"tcgplayer-cdn\.tcgplayer\.com/product/(\d+)")


def _is_non_pokemon_item_name(nombre: str) -> bool:
    if not nombre:
        return False
    low = nombre.strip().lower()
    return any(kw in low or kw in nombre for kw in _NON_POKEMON_ITEM_KEYWORDS)


def _clean_num(num: str | None) -> str:
    if not num:
        return ""
    s = str(num).strip()
    if "/" in s:
        s = s.split("/", 1)[0].strip()
    s = s.lstrip("#").replace(" ", "")
    return (s.lstrip("0") or "0").lower() if s.isdigit() else s.lower()


def _norm_words(s: str) -> set[str]:
    s = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", str(s or "").lower())
    s = s.replace("-", " ").replace("'", "").replace("é", "e")
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    stop = {
        "cosmos", "cosmo", "holo", "holofoil", "reverse", "mirror", "foil",
        "poke", "ball", "master", "cracked", "ice", "confetti", "non",
        "stamped", "promo", "staff", "prerelease", "play", "pokemon",
        "prize", "pack", "series", "the", "of", "and",
    }
    return {w for w in s.split() if len(w) >= 2 and not w.isdigit() and w not in stop}


def _sort_variants(vset: set[str] | list[str]) -> str:
    order_idx = {name: i for i, name in enumerate(VARIANT_DISPLAY_ORDER)}
    cleaned = sorted({normalize_variant_name(v) for v in vset if v}, key=lambda x: order_idx.get(x, 999))
    return ",".join(cleaned) if cleaned else "Normal"


def load_pokeapi_species_maps():
    resp = requests.get(
        "https://raw.githubusercontent.com/PokeAPI/pokeapi/master/data/v2/csv/pokemon_species_names.csv",
        headers=HEADERS,
        timeout=25,
    )
    resp.raise_for_status()

    cjk_by_lang: dict[str, dict[str, int]] = {"ja": {}, "zh": {}, "zh-cn": {}}
    all_cjk: dict[str, int] = {}
    fr_names: dict[str, int] = {}
    kata_by_dex: dict[int, str] = {}

    for row in csv.DictReader(io.StringIO(resp.text)):
        try:
            dex = int(row["pokemon_species_id"])
            lid = int(row["local_language_id"])
            nm = str(row["name"] or "").strip()
        except Exception:
            continue
        if not nm or not (1 <= dex <= 1025):
            continue
        if lid in (1, 11):
            cjk_by_lang["ja"][nm] = dex
            all_cjk[nm] = dex
            if lid == 1:
                kata_by_dex[dex] = nm
        elif lid == 4:
            cjk_by_lang["zh"][nm] = dex
            all_cjk[nm] = dex
        elif lid == 12:
            cjk_by_lang["zh-cn"][nm] = dex
            all_cjk[nm] = dex
        elif lid == 5:
            fr_names[nm.lower()] = dex

    for k, v in EXTRA_CJK_NAMES.items():
        all_cjk[k] = v
        for lg in cjk_by_lang:
            cjk_by_lang[lg].setdefault(k, v)

    sorted_cjk = sorted(all_cjk.items(), key=lambda x: -len(x[0]))
    sorted_by_lang = {
        lg: sorted(mp.items(), key=lambda x: -len(x[0]))
        for lg, mp in cjk_by_lang.items()
    }
    return cjk_by_lang, all_cjk, sorted_by_lang, sorted_cjk, fr_names, kata_by_dex


def _detect_cjk_species(
    nombre: str,
    lang: str,
    cjk_by_lang: dict[str, dict[str, int]],
    all_cjk: dict[str, int],
    sorted_by_lang: dict[str, list[tuple[str, int]]],
    sorted_cjk: list[tuple[str, int]],
) -> tuple[str | None, int | None]:
    if not nombre:
        return None, None
    parts = re.split(r"[&＆]", nombre.strip())
    lang_map = cjk_by_lang.get(lang, {})
    lang_sorted = sorted_by_lang.get(lang, [])
    found: list[int] = []

    for part in parts:
        cleaned = re.sub(
            r"(?:\s*(?:VMAX|VSTAR|V-UNION|GX|EX|ex|V|BREAK|LV\.X|δ|☆|★|◇))+$",
            "",
            part.strip(),
            flags=re.IGNORECASE,
        ).strip()
        d = lang_map.get(cleaned) or all_cjk.get(cleaned)
        if d is None:
            for cand, cdex in lang_sorted:
                if len(cand) >= 2 and cand in part:
                    d = cdex
                    break
        if d is None:
            for cand, cdex in sorted_cjk:
                if len(cand) >= 2 and cand in part:
                    d = cdex
                    break
        if d is not None and d not in found:
            found.append(d)

    if not found:
        return None, None
    gens = []
    for d in found:
        g = DEX_ID_TO_GENERATION.get(d)
        if g and g not in gens:
            gens.append(g)
    return (",".join(gens) if gens else None), min(found)


def _detect_fr_species(nombre: str, fr_names: dict[str, int]) -> tuple[str | None, int | None]:
    if not nombre:
        return None, None
    parts = re.split(r"\s*&\s*|\s+et\s+", nombre.strip(), flags=re.IGNORECASE)
    found: list[int] = []
    for part in parts:
        low = part.strip().lower()
        cleaned = re.sub(
            r"(?:[\s\-]+(?:vmax|vstar|v-union|gx|ex|v|turbo|niv\.x|légende|radieux|brillant|obscur))+$",
            "",
            low,
            flags=re.IGNORECASE,
        ).strip()
        d = fr_names.get(cleaned)
        if d is None:
            toks = [t for t in re.split(r"[\s\-/']+", cleaned) if t]
            for tok in reversed(toks):
                if tok in fr_names:
                    d = fr_names[tok]
                    break
        if d is not None and d not in found:
            found.append(d)
    if not found:
        return None, None
    gens = []
    for d in found:
        g = DEX_ID_TO_GENERATION.get(d)
        if g and g not in gens:
            gens.append(g)
    return (",".join(gens) if gens else None), min(found)


def fetch_tcgcsv_catalog_index(needed_pids: set[int]) -> tuple[dict[int, tuple[int, int, str, str, str]], dict[int, list[tuple[int, str, str]]]]:
    """
    Descarga grupos Cat 3 (EN) y Cat 85 (JP) de TCGCSV en paralelo con Session reutilizada.
    Retorna:
      - pid_info[pid] = (cat_id, group_id, group_name, prod_name, number_str)
      - group_prods[group_id] = [(pid, prod_name, clean_num)]
    """
    sess = requests.Session()
    sess.headers.update(HEADERS)
    adapter = requests.adapters.HTTPAdapter(pool_connections=32, pool_maxsize=32)
    sess.mount("https://", adapter)

    g3 = sess.get("https://tcgcsv.com/tcgplayer/3/groups", timeout=15).json().get("results", [])
    g85 = sess.get("https://tcgcsv.com/tcgplayer/85/groups", timeout=15).json().get("results", [])
    all_groups = [(3, int(g["groupId"]), g.get("name", ""), g.get("abbreviation", "")) for g in g3] + [
        (85, int(g["groupId"]), g.get("name", ""), g.get("abbreviation", "")) for g in g85
    ]

    # Mapear grupos JP con colisiones conocidas (mG, svAM, svAW, sA, XY) y Trainer Kits EN
    interesting_gids = set(TRAINER_KIT_GROUPS.values())
    jp_code_to_gid: dict[str, int] = {}
    for cat, gid, gname, abbr in all_groups:
        if cat == 85:
            prefix = gname.split(":", 1)[0].strip() if ":" in gname else abbr.strip()
            if prefix:
                jp_code_to_gid[prefix] = gid
            if abbr:
                jp_code_to_gid.setdefault(abbr.strip(), gid)
            if prefix in ("mG", "svAM", "svAW", "sA", "XY", "XY2", "XY3", "XY4", "XY6", "XY7"):
                interesting_gids.add(gid)

    pid_info: dict[int, tuple[int, int, str, str, str]] = {}
    group_prods: dict[int, list[tuple[int, str, str]]] = {}

    def _fetch(item):
        cat, gid, gname, _abbr = item
        for _ in range(2):
            try:
                r = sess.get(f"https://tcgcsv.com/tcgplayer/{cat}/{gid}/products", timeout=10)
                if r.status_code == 200:
                    p_hits = []
                    g_list = [] if gid in interesting_gids else None
                    for p in r.json().get("results", []):
                        pid = int(p["productId"])
                        ext = {
                            str(e.get("name", "")).lower(): str(e.get("value", ""))
                            for e in (p.get("extendedData") or [])
                        }
                        pnum = ext.get("number", "")
                        pname = str(p.get("name") or "")
                        if pid in needed_pids:
                            p_hits.append((pid, cat, gid, gname, pname, pnum))
                        if g_list is not None and pnum:
                            g_list.append((pid, pname, _clean_num(pnum)))
                    return gid, p_hits, g_list
            except Exception:
                pass
        return gid, [], None

    with ThreadPoolExecutor(max_workers=32) as ex:
        for gid, p_hits, g_list in ex.map(_fetch, all_groups):
            for pid, cat, g_id, gname, pname, pnum in p_hits:
                pid_info[pid] = (cat, g_id, gname, pname, pnum)
            if g_list:
                group_prods[gid] = g_list

    return pid_info, group_prods, jp_code_to_gid


def repair_all(db_path: str) -> tuple[dict, set[tuple[str, str]], set[tuple[str, str, str]]]:
    """
    Repara `db_path` y retorna `(stats, touched_base_images, valid_variant_keys)`.
    """
    cjk_by_lang, all_cjk, sorted_by_lang, sorted_cjk, fr_names, _kata = load_pokeapi_species_maps()

    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        stats = Counter()
        touched_base_imgs: set[tuple[str, str]] = set()

        # ── Paso 1: Desmarcar `trainer` falso en cartas Pokémon asiáticas ──
        asian_trn_rows = cur.execute(
            """
            SELECT id, id_api, idioma, nombre, stage, type, trainer, image_url
            FROM Cartas
            WHERE idioma IN ('ja', 'zh', 'zh-cn')
              AND trainer IS NOT NULL
              AND trainer NOT IN ('', 'Ninguno', 'Desconocido', 'Normal')
            """
        ).fetchall()

        unmark_trn_ids = []
        for rid, cid, lang, nom, stg, ctype, trn, url in asian_trn_rows:
            if _is_energy_card_name(nom or "") or _is_non_pokemon_item_name(nom or ""):
                continue
            # Si tiene nombre de especie Pokémon real (CJK o inglés con sufijo EX/ex/GX/V o nombre exacto)
            _, dex = _detect_cjk_species(nom, lang, cjk_by_lang, all_cjk, sorted_by_lang, sorted_cjk)
            if dex is None:
                # Probar sin pasar trainer para ver si el nombre es un Pokémon real (ej. 'Mega Gengar ex', 'Articuno')
                _, dex = detect_card_info(nom, stage=None, card_type=ctype, trainer=None)
            is_pc_trainer = bool(url and re.search(r"/\d+_[TE]_[A-Z0-9]+\.", url) and (cid.split("-", 1)[0] in url))
            if dex is not None and not is_pc_trainer:
                unmark_trn_ids.append((rid,))
                stats[f"{lang}:restored_pokemon_from_false_trainer"] += 1

        if unmark_trn_ids:
            cur.executemany("UPDATE Cartas SET trainer = 'Ninguno' WHERE id = ?", unmark_trn_ids)
            conn.commit()

        # ── Paso 2: Revalidar `pokedex_id`, `generacion` y `stage` en las 158,944 filas ──
        rows = cur.execute(
            "SELECT id, id_api, idioma, nombre, stage, type, trainer, pokedex_id, generacion FROM Cartas"
        ).fetchall()
        dex_updates = []
        for rid, cid, idioma, nombre, stage, ctype, trainer, cur_dex, cur_gen in rows:
            lang = str(idioma or "es").strip().lower()
            nom = str(nombre or "").strip()

            if _is_trainer_value(trainer) or _is_energy_card_name(nom) or _is_non_pokemon_item_name(nom):
                if cur_dex is not None or cur_gen is not None or stage != "Ninguno":
                    dex_updates.append((None, None, "Ninguno", rid))
                    stats[f"{lang}:cleared_non_pokemon"] += 1
                continue

            if lang in ("ja", "zh", "zh-cn"):
                gen, dex = _detect_cjk_species(nom, lang, cjk_by_lang, all_cjk, sorted_by_lang, sorted_cjk)
                if dex is None:
                    gen, dex = detect_card_info(nom, stage=stage, card_type=ctype, trainer=trainer)
                if dex is not None:
                    if dex != cur_dex or gen != cur_gen:
                        dex_updates.append((dex, gen, stage, rid))
                        stats[f"{lang}:fixed_pokemon_dex"] += 1
                else:
                    if cur_dex is not None or cur_gen is not None:
                        dex_updates.append((None, None, stage, rid))
                        stats[f"{lang}:cleared_unmatched"] += 1
                continue

            gen, dex = detect_card_info(nom, stage=stage, card_type=ctype, trainer=trainer)
            if dex is None and lang == "fr":
                gen, dex = _detect_fr_species(nom, fr_names)
            if dex is not None and (dex != cur_dex or gen != cur_gen):
                dex_updates.append((dex, gen, stage, rid))
                stats[f"{lang}:fixed_pokemon_dex"] += 1

        if dex_updates:
            cur.executemany(
                "UPDATE Cartas SET pokedex_id = ?, generacion = ?, stage = ? WHERE id = ?",
                dex_updates,
            )
            conn.commit()

        # ── Paso 3: Auditar todos los PIDs de TCGplayer en `carta_variante_imagenes` y `Cartas` ──
        var_rows = cur.execute(
            """
            SELECT v.id, v.id_api, v.idioma, v.variante, v.image_url, c.nombre, c.pokedex_id
            FROM carta_variante_imagenes v
            LEFT JOIN Cartas c ON lower(c.id_api)=lower(v.id_api) AND lower(c.idioma)=lower(v.idioma)
            """
        ).fetchall()
        carta_tcgp_rows = cur.execute(
            """
            SELECT id, id_api, idioma, nombre, set_id, number, pokedex_id, trainer, image_url
            FROM Cartas
            WHERE image_url LIKE '%tcgplayer-cdn.tcgplayer.com/product/%'
            """
        ).fetchall()

        needed_pids = set()
        for r in var_rows:
            m = PID_RE.search(r[4] or "")
            if m:
                needed_pids.add(int(m.group(1)))
        for r in carta_tcgp_rows:
            m = PID_RE.search(r[8] or "")
            if m:
                needed_pids.add(int(m.group(1)))

        print(f"  Verificando {len(needed_pids):,} productIds únicos contra TCGCSV...")
        pid_info, group_prods, jp_code_to_gid = fetch_tcgcsv_catalog_index(needed_pids)
        print(f"  Resueltos {len(pid_info):,} / {len(needed_pids):,} PIDs.")

        en_name_by_canon: dict[str, str] = {}
        for cid_e, nom_e in cur.execute("SELECT id_api, nombre FROM Cartas WHERE idioma='en'").fetchall():
            if cid_e and nom_e:
                en_name_by_canon[cid_e.lower()] = nom_e
                en_name_by_canon[tcgdex_to_pokemontcg_id(cid_e).lower()] = nom_e

        def _is_pid_compatible(lang: str, cid: str, cname: str, cdex: int | None, pid: int) -> bool:
            info = pid_info.get(pid)
            if not info:
                return True
            cat, _gid, _gname, pname, _pnum = info
            # Un card ZH no debe tener un escaneo japonés de Cat 85
            if lang == "zh" and cat == 85:
                return False
            # Comparar especie Pokémon si alguno de los dos es un Pokémon
            _, pdex = detect_card_info(pname, stage=None, card_type=None, trainer=None)
            if _is_energy_card_name(pname) or _is_non_pokemon_item_name(pname):
                pdex = None
            if cdex is not None and pdex != int(cdex):
                return False
            if cdex is None and pdex is not None:
                return False
            # Comparar palabras en alfabeto latino
            ref_name = (
                (en_name_by_canon.get(cid.lower()) or en_name_by_canon.get(tcgdex_to_pokemontcg_id(cid).lower()) or cname)
                if lang in ("en", "es", "fr", "pt")
                else cname
            )
            if ref_name and re.search(r"[a-zA-Z]", ref_name) and not re.search(r"[\u3040-\u9fff]", ref_name):
                cw = _norm_words(ref_name)
                pw = _norm_words(pname)
                if cw and pw and not (cw & pw):
                    return False
            return True

        bad_var_ids = []
        affected_card_keys: set[tuple[str, str]] = set()
        for vid, cid, lang, var, url, cname, cdex in var_rows:
            lc = (lang or "en").lower()
            m = PID_RE.search(url or "")
            if lc == "zh":
                bad_var_ids.append((vid,))
                affected_card_keys.add(((cid or "").lower(), lc))
                stats["var_img:deleted_zh_jp_copy"] += 1
                continue
            if m:
                pid = int(m.group(1))
                if not _is_pid_compatible(lc, cid or "", cname or "", cdex, pid):
                    bad_var_ids.append((vid,))
                    affected_card_keys.add(((cid or "").lower(), lc))
                    stats[f"var_img:deleted_mismatch_{lc}"] += 1

        if bad_var_ids:
            cur.executemany("DELETE FROM carta_variante_imagenes WHERE id = ?", bad_var_ids)
            conn.commit()

        # ── Paso 4: Recalcular `variantes_disponibles` en sets multi-serie y cartas afectadas ──
        valid_var_scans: dict[tuple[str, str], set[str]] = defaultdict(set)
        valid_variant_keys: set[tuple[str, str, str]] = set()
        for cid, lang, var in cur.execute("SELECT id_api, idioma, variante FROM carta_variante_imagenes").fetchall():
            if cid and var:
                lc = (lang or "en").lower()
                vn = normalize_variant_name(var)
                valid_var_scans[(cid.lower(), lc)].add(vn)
                valid_variant_keys.add((cid.lower(), lc, vn))

        var_list_updates = []
        for rid, cid, lang, sid, rar, esp, cur_vars in cur.execute(
            "SELECT id, id_api, idioma, set_id, rarity, especial_type, variantes_disponibles FROM Cartas"
        ).fetchall():
            lc = (lang or "es").lower()
            s_low = (sid or "").lower()
            cl = (cid or "").lower()
            if s_low in MULTI_SERIES_NUMBER_COLLISION_SETS or (cl, lc) in affected_card_keys:
                base_v = set(infer_fallback_variants(rarity=rar, especial_type=esp, idioma=lc, set_id=sid))
                base_v |= valid_var_scans.get((cl, lc), set())
                if lc in ("es", "fr", "pt"):
                    canon = tcgdex_to_pokemontcg_id(cid or "").lower()
                    base_v |= valid_var_scans.get((canon, "en"), set())
                new_v_str = _sort_variants(base_v)
                if new_v_str != cur_vars:
                    var_list_updates.append((new_v_str, rid))
                    stats[f"variantes_fixed:{s_low or lc}"] += 1

        if var_list_updates:
            cur.executemany("UPDATE Cartas SET variantes_disponibles = ? WHERE id = ?", var_list_updates)
            conn.commit()

        # ── Paso 5: Corregir `Cartas.image_url` con PID erróneo en TCGplayer ──
        img_fixes = []
        for rid, cid, lang, cname, sid, cnum, cdex, trn, url in carta_tcgp_rows:
            lc = (lang or "en").lower()
            m = PID_RE.search(url or "")
            if not m:
                continue
            pid = int(m.group(1))
            if _is_pid_compatible(lc, cid or "", cname or "", cdex, pid):
                continue

            # Intentar encontrar el PID correcto por (grupo, número, nombre) en Trainer Kits o grupos JP
            replacement_url = None
            s_low = (sid or "").lower()
            cn_clean = _clean_num(cnum)
            ref_name = (
                (en_name_by_canon.get((cid or "").lower()) or cname or "")
                if lc in ("en", "es", "fr", "pt")
                else (cname or "")
            )
            cw = _norm_words(ref_name)
            gid_cand = TRAINER_KIT_GROUPS.get(s_low) or jp_code_to_gid.get(sid or "")
            if gid_cand and gid_cand in group_prods:
                for cand_pid, cand_pname, cand_num in group_prods[gid_cand]:
                    if cand_num == cn_clean:
                        pw = _norm_words(cand_pname)
                        if cw and pw and (cw & pw):
                            replacement_url = f"https://tcgplayer-cdn.tcgplayer.com/product/{cand_pid}_in_400x400.jpg"
                            break

            img_fixes.append((replacement_url, rid))
            touched_base_imgs.add(((cid or "").lower(), lc))
            stats[f"carta_img_tcgp_fixed:{lc}"] += 1

        # ── Paso 6: Corregir colisiones de `pokemon-card.com` en JA (`mG`, `svAM`, `svAW`, `sA`, `XY`) ──
        COLLIDED_JA_SETS = {"mG", "svAM", "svAW", "sA"}
        ja_pc_rows = cur.execute(
            """
            SELECT id, id_api, set_id, number, nombre, pokedex_id, trainer, image_url
            FROM Cartas
            WHERE idioma = 'ja' AND image_url LIKE '%www.pokemon-card.com/%'
            """
        ).fetchall()
        for rid, cid, sid, cnum, cname, cdex, trn, url in ja_pc_rows:
            m = re.search(r"/card_images/large/([^/]+)/\d+_([A-Z])_([A-Z0-9]+)\.", url or "")
            if not m:
                continue
            uset, utype, _urom = m.group(1), m.group(2), m.group(3)
            is_trn = _is_trainer_value(trn)
            type_clash = (cdex is not None and utype != "P") or (is_trn and utype == "P")
            set_clash = (sid in COLLIDED_JA_SETS and uset != sid)
            if not (type_clash or set_clash):
                continue

            replacement_url = None
            gid_cand = jp_code_to_gid.get(sid or "")
            cn_clean = _clean_num(cnum)
            cw = _norm_words(cname or "")
            if gid_cand and gid_cand in group_prods:
                for cand_pid, cand_pname, cand_num in group_prods[gid_cand]:
                    if cand_num == cn_clean:
                        pw = _norm_words(cand_pname)
                        if (cw and pw and (cw & pw)) or not cw:
                            replacement_url = f"https://tcgplayer-cdn.tcgplayer.com/product/{cand_pid}_in_400x400.jpg"
                            break

            img_fixes.append((replacement_url, rid))
            touched_base_imgs.add(((cid or "").lower(), "ja"))
            stats[f"carta_img_pc_fixed:{sid}"] += 1

        if img_fixes:
            cur.executemany("UPDATE Cartas SET image_url = ? WHERE id = ?", img_fixes)
            conn.commit()

        # ── Paso 7: Purgar lote histórico de 100 filas JA insertadas en ES (id 20540..20639),
        #            corregir 3 cartas FR mal catalogadas y fusionar sets ZH duplicados con marca F ──
        has_uc = bool(cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='usuario_carta'").fetchone())
        has_mc = bool(cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='MazoCarta'").fetchone())
        guard = ""
        if has_uc:
            guard += " AND NOT EXISTS (SELECT 1 FROM usuario_carta uc WHERE uc.carta_id = Cartas.id_api AND COALESCE(uc.idioma, 'es') = COALESCE(Cartas.idioma, 'es'))"
        if has_mc:
            guard += " AND NOT EXISTS (SELECT 1 FROM MazoCarta mc WHERE mc.id_api = Cartas.id_api AND COALESCE(mc.idioma, 'es') = COALESCE(Cartas.idioma, 'es'))"

        cur.execute(
            f"""
            DELETE FROM Cartas
            WHERE idioma = 'es'
              AND id BETWEEN 20540 AND 20639
              AND EXISTS (
                  SELECT 1 FROM Cartas AS j
                  WHERE j.idioma = 'ja' AND lower(j.id_api) = lower(Cartas.id_api)
              ){guard}
            """
        )
        if cur.rowcount > 0:
            stats["purged_legacy_jp_in_es"] += cur.rowcount

        # Corregir las 3 entradas FR mal catalogadas en origen (cel25cc-CC005, cel25cc-CC011, 2021swsh-12)
        fr_fixes = [
            ("Léviator Obscur", 130, "Kanto", "Stage 1", "cel25cc-CC005"),
            ("Groudon de la Team Magma", 383, "Hoenn", "Basic", "cel25cc-CC011"),
            ("Ouisticram", 390, "Sinnoh", "Basic", "2021swsh-12"),
        ]
        for f_nom, f_dex, f_gen, f_stg, f_cid in fr_fixes:
            cur.execute(
                "UPDATE Cartas SET nombre = ?, pokedex_id = ?, generacion = ?, stage = ? "
                "WHERE idioma = 'fr' AND id_api = ? AND nombre != ?",
                (f_nom, f_dex, f_gen, f_stg, f_cid, f_nom),
            )
            if cur.rowcount > 0:
                stats["fr_catalog_mismatches_fixed"] += cur.rowcount
                touched_base_imgs.add((f_cid.lower(), "fr"))

        # Fusionar sets ZH duplicados con marca de regulación ('SV3 F'->'SV3', 'SV2a F'->'SV2a', 'SV9aF'->'SV9a', 'SVP1 F'->'SVP1')
        for canon_set, dup_set in (("SV3", "SV3 F"), ("SV2a", "SV2a F"), ("SV9a", "SV9aF"), ("SVP1", "SVP1 F")):
            dup_rows = cur.execute(
                "SELECT id, id_api, number, nombre, type, rarity, set_name, stage, especial_type, trainer, generacion, pokedex_id, image_url "
                "FROM Cartas WHERE idioma = 'zh' AND set_id = ?",
                (dup_set,),
            ).fetchall()
            if not dup_rows:
                continue
            canon_by_num = {
                r[0]: (r[1], r[2], r[3])
                for r in cur.execute(
                    "SELECT number, id, id_api, image_url FROM Cartas WHERE idioma = 'zh' AND set_id = ?",
                    (canon_set,),
                ).fetchall()
            }
            for d_row in dup_rows:
                d_id, _d_cid, d_num, d_nom, d_type, d_rar, d_sname, d_stg, d_esp, d_trn, d_gen, d_dex, d_url = d_row
                if d_num in canon_by_num:
                    c_rid, c_cid, c_url = canon_by_num[d_num]
                    if d_url and d_url != c_url and "asia.pokemon-card.com/tw" in d_url:
                        cur.execute(
                            "UPDATE Cartas SET image_url = ?, set_name = COALESCE(NULLIF(?, ''), set_name) WHERE id = ?",
                            (d_url, d_sname, c_rid),
                        )
                        touched_base_imgs.add((c_cid.lower(), "zh"))
                        stats[f"zh_tw_img_upgraded:{canon_set}"] += 1
                else:
                    new_cid = f"{canon_set}-{d_num}"
                    cur.execute(
                        "UPDATE Cartas SET id_api = ?, set_id = ? WHERE id = ? "
                        "AND NOT EXISTS (SELECT 1 FROM Cartas c2 WHERE c2.idioma='zh' AND lower(c2.id_api)=lower(?))",
                        (new_cid, canon_set, d_id, new_cid),
                    )
                    if cur.rowcount > 0:
                        stats[f"zh_tw_extra_merged:{canon_set}"] += 1
            cur.execute(f"DELETE FROM Cartas WHERE idioma = 'zh' AND set_id = ?{guard}", (dup_set,))
            if cur.rowcount > 0:
                stats[f"zh_dup_set_purged:{dup_set}"] += cur.rowcount

        # Normalizar set_id='SV' en promos SV-P de ZH y limpiar URLs JP colisionantes en ZH
        cur.execute(
            "UPDATE Cartas SET set_id = 'SV-P' WHERE idioma = 'zh' AND set_id = 'SV' AND id_api LIKE 'SV-P-%'"
        )
        if cur.rowcount > 0:
            stats["zh_svp_set_id_fixed"] += cur.rowcount
        for r_id, r_cid in cur.execute(
            "SELECT id, id_api FROM Cartas WHERE idioma = 'zh' AND ("
            "image_url LIKE '%images.pokemontcg.io/%' OR "
            "(id_api = 'SV-P-56' AND image_url LIKE '%limitlesstcg.%/tpc/%')"
            ")"
        ).fetchall():
            cur.execute("UPDATE Cartas SET image_url = NULL WHERE id = ?", (r_id,))
            touched_base_imgs.add((r_cid.lower(), "zh"))
            stats["zh_bad_cross_lang_url_cleared"] += 1

        conn.commit()
        return dict(stats), touched_base_imgs, valid_variant_keys
    finally:
        conn.close()


def clean_stale_local_images(
    touched_base_imgs: set[tuple[str, str]],
    valid_variant_keys: set[tuple[str, str, str]],
    en_variant_ids: set[tuple[str, str]],
) -> list[str]:
    """
    Elimina de `assets/images`, `assets/images_hd` y `assets/images_webp` cualquier archivo
    local cacheado de variante (`_var_`) o base que haya quedado inválido tras la limpieza.
    """
    removed = []
    slug_to_var = {}
    for vname in VARIANT_DISPLAY_ORDER:
        slug = "".join(c for c in vname.lower().replace(" ", "_") if c.isalnum() or c == "_")
        if slug:
            slug_to_var[slug] = vname

    var_file_re = re.compile(r"^.+_([a-z0-9.\-]+)_var_([\w]+?)(?:_hires)?\.(?:webp|png|jpg)$", re.IGNORECASE | re.UNICODE)
    base_file_re = re.compile(r"^.+_([a-z0-9.\-]+?)(?:_hires)?\.(?:webp|png|jpg)$", re.IGNORECASE)

    for root_dir in (IMAGES_DIR, IMAGES_HD_DIR, IMAGES_WEBP_DIR):
        if not root_dir or not os.path.isdir(root_dir):
            continue
        for dirpath, _dirs, files in os.walk(root_dir):
            rel_dir = os.path.relpath(dirpath, root_dir).replace("\\", "/").strip("/").lower()
            lang_folder = rel_dir.split("/", 1)[0] if rel_dir and rel_dir != "." else "en"
            for fname in files:
                fpath = os.path.join(dirpath, fname)
                mv = var_file_re.match(fname)
                if mv:
                    cid_l = mv.group(1).lower()
                    vslug = mv.group(2).lower()
                    vname = slug_to_var.get(vslug)
                    canon_l = tcgdex_to_pokemontcg_id(cid_l).lower()
                    keep = False
                    if vname:
                        if (cid_l, lang_folder, vname) in valid_variant_keys:
                            keep = True
                        elif lang_folder in ("en", "es", "fr", "pt") and (
                            (cid_l, vname) in en_variant_ids or (canon_l, vname) in en_variant_ids
                        ):
                            keep = True
                    if not keep:
                        try:
                            os.remove(fpath)
                            removed.append(fpath)
                        except OSError:
                            pass
                    continue

                mb = base_file_re.match(fname)
                if mb:
                    cid_l = mb.group(1).lower()
                    if (cid_l, lang_folder) in touched_base_imgs:
                        try:
                            os.remove(fpath)
                            removed.append(fpath)
                        except OSError:
                            pass

    # Purgar archivos cacheados en zh/ o zh-cn/ cuyo MD5 sea idéntico a un escaneo de ja/ o en/
    ref_md5s: set[str] = set()
    for root_dir in (IMAGES_DIR, IMAGES_HD_DIR):
        if not root_dir or not os.path.isdir(root_dir):
            continue
        for ref_lg in ("ja", "en", "es"):
            lg_dir = os.path.join(root_dir, ref_lg)
            if not os.path.isdir(lg_dir):
                continue
            for fn in os.listdir(lg_dir):
                fp = os.path.join(lg_dir, fn)
                if os.path.isfile(fp):
                    try:
                        with open(fp, "rb") as fh:
                            ref_md5s.add(hashlib.md5(fh.read()).hexdigest())
                    except OSError:
                        pass
    if ref_md5s:
        for root_dir in (IMAGES_DIR, IMAGES_HD_DIR):
            if not root_dir or not os.path.isdir(root_dir):
                continue
            for zh_lg in ("zh", "zh-cn"):
                lg_dir = os.path.join(root_dir, zh_lg)
                if not os.path.isdir(lg_dir):
                    continue
                for fn in os.listdir(lg_dir):
                    fp = os.path.join(lg_dir, fn)
                    if not os.path.isfile(fp):
                        continue
                    try:
                        with open(fp, "rb") as fh:
                            digest = hashlib.md5(fh.read()).hexdigest()
                        if digest in ref_md5s:
                            os.remove(fp)
                            removed.append(fp)
                    except OSError:
                        pass

    return removed


def main():
    t0 = time.perf_counter()
    print("=== Reparación integral de consistencia (Imágenes, Variantes y Pokédex) ===")

    if os.path.exists(DB_PATH):
        os.makedirs(BACKUPS_DIR, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        bkp = os.path.join(BACKUPS_DIR, f"PokeDatabase_backup_pre_consistency_{ts}.db")
        shutil.copy2(DB_PATH, bkp)
        print(f"  [Backup] Respaldo creado en: {bkp}")

    print(f"\n[1/4] Reparando SEED_DB: {SEED_DB_PATH}")
    stats, touched_base, valid_var_keys = repair_all(SEED_DB_PATH)
    for k, v in sorted(stats.items()):
        print(f"    {k}: {v:,}")

    norm_s = normalize_cards_database(SEED_DB_PATH, force=True)
    gen_u, gen_t = populate_generations_in_db(SEED_DB_PATH, force=False)
    print(f"  Normalización SEED_DB (v{norm_s.get('user_version')}): updates={norm_s.get('total_updates', 0):,} | gen_fill={gen_u:,} ({gen_t:,})")

    if os.path.exists(DB_PATH) and os.path.abspath(DB_PATH) != os.path.abspath(SEED_DB_PATH):
        print(f"\n[2/4] Sincronizando SEED_DB -> USER_DB: {DB_PATH}")
        sync_res = sync_catalog_from_seed_db(SEED_DB_PATH, DB_PATH)
        print(f"  sync_catalog_from_seed_db: {sync_res}")
        norm_u = normalize_cards_database(DB_PATH, force=True)
        populate_generations_in_db(DB_PATH, force=False)
        print(f"  Normalización USER_DB (v{norm_u.get('user_version')}): updates={norm_u.get('total_updates', 0):,}")

    print("\n[3/4] Limpiando imágenes locales cacheadas obsoletas...")
    en_var_ids = {(cid, vname) for (cid, lc, vname) in valid_var_keys if lc == "en"}
    removed_files = clean_stale_local_images(touched_base, valid_var_keys, en_var_ids)
    print(f"  Archivos locales obsoletos eliminados: {len(removed_files)}")
    for rf in removed_files:
        print(f"    - {rf}")

    print(f"\n[4/4] Completado en {time.perf_counter() - t0:.2f}s.")


if __name__ == "__main__":
    main()
