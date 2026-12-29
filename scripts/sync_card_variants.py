"""
Sincronización integral de variantes reales por carta (`Cartas.variantes_disponibles`)
y escaneos adicionales por variante (`carta_variante_imagenes`) desde TCGCSV (EN Cat 3 + JP Cat 85)
más reglas físicas exactas por era/rareza/idioma.

Reemplaza el placeholder genérico 'normal,reverse,holo' por las variantes reales que existen
para cada carta individual (ej. Sylveon sv08.5-040 -> Holográfica,Holográfica Reverse,Pokeball,Masterball;
Sylveon ex SIR sv08.5-156 -> Full Art; Sylveon ex Double Rare sv08.5-041 -> Holográfica).

Uso:
  python scripts/sync_card_variants.py
"""

from __future__ import annotations

import os
import re
import sqlite3
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from MyQtApp.config import (
    DB_PATH,
    SEED_DB_PATH,
    VARIANT_DISPLAY_ORDER,
    infer_fallback_variants,
    normalize_variant_name,
)
from MyQtApp.app.card_data_migration import sync_catalog_from_seed_db
from MyQtApp.app.getImgs import (
    SET_TO_LIMITLESS_CODE,
    TCGDEX_TO_PTCG_SET_MAP,
    tcgdex_to_pokemontcg_id,
)

HEADERS = {
    "User-Agent": "PokeBinder/2.4 (https://github.com/UnifySuite/PokeBinderInventory)"
}

_SEALED_KEYWORDS = (
    "booster box", "booster pack", "booster bundle", "elite trainer box", "etb",
    "case of", "display box", "blister", "collection box", "premium collection",
    "tin ", " tin", "mini tin", "deck box", "sleeves", "playmat", "binder",
    "portfolio", "code card", "coin ", "dice ", "acrylic", "sticker",
    "theme deck", "battle deck", "starter deck", "build & battle", "prerelease kit",
    "gift box", "special set", "file set", "card file", "jumbo", "oversized",
    "box topper", "sealed", "pack art", "art set", "empty ",
)

EXPLICIT_EN_GROUP_TO_SET = {
    23821: "sv8pt5",
    24325: "zsv10pt5",
    24326: "rsv10pt5",
    23237: "sv3pt5",
    23353: "sv4pt5",
    23529: "sv6pt5",
    24380: "me1",
    24448: "me2",
    24541: "me2pt5",
    24587: "me3",
    24655: "me4",
    24688: "me5",
    24722: "me55",
    24831: "me6",
    24955: "me7",
    24451: "mep",
    22872: "svp",
    2545: "swshp",
    1861: "smp",
    1451: "xyp",
    23306: "mcd23",
    24163: "mcd24",
    24938: "mcd26",
    1532: "tk-xy-sy",
    1533: "tk-xy-b",
    1536: "tk-xy-latia",
    1796: "tk-xy-p",
    2069: "tk-sm-l",
    2208: "tk-sm-s",
    23561: "ttbb24",
    23266: "ttbb23",
    3179: "ttbb22",
    1938: "altp",
    1840: "deckex",
    22880: "pps",
}


def _norm_set_name(s: str) -> str:
    s = str(s or "").lower()
    s = re.sub(r"^[a-z0-9.\-]+\s*:\s*", "", s)
    s = s.replace("—", " ").replace("-", " ").replace("&", "and")
    s = re.sub(r"[^a-z0-9 ]+", "", s)
    return re.sub(r"\s+", " ", s).strip()


def _clean_num(num: str | None) -> str:
    if not num:
        return ""
    s = str(num).strip()
    if "/" in s:
        s = s.split("/", 1)[0].strip()
    s = s.lstrip("#").replace(" ", "")
    return (s.lstrip("0") or "0").lower() if s.isdigit() else s.lower()


def _is_full_art_rarity(rarity: str | None) -> bool:
    r = str(rarity or "").strip().lower()
    return any(
        k in r
        for k in (
            "illustration rare", "special illustration", "special art rare", "art rare",
            "ultra rare", "rare ultra", "hyper rare", "rare rainbow", "rare secret",
            "shiny ultra", "trainer gallery", "galarian gallery", "character rare",
            "character super rare",
        )
    )


def _classify_special_product_variant(prod_name: str) -> str | None:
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
    if "non-holo" in low or "non holo" in low:
        return "Normal"
    return None


def _is_single_card_product(prod: dict) -> tuple[bool, dict[str, str]]:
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
    if not ext.get("number"):
        return False, ext
    return True, ext


def _fetch_group_data(cat_id: int, gid: int) -> tuple[int, list[dict], list[dict]]:
    prods, prices = [], []
    for attempt in range(2):
        try:
            rp = requests.get(f"https://tcgcsv.com/tcgplayer/{cat_id}/{gid}/products", headers=HEADERS, timeout=20)
            if rp.status_code == 200:
                prods = rp.json().get("results", [])
                break
        except Exception:
            time.sleep(0.3 * (attempt + 1))
    for attempt in range(2):
        try:
            rpr = requests.get(f"https://tcgcsv.com/tcgplayer/{cat_id}/{gid}/prices", headers=HEADERS, timeout=20)
            if rpr.status_code == 200:
                prices = rpr.json().get("results", [])
                break
        except Exception:
            time.sleep(0.3 * (attempt + 1))
    return gid, prods, prices


def _verify_tcgplayer_url(pid: int) -> str | None:
    for suffix in ("_in_400x400.jpg", "_200w.jpg"):
        url = f"https://tcgplayer-cdn.tcgplayer.com/product/{pid}{suffix}"
        try:
            r = requests.head(url, headers=HEADERS, timeout=7)
            if r.status_code == 200 and int(r.headers.get("content-length") or 1000) > 400:
                return url
        except Exception:
            continue
    return None


def _norm_card_words(s: str) -> set[str]:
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


def _names_compatible(db_en_name: str, tcgcsv_prod_name: str) -> bool:
    if not db_en_name or not tcgcsv_prod_name:
        return True
    if not re.search(r"[a-zA-Z]", db_en_name):
        return True
    cw = _norm_card_words(db_en_name)
    pw = _norm_card_words(tcgcsv_prod_name)
    if not cw or not pw:
        return True
    return bool(cw & pw)


def _sort_variants(vset: set[str] | list[str]) -> str:
    order_idx = {name: i for i, name in enumerate(VARIANT_DISPLAY_ORDER)}
    cleaned = sorted({normalize_variant_name(v) for v in vset if v}, key=lambda x: order_idx.get(x, 999))
    return ",".join(cleaned) if cleaned else "Normal"


def main():
    t0 = time.perf_counter()
    print("=== PokeBinder Real Card Variants Sync ===")

    conn = sqlite3.connect(SEED_DB_PATH)
    cur = conn.cursor()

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

    all_cards = cur.execute(
        "SELECT id, id_api, idioma, set_id, set_name, number, rarity, especial_type, nombre FROM Cartas"
    ).fetchall()
    print(f"  Cartas totales en SEED_DB: {len(all_cards):,}")

    en_name_by_canon: dict[str, str] = {}
    for row in all_cards:
        if (row[2] or "").lower() == "en" and row[1] and row[8]:
            en_name_by_canon[row[1].lower()] = row[8]
            en_name_by_canon[tcgdex_to_pokemontcg_id(row[1]).lower()] = row[8]

    # Índices para matching de sets EN/internacionales y JA/asiáticos
    en_sid_exact: dict[str, set[str]] = defaultdict(set)
    en_name_to_sids: dict[str, set[str]] = defaultdict(set)
    ja_sid_exact: dict[str, set[str]] = defaultdict(set)

    # Mapa de cartas por (is_asian_code, canon_set_lower, clean_num) -> list of row tuples
    intl_cards_by_sn: dict[tuple[str, str], list[tuple]] = defaultdict(list)
    asian_cards_by_sn: dict[tuple[str, str], list[tuple]] = defaultdict(list)

    for row in all_cards:
        row_id, cid, lang, sid, sname, num, rarity, esp, _cname = row
        lang_c = (lang or "es").lower()
        if lang_c == "zh-cn":
            continue
        cn = _clean_num(num or (cid.split("-", 1)[1] if cid and "-" in cid else ""))
        if not cn:
            continue

        if lang_c in ("en", "es", "fr", "pt"):
            if sid:
                s_low = sid.lower()
                canon_sid = tcgdex_to_pokemontcg_id(f"{sid}-1").split("-", 1)[0].lower()
                en_sid_exact[s_low].add(canon_sid)
                en_sid_exact[canon_sid].add(canon_sid)
                if lang_c == "en" and sname:
                    nn = _norm_set_name(sname)
                    if nn:
                        en_name_to_sids[nn].add(canon_sid)
                intl_cards_by_sn[(canon_sid, cn)].append(row)
                intl_cards_by_sn[(s_low, cn)].append(row)
            if cid and "-" in cid:
                c_canon = tcgdex_to_pokemontcg_id(cid)
                cs, cnum = c_canon.split("-", 1)
                intl_cards_by_sn[(cs.lower(), _clean_num(cnum))].append(row)
        elif lang_c in ("ja", "zh"):
            if sid:
                s_low = sid.lower()
                ja_sid_exact[s_low].add(s_low)
                asian_cards_by_sn[(s_low, cn)].append(row)

    abbr_to_canon_sids: dict[str, set[str]] = defaultdict(set)
    for sid, lcode in SET_TO_LIMITLESS_CODE.items():
        canon = tcgdex_to_pokemontcg_id(f"{sid}-1").split("-", 1)[0].lower()
        abbr_to_canon_sids[lcode.lower()].add(canon)
        abbr_to_canon_sids[lcode.lower()].add(sid.lower())
    for td_sid, pt_sid in TCGDEX_TO_PTCG_SET_MAP.items():
        if pt_sid.lower() in SET_TO_LIMITLESS_CODE:
            lcode = SET_TO_LIMITLESS_CODE[pt_sid.lower()].lower()
            abbr_to_canon_sids[lcode].add(pt_sid.lower())
            abbr_to_canon_sids[lcode].add(td_sid.lower())

    # 1. Resolver grupos EN (Cat 3)
    g3 = requests.get("https://tcgcsv.com/tcgplayer/3/groups", headers=HEADERS, timeout=20).json().get("results", [])
    en_group_targets: dict[int, set[str]] = {}
    for g in g3:
        gid = int(g["groupId"])
        sids = set()
        if gid in EXPLICIT_EN_GROUP_TO_SET:
            exp_s = EXPLICIT_EN_GROUP_TO_SET[gid].lower()
            sids.add(exp_s)
            sids |= en_sid_exact.get(exp_s, set())
        abbr = str(g.get("abbreviation") or "").strip().lower()
        gname = _norm_set_name(g.get("name") or "")
        if abbr and abbr in abbr_to_canon_sids:
            sids |= abbr_to_canon_sids[abbr]
        if abbr and abbr in en_sid_exact:
            sids |= en_sid_exact[abbr]
        if gname and gname in en_name_to_sids:
            sids |= en_name_to_sids[gname]
        if sids:
            en_group_targets[gid] = sids

    # 2. Resolver grupos JP (Cat 85)
    g85 = requests.get("https://tcgcsv.com/tcgplayer/85/groups", headers=HEADERS, timeout=20).json().get("results", [])
    jp_group_targets: dict[int, set[str]] = {}
    for g in g85:
        gid = int(g["groupId"])
        abbr = str(g.get("abbreviation") or "").strip().lower()
        raw_name = str(g.get("name") or "")
        prefix = raw_name.split(":", 1)[0].strip().lower() if ":" in raw_name else ""
        sids = set()
        if abbr and abbr in ja_sid_exact:
            sids |= ja_sid_exact[abbr]
        if prefix and prefix in ja_sid_exact:
            sids |= ja_sid_exact[prefix]
        if sids:
            jp_group_targets[gid] = sids

    print(f"  Descargando SKUs de variantes en paralelo: {len(en_group_targets)} sets EN + {len(jp_group_targets)} sets JP...")

    intl_variants_map: dict[tuple[str, str], set[str]] = defaultdict(set)
    asian_variants_map: dict[tuple[str, str], set[str]] = defaultdict(set)

    existing_var_imgs = {
        (r[0].lower(), r[1].lower(), r[2])
        for r in cur.execute("SELECT id_api, idioma, variante FROM carta_variante_imagenes").fetchall()
    }
    new_img_candidates: dict[tuple[str, str, str, str], tuple[int, str]] = {}  # (domain, sid, cn, var) -> (pid, pname)

    def _process_group_results(domain: str, sids: set[str], prods: list[dict], prices: list[dict]):
        subtypes_by_pid: dict[int, set[str]] = defaultdict(set)
        for pr in prices:
            pid = pr.get("productId")
            st = str(pr.get("subTypeName") or "").strip()
            if pid and st:
                subtypes_by_pid[int(pid)].add(st)

        target_map = intl_variants_map if domain == "intl" else asian_variants_map
        for p in prods:
            ok, ext = _is_single_card_product(p)
            if not ok:
                continue
            cn = _clean_num(ext.get("number"))
            if not cn:
                continue
            pid = int(p["productId"])
            pname = str(p.get("name") or "")
            prar = ext.get("rarity") or ""
            is_fa = _is_full_art_rarity(prar)

            spec_var = _classify_special_product_variant(pname)
            found_vars: set[str] = set()
            if spec_var:
                found_vars.add(spec_var)
                if spec_var != "Normal":
                    for s in sids:
                        cand_key = (domain, s, cn, spec_var)
                        if cand_key not in new_img_candidates:
                            new_img_candidates[cand_key] = (pid, pname)
            else:
                sts = subtypes_by_pid.get(pid, set())
                for st in sts:
                    stl = st.lower()
                    if "1st edition" in stl:
                        found_vars.add("1ª Edición")
                    elif "reverse" in stl:
                        found_vars.add("Holográfica Reverse")
                    elif "holofoil" in stl:
                        found_vars.add("Full Art" if is_fa else "Holográfica")
                    elif stl in ("normal", "unlimited"):
                        found_vars.add("Normal")
                if not found_vars:
                    found_vars.add("Full Art" if is_fa else ("Holográfica" if "holo" in prar.lower() else "Normal"))

            for s in sids:
                target_map[(s, cn)] |= found_vars

    tasks = [(3, "intl", gid, sids) for gid, sids in en_group_targets.items()] + [
        (85, "asian", gid, sids) for gid, sids in jp_group_targets.items()
    ]

    with ThreadPoolExecutor(max_workers=24) as ex:
        fut_map = {ex.submit(_fetch_group_data, cat_id, gid): (domain, sids) for cat_id, domain, gid, sids in tasks}
        done_cnt = 0
        for fut in as_completed(fut_map):
            done_cnt += 1
            if done_cnt % 150 == 0 or done_cnt == len(tasks):
                print(f"    Procesados {done_cnt}/{len(tasks)} grupos TCGCSV...")
            domain, sids = fut_map[fut]
            _gid, prods, prices = fut.result()
            if prods:
                _process_group_results(domain, sids, prods, prices)

    # 3. Verificar nuevos escaneos reales de variantes que aún no estén en carta_variante_imagenes
    pids_to_verify: dict[int, list[tuple[str, str, str, str, str]]] = defaultdict(list)
    for (domain, sid, cn, var), (pid, pname) in new_img_candidates.items():
        matched_rows = intl_cards_by_sn.get((sid, cn), []) if domain == "intl" else asian_cards_by_sn.get((sid, cn), [])
        needs_check = False
        for r in matched_rows:
            ref_en = en_name_by_canon.get(r[1].lower()) or en_name_by_canon.get(tcgdex_to_pokemontcg_id(r[1]).lower()) or r[8]
            if not _names_compatible(ref_en, pname):
                continue
            if (r[1].lower(), (r[2] or "en").lower(), var) not in existing_var_imgs:
                needs_check = True
                break
        if needs_check:
            pids_to_verify[pid].append((domain, sid, cn, var, pname))

    if pids_to_verify:
        print(f"  Verificando {len(pids_to_verify):,} candidatos adicionales de imagen por variante...")
        new_var_img_rows = []
        with ThreadPoolExecutor(max_workers=24) as ex:
            vfuts = {ex.submit(_verify_tcgplayer_url, pid): pid for pid in pids_to_verify}
            for fut in as_completed(vfuts):
                pid = vfuts[fut]
                url = fut.result()
                if not url:
                    continue
                for domain, sid, cn, var, pname in pids_to_verify[pid]:
                    matched_rows = (
                        intl_cards_by_sn.get((sid, cn), [])
                        if domain == "intl"
                        else asian_cards_by_sn.get((sid, cn), [])
                    )
                    for r in matched_rows:
                        cid, clang = r[1], (r[2] or "en")
                        ref_en = en_name_by_canon.get(cid.lower()) or en_name_by_canon.get(tcgdex_to_pokemontcg_id(cid).lower()) or r[8]
                        if not _names_compatible(ref_en, pname):
                            continue
                        k = (cid.lower(), clang.lower(), var)
                        if k not in existing_var_imgs:
                            existing_var_imgs.add(k)
                            new_var_img_rows.append((cid, clang, var, url))
        if new_var_img_rows:
            cur.executemany(
                "INSERT OR REPLACE INTO carta_variante_imagenes (id_api, idioma, variante, image_url) VALUES (?, ?, ?, ?)",
                new_var_img_rows,
            )
            conn.commit()
            print(f"  +{len(new_var_img_rows):,} nuevos escaneos reales añadidos a carta_variante_imagenes.")

    # Mapa final de variantes con escaneo confirmado por (id_api_lower, idioma_lower)
    confirmed_scan_vars: dict[tuple[str, str], set[str]] = defaultdict(set)
    for cid, clang, var in cur.execute("SELECT id_api, idioma, variante FROM carta_variante_imagenes").fetchall():
        if cid and var:
            confirmed_scan_vars[(cid.lower(), (clang or "en").lower())].add(normalize_variant_name(var))

    # 4. Calcular variantes_disponibles exactas para las 158,944 cartas
    updates = []
    total_expanded_variants = 0
    for row in all_cards:
        row_id, cid, lang, sid, _sname, num, rarity, esp, _cname = row
        lang_c = (lang or "es").lower()
        vset: set[str] = set()

        if lang_c != "zh-cn":
            cn = _clean_num(num or (cid.split("-", 1)[1] if cid and "-" in cid else ""))
            if lang_c in ("en", "es", "fr", "pt"):
                if sid and cn:
                    s_low = sid.lower()
                    canon_sid = tcgdex_to_pokemontcg_id(f"{sid}-1").split("-", 1)[0].lower()
                    vset |= intl_variants_map.get((canon_sid, cn), set())
                    vset |= intl_variants_map.get((s_low, cn), set())
                if cid and "-" in cid:
                    c_canon = tcgdex_to_pokemontcg_id(cid)
                    cs, cnum = c_canon.split("-", 1)
                    vset |= intl_variants_map.get((cs.lower(), _clean_num(cnum)), set())
            elif lang_c in ("ja", "zh") and sid and cn:
                vset |= asian_variants_map.get((sid.lower(), cn), set())

        # Siempre incluir cualquier variante con escaneo real verificado en BD
        if cid:
            vset |= confirmed_scan_vars.get((cid.lower(), lang_c), set())

        # Si la carta es Full Art / SIR y ya tiene 'Full Art', evitar duplicar 'Holográfica' por mezcla de fuentes
        if "Full Art" in vset and "Holográfica" in vset and _is_full_art_rarity(rarity):
            vset.discard("Holográfica")

        if not vset:
            vset = set(infer_fallback_variants(rarity=rarity, especial_type=esp, idioma=lang_c, set_id=sid))

        var_str = _sort_variants(vset)
        total_expanded_variants += var_str.count(",") + 1
        updates.append((var_str, row_id))

    print(f"  Actualizando variantes_disponibles en {len(updates):,} cartas (total cartas+variantes expandidas: {total_expanded_variants:,})...")
    cur.executemany("UPDATE Cartas SET variantes_disponibles = ? WHERE id = ?", updates)
    conn.commit()

    top_combos = cur.execute(
        "SELECT variantes_disponibles, COUNT(*) FROM Cartas GROUP BY variantes_disponibles ORDER BY COUNT(*) DESC LIMIT 15"
    ).fetchall()
    sylv_check = cur.execute(
        """
        SELECT id_api, idioma, nombre, rarity, variantes_disponibles
        FROM Cartas
        WHERE id_api IN ('sv08.5-040', 'sv08.5-041', 'sv08.5-156', 'sv8pt5-40', 'SV8a-068', 'SV8a-212', 'sm12-155', 'CBB2C-0915')
        ORDER BY id_api, idioma
        """
    ).fetchall()
    tot_var_imgs = cur.execute("SELECT COUNT(*) FROM carta_variante_imagenes").fetchone()[0]
    conn.close()

    print("\n  Distribución top 15 de variantes_disponibles en SEED_DB:")
    for vc, cnt in top_combos:
        print(f"    {cnt:7,d} -> {vc}")
    print("\n  Muestra de Sylveon en SEED_DB:")
    for r in sylv_check:
        print(f"    {r}")
    print(f"\n  Total escaneos reales en carta_variante_imagenes: {tot_var_imgs:,}")

    if os.path.exists(DB_PATH) and os.path.abspath(DB_PATH) != os.path.abspath(SEED_DB_PATH):
        merge_res = sync_catalog_from_seed_db(SEED_DB_PATH, DB_PATH)
        print(f"  [USER_DB] Merge completado: {merge_res}")

    print(f"[COMPLETADO] Sincronización de variantes reales finalizada en {time.perf_counter() - t0:.1f}s.")


if __name__ == "__main__":
    main()
