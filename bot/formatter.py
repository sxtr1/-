from __future__ import annotations

import html

from bot.models import ApartmentListing
from bot.settings import SearchCriteria

TELEGRAM_CAPTION_LIMIT = 1024


def _esc(text: str | None) -> str:
    if not text:
        return "—"
    return html.escape(str(text), quote=False)


def _score_emoji(score: float) -> str:
    if score >= 8.5:
        return "🔥"
    if score >= 7.0:
        return "✅"
    if score >= 5.5:
        return "😐"
    return "⚠️"


def _market_label(position: str, delta_pct: float) -> str:
    if position == "below_market" or delta_pct <= -8:
        return f"📉 ниже рынка ({delta_pct:+.0f}%)"
    if position == "above_market" or delta_pct >= 8:
        return f"📈 выше рынка ({delta_pct:+.0f}%)"
    return f"➖ около рынка ({delta_pct:+.0f}%)"


def format_criteria(criteria: SearchCriteria) -> str:
    return (
        "<b>Критерии поиска</b>\n"
        f"• Внутри МКАД\n"
        f"• Не апартаменты, не доли\n"
        f"• До метро ≤ {criteria.max_metro_walk_min} мин пешком\n"
        f"• Площадь от {criteria.min_area:g} м²\n"
        f"• Цена до {criteria.max_price:,} ₽\n".replace(",", " ")
        + f"• Не первый этаж (от {criteria.min_floor})\n"
        f"• Лифт обязателен\n"
        f"• Электрическая плита (без газа)"
    )


def format_welcome() -> str:
    from bot.modes import MODES, MODE_MAX_FLIP, MODE_MERGED, MODE_LARGE

    return (
        "🏠 <b>Flip-бот по квартирам Москвы</b>\n\n"
        "Фоновый скан Циан + Avito обновляет каталог. "
        "Выберите режим и запросите топ вариантов.\n\n"
        f"• {MODES[MODE_MAX_FLIP].button} — {MODES[MODE_MAX_FLIP].hint}\n"
        f"• {MODES[MODE_MERGED].button} — {MODES[MODE_MERGED].hint}\n"
        f"• {MODES[MODE_LARGE].button} — {MODES[MODE_LARGE].hint}"
    )


def format_best_header(*, mode, count: int, total: int, scanned: int | None = None) -> str:
    base = f"<b>{mode.title}</b>\n{mode.hint}\n\nПоказываю {count} из {total} в каталоге flip"
    if scanned and scanned > total:
        base += f"\n<i>📡 Просмотрено на последнем скане: {scanned:,}</i>".replace(",", " ")
    return base


def format_status(
    *,
    subscribers: int,
    seen: int,
    criteria: SearchCriteria,
    run_mode: str,
    market_samples: int = 0,
) -> str:
    return (
        f"<b>Статус</b>\n"
        f"Режим: <code>{run_mode}</code>\n"
        f"Подписчиков: {subscribers}\n"
        f"В каталоге: {seen}\n"
        f"Рыночных сэмплов: {market_samples}\n\n"
        f"{format_criteria(criteria)}"
    )


def format_analysis_block(analysis: dict) -> str:
    score = float(analysis.get("score") or 0)
    flip_score = float(analysis.get("flip_score") or 0)
    fm = analysis.get("flip_model") or {}
    market = analysis.get("market") or {}
    resale = market.get("resale") or {}
    delta = float(market.get("price_vs_market_pct") or 0)
    ppm = int(market.get("price_per_m2") or 0)
    median = int(market.get("market_median_m2") or 0)
    position = market.get("market_position") or "at_market"

    mfi = float(fm.get("mfi_score") or 0)
    grade = fm.get("mfi_grade") or "—"
    if mfi > 0:
        lines = [
            f"\n📊 <b>MFI {mfi:g}/100</b> · grade <b>{grade}</b> · flip <b>{flip_score:g}/10</b> {_score_emoji(flip_score)}",
            f"<b>{_esc(analysis.get('verdict') or '—')}</b>",
        ]
    else:
        lines = [
            f"\n📊 <b>Оценка {score:g}/10</b> · flip <b>{flip_score:g}/10</b> {_score_emoji(flip_score)}",
            f"<b>{_esc(analysis.get('verdict') or '—')}</b>",
        ]

    if fm:
        lines.append(
            f"💰 <b>P/L:</b> {int(fm.get('net_profit') or 0):+,} ₽ · ROI {float(fm.get('net_roi_pct') or 0):+.1f}% · "
            f"годовых ~{float(fm.get('annualized_roi_pct') or 0):+.1f}%".replace(",", " ")
        )
        lines.append(
            f"🏷 ARV {int(fm.get('arv_base') or 0):,} ₽ · вложено {int(fm.get('total_investment') or 0):,} ₽".replace(",", " ")
        )
        rule = float(fm.get("seventy_rule_ratio") or 0)
        rule_ok = "✅" if fm.get("passes_70_rule") else "❌"
        lines.append(f"📐 Правило 70%: {rule:.0%} {rule_ok} · ремонт ~{int(fm.get('reno_cost') or 0):,} ₽".replace(",", " "))
        comp = fm.get("components") or {}
        if comp:
            lines.append(
                f"🧮 ROI {comp.get('roi', 0)} + comps {comp.get('comps', 0)} + "
                f"70% {comp.get('rule_70', 0)} + цена {comp.get('price_position', 0)} + "
                f"локация {comp.get('location', 0)} − риск {10 - float(comp.get('risk', 0)):g}"
            )
    elif resale:
        net = int(resale.get("net_profit_estimate") or 0)
        net_pct = float(resale.get("net_profit_pct") or 0)
        gross = int(resale.get("gross_profit") or 0)
        mval = int(resale.get("market_value") or 0)
        lines.append(
            f"💰 <b>Перепродажа (оценка бота):</b> ~{net:+,} ₽ после издержек ({net_pct:+.1f}%)".replace(",", " ")
        )
        lines.append(
            f"📊 рынок {mval:,} ₽ · валовая маржа {gross:+,} ₽".replace(",", " ")
        )

    conf = market.get("market_confidence") or "none"
    samples = int(market.get("sample_size") or 0)
    if conf == "high":
        lines.append(f"📎 Компы: {samples} · надёжность высокая")
    elif conf == "medium":
        lines.append(f"📎 Компы: {samples} · надёжность средняя")
    elif samples > 0:
        lines.append(f"📎 Компы: {samples} · ⚠️ мало данных")
    else:
        lines.append("📎 Компы: нет · оценка по ориентиру района")

    if market.get("needs_manual_verification"):
        lines.append("🚨 Рынок >> цены — нужна ручная сверка с ЦИАН/Яндекс")
    if market.get("is_margin_anomaly"):
        lines.append("🚨 Маржа >30% — вероятная ошибка компов, не «золото»")

    reno = analysis.get("renovation") or {}
    if reno:
        state = reno.get("state", "?")
        cost = int(reno.get("cost") or 0)
        if reno.get("net_profit_with_reno") is not None:
            lines.append(
                f"🔧 <b>С ремонтом:</b> ~{int(reno['net_profit_with_reno']):+,} ₽ ({float(reno.get('net_profit_pct_with_reno', 0)):+.1f}%) · {state} ~{cost:,} ₽".replace(",", " ")
            )
        if reno.get("state") == "ready" and reno.get("net_profit_ready") is not None:
            lines.append(
                f"✨ <b>Без ремонта:</b> ~{int(reno['net_profit_ready']):+,} ₽ ({float(reno.get('net_profit_pct_ready', 0)):+.1f}%)".replace(",", " ")
            )
        elif reno.get("state") in {"full", "cosmetic"} and not reno.get("worth_renovating"):
            lines.append("⚠️ Ремонт может съесть маржу — flip без отделки рискован")

    rv = analysis.get("resale_verdict")
    if rv:
        lines.append(f"📈 {_esc(rv)}")

    if market.get("arv_p25_m2") and market.get("arv_p75_m2"):
        lines.append(
            f"📈 Коридор ₽/m²: {int(market['arv_p25_m2']):,} – {int(market['arv_p75_m2']):,} "
            f"(IQR {float(market.get('comp_iqr_pct') or 0):.0f}%)".replace(",", " ")
        )

    lines.append(_market_label(position, delta))
    lines.append(f"₽/м²: <b>{ppm:,}</b> vs рынок {median:,}".replace(",", " "))

    if analysis.get("is_good_deal"):
        lines.append("💎 <b>Выгодная сделка</b> (компы подтверждены)")
    elif samples < 5 or market.get("needs_manual_verification") or market.get("is_margin_anomaly"):
        lines.append("🔍 <b>Нужна ручная проверка</b> — не доверяйте марже вслепую")

    pros = analysis.get("pros") or []
    cons = analysis.get("cons") or []
    if pros:
        lines.append("➕ " + "; ".join(_esc(x) for x in pros[:3]))
    if cons:
        lines.append("➖ " + "; ".join(_esc(x) for x in cons[:2]))

    summary = (analysis.get("summary") or "").strip()
    if summary and summary != rv:
        lines.append(f"💬 {_esc(summary[:350])}")

    return "\n".join(lines)


def format_listing(listing: ApartmentListing) -> str:
    area = f"{listing.area:g} м²" if listing.area else "—"
    floor = f"{listing.floor}/{listing.floors_total}" if listing.floor and listing.floors_total else (
        str(listing.floor) if listing.floor else "—"
    )
    metro = f"{listing.metro_walk_min} мин пешком" if listing.metro_walk_min else "—"
    elevator = "да" if listing.has_elevator else ("нет" if listing.has_elevator is False else "—")
    stove = listing.stove_type or "—"
    tier = listing.raw_facts.get("deal_tier")
    mode_id = listing.raw_facts.get("search_mode")
    from bot.modes import MODES

    mode_label = MODES[mode_id].button if mode_id in MODES else ""
    tier_label = {
        "flip": "💰 flip",
        "flip_reno": "🔧 flip + ремонт",
        "merged": "🔀 объединённая",
        "large": "🏢 большая",
    }.get(tier, "")
    header = mode_label or tier_label

    text = (
        (f"{header}\n" if header else "")
        + f"<b>{_esc(listing.title)}</b>\n"
        f"💰 <b>{listing.price:,} ₽</b>\n".replace(",", " ")
        + f"📐 {area} · этаж {floor}\n"
        f"🚇 {metro}\n"
        f"🛗 лифт: {elevator} · плита: {_esc(stove)}\n"
        f"📍 {_esc(listing.address)}\n"
        f"🔗 {listing.source.upper()}: {listing.url}"
    )

    if listing.analysis:
        text += format_analysis_block(listing.analysis)
    return text


def format_listing_short(listing: ApartmentListing) -> str:
    """Короткая подпись к фото (лимит Telegram 1024 символа)."""
    area = f"{listing.area:g} м²" if listing.area else "—"
    tier = listing.raw_facts.get("deal_tier")
    mode_id = listing.raw_facts.get("search_mode")
    from bot.modes import MODES

    prefix = MODES[mode_id].button if mode_id in MODES else {
        "flip": "💰 flip",
        "merged": "🔀",
        "large": "🏢",
    }.get(tier, "")
    return (
        prefix
        + f"<b>{_esc(listing.title)}</b>\n"
        f"💰 <b>{listing.price:,} ₽</b> · {area}\n".replace(",", " ")
        + f"📍 {_esc(listing.address)}\n"
        f"🔗 {listing.source.upper()}: {listing.url}"
    )
