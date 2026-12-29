"""
Sincronización de imágenes reales diferenciadas por variante (Poké Ball, Master Ball,
Reverse Holo / Mirror Foil, Cosmo Holo) desde TCGCSV (EN cat 3 y JP cat 85) hacia
la tabla `carta_variante_imagenes` de PokeBinder.

Solo guarda URLs verificadas con HTTP 200 reales para evitar 403/placeholders.

Uso:
  python scripts/sync_variant_images.py
"""

from __future__ import annotations

import os
import re
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from MyQtApp.config import DB_PATH, SEED_DB_PATH
from MyQtApp.app.card_data_migration import sync_catalog_from_seed_db
from MyQtApp.app.getImgs import tcgdex_to_pokemontcg_id

HEADERS = {
    "User-Agent": "PokeBinder/2.4 (https://github.com/UnifySuite/PokeBinderInventory)"
}

# Sets clave con escaneos diferenciados de Poké Ball, Master Ball, Mirror Foil, Reverse, Cosmo
TARGET_EN_GROUPS = {
    23821: "sv8pt5",    # Prismatic Evolutions (Poké Ball / Master Ball!)
    24325: "zsv10pt5",  # Black Bolt (Poké Ball / Master Ball!)
    24326: "rsv10pt5",  # White Flare (Poké Ball / Master Ball!)
    23237: "sv3pt5",    # 151
    23353: "sv4pt5",    # Paldean Fates
    23529: "sv6pt5",    # Shrouded Fable
    24380: "me1",       # Mega Evolution
    24448: "me2",       # Phantasmal Flames
    24541: "me2pt5",    # Ascended Heroes
    24587: "me3",       # Perfect Order
    24655: "me4",       # Chaos Rising
    24688: "me5",       # Pitch Black
    24722: "me55",      # 30th Celebration
    24831: "me6",       # Delta Reign
}

TARGET_JP_CODES = {
    "SV8a", "SV2a", "SV11B", "SV11W", "S8b", "S12a", "M2a", "M6a", "SV4a", "S4a", "SM12a",
}


def _clean_num(num: str | None) -> str:
    if not num:
        return ""
    s = str(num).strip()
    if "/" in s:
        s = s.split("/", 1)[0].strip()
    s = s.lstrip("#")
    return (s.lstrip("0") or "0") if s.isdigit() else s


def _classify_variant(prod_name: str) -> str | None:
    low = str(prod_name or "").lower()
    if "master ball" in low or "masterball" in low:
        return "Masterball"
    if "poke ball" in low or "poké ball" in low or "pokeball" in low:
        return "Pokeball"
    if "cosmos" in low or "cosmo holo" in low:
        return "Cosmo Holo"
    if "cracked ice" in low:
        return "Cracked Ice Holo"
    if "confetti" in low:
        return "Confetti Holo"
    if "mirror foil" in low or "reverse holo" in low or "reverse foil" in low:
        return "Holográfica Reverse"
    return None


def _ensure_table(conn: sqlite3.Connection):
    conn.execute(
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
    conn.execute("CREATE INDEX IF NOT EXISTS ix_carta_var_img_lookup ON carta_variante_imagenes (id_api, idioma)")
    conn.commit()


def _verify_tcgplayer_url(pid: int) -> str | None:
    """Verifica rápidamente por HEAD que la imagen de TCGplayer existe y no retorna 403/404."""
    for suffix in ("_in_400x400.jpg", "_200w.jpg"):
        url = f"https://tcgplayer-cdn.tcgplayer.com/product/{pid}{suffix}"
        try:
            r = requests.head(url, headers=HEADERS, timeout=7)
            if r.status_code == 200 and int(r.headers.get("content-length") or 1000) > 400:
                return url
        except Exception:
            continue
    return None


def main():
    t0 = time.perf_counter()
    print("=== PokeBinder Variant Images Sync (TCGCSV EN + JP) ===")

    conn = sqlite3.connect(SEED_DB_PATH)
    _ensure_table(conn)
    cur = conn.cursor()

    # Mapa de cartas existentes en BD para vincular por (idioma, set_id_canon, num_clean) -> [(id_api, nombre)]
    db_cards_by_sn: dict[tuple[str, str, str], list[tuple[str, str]]] = {}
    en_name_by_canon: dict[str, str] = {}
    for cid, lang, sid, num, cname in cur.execute("SELECT id_api, idioma, set_id, number, nombre FROM Cartas").fetchall():
        if not cid or not sid or not num:
            continue
        if (lang or "").lower() == "en" and cname:
            en_name_by_canon[cid.lower()] = cname
            en_name_by_canon[tcgdex_to_pokemontcg_id(cid).lower()] = cname
        cn = _clean_num(num).lower()
        db_cards_by_sn.setdefault((lang, sid.lower(), cn), []).append((cid, cname or ""))
        canon = tcgdex_to_pokemontcg_id(cid)
        if "-" in canon:
            cs, cnum = canon.split("-", 1)
            db_cards_by_sn.setdefault((lang, cs.lower(), _clean_num(cnum).lower()), []).append((cid, cname or ""))

    candidates = []  # (cat_id, target_lang, set_code, num_clean, variante, pid, pname)

    # 1. Descargar productos de los sets EN objetivo
    print(f"  Consultando {len(TARGET_EN_GROUPS)} sets EN en TCGCSV...")
    for gid, set_code in TARGET_EN_GROUPS.items():
        try:
            r = requests.get(f"https://tcgcsv.com/tcgplayer/3/{gid}/products", headers=HEADERS, timeout=20)
            if r.status_code != 200:
                continue
            prods = r.json().get("results", [])
        except Exception:
            continue
        for p in prods:
            var = _classify_variant(p.get("name", ""))
            if not var:
                continue
            ext = {str(e.get("name", "")).lower(): str(e.get("value", "")) for e in (p.get("extendedData") or [])}
            cn = _clean_num(ext.get("number"))
            pid = p.get("productId")
            if cn and pid:
                candidates.append((3, "en", set_code, cn.lower(), var, int(pid), str(p.get("name") or "")))

    # 2. Buscar grupos JP correspondientes en TCGCSV Cat 85
    print("  Consultando sets JP objetivo en TCGCSV (cat 85)...")
    try:
        rg = requests.get("https://tcgcsv.com/tcgplayer/85/groups", headers=HEADERS, timeout=20)
        jp_groups = rg.json().get("results", []) if rg.status_code == 200 else []
    except Exception:
        jp_groups = []

    matched_jp_groups = []
    for g in jp_groups:
        abbr = str(g.get("abbreviation") or "").strip()
        gname = str(g.get("name") or "")
        code = abbr or (gname.split(":", 1)[0].strip() if ":" in gname else "")
        if code in TARGET_JP_CODES:
            matched_jp_groups.append((g["groupId"], code))

    print(f"  Encontrados {len(matched_jp_groups)} grupos JP con variantes: {[c for _, c in matched_jp_groups]}")
    for gid, set_code in matched_jp_groups:
        try:
            r = requests.get(f"https://tcgcsv.com/tcgplayer/85/{gid}/products", headers=HEADERS, timeout=20)
            if r.status_code != 200:
                continue
            prods = r.json().get("results", [])
        except Exception:
            continue
        for p in prods:
            var = _classify_variant(p.get("name", ""))
            if not var:
                continue
            ext = {str(e.get("name", "")).lower(): str(e.get("value", "")) for e in (p.get("extendedData") or [])}
            cn = _clean_num(ext.get("number"))
            pid = p.get("productId")
            if cn and pid:
                candidates.append((85, "ja", set_code, cn.lower(), var, int(pid), str(p.get("name") or "")))

    # Deduplicar por (lang, set_code, num, var)
    dedup = {}
    for item in candidates:
        key = (item[1], item[2].lower(), item[3], item[4])
        if key not in dedup:
            dedup[key] = item
    unique_cands = list(dedup.values())
    print(f"  Candidatos de variantes únicos a verificar: {len(unique_cands):,}. Verificando HTTP 200 en paralelo...")

    verified_rows = []
    ok_cnt = 0
    skip_403 = 0

    def _check(item):
        _cat, lang, scode, cn, var, pid, _pname = item
        url = _verify_tcgplayer_url(pid)
        return item, url

    def _words(s: str) -> set[str]:
        s = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", str(s or "").lower()).replace("-", " ").replace("'", "")
        s = re.sub(r"[^a-z0-9 ]+", " ", s)
        stop = {"cosmos", "cosmo", "holo", "holofoil", "reverse", "mirror", "foil", "poke", "ball", "master", "cracked", "ice", "confetti", "non", "stamped", "promo"}
        return {w for w in s.split() if len(w) >= 2 and not w.isdigit() and w not in stop}

    with ThreadPoolExecutor(max_workers=24) as ex:
        futures = [ex.submit(_check, it) for it in unique_cands]
        for idx, fut in enumerate(as_completed(futures), start=1):
            if idx % 400 == 0 or idx == len(unique_cands):
                print(f"    Verificados {idx}/{len(unique_cands)} ({ok_cnt} OK, {skip_403} sin foto)...")
            item, url = fut.result()
            if not url:
                skip_403 += 1
                continue
            ok_cnt += 1
            _cat, lang, scode, cn, var, _pid, pname = item

            # Vincular con id_api en el idioma nativo (no copiar escaneos JP a ZH)
            target_langs = ("en", "es", "fr", "pt") if lang == "en" else ("ja",)
            pw = _words(pname)
            for tl in target_langs:
                matched_entries = db_cards_by_sn.get((tl, scode.lower(), cn), [])
                for cid, cname in set(matched_entries):
                    ref_en = en_name_by_canon.get(cid.lower()) or en_name_by_canon.get(tcgdex_to_pokemontcg_id(cid).lower()) or cname
                    if re.search(r"[a-zA-Z]", ref_en):
                        cw = _words(ref_en)
                        if cw and pw and not (cw & pw):
                            continue
                    verified_rows.append((cid, tl, var, url))

    if verified_rows:
        cur.executemany(
            """
            INSERT OR REPLACE INTO carta_variante_imagenes (id_api, idioma, variante, image_url)
            VALUES (?, ?, ?, ?)
            """,
            verified_rows,
        )
        conn.commit()

    tot_rows = cur.execute("SELECT COUNT(*) FROM carta_variante_imagenes").fetchone()[0]
    by_var = cur.execute(
        "SELECT variante, COUNT(*) FROM carta_variante_imagenes GROUP BY variante ORDER BY COUNT(*) DESC"
    ).fetchall()
    conn.close()

    print(f"\n  [SEED_DB] carta_variante_imagenes: {tot_rows:,} registros verificados -> {by_var}")

    if os.path.exists(DB_PATH) and os.path.abspath(DB_PATH) != os.path.abspath(SEED_DB_PATH):
        res = sync_catalog_from_seed_db(SEED_DB_PATH, DB_PATH)
        print(f"  [USER_DB] Merge variantes: {res}")

    print(f"[COMPLETADO] Sync de imágenes por variante terminado en {time.perf_counter() - t0:.1f}s.")


if __name__ == "__main__":
    main()
