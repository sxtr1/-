from __future__ import annotations

import asyncio
import logging
import subprocess
from pathlib import Path

import aiohttp
from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode

logger = logging.getLogger(__name__)


def outline_vpn_active() -> bool:
    try:
        out = subprocess.check_output(["ip", "route", "show", "default"], text=True, timeout=5)
    except Exception:
        return False
    return "outline-tun" in out


async def _probe(token: str, proxy: str | None, timeout: int = 12) -> bool:
    url = f"https://api.telegram.org/bot{token}/getMe"
    try:
        if proxy:
            connector = aiohttp.TCPConnector()
            async with aiohttp.ClientSession(connector=connector) as session:
                async with session.get(
                    url,
                    proxy=proxy,
                    timeout=aiohttp.ClientTimeout(total=timeout),
                ) as resp:
                    data = await resp.json()
                    return bool(data.get("ok"))
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
                data = await resp.json()
                return bool(data.get("ok"))
    except Exception:
        return False


async def resolve_telegram_proxy(token: str, configured_proxy: str | None) -> str | None:
    """Pick working path: VPN direct first when Outline is up, else SOCKS fallback."""
    for attempt in range(3):
        if outline_vpn_active():
            if await _probe(token, None):
                logger.info("Telegram via Outline VPN (direct)")
                return None
            if configured_proxy and await _probe(token, configured_proxy):
                logger.info("Telegram via SOCKS fallback (VPN up but direct failed)")
                return configured_proxy
        else:
            if configured_proxy and await _probe(token, configured_proxy):
                logger.info("Telegram via SOCKS proxy")
                return configured_proxy
            if await _probe(token, None):
                logger.info("Telegram direct (no VPN)")
                return None
        await asyncio.sleep(2)

    if configured_proxy:
        logger.warning("Probe failed — using configured proxy as last resort")
        return configured_proxy
    return None


def build_bot(token: str, proxy: str | None) -> Bot:
    kwargs = dict(default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    if proxy:
        session = AiohttpSession(proxy=proxy, timeout=90)
        return Bot(token=token, session=session, **kwargs)
    session = AiohttpSession(timeout=90)
    return Bot(token=token, session=session, **kwargs)
