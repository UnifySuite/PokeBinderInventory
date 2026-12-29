"""Preferencias de usuario, monedas, música, zoom de cartas y estilos globales."""

from __future__ import annotations

import json
import os
import re

from MyQtApp.core.paths import SETTINGS_FILE, SOUNDS_DIR, STYLE_DARK_FILE, STYLE_FILE

DEFAULT_SETTINGS = {
    "volumen_musica": 20,
    "volumen_sonido": 80,
    "pista_musica": 1,
    "animaciones": True,
    "velocidad_animaciones": "Equilibrado",
    "tema_oscuro": False,
    "tamano_fuente": 14,
    "idioma": "Español",
    "tamano_cartas": "Normal",
    "vista_zoom_pct": 100,
    "modo_pantalla": "ventana",
    "custom_colors": [],
    "tcgmatch_api_key": "",
    "moneda": "USD",
    "idiomas_cartas_opcionales": [],
    "binder_view_mode": "carpeta",
}

BASE_CARD_LANGUAGES: tuple[str, ...] = ("es", "en", "ja", "zh-cn", "zh")
OPTIONAL_CARD_LANGUAGES: tuple[str, ...] = ("fr", "pt")


def get_enabled_optional_card_languages(settings: dict | None = None) -> list[str]:
    """Retorna la lista ordenada de idiomas opcionales de cartas activados por el usuario."""
    data = settings if isinstance(settings, dict) else load_settings()
    raw = data.get("idiomas_cartas_opcionales", [])
    if not isinstance(raw, (list, tuple, set)):
        return []
    enabled_set = {str(x).strip().lower() for x in raw if x}
    return [lang for lang in OPTIONAL_CARD_LANGUAGES if lang in enabled_set]


def get_enabled_card_languages(settings: dict | None = None) -> list[str]:
    """Retorna todos los idiomas de cartas visibles en Buscar (base + opcionales habilitados)."""
    return list(BASE_CARD_LANGUAGES) + get_enabled_optional_card_languages(settings)

CARD_BASE_WIDTH = 120
CARD_BASE_HEIGHT = 170
CARD_ZOOM_MIN_PCT = 70
CARD_ZOOM_MAX_PCT = 200
CARD_ZOOM_STEP_PCT = 10
CARD_ZOOM_DEFAULT_PCT = 100
LEGACY_TAMANO_TO_ZOOM_PCT = {
    "Pequeño": 80,
    "Normal": 100,
    "Grande": 130,
}


def clamp_card_zoom_pct(zoom_pct: int) -> int:
    try:
        val = int(round(float(zoom_pct)))
    except (TypeError, ValueError):
        val = CARD_ZOOM_DEFAULT_PCT
    return max(CARD_ZOOM_MIN_PCT, min(CARD_ZOOM_MAX_PCT, val))


def get_card_zoom_pct(settings: dict | None = None) -> int:
    data = settings if isinstance(settings, dict) else load_settings()
    if "vista_zoom_pct" in data and data["vista_zoom_pct"] is not None:
        return clamp_card_zoom_pct(data["vista_zoom_pct"])
    legacy = data.get("tamano_cartas", "Normal")
    return LEGACY_TAMANO_TO_ZOOM_PCT.get(legacy, CARD_ZOOM_DEFAULT_PCT)


def zoom_pct_to_card_size(zoom_pct: int) -> tuple[int, int]:
    pct = clamp_card_zoom_pct(zoom_pct)
    w = max(1, round(CARD_BASE_WIDTH * pct / 100.0))
    h = max(1, round(CARD_BASE_HEIGHT * pct / 100.0))
    return (w, h)


SUPPORTED_CURRENCIES = {
    "USD": {"name": "USD - Dólar ($)", "symbol": "$", "decimals": 2, "rate_from_usd": 1.0},
    "CLP": {"name": "CLP - Peso Chileno ($)", "symbol": "$", "decimals": 0, "rate_from_usd": 950.0},
    "EUR": {"name": "EUR - Euro (€)", "symbol": "€", "decimals": 2, "rate_from_usd": 0.92},
    "MXN": {"name": "MXN - Peso Mexicano ($)", "symbol": "$", "decimals": 2, "rate_from_usd": 20.2},
    "ARS": {"name": "ARS - Peso Argentino ($)", "symbol": "$", "decimals": 0, "rate_from_usd": 1000.0},
    "COP": {"name": "COP - Peso Colombiano ($)", "symbol": "$", "decimals": 0, "rate_from_usd": 4400.0},
    "PEN": {"name": "PEN - Sol Peruano (S/)", "symbol": "S/", "decimals": 2, "rate_from_usd": 3.75},
    "BRL": {"name": "BRL - Real Brasileño (R$)", "symbol": "R$", "decimals": 2, "rate_from_usd": 5.80},
}

ANIMATION_SPEED_FACTORS = {
    "Rápido": 0.65,
    "Equilibrado": 1.0,
    "Cinematográfico": 1.42,
}


def get_animation_duration_scale() -> float:
    """Retorna el multiplicador de duración de animaciones según el ritmo configurado."""
    settings = load_settings()
    speed_key = settings.get("velocidad_animaciones", "Equilibrado")
    return ANIMATION_SPEED_FACTORS.get(speed_key, 1.0)


def scale_anim_duration(base_ms: int, min_ms: int = 90) -> int:
    """Escala una duración base en milisegundos según el ritmo de animaciones activo."""
    return max(int(min_ms), int(round(base_ms * get_animation_duration_scale())))


def load_settings() -> dict:
    if not os.path.exists(SETTINGS_FILE):
        return DEFAULT_SETTINGS.copy()
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return {**DEFAULT_SETTINGS, **data}
    except Exception:
        return DEFAULT_SETTINGS.copy()


def save_settings(settings: dict) -> None:
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(settings, f, indent=4)
    except Exception as e:
        print(f"Error guardando settings: {e}")


def apply_global_style(app) -> None:
    settings = load_settings()
    es_oscuro = settings.get("tema_oscuro", False)
    font_size = settings.get("tamano_fuente", 14)

    path = STYLE_DARK_FILE if es_oscuro else STYLE_FILE
    if not os.path.exists(path):
        return

    try:
        with open(path, "r", encoding="utf-8") as f:
            content = f.read()

        scale = font_size / 14.0

        def repl(match):
            orig_val = int(match.group(1))
            new_val = max(6, int(orig_val * scale))
            return f"font-size: {new_val}px;"

        new_content = re.sub(r"font-size\s*:\s*(\d+)px\s*;", repl, content)
        app.setStyleSheet(new_content)
    except Exception as e:
        print(f"Error applying stylesheet: {e}")


MUSIC_TRACK_NAMES = {
    1: "Calum Bowen - Everything's Gonna Be Okay",
    2: "Tsundere Twintails - Morning Alarm",
    3: "Pokemón - Lake",
    4: "Kokonoku - 1:21 Pm",
    5: "2010 Toyota Corolla",
    6: "Dosbomb. - Meow.",
    7: "Ryo Aratani - Neko Atsume no Theme",
    8: "Tsundere Twintails - Rest Area",
    9: "Tsundere Twintails - A Letter",
    10: "Tsundere Twintails - Sunshine",
    11: "Tsundere Twintails - Waiting",
}


def get_music_track_path(pista: int) -> str:
    """Retorna la ruta completa al archivo de música de la pista dada."""
    for ext in [".mp3", ".m4a", ".wav", ".ogg"]:
        filename = f"musica_fondo_{pista}{ext}"
        path = os.path.join(SOUNDS_DIR, filename)
        if os.path.exists(path):
            return path
    return os.path.join(SOUNDS_DIR, f"musica_fondo_{pista}.mp3")


def get_available_music_tracks() -> list[int]:
    """Retorna la lista ordenada de números de pista musicales presentes en assets/sounds."""
    tracks = set()
    if os.path.exists(SOUNDS_DIR):
        for fname in os.listdir(SOUNDS_DIR):
            if fname.startswith("musica_fondo_"):
                base = fname.replace("musica_fondo_", "")
                parts = base.split(".")
                if parts[0].isdigit():
                    tracks.add(int(parts[0]))
    return sorted(list(tracks)) if tracks else [1, 2, 3]
