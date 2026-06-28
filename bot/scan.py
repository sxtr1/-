from __future__ import annotations

import argparse
import asyncio
import logging

from bot.collector import collect_and_pick_deals
from bot.formatter import format_listing
from bot.settings import get_settings

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)


async def main() -> None:
    parser = argparse.ArgumentParser(description="Разовый широкий сбор")
    parser.add_argument("--source", choices=["cian", "avito", "all"], default="all")
    parser.add_argument("--pages", type=int, default=None)
    args = parser.parse_args()

    settings = get_settings()
    sources = ["cian", "avito"] if args.source == "all" else [args.source]
    pages = args.pages or settings.max_pages_per_source

    notify, all_listings = await collect_and_pick_deals(
        settings.criteria,
        settings.scan,
        sources=sources,
        max_pages=pages,
        enrich_details=settings.enrich_details,
    )

    print(f"\n=== Просмотрено: {len(all_listings)} | К отправке: {len(notify)} ===")
    for listing in notify[:25]:
        print(format_listing(listing).replace("<b>", "").replace("</b>", ""))
        print("-" * 40)


if __name__ == "__main__":
    asyncio.run(main())
