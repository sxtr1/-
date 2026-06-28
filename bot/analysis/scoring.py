from __future__ import annotations

import re

from bot.analysis.market import (
    ListingAnalysis,
    MarketStats,
    MIN_PEER_SAMPLES_STRONG,
    MIN_PEER_SAMPLES_WEAK,
    MAX_FLIP_NO_COMPS,
    apply_confidence_caps,
    _flip_score_from_resale,
)
from bot.models import ApartmentListing
from bot.modes import MODE_MAX_FLIP, MODE_MERGED, MODE_LARGE

RENO_CLAIM_RE = re.compile(
    r"(хорош\w*\s+ремонт|отличн\w*\s+ремонт|качественн\w*\s+ремонт|евроремонт|с\s+ремонтом)",
    re.I,
)
AUCTION_RE = re.compile(r"\b(аукцион|фонд\s+реноваци|залог|обременен|уступк)\b", re.I)


def _has_renovation_data(listing: ApartmentListing) -> bool:
    reno = listing.raw_facts.get("renovation") or {}
    state = reno.get("state")
    return bool(state and state != "unknown")


def _is_auction_listing(listing: ApartmentListing) -> bool:
    blob = f"{listing.title} {listing.description} {listing.address}".lower()
    return bool(AUCTION_RE.search(blob))


def build_listing_analysis(
    listing: ApartmentListing,
    market: MarketStats,
    *,
    search_mode: str = MODE_MAX_FLIP,
) -> ListingAnalysis:
    pros: list[str] = []
    cons: list[str] = []
    risks: list[str] = []
    resale = market.resale

    if market.sample_size < MIN_PEER_SAMPLES_STRONG:
        risks.append(f"Мало компов ({market.sample_size}) — рынок оценён осторожно")
    if market.needs_manual_verification:
        risks.append("Рынок сильно выше цены — проверьте компы вручную")
    if market.is_margin_anomaly:
        risks.append("Маржа >30% — вероятно неверные компы, не «золотая» сделка")

    if market.price_vs_market_pct <= -10:
        pros.append(f"Цена ниже оценки рынка на {abs(market.price_vs_market_pct):.0f}%")
    elif market.price_vs_market_pct >= 10:
        cons.append(f"Выше рынка на {market.price_vs_market_pct:.0f}%")

    if resale:
        if resale.net_profit_pct >= 5:
            pros.append(
                f"Оценка после издержек ~{resale.net_profit_pct:+.0f}% ({resale.net_profit_estimate:,} ₽)".replace(",", " ")
            )
        elif resale.net_profit_pct < 0:
            cons.append(f"Перепродажа в минус ~{resale.net_profit_pct:.0f}%")
        elif resale.net_profit_pct < 3:
            cons.append("Маржа после издержек слишком тонкая")

    if listing.metro_walk_min and listing.metro_walk_min <= 8:
        pros.append(f"Близко к метро ({listing.metro_walk_min} мин)")
    elif listing.metro_walk_min and listing.metro_walk_min > 10:
        cons.append(f"Далеко от метро ({listing.metro_walk_min} мин)")

    if listing.raw_facts.get("offer_type") == "primary" or "дду" in listing.description.lower():
        risks.append("Новостройка — риск сроков сдачи, сложнее быстрый flip")

    if _is_auction_listing(listing):
        risks.append("Аукцион/особый статус — нужны условия торгов и юр. проверка")

    reno = listing.raw_facts.get("renovation") or {}
    if reno.get("worth_renovating") and reno.get("net_profit_pct_with_reno") is not None:
        net_pct = float(reno["net_profit_pct_with_reno"])
        pros.append(f"С ремонтом (оценка) ~{net_pct:+.0f}% ({reno.get('net_profit_with_reno', 0):,} ₽)".replace(",", " "))
    elif reno.get("state") == "ready" and reno.get("net_profit_pct_ready") is not None:
        pros.append("Готовая — flip без вложений в отделку")

    if search_mode == MODE_MERGED:
        signals = listing.raw_facts.get("merged_signals") or []
        if signals:
            pros.append("Объединённая: " + signals[0])

    flip_score = _flip_score_from_resale(resale) if resale else min(market.deal_score, MAX_FLIP_NO_COMPS)
    if not resale or market.sample_size < MIN_PEER_SAMPLES_WEAK:
        flip_score = min(flip_score, MAX_FLIP_NO_COMPS)
    if reno.get("worth_renovating"):
        flip_score = min(10.0, flip_score + 0.3)
    flip_score = apply_confidence_caps(flip_score, market)
    if _is_auction_listing(listing):
        flip_score = min(flip_score, 7.0)

    score = round((market.deal_score + flip_score) / 2, 1)
    score = apply_confidence_caps(score, market)

    is_good = bool(
        resale
        and resale.net_profit_pct >= 5
        and market.price_vs_market_pct <= 0
        and market.sample_size >= MIN_PEER_SAMPLES_STRONG
        and market.market_confidence in {"high", "medium"}
        and not market.needs_manual_verification
        and not market.is_margin_anomaly
    )

    if market.sample_size < MIN_PEER_SAMPLES_STRONG or market.needs_manual_verification:
        verdict = "Нужно проверить — мало компов или сомнительная оценка рынка"
        resale_verdict = "Не доверяйте марже без ручной сверки с ЦИАН/Яндекс по ЖК"
    elif market.is_margin_anomaly:
        verdict = "Аномальная маржа — вероятно неверные компы"
        resale_verdict = "Сверьте ₽/м² с аналогами в том же доме/ЖК"
    elif resale and resale.net_profit_pct >= 7 and market.market_confidence == "high":
        verdict = "Потенциал перепродажи (при подтверждённых компах)"
        resale_verdict = (
            f"Оценка: ~{resale.net_profit_estimate:,} ₽ после издержек ({resale.net_profit_pct:+.1f}%)".replace(",", " ")
        )
    elif resale and resale.net_profit_pct >= 3:
        verdict = "Умеренный потенциал — нужна проверка"
        resale_verdict = f"Ориентир ~{resale.net_profit_estimate:,} ₽ после издержек".replace(",", " ")
    elif resale and resale.net_profit_pct >= 0:
        verdict = "Около рынка — flip маловероятен"
        resale_verdict = "Маржа слишком тонкая для перепродажи"
    else:
        verdict = "Дорого для перепродажи"
        resale_verdict = "Покупка выше рынка — flip в убыток"

    return ListingAnalysis(
        score=score,
        verdict=verdict,
        is_good_deal=is_good,
        market=market,
        flip_score=flip_score,
        resale_verdict=resale_verdict,
        pros=pros[:4],
        cons=cons[:4],
        risks=risks[:3],
        summary=resale_verdict,
        model="mfi",
    )
