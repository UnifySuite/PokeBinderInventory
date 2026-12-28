"""Constantes, modos de cuadrícula y re-exportación de temas para Binder."""

from MyQtApp.ui.BinderCoverWidget import (
    BINDER_DESIGNS,
    BINDER_COVERS_DIR,
    resolve_design_key,
    get_design_default_interior_color,
)

BINDER_THEMES = BINDER_DESIGNS

PAGE_DRAG_MIME = "application/x-pokebinder-page"

BINDER_TYPES = ("normal", "toploader")
BINDER_MODE_ORDER = ["2x2", "3x3", "4x3", "3x4", "4x4"]

SLEEVE_COLOR_PRESETS = [
    ("Negro Mate", "#18181b"),
    ("Blanco Perla", "#f8fafc"),
    ("Rojo Carmesí", "#dc2626"),
    ("Azul Zafiro", "#2563eb"),
    ("Verde Esmeralda", "#16a34a"),
    ("Amarillo Pikachu", "#eab308"),
    ("Morado Gengar", "#7c3aed"),
    ("Rosa Sylveon", "#ec4899"),
    ("Naranja Charizard", "#ea580c"),
    ("Celeste Glaceon", "#06b6d4"),
    ("Dorado Metálico", "#d97706"),
    ("Plata", "#94a3b8"),
]

BINDER_MODES = {
    "2x2": {
        "rows": 2,
        "cols": 2,
        "slot_w": 130,
        "slot_h": 180,
        "card_w": 120,
        "card_h": 170,
    },
    "3x3": {
        "rows": 3,
        "cols": 3,
        "slot_w": 110,
        "slot_h": 155,
        "card_w": 100,
        "card_h": 145,
    },
    "4x3": {
        "rows": 4,
        "cols": 3,
        "slot_w": 85,
        "slot_h": 120,
        "card_w": 75,
        "card_h": 105,
    },
    "3x4": {
        "rows": 3,
        "cols": 4,
        "slot_w": 85,
        "slot_h": 120,
        "card_w": 75,
        "card_h": 105,
    },
    "4x4": {
        "rows": 4,
        "cols": 4,
        "slot_w": 85,
        "slot_h": 120,
        "card_w": 75,
        "card_h": 105,
    },
}


def compute_responsive_binder_metrics(mode: str, avail_w: int, avail_h: int) -> dict:
    """
    Calcula de forma responsiva las dimensiones de bolsillos, cartas y espaciados
    del pliego abierto para rellenar el espacio disponible según el tamaño de la ventana
    y la cuadrícula (2x2, 3x3, 4x3, 3x4, 4x4) de cada binder.
    """
    base_cfg = BINDER_MODES.get(mode, BINDER_MODES["3x3"])
    rows = int(base_cfg["rows"])
    cols = int(base_cfg["cols"])

    if avail_w <= 120 or avail_h <= 120:
        return {
            "rows": rows,
            "cols": cols,
            "slot_w": int(base_cfg["slot_w"]),
            "slot_h": int(base_cfg["slot_h"]),
            "card_w": int(base_cfg["card_w"]),
            "card_h": int(base_cfg["card_h"]),
            "slot_spacing": 10,
            "page_margin": 10,
            "spine_spacing": 44,
        }

    # Separación central del lomo (siempre >= 42px para alojar anillas cromadas de 40px)
    spine_spacing = max(42, min(52, int(avail_w * 0.032)))
    spread_margin_x = 26
    spread_margin_top = 18
    spread_margin_bottom = 22

    page_margin = 10 if min(avail_w, avail_h) >= 500 else 8
    slot_spacing = 10 if (rows <= 3 and cols <= 3) else 8

    max_page_w = max(140.0, (float(avail_w) - spine_spacing - 2.0 * spread_margin_x) / 2.0)
    max_page_h = max(180.0, float(avail_h) - spread_margin_top - spread_margin_bottom)

    avail_slots_w = max(80.0, max_page_w - 2.0 * page_margin - (cols - 1) * slot_spacing)
    avail_slots_h = max(100.0, max_page_h - 2.0 * page_margin - (rows - 1) * slot_spacing)

    card_aspect = 2.5 / 3.5  # Proporción oficial de carta Pokémon TCG
    slot_h_from_h = avail_slots_h / rows
    slot_h_from_w = (avail_slots_w / cols) / card_aspect

    raw_slot_h = min(slot_h_from_h, slot_h_from_w)
    slot_h = max(84, min(440, int(raw_slot_h)))
    slot_w = max(60, int(round(slot_h * card_aspect)))

    # Ajuste fino por redondeo para garantizar que nunca se recorte el marco exterior
    while cols * slot_w + (cols - 1) * slot_spacing + 2 * page_margin > max_page_w and slot_w > 60:
        slot_w -= 1
        slot_h = max(84, int(round(slot_w / card_aspect)))
    while rows * slot_h + (rows - 1) * slot_spacing + 2 * page_margin > max_page_h and slot_h > 84:
        slot_h -= 1
        slot_w = max(60, int(round(slot_h * card_aspect)))

    inset_x = max(8, min(16, int(round(slot_w * 0.075))))
    inset_y = max(10, min(18, int(round(slot_h * 0.068))))
    card_w = max(44, slot_w - inset_x)
    card_h = max(62, slot_h - inset_y)

    return {
        "rows": rows,
        "cols": cols,
        "slot_w": slot_w,
        "slot_h": slot_h,
        "card_w": card_w,
        "card_h": card_h,
        "slot_spacing": slot_spacing,
        "page_margin": page_margin,
        "spine_spacing": spine_spacing,
    }
