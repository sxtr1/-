from __future__ import annotations

import asyncio
import logging

from aiogram import Dispatcher, F
from aiogram.exceptions import TelegramNetworkError
from aiogram.filters import Command
from aiogram.types import CallbackQuery, ErrorEvent, Message

from bot.formatter import format_best_header, format_listing, format_welcome
from bot.keyboards import CB_BEST, best_count_keyboard, main_menu
from bot.modes import MODES, get_mode
from bot.notifier import send_listing as notifier_send_listing
from bot.settings import get_settings
from bot.storage import Storage
from bot.telegram_transport import build_bot, resolve_telegram_proxy

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

settings = get_settings()
storage = Storage(settings.db_path)

bot = build_bot(settings.bot_token, settings.telegram_proxy)
dp = Dispatcher()
_current_proxy: str | None = settings.telegram_proxy
_transport_lock = asyncio.Lock()

MODE_BUTTONS = {m.button for m in MODES.values()}


def _mode_by_button(text: str):
    for mode in MODES.values():
        if mode.button == text:
            return mode
    return None


async def refresh_bot_transport() -> None:
    global bot, _current_proxy
    async with _transport_lock:
        proxy = await resolve_telegram_proxy(settings.bot_token, settings.telegram_proxy)
        if proxy == _current_proxy and bot is not None:
            return
        logger.info("Switching Telegram transport: %s -> %s", _current_proxy, proxy)
        _current_proxy = proxy
        bot = build_bot(settings.bot_token, proxy)


async def safe_answer(message: Message, text: str, **kwargs) -> bool:
    for attempt in range(3):
        try:
            await message.answer(text, **kwargs)
            return True
        except TelegramNetworkError as exc:
            logger.warning("Telegram send failed (attempt %s): %s", attempt + 1, exc)
            await refresh_bot_transport()
            await asyncio.sleep(1.5 * (attempt + 1))
    return False


async def send_listing(chat_id: int, listing) -> None:
    ok = await notifier_send_listing(chat_id, listing, settings)
    if not ok:
        logger.warning("Failed to send listing %s to %s", listing.dedupe_key, chat_id)


async def send_best_deals(chat_id: int, search_mode: str, *, limit: int = 5) -> None:
    mode = get_mode(search_mode)
    deals = storage.fetch_best_deals(search_mode=search_mode, limit=limit)
    total = storage.count_candidates(search_mode=search_mode)

    if not deals:
        await bot.send_message(
            chat_id,
            f"Пока нет вариантов в режиме <b>{mode.title}</b>.\n"
            f"{mode.hint}\n\n"
            "Фоновый скан обновляет каталог каждые 10 мин — попробуйте позже.",
            parse_mode="HTML",
            reply_markup=main_menu(),
        )
        return

    await bot.send_message(
        chat_id,
        format_best_header(mode=mode, count=len(deals), total=total, scanned=storage.count_market_samples()),
        parse_mode="HTML",
        reply_markup=main_menu(),
    )
    for listing in deals:
        await send_listing(chat_id, listing)
        await asyncio.sleep(0.35)


@dp.errors()
async def on_error(event: ErrorEvent) -> bool:
    exc = event.exception
    if isinstance(exc, TelegramNetworkError):
        logger.warning("Handler network error: %s", exc)
        await refresh_bot_transport()
        return True
    logger.exception("Unhandled error: %s", exc)
    return True


@dp.message(Command("start"))
async def cmd_start(message: Message) -> None:
    storage.add_subscriber(message.chat.id, message.from_user.username if message.from_user else None)
    ok = await safe_answer(message, format_welcome(), parse_mode="HTML", reply_markup=main_menu())
    if not ok:
        await safe_answer(message, "🏠 Бот на связи, но Telegram нестабилен. Нажмите /start ещё раз через 10 сек.")


@dp.message(Command("ping"))
async def cmd_ping(message: Message) -> None:
    await safe_answer(message, "🏠 Бот на связи. Выберите режим flip в меню ниже.", reply_markup=main_menu())


@dp.message(F.text.in_(MODE_BUTTONS))
async def btn_mode(message: Message) -> None:
    mode = _mode_by_button(message.text or "")
    if not mode:
        return
    await safe_answer(
        message,
        f"<b>{mode.title}</b>\n{mode.hint}\n\nСколько лучших вариантов показать?",
        parse_mode="HTML",
        reply_markup=best_count_keyboard(mode.id),
    )


@dp.callback_query(F.data.startswith(f"{CB_BEST}:"))
async def cb_best(query: CallbackQuery) -> None:
    await query.answer("Подбираю лучшие…")
    if not query.message:
        return
    parts = (query.data or "").split(":")
    if len(parts) != 3:
        return
    search_mode = parts[1]
    limit = int(parts[2])
    try:
        await query.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    chat_id = query.message.chat.id
    asyncio.create_task(_send_best_background(chat_id, search_mode, limit))


async def _send_best_background(chat_id: int, search_mode: str, limit: int) -> None:
    try:
        await bot.send_chat_action(chat_id, "typing")
        await send_best_deals(chat_id, search_mode, limit=limit)
    except Exception as exc:
        logger.exception("Background send failed: %s", exc)
        await refresh_bot_transport()
        try:
            await bot.send_message(chat_id, "❌ Не удалось отправить. Попробуйте ещё раз.", reply_markup=main_menu())
        except Exception:
            pass


async def transport_watchdog() -> None:
    while True:
        await asyncio.sleep(90)
        try:
            await refresh_bot_transport()
            await bot.get_me()
        except Exception as exc:
            logger.warning("Transport watchdog: %s", exc)


async def wait_for_telegram() -> None:
    while True:
        await refresh_bot_transport()
        try:
            me = await bot.get_me()
            logger.info("Telegram bot ready: @%s", me.username)
            return
        except Exception as exc:
            logger.warning("Telegram unavailable, retry 10s: %s", exc)
            await asyncio.sleep(10)


async def main() -> None:
    if not settings.bot_token:
        raise SystemExit("BOT_TOKEN не задан в .env")
    await wait_for_telegram()
    asyncio.create_task(transport_watchdog())
    await dp.start_polling(bot, polling_timeout=30, handle_signals=True)


if __name__ == "__main__":
    asyncio.run(main())
