"""Persistencia de estilos y diseños de Portamazos 3D."""

import json
import os

from MyQtApp.config import USER_DATA_DIR
from MyQtApp.ui.BinderCoverWidget import BINDER_DESIGNS

DECK_BOXES_STYLE_FILE = os.path.join(USER_DATA_DIR, "deck_boxes.json")
_DEFAULT_DESIGN_KEYS = list(BINDER_DESIGNS.keys())


def _load_deck_box_styles() -> dict:
    if not os.path.exists(DECK_BOXES_STYLE_FILE):
        return {}
    try:
        with open(DECK_BOXES_STYLE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_deck_box_styles(data: dict):
    try:
        os.makedirs(USER_DATA_DIR, exist_ok=True)
        with open(DECK_BOXES_STYLE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"Error guardando estilos de portamazos: {e}")
