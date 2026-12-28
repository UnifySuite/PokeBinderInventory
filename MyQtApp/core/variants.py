"""Catálogo de idiomas, variantes oficiales de cartas y reglas de normalización."""

from __future__ import annotations

TCGDEX_LANG_MAP = {
    "es": "es",
    "en": "en",
    "ja": "ja",
    "fr": "fr",
    "pt": "pt",
    "zh": "zh-tw",
    "zh-cn": "zh-cn",
}

LANG_NORMALIZE_MAP = {
    "es": "es", "español": "es", "espanol": "es", "spanish": "es",
    "en": "en", "inglés": "en", "ingles": "en", "english": "en",
    "ja": "ja", "japonés": "ja", "japones": "ja", "japanese": "ja",
    "fr": "fr", "francés": "fr", "frances": "fr", "french": "fr",
    "pt": "pt", "portugués": "pt", "portugues": "pt", "portuguese": "pt",
    "zh": "zh", "chino": "zh", "chinese": "zh", "zh-tw": "zh", "tw": "zh",
    "chino tradicional": "zh", "traditional chinese": "zh", "繁體中文": "zh",
    "zh-cn": "zh-cn", "zh_cn": "zh-cn", "cn": "zh-cn", "scn": "zh-cn", "chs": "zh-cn",
    "zh-hans": "zh-cn", "chino simplificado": "zh-cn", "simplified chinese": "zh-cn", "简体中文": "zh-cn",
}


def normalize_lang_code(lang: str) -> str:
    if not lang:
        return "es"
    clean = str(lang).strip().lower()
    return LANG_NORMALIZE_MAP.get(clean, clean[:2] if len(clean) >= 2 else "es")


VARIANT_COLOR_MAP = {
    "Normal": {"name": "Normal", "color": "#0284c7", "border": "#38bdf8"},
    "Holográfica": {"name": "Holográfica", "color": "#9333ea", "border": "#c084fc"},
    "Holográfica Reverse": {"name": "Holográfica Reverse", "color": "#16a34a", "border": "#4ade80"},
    "Pokeball": {"name": "Pokeball", "color": "#dc2626", "border": "#f87171"},
    "Masterball": {"name": "Masterball", "color": "#a21caf", "border": "#e879f9"},
    "Full Art": {"name": "Full Art", "color": "#d97706", "border": "#fbbf24"},
    "1ª Edición": {"name": "1ª Edición", "color": "#ca8a04", "border": "#fde047"},
    "Cosmo Holo": {"name": "Cosmo Holo", "color": "#4f46e5", "border": "#818cf8"},
    "Cracked Ice Holo": {"name": "Cracked Ice Holo", "color": "#06b6d4", "border": "#67e8f9"},
    "Confetti Holo": {"name": "Confetti Holo", "color": "#ec4899", "border": "#f9a8d4"},
}

VARIANT_SHORT_LABELS = {
    "Normal": "Normal",
    "Holográfica": "Holo",
    "Holográfica Reverse": "Reverse",
    "Pokeball": "Poké Ball",
    "Masterball": "Master Ball",
    "Full Art": "Full Art",
    "1ª Edición": "1ª Ed.",
    "Cosmo Holo": "Cosmo",
    "Cracked Ice Holo": "Cracked Ice",
    "Confetti Holo": "Confetti",
}

VARIANT_DISPLAY_ORDER = (
    "Normal",
    "Holográfica",
    "1ª Edición",
    "Holográfica Reverse",
    "Pokeball",
    "Masterball",
    "Full Art",
    "Cosmo Holo",
    "Cracked Ice Holo",
    "Confetti Holo",
)

LEGACY_VARIANT_MAP = {
    "holo": "Holográfica",
    "holofoil": "Holográfica",
    "holografica": "Holográfica",
    "holográfica": "Holográfica",
    "reverse": "Holográfica Reverse",
    "reverse holo": "Holográfica Reverse",
    "reverse holofoil": "Holográfica Reverse",
    "holografica reverse": "Holográfica Reverse",
    "holográfica reverse": "Holográfica Reverse",
    "pokeball": "Pokeball",
    "poke ball": "Pokeball",
    "poké ball": "Pokeball",
    "masterball": "Masterball",
    "master ball": "Masterball",
    "full art": "Full Art",
    "1a edicion": "1ª Edición",
    "1ª edicion": "1ª Edición",
    "1ª edición": "1ª Edición",
    "1st edition": "1ª Edición",
    "first edition": "1ª Edición",
    "cosmo holo": "Cosmo Holo",
    "cosmos holo": "Cosmo Holo",
    "cracked ice holo": "Cracked Ice Holo",
    "confetti holo": "Confetti Holo",
    "normal": "Normal",
    "normal / base": "Normal",
}


def normalize_variant_name(variante: str | None) -> str:
    """Normaliza cualquier nombre de variante (incluyendo heredados) al catálogo oficial de Variantes."""
    if not variante:
        return "Normal"
    if variante in VARIANT_COLOR_MAP:
        return variante
    key = str(variante).strip().lower()
    return LEGACY_VARIANT_MAP.get(key, "Normal")


def infer_fallback_variants(
    rarity: str | None = None,
    especial_type: str | None = None,
    idioma: str | None = None,
    set_id: str | None = None,
) -> list[str]:
    """Infiere variantes físicamente reales cuando una carta aún tiene el placeholder legacy."""
    r = str(rarity or "").strip().lower()
    esp = str(especial_type or "").strip()
    lang = normalize_lang_code(idioma or "es")
    sid = str(set_id or "").strip()

    if lang == "zh-cn" or sid in {
        "A1", "A1a", "A2", "A2a", "A2b", "A3", "A3a", "A3b", "A4", "A4a", "A4b",
        "B1", "B1a", "B2", "B2a", "B2b", "C1", "C2", "P-A", "P-B", "P-C",
    }:
        if any(k in r for k in ("illustration", "ultra", "hyper", "rainbow", "secret", "shiny ultra", "sar", "ur", "hr")):
            return ["Full Art"]
        if any(k in r for k in ("double rare", "holo", "vmax", "vstar", "gx", "ex", "★", "promo", "shiny", "radiant", "amazing", "ace")):
            return ["Holográfica"]
        if esp and esp not in ("Normal", "Ninguno", "Desconocido"):
            return ["Holográfica"]
        return ["Normal"]

    if any(k in r for k in (
        "illustration rare", "special illustration", "ultra rare", "rare ultra",
        "hyper rare", "rare rainbow", "rare secret", "shiny ultra", "trainer gallery",
        "galarian gallery", "character rare",
    )):
        return ["Full Art"]

    if (esp and esp not in ("Normal", "Ninguno", "Desconocido")) or any(k in r for k in (
        "double rare", "holo ex", "holo gx", "holo v", "vmax", "vstar",
        "radiant", "amazing", "ace spec", "prism", "shiny", "promo", "break", "legend", "lv.x",
    )):
        return ["Holográfica"]

    if lang in ("ja", "zh"):
        if "holo" in r or r == "rare":
            return ["Holográfica"]
        return ["Normal"]

    if "holo" in r:
        return ["Holográfica", "Holográfica Reverse"]
    if r in ("common", "uncommon", "rare"):
        if sid.lower().startswith(("sv", "me", "zsv", "rsv")) and r == "rare":
            return ["Holográfica", "Holográfica Reverse"]
        return ["Normal", "Holográfica Reverse"]
    return ["Normal"]


def parse_card_variants(
    raw_variants: str | None,
    rarity: str | None = None,
    especial_type: str | None = None,
    idioma: str | None = None,
    set_id: str | None = None,
) -> list[str]:
    """Convierte `Cartas.variantes_disponibles` en la lista ordenada y deduplicada de variantes reales."""
    s = str(raw_variants or "").strip()
    if not s or s.lower() == "normal,reverse,holo":
        return infer_fallback_variants(rarity=rarity, especial_type=especial_type, idioma=idioma, set_id=set_id)

    parsed: list[str] = []
    seen = set()
    for tok in s.split(","):
        tok_clean = tok.strip()
        if not tok_clean:
            continue
        vn = normalize_variant_name(tok_clean)
        if vn not in seen:
            seen.add(vn)
            parsed.append(vn)
    if not parsed:
        return ["Normal"]
    order_idx = {name: i for i, name in enumerate(VARIANT_DISPLAY_ORDER)}
    parsed.sort(key=lambda x: order_idx.get(x, 999))
    return parsed
