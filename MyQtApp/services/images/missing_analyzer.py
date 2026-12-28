"""Análisis de cobertura de imágenes locales contra SQLite (puro, sin dependencias de PyQt6)."""

from __future__ import annotations

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import sqlite3
from typing import Callable

from MyQtApp.config import DB_PATH, IMAGES_DIR, IMAGES_WEBP_DIR, normalize_lang_code

try:
    import pokebinder_core as _NATIVE_BACKEND  # type: ignore[import-not-found]
except Exception:
    _NATIVE_BACKEND = None


def clean_card_filename(nombre_archivo: str) -> str:
    """Normaliza un nombre de carta al formato de archivo local sin depender de módulos Qt."""
    raw = str(nombre_archivo or "card").lower().replace(" ", "_")
    cleaned = "".join(c for c in raw if c.isalnum() or c == "_")
    return cleaned or "card"


def scan_local_images(images_dir: str, images_webp_dir: str) -> tuple[dict[str, set[str]], set[str]]:
    """
    Escanea assets/images y assets/images_webp retornando:
    - files_by_lang: {lang_code -> set(filenames_lower)}
    - root_files: set(filenames_lower) en raíz sin subcarpeta de idioma
    Usa el escáner nativo en Rust (`pokebinder_core`) si está disponible.
    """
    if _NATIVE_BACKEND is not None and hasattr(_NATIVE_BACKEND, "scan_local_images_fast"):
        try:
            dirs = [d for d in (images_dir, images_webp_dir) if d]
            by_lang_raw, root_raw = _NATIVE_BACKEND.scan_local_images_fast(dirs)
            files_by_lang: dict[str, set[str]] = defaultdict(set)
            for lang_k, fset in by_lang_raw.items():
                files_by_lang[str(lang_k)] = set(fset)
            return files_by_lang, set(root_raw)
        except Exception:
            pass

    files_by_lang = defaultdict(set)
    root_files: set[str] = set()
    valid_exts = (".webp", ".png", ".jpg", ".jpeg")

    for base_dir in (images_dir, images_webp_dir):
        if not base_dir or not os.path.exists(base_dir):
            continue
        for root, _, files in os.walk(base_dir):
            rel_dir = os.path.relpath(root, base_dir).replace("\\", "/").lower()
            is_root = rel_dir in (".", "")
            lang_folder = rel_dir.split("/")[0] if not is_root else None
            for fname in files:
                fl = fname.lower()
                if not fl.endswith(valid_exts):
                    continue
                if is_root:
                    root_files.add(fl)
                elif lang_folder:
                    files_by_lang[lang_folder].add(fl)

    return files_by_lang, root_files


def analyze_missing_images(
    db_path: str = DB_PATH,
    images_dir: str = IMAGES_DIR,
    images_webp_dir: str = IMAGES_WEBP_DIR,
    top_n: int = 15,
) -> dict:
    """
    Cruza la tabla Cartas contra las imágenes locales (.webp/.png) para detectar
    exactamente qué Pokémon, sets e idiomas carecen de imagen local.
    """
    files_by_lang, root_files = scan_local_images(images_dir, images_webp_dir)

    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        cur.execute("SELECT id_api, idioma, nombre, set_id, number FROM Cartas")
        rows = cur.fetchall()
    finally:
        conn.close()

    by_language: dict[str, dict] = {}
    missing_records: dict[str, list[dict]] = defaultdict(list)
    missing_pokemon_by_lang: dict[str, Counter] = defaultdict(Counter)
    missing_sets_by_lang: dict[str, Counter] = defaultdict(Counter)
    total_per_lang: Counter = Counter()
    present_per_lang: Counter = Counter()

    exts = (".webp", ".png", ".jpg")

    for id_api, idioma, nombre, set_id, number in rows:
        lang = normalize_lang_code(idioma or "en")
        total_per_lang[lang] += 1

        clean_id = str(id_api or "").lower()
        clean_name = clean_card_filename(nombre or "")
        raw_name = str(nombre or "").lower().replace(" ", "_")

        lang_set = files_by_lang.get(lang, set())
        found = False
        for name_cand in (clean_name, raw_name):
            for ext in exts:
                fname = f"{name_cand}_{clean_id}{ext}"
                if fname in lang_set or (lang == "en" and fname in root_files):
                    found = True
                    break
            if found:
                break

        if found:
            present_per_lang[lang] += 1
        else:
            missing_pokemon_by_lang[lang][nombre or "Desconocido"] += 1
            missing_sets_by_lang[lang][set_id or "N/A"] += 1
            missing_records[lang].append({
                "id_api": id_api,
                "idioma": lang,
                "nombre": nombre,
                "set_id": set_id,
                "number": number,
            })

    total_db = sum(total_per_lang.values())
    total_present = sum(present_per_lang.values())
    total_missing = total_db - total_present

    for lang in sorted(total_per_lang.keys()):
        tot = total_per_lang[lang]
        pres = present_per_lang[lang]
        miss = tot - pres
        pct = round((pres / tot) * 100.0, 2) if tot else 0.0
        by_language[lang] = {
            "total": tot,
            "present": pres,
            "missing": miss,
            "coverage_pct": pct,
            "top_missing_pokemon": [
                {"nombre": k, "faltantes": v}
                for k, v in missing_pokemon_by_lang[lang].most_common(top_n)
            ],
            "top_missing_sets": [
                {"set_id": k, "faltantes": v}
                for k, v in missing_sets_by_lang[lang].most_common(top_n)
            ],
        }

    return {
        "summary": {
            "total_cards": total_db,
            "total_present": total_present,
            "total_missing": total_missing,
            "coverage_pct": round((total_present / total_db) * 100.0, 2) if total_db else 0.0,
        },
        "by_language": by_language,
        "missing_records": dict(missing_records),
    }


def sync_missing_webp_images(
    languages: list[str] | None = None,
    limit_per_lang: int | None = None,
    max_workers: int = 10,
    progress_callback=None,
    downloader: Callable[..., object] | None = None,
) -> dict:
    """
    Descarga en paralelo las imágenes .webp faltantes detectadas por analyze_missing_images.
    Permite inyectar un `downloader` puro o usar de forma perezosa `MyQtApp.app.getImgs.download_card_webp`.
    """
    if downloader is None:
        from MyQtApp.app.getImgs import download_card_webp

        downloader = download_card_webp

    report = analyze_missing_images()
    missing_map = report["missing_records"]
    target_langs = languages or sorted(missing_map.keys())

    stats: dict[str, dict] = {}
    for lang in target_langs:
        lang_code = normalize_lang_code(lang)
        items = missing_map.get(lang_code, [])
        if limit_per_lang:
            items = items[:limit_per_lang]

        downloaded = 0
        failed = 0
        total = len(items)

        if total == 0:
            stats[lang_code] = {"requested": 0, "downloaded": 0, "failed": 0}
            continue

        def _task(rec):
            return downloader(
                rec["id_api"],
                nombre_archivo=rec["nombre"],
                idioma=lang_code,
                set_id=rec.get("set_id"),
                number=rec.get("number"),
            )

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = [executor.submit(_task, rec) for rec in items]
            for idx, fut in enumerate(as_completed(futures), start=1):
                try:
                    res = fut.result()
                    if res:
                        downloaded += 1
                    else:
                        failed += 1
                except Exception:
                    failed += 1
                if progress_callback:
                    progress_callback(lang_code, idx, total, downloaded)

        stats[lang_code] = {
            "requested": total,
            "downloaded": downloaded,
            "failed": failed,
        }

    return stats


def export_analysis_report(output_json_path: str) -> dict:
    """Ejecuta el análisis completo y guarda un resumen JSON (sin volcar todos los registros crudos)."""
    report = analyze_missing_images()
    clean_report = {
        "summary": report["summary"],
        "by_language": report["by_language"],
    }
    os.makedirs(os.path.dirname(os.path.abspath(output_json_path)), exist_ok=True)
    with open(output_json_path, "w", encoding="utf-8") as f:
        json.dump(clean_report, f, indent=2, ensure_ascii=False)
    return clean_report
