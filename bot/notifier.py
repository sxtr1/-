from __future__ import annotations

import asyncio
import logging

from aiogram.exceptions import TelegramNetworkError

from bot.formatter import format_best_header, format_listing, format_listing_short
from bot.modes import MODES, get_mode
from bot.models import ApartmentListing
from bot.settings import Settings
from bot.storage import Storage
from bot.telegram_transport import build_bot, resolve_telegram_proxy

logger = logging.getLogger(__name__)

_bot = None
_current_proxy: str | None = None
_transport_lock = asyncio.Lock()


async def _refresh_transport(settings: Settings) -> None:
    global _bot, _current_proxy
    async with _transport_lock:
        proxy = await resolve_telegram_proxy(settings.bot_token, settings.telegram_proxy)
        if proxy == _current_proxy and _bot is not None:
            return
        _current_proxy = proxy
        _bot = build_bot(settings.bot_token, proxy)


async def send_listing(chat_id: int, listing: ApartmentListing, settings: Settings) -> bool:
    await _refresh_transport(settings)
    assert _bot is not None
    text = format_listing(listing)
    for attempt in range(2):
        try:
            if listing.image_url:
                caption = format_listing_short(listing)
                try:
                    await _bot.send_photo(chat_id, photo=listing.image_url, caption=caption, parse_mode="HTML")
                    if len(text) > len(caption):
                        await _bot.send_message(chat_id, text, parse_mode="HTML")
                    return True
                except Exception as exc:
                    logger.warning("Photo failed %s: %s", listing.listing_id, exc)
            await _bot.send_message(chat_id, text, parse_mode="HTML")
            return True
        except TelegramNetworkError as exc:
            logger.warning("Send listing failed (attempt %s): %s", attempt + 1, exc)
            await _refresh_transport(settings)
            await asyncio.sleep(1.5)
    return False


def qualifies_for_auto_notify(listing: ApartmentListing, *, min_flip: float) -> bool:
    analysis = listing.analysis or {}
    fm = analysis.get("flip_model") or {}
    market = analysis.get("market") or {}
    flip = float(analysis.get("flip_score") or 0)
    mfi = float(fm.get("mfi_score") or 0)

    if market.get("is_margin_anomaly") or market.get("needs_manual_verification"):
        return False
    if analysis.get("is_good_deal"):
        return True
    if fm and fm.get("passes_70_rule") and mfi >= 65:
        conf = market.get("market_confidence") or "none"
        if conf in {"high", "medium"} and int(market.get("sample_size") or 0) >= 5:
            return float(fm.get("net_roi_pct") or 0) >= 5
    if flip >= min_flip and mfi >= 60:
        conf = market.get("market_confidence") or "none"
        samples = int(market.get("sample_size") or 0)
        if conf in {"high", "medium"} and samples >= 5:
            return float(fm.get("net_roi_pct") or -999) >= 3
    return False


async def auto_notify_after_scan(storage: Storage, settings: Settings) -> int:
    """Рассылает новые сделки подписчикам без нажатия кнопок."""
    if not settings.auto_notify:
        return 0
    if not settings.bot_token:
        logger.warning("AUTO_NOTIFY: BOT_TOKEN missing")
        return 0

    subscribers = storage.list_subscribers()
    if not subscribers:
        logger.info("AUTO_NOTIFY: no subscribers")
        return 0

    sent = 0
    for mode_id in MODES:
        mode = get_mode(mode_id)
        deals = storage.fetch_best_deals(
            search_mode=mode_id,
            limit=settings.scan.max_notify_per_scan,
            min_flip_score=settings.auto_notify_min_flip,
        )
        fresh = storage.filter_unnotified(deals, min_flip_delta=0.4)
        if not fresh:
            continue

        header = (
            f"🔔 <b>Новые сделки · {mode.title}</b>\n"
            f"{mode.hint}\n\n"
            f"Найдено {len(fresh)} — отправляю автоматически."
        )
        for chat_id in subscribers:
            try:
                await _refresh_transport(settings)
                assert _bot is not None
                await _bot.send_message(chat_id, header, parse_mode="HTML")
            except Exception as exc:
                logger.warning("AUTO_NOTIFY header failed chat=%s: %s", chat_id, exc)
                continue

            for listing in fresh:
                if not qualifies_for_auto_notify(listing, min_flip=settings.auto_notify_min_flip):
                    continue
                ok = await send_listing(chat_id, listing, settings)
                if ok:
                    storage.mark_notified(listing)
                    sent += 1
                await asyncio.sleep(0.4)

    if sent:
        logger.info("AUTO_NOTIFY: delivered %s listing(s)", sent)
    return sent
