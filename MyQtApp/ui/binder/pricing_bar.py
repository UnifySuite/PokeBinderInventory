"""Helpers de cálculo y renderizado de la barra de precios acumulativos del Binder."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel

from MyQtApp.app.price_updater import (
    PRICE_SOURCE_ORDER,
    format_price,
    get_active_currency,
    obtener_precios_multiples_cartas_bd,
)
from MyQtApp.i18n import t
from MyQtApp.services.binder_store import (
    extract_folder_card_entries,
    summarize_folder_prices,
)

_SOURCE_PILL_PALETTE = {
    "TCGPlayer": ("#ecfdf5", "#15803d", "#86efac", "#d1fae5"),
    "TCGMatch": ("#eff6ff", "#1d4ed8", "#93c5fd", "#dbeafe"),
    "Cardmarket": ("#fef2f2", "#be123c", "#fda4af", "#fee2e2"),
    "PokemonTCG": ("#fef3c7", "#b45309", "#fcd34d", "#fde68a"),
    "TCGCSV": ("#f5f3ff", "#6d28d9", "#c4b5fd", "#ede9fe"),
}


def format_source_total(info: dict, active_curr: str) -> str:
    """Formatea el valor acumulado de una fuente de precios en la moneda activa."""
    moneda = str(info.get("moneda") or "USD").upper()
    orig = float(info.get("orig") or 0.0)
    usd = float(info.get("usd") or 0.0)
    if moneda == active_curr and orig > 0:
        return format_price(orig, moneda, target_currency=active_curr, include_code=True)
    return format_price(usd, "USD", target_currency=active_curr, include_code=True)


def calculate_folder_prices(folder_data: dict) -> dict:
    """Consulta BD y agrega el valor acumulativo total de una carpeta/binder por fuente API."""
    entries = extract_folder_card_entries(folder_data)
    card_ids = [cid for cid, _ in entries]
    if not card_ids:
        return summarize_folder_prices([], {}, {})
    multi_prices, base_prices = obtener_precios_multiples_cartas_bd(card_ids)
    return summarize_folder_prices(entries, multi_prices, base_prices)


def render_binder_price_pills(pills_layout, title_lbl: QLabel, price_summary: dict) -> None:
    """Actualiza los widgets de píldoras de mercado en la barra de valor del Binder."""
    while pills_layout.count():
        item = pills_layout.takeAt(0)
        if item and item.widget():
            item.widget().deleteLater()

    total_cards = price_summary["total_cards"]
    sources = price_summary["sources"]
    active_curr = get_active_currency()

    title_lbl.setText(f"{t('Valor del Binder')} ({total_cards} cartas):")

    if total_cards == 0:
        lbl = QLabel(format_price(0.0, "USD", target_currency=active_curr, include_code=True))
        lbl.setStyleSheet("font-size: 12px; color: #8c5464; font-weight: 600; border: none; background: transparent;")
        pills_layout.addWidget(lbl)
        pills_layout.addStretch()
        return

    ordered_sources = [s for s in PRICE_SOURCE_ORDER if s in sources] + [
        s for s in sources.keys() if s not in PRICE_SOURCE_ORDER
    ]

    if ordered_sources:
        for src in ordered_sources:
            info = sources[src]
            bg, fg, bd, hover_bg = _SOURCE_PILL_PALETTE.get(src, ("#f8fafc", "#334155", "#cbd5e1", "#e2e8f0"))
            val_txt = format_source_total(info, active_curr)
            pill = QLabel(src)
            pill.setCursor(Qt.CursorShape.PointingHandCursor)
            pill.setToolTip(
                f"{src}\n"
                f"{t('Valor del Binder')}: {val_txt}\n"
                f"Cartas cotizadas: {info['priced_count']}/{total_cards}"
            )
            pill.setStyleSheet(
                f"QLabel {{ background-color: {bg}; color: {fg}; border: 1px solid {bd}; "
                f"border-radius: 8px; padding: 3px 10px; font-size: 11px; font-weight: bold; }}"
                f"QLabel:hover {{ background-color: {hover_bg}; border-color: {fg}; }}"
            )
            pills_layout.addWidget(pill)
    else:
        base_usd = price_summary["base_total_usd"]
        base_fmt = format_price(base_usd, "USD", target_currency=active_curr, include_code=True)
        hint_txt = t("Presiona 'Cotizar Mercado' para comparar precios entre TCGPlayer, TCGMatch y PokemonTCG")
        pill = QLabel(t("Mercado Base"))
        pill.setCursor(Qt.CursorShape.PointingHandCursor)
        pill.setToolTip(
            f"{t('Mercado Base')}\n"
            f"{t('Valor del Binder')}: {base_fmt}\n"
            f"Cartas con precio base: {price_summary['base_priced_count']}/{total_cards}\n"
            f"{hint_txt}"
        )
        pill.setStyleSheet(
            "QLabel { background-color: #fff0f3; color: #703043; border: 1px solid #f2a7b7; "
            "border-radius: 8px; padding: 3px 10px; font-size: 11px; font-weight: bold; }"
            "QLabel:hover { background-color: #ffe4e9; border-color: #f56b7b; }"
        )
        pills_layout.addWidget(pill)

    pills_layout.addStretch()
