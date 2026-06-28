from __future__ import annotations

import argparse
import asyncio
import logging

import aiohttp

from bot.collector import fetch_all_listings
from bot.settings import get_settings
from bot.modes import unified_criteria, unified_scan_settings

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)


async def post_to_hub(listings, settings) -> None:
    if not settings.hub_url:
        raise RuntimeError("HUB_URL не задан в .env")

    from dataclasses import asdict

    payload = {"listings": [asdict(x) for x in listings]}

    headers = {"Content-Type": "application/json"}
    if settings.hub_secret:
        headers["X-Hub-Secret"] = settings.hub_secret

    url = settings.hub_url.rstrip("/") + "/api/listings"
    async with aiohttp.ClientSession() as session:
        async with session.post(url, json=payload, headers=headers, timeout=aiohttp.ClientTimeout(total=120)) as resp:
            body = await resp.text()
            if resp.status >= 300:
                raise RuntimeError(f"Hub returned {resp.status}: {body[:500]}")
            logger.info("Hub response: %s", body)


async def run_once() -> None:
    settings = get_settings()
    criteria = unified_criteria()
    scan = unified_scan_settings(settings.scan)
    all_listings = await fetch_all_listings(
        criteria,
        scan,
        sources=["avito"],
        max_pages=settings.max_pages_per_source,
        enrich_details=settings.enrich_details,
    )
    logger.info("Avito agent: parsed=%s", len(all_listings))

    if not all_listings:
        logger.info("Nothing to send.")
        return

    await post_to_hub(all_listings, settings)
    logger.info("Sent %s raw listings to hub", len(all_listings))


async def run_loop(interval_min: int) -> None:
    while True:
        try:
            await run_once()
        except Exception as exc:
            logger.exception("Agent cycle failed: %s", exc)
        await asyncio.sleep(interval_min * 60)


def main() -> None:
    parser = argparse.ArgumentParser(description="Avito-агент для домашнего сервера без VPN")
    parser.add_argument("--once", action="store_true", help="Один проход и выход")
    parser.add_argument("--interval", type=int, default=None, help="Интервал в минутах")
    args = parser.parse_args()

    settings = get_settings()
    if not settings.hub_url:
        raise SystemExit("Укажи HUB_URL в .env (адрес машины с Telegram/VPN)")

    interval = args.interval or settings.check_interval_minutes
    if args.once:
        asyncio.run(run_once())
    else:
        asyncio.run(run_loop(interval))


if __name__ == "__main__":
    main()
