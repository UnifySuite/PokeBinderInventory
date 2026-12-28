"""Catálogo y resolución pura de perfiles holográficos 3D (sin dependencias de PyQt6)."""

from __future__ import annotations

import unicodedata

# Catálogo oficial de perfiles visuales (21 perfiles distintos)
HOLO_PROFILES: dict[str, dict[str, str]] = {
    "matte_none": {
        "profile": "matte_none",
        "label": "Mate (Sin holo)",
        "accent": "#94a3b8",
    },
    "reverse_holo": {
        "profile": "reverse_holo",
        "label": "Reverse Holo",
        "accent": "#4ade80",
    },
    "rare_holo": {
        "profile": "rare_holo",
        "label": "Holo Clásico",
        "accent": "#c084fc",
    },
    "double_rare_ex_v": {
        "profile": "double_rare_ex_v",
        "label": "Doble Haz EX/V/GX",
        "accent": "#38bdf8",
    },
    "vmax_kinetic": {
        "profile": "vmax_kinetic",
        "label": "VMAX Relieve",
        "accent": "#e879f9",
    },
    "vstar_aura": {
        "profile": "vstar_aura",
        "label": "Aura VSTAR",
        "accent": "#fde047",
    },
    "full_art_etched": {
        "profile": "full_art_etched",
        "label": "Full Art Relieve",
        "accent": "#fbbf24",
    },
    "illustration_rare": {
        "profile": "illustration_rare",
        "label": "Aurora Ilustración",
        "accent": "#f9a8d4",
    },
    "special_illustration_rare": {
        "profile": "special_illustration_rare",
        "label": "SIR Prisma Relieve",
        "accent": "#f59e0b",
    },
    "rainbow_hyper": {
        "profile": "rainbow_hyper",
        "label": "Arcoíris Hyper",
        "accent": "#ec4899",
    },
    "gold_secret": {
        "profile": "gold_secret",
        "label": "Oro 24K Secreta",
        "accent": "#fde047",
    },
    "shiny_radiant": {
        "profile": "shiny_radiant",
        "label": "Shiny Cristal",
        "accent": "#67e8f9",
    },
    "ace_spec": {
        "profile": "ace_spec",
        "label": "ACE SPEC Neón",
        "accent": "#f43f5e",
    },
    "prism_star": {
        "profile": "prism_star",
        "label": "Estrella Prisma",
        "accent": "#22d3ee",
    },
    "amazing_rare": {
        "profile": "amazing_rare",
        "label": "Amazing Prisma",
        "accent": "#c084fc",
    },
    "classic_gold_break": {
        "profile": "classic_gold_break",
        "label": "Oro Clásico / BREAK",
        "accent": "#f59e0b",
    },
    "cosmo_holo": {
        "profile": "cosmo_holo",
        "label": "Cosmo Holo",
        "accent": "#818cf8",
    },
    "pokeball_holo": {
        "profile": "pokeball_holo",
        "label": "Patrón Poké Ball",
        "accent": "#f87171",
    },
    "masterball_holo": {
        "profile": "masterball_holo",
        "label": "Patrón Master Ball",
        "accent": "#e879f9",
    },
    "cracked_ice": {
        "profile": "cracked_ice",
        "label": "Hielo Fracturado",
        "accent": "#67e8f9",
    },
    "confetti_holo": {
        "profile": "confetti_holo",
        "label": "Confeti Holo",
        "accent": "#f472b6",
    },
}

ETCH_ENABLED_PROFILES: frozenset[str] = frozenset({
    "special_illustration_rare",
    "full_art_etched",
    "vmax_kinetic",
    "vstar_aura",
    "rainbow_hyper",
    "gold_secret",
    "shiny_radiant",
    "ace_spec",
    "prism_star",
    "amazing_rare",
    "classic_gold_break",
    "pokeball_holo",
    "masterball_holo",
    "illustration_rare",
    "double_rare_ex_v",
    "reverse_holo",
})

PROFILE_ZONE_DESCRIPTIONS: dict[str, str] = {
    "matte_none": "Acabado de cartón mate estándar sin lámina holográfica.",
    "reverse_holo": "Foil selectivo en el marco de la carta; la ilustración y los textos se mantienen mate.",
    "rare_holo": "Brillo prismático detrás del Pokémon dentro de la ventana de arte; Pokémon y textos mate.",
    "double_rare_ex_v": "Haz doble diagonal sobre el fondo con textura satinada y textos/Rule Box protegidos.",
    "vmax_kinetic": "Foil kinético texturizado con realce en bordes del Pokémon y tipografía mate nítida.",
    "vstar_aura": "Aura estelar radial en fondo con protección de textos, energías y caja VSTAR.",
    "full_art_etched": "Textura grabada en toda la carta excepto textos, iconos de energía y cajas de reglas.",
    "illustration_rare": "Aurora perlada sobre fondo e ilustración; Pokémon y textos legibles sin deslumbramiento.",
    "special_illustration_rare": "Relieve prismático SIR con énfasis en fondo/ribetes y textos opacos.",
    "rainbow_hyper": "Foil arcoíris hiper-raro grabando fondo y contornos con tinta negra/blanca mate.",
    "gold_secret": "Lámina oro 24K en fondo y bordes manteniendo tipografía, iconos y Rule Box mate.",
    "shiny_radiant": "Foil cristalino selectivo destacando el fondo brillante detrás del Pokémon Shiny.",
    "ace_spec": "Barrido neón fucsia/magenta en fondo respetando recuadros y reglas ACE SPEC.",
    "prism_star": "Facetas prismáticas en ventana y borde protegiendo el sujeto y texto.",
    "amazing_rare": "Salpicadura multicolor iridiscente alrededor de la ventana con texto protegido.",
    "classic_gold_break": "Foil metálico cálido en zonas activas conservando tipografía opaca.",
    "cosmo_holo": "Orbes y anillos Cosmo Holo detrás del Pokémon en la ventana de arte.",
    "pokeball_holo": "Patrón vectorial Poké Ball en marco exterior con ilustración y textos mate.",
    "masterball_holo": "Patrón vectorial Master Ball en marco exterior con ilustración y textos mate.",
    "cracked_ice": "Facetas de hielo fracturado detrás del Pokémon en la ventana de ilustración.",
    "confetti_holo": "Destellos confeti detrás del Pokémon conservando el sujeto y marco mate.",
}

_EXPLICIT_VARIANT_MAP: dict[str, str] = {
    "masterball": "masterball_holo",
    "master ball": "masterball_holo",
    "masterball holo": "masterball_holo",
    "master ball holo": "masterball_holo",
    "pokeball": "pokeball_holo",
    "poke ball": "pokeball_holo",
    "pokeball holo": "pokeball_holo",
    "poke ball holo": "pokeball_holo",
    "cracked ice holo": "cracked_ice",
    "cracked ice": "cracked_ice",
    "confetti holo": "confetti_holo",
    "confetti": "confetti_holo",
    "cosmo holo": "cosmo_holo",
    "cosmos holo": "cosmo_holo",
    "cosmo": "cosmo_holo",
    "full art": "full_art_etched",
    "holografica reverse": "reverse_holo",
    "reverse holo": "reverse_holo",
    "reverse": "reverse_holo",
}

_RARITY_PROFILE_MAP: dict[str, str] = {
    "rare rainbow": "rainbow_hyper",
    "hyper rare": "gold_secret",
    "rare secret": "gold_secret",
    "mega hyper rare": "gold_secret",
    "special illustration rare": "special_illustration_rare",
    "illustration rare": "illustration_rare",
    "rare ultra": "full_art_etched",
    "ultra rare": "full_art_etched",
    "rare shiny": "shiny_radiant",
    "shiny rare": "shiny_radiant",
    "rare shiny gx": "shiny_radiant",
    "shiny ultra rare": "shiny_radiant",
    "radiant rare": "shiny_radiant",
    "rare shining": "shiny_radiant",
    "ace spec rare": "ace_spec",
    "rare ace": "ace_spec",
    "rare prism star": "prism_star",
    "amazing rare": "amazing_rare",
    "rare break": "classic_gold_break",
    "rare prime": "classic_gold_break",
    "legend": "classic_gold_break",
    "black white rare": "classic_gold_break",
    "rare holo star": "cosmo_holo",
    "rare holo vmax": "vmax_kinetic",
    "mega_attack_rare": "vmax_kinetic",
    "mega attack rare": "vmax_kinetic",
    "rare holo vstar": "vstar_aura",
    "double rare": "double_rare_ex_v",
    "rare holo ex": "double_rare_ex_v",
    "rare holo v": "double_rare_ex_v",
    "rare holo gx": "double_rare_ex_v",
    "rare holo lv.x": "double_rare_ex_v",
    "rare holo lv x": "double_rare_ex_v",
}

_BASE_HOLO_RARITIES: set[str] = {
    "rare holo",
    "promo",
    "classic collection",
    "trainer gallery rare holo",
}

_ESPECIAL_PROFILE_MAP: dict[str, str] = {
    "vmax": "vmax_kinetic",
    "v-max": "vmax_kinetic",
    "mega": "vmax_kinetic",
    "v-union": "vmax_kinetic",
    "v union": "vmax_kinetic",
    "vstar": "vstar_aura",
    "v-star": "vstar_aura",
    "ex": "double_rare_ex_v",
    "v": "double_rare_ex_v",
    "gx": "double_rare_ex_v",
    "level-up": "double_rare_ex_v",
    "lv.x": "double_rare_ex_v",
    "ace spec": "ace_spec",
    "prism star": "prism_star",
    "radiant": "shiny_radiant",
    "break": "classic_gold_break",
    "prime": "classic_gold_break",
    "legend": "classic_gold_break",
    "star": "cosmo_holo",
    "tera": "double_rare_ex_v",
}


def normalize_text(value: str | None) -> str:
    """Normaliza cadenas eliminando acentos y espacios sobrantes."""
    if not value:
        return ""
    decomposed = unicodedata.normalize("NFKD", str(value).strip())
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(stripped.lower().split())


def _profile_dict(profile_key: str) -> dict[str, str]:
    """Devuelve una copia del diccionario descriptor para el perfil solicitado."""
    return dict(HOLO_PROFILES.get(profile_key, HOLO_PROFILES["matte_none"]))


def resolve_holo_profile(
    rarity: str | None,
    especial_type: str | None = None,
    variante: str | None = None,
    tag: str | None = None,
) -> dict[str, str]:
    """Resuelve el perfil holográfico 3D más fiel según variante, rareza, rule-box y tag."""
    var_norm = normalize_text(variante)
    if var_norm in _EXPLICIT_VARIANT_MAP:
        return _profile_dict(_EXPLICIT_VARIANT_MAP[var_norm])

    rarity_norm = normalize_text(rarity)
    if rarity_norm in _RARITY_PROFILE_MAP:
        return _profile_dict(_RARITY_PROFILE_MAP[rarity_norm])

    esp_norm = normalize_text(especial_type)
    if esp_norm in _ESPECIAL_PROFILE_MAP:
        return _profile_dict(_ESPECIAL_PROFILE_MAP[esp_norm])

    tag_tokens = {normalize_text(part) for part in str(tag or "").split(",") if part.strip()}
    if rarity_norm == "promo":
        if "prime" in tag_tokens:
            return _profile_dict("classic_gold_break")
        if "star" in tag_tokens:
            return _profile_dict("cosmo_holo")

    if rarity_norm in _BASE_HOLO_RARITIES:
        return _profile_dict("rare_holo")

    if var_norm in {"holo", "holografica"}:
        return _profile_dict("rare_holo")

    return _profile_dict("matte_none")


def get_profile_zone_tooltip(profile_key: str) -> str:
    """Devuelve una descripción breve en español de las zonas físicas de foil activo."""
    return PROFILE_ZONE_DESCRIPTIONS.get(
        profile_key,
        "Efecto holográfico selectivo adaptado a las capas reales de impresión.",
    )
