"""
Lógica pura de persistencia, conteo, reflow, intercambio de hojas y agregación de precios para Binders.

Sin dependencias de PyQt6 ni SQLAlchemy: fácil de testear y lista para migración parcial a Rust.
"""

from __future__ import annotations

import copy
import json
import os

from MyQtApp.config import normalize_variant_name

BINDER_GRID_DIMS: dict[str, tuple[int, int]] = {
    "2x2": (2, 2),
    "3x3": (3, 3),
    "4x3": (4, 3),
    "3x4": (3, 4),
    "4x4": (4, 4),
}
BINDER_MODE_KEYS: tuple[str, ...] = tuple(BINDER_GRID_DIMS.keys())


def load_binder_file(path: str, usuario: str) -> tuple[dict, bool]:
    """
    Carga el JSON de binders, asegura la estructura del usuario y migra datos legados si existen.
    Retorna `(binder_data, needs_save)`.
    """
    binder_data: dict = {}
    if path and os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                binder_data = loaded
        except Exception:
            binder_data = {}

    if usuario not in binder_data or not isinstance(binder_data.get(usuario), dict):
        binder_data[usuario] = {}

    user_data = binder_data[usuario]
    needs_save = False

    if "folders" not in user_data:
        existing_cards = {mode: user_data.get(mode, {}) for mode in BINDER_MODE_KEYS}
        has_existing = any(isinstance(v, dict) and len(v) > 0 for v in existing_cards.values())
        if has_existing:
            user_data["folders"] = {
                "default": {
                    "name": "Mi Carpeta",
                    "color": "#ffeef2",
                    "design": "Clásico Rosa",
                    "mode": "3x3",
                    "cards": existing_cards,
                }
            }
        else:
            user_data["folders"] = {}
        needs_save = True

    return binder_data, needs_save


def save_binder_file(path: str, binder_data: dict) -> None:
    """Guarda el diccionario completo de binders en JSON UTF-8."""
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(binder_data, f, indent=4)


def extract_sleeve_color(card_info) -> str | None:
    if isinstance(card_info, dict):
        val = card_info.get("sleeve_color")
        return str(val).strip() or None if val else None
    return None


def parse_card_entry(card_info) -> tuple[str | None, str, str]:
    """Extrae `(card_id, idioma, variante)` de una entrada almacenada en `binder_data`."""
    card_id = None
    card_lang = "en"
    card_var = "Normal"
    if isinstance(card_info, dict):
        card_id = card_info.get("id_api")
        card_lang = card_info.get("idioma") or "en"
        card_var = card_info.get("variante") or "Normal"
    elif isinstance(card_info, str):
        if ":" in card_info:
            card_id, card_lang = card_info.split(":", 1)
        else:
            card_id = card_info
    return card_id, card_lang, card_var


def extract_folder_card_entries(folder_data: dict) -> list[tuple[str, str]]:
    """Retorna lista de `(id_api, idioma)` de todas las cartas colocadas en el modo activo de la carpeta."""
    if not isinstance(folder_data, dict):
        return []
    mode = folder_data.get("mode", "3x3")
    cards_dict = folder_data.get("cards", {}).get(mode, {})
    if not isinstance(cards_dict, dict):
        return []
    entries: list[tuple[str, str]] = []
    for slot_val in cards_dict.values():
        if isinstance(slot_val, dict):
            cid = slot_val.get("id_api")
            lang = slot_val.get("idioma", "en")
            if cid:
                entries.append((cid, lang))
        elif isinstance(slot_val, str) and slot_val:
            if ":" in slot_val:
                cid, lang = slot_val.split(":", 1)
                entries.append((cid, lang))
            else:
                entries.append((slot_val, "en"))
    return entries


def reflow_folder_cards_for_mode(folder_obj: dict, old_mode: str, new_mode: str) -> None:
    """
    Reajusta secuencialmente las cartas del binder al cambiar su cuadrícula (ej. 3x3 -> 4x4)
    preservando el orden `(página, bolsillo)` sin perder cartas.
    """
    if not folder_obj or old_mode == new_mode or new_mode not in BINDER_GRID_DIMS:
        return

    cards_by_mode = folder_obj.setdefault("cards", {})
    for m_key in BINDER_MODE_KEYS:
        cards_by_mode.setdefault(m_key, {})

    old_cards = cards_by_mode.get(old_mode, {})
    if not old_cards:
        return

    ordered_entries = []
    for raw_key, card_entry in old_cards.items():
        if card_entry is None:
            continue
        try:
            p_str, s_str = str(raw_key).split("_", 1)
            page_idx = int(p_str)
            slot_idx = int(s_str)
        except (ValueError, TypeError):
            page_idx, slot_idx = 10**9, 10**9
        ordered_entries.append((page_idx, slot_idx, str(raw_key), card_entry))

    ordered_entries.sort(key=lambda item: (item[0], item[1], item[2]))

    rows, cols = BINDER_GRID_DIMS[new_mode]
    slots_per_page = max(1, int(rows) * int(cols))

    reflowed = {}
    for idx, (_p, _s, _k, card_entry) in enumerate(ordered_entries):
        new_page = idx // slots_per_page
        new_slot = idx % slots_per_page
        reflowed[f"{new_page}_{new_slot}"] = copy.deepcopy(card_entry)

    for m_key in BINDER_MODE_KEYS:
        cards_by_mode[m_key] = {}
    cards_by_mode[new_mode] = reflowed


def swap_folder_pages(cards_dict: dict, page_a: int, page_b: int) -> tuple[bool, bool, bool]:
    """
    Intercambia todas las entradas entre `page_a` y `page_b` en `cards_dict` (in-place).
    Retorna `(changed, had_entries_a, had_entries_b)`.
    """
    if page_a < 0 or page_b < 0 or page_a == page_b or not isinstance(cards_dict, dict):
        return False, False, False

    prefix_a = f"{page_a}_"
    prefix_b = f"{page_b}_"

    entries_a: dict[str, object] = {}
    entries_b: dict[str, object] = {}
    keys_to_delete = []

    for key, val in cards_dict.items():
        if key.startswith(prefix_a):
            slot_part = key[len(prefix_a):]
            entries_a[slot_part] = copy.deepcopy(val) if isinstance(val, dict) else val
            keys_to_delete.append(key)
        elif key.startswith(prefix_b):
            slot_part = key[len(prefix_b):]
            entries_b[slot_part] = copy.deepcopy(val) if isinstance(val, dict) else val
            keys_to_delete.append(key)

    if not entries_a and not entries_b:
        return False, False, False

    for k in keys_to_delete:
        cards_dict.pop(k, None)

    for slot_part, val in entries_a.items():
        cards_dict[f"{page_b}_{slot_part}"] = val
    for slot_part, val in entries_b.items():
        cards_dict[f"{page_a}_{slot_part}"] = val

    return True, bool(entries_a), bool(entries_b)


def count_used_cards_across_folders(folders: dict) -> tuple[dict[tuple, int], dict[str, int]]:
    """
    Cuenta todas las copias colocadas de cada carta sumando todos los binders del usuario.
    Retorna `(exact_counts[(id_api, idioma, variante) y (id_api, idioma)], no_lang_counts[id_api])`.
    """
    exact_counts: dict[tuple, int] = {}
    no_lang_counts: dict[str, int] = {}
    if not isinstance(folders, dict):
        return exact_counts, no_lang_counts

    for f_data in folders.values():
        if not isinstance(f_data, dict):
            continue
        mode = f_data.get("mode", "3x3")
        cards_by_mode = f_data.get("cards", {})
        if not isinstance(cards_by_mode, dict):
            continue
        cards_dict = cards_by_mode.get(mode, {})
        if not isinstance(cards_dict, dict):
            continue
        for entry in cards_dict.values():
            if not entry:
                continue
            if isinstance(entry, dict):
                cid = entry.get("id_api")
                if cid:
                    lang = entry.get("idioma")
                    var_norm = normalize_variant_name(entry.get("variante"))
                    if lang:
                        key2 = (str(cid), str(lang))
                        key3 = (str(cid), str(lang), var_norm)
                        exact_counts[key2] = exact_counts.get(key2, 0) + 1
                        exact_counts[key3] = exact_counts.get(key3, 0) + 1
                    else:
                        no_lang_counts[str(cid)] = no_lang_counts.get(str(cid), 0) + 1
            elif isinstance(entry, str):
                if ":" in entry:
                    cid, lang = entry.split(":", 1)
                    key2 = (cid, lang)
                    key3 = (cid, lang, "Normal")
                    exact_counts[key2] = exact_counts.get(key2, 0) + 1
                    exact_counts[key3] = exact_counts.get(key3, 0) + 1
                else:
                    no_lang_counts[entry] = no_lang_counts.get(entry, 0) + 1

    return exact_counts, no_lang_counts


def count_cards_by_page(cards_dict: dict) -> dict[int, int]:
    """Cuenta cuántas cartas hay por índice de hoja en `cards_dict`."""
    page_counts: dict[int, int] = {}
    if not isinstance(cards_dict, dict):
        return page_counts
    for key, val in cards_dict.items():
        if not val:
            continue
        try:
            p_str, _ = str(key).split("_", 1)
            p_idx = int(p_str)
            page_counts[p_idx] = page_counts.get(p_idx, 0) + 1
        except Exception:
            continue
    return page_counts


def summarize_folder_prices(
    entries: list[tuple[str, str]],
    multi_prices: dict,
    base_prices: dict,
) -> dict:
    """Agrega precios acumulativos por fuente API y precio base a partir de diccionarios pre-consultados."""
    card_ids = [cid for cid, _ in entries]
    if not card_ids:
        return {
            "total_cards": 0,
            "sources": {},
            "base_total_usd": 0.0,
            "base_priced_count": 0,
            "entries": [],
        }

    totals_by_source: dict[str, dict] = {}
    base_total_usd = 0.0
    base_priced_count = 0

    for cid in card_ids:
        bp = float(base_prices.get(cid, 0.0) or 0.0)
        if bp > 0:
            base_total_usd += bp
            base_priced_count += 1

        c_sources = multi_prices.get(cid, {})
        for src, info in c_sources.items():
            usd = float(info.get("precio_usd") or 0.0)
            orig = float(info.get("precio_original") or 0.0)
            if usd <= 0 and orig <= 0:
                continue
            bucket = totals_by_source.setdefault(
                src,
                {"usd": 0.0, "orig": 0.0, "moneda": info.get("moneda", "USD"), "priced_count": 0},
            )
            bucket["usd"] += usd
            bucket["orig"] += orig
            bucket["priced_count"] += 1

    for bucket in totals_by_source.values():
        bucket["usd"] = round(bucket["usd"], 2)
        bucket["orig"] = round(bucket["orig"], 2)

    return {
        "total_cards": len(card_ids),
        "sources": totals_by_source,
        "base_total_usd": round(base_total_usd, 2),
        "base_priced_count": base_priced_count,
        "entries": entries,
    }
