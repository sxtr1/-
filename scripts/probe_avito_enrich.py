"""Probe Avito enrichment for a large flat candidate."""
import asyncio
import json

from bot.browser.context import open_site_context
from bot.models import ApartmentListing
from bot.providers.avito import _enrich_listing
from bot.settings import AVITO_SEARCH_URL, SearchCriteria


async def main() -> None:
    c = SearchCriteria()
    url = AVITO_SEARCH_URL.format(max_price=c.max_price)
    async with open_site_context("avito") as (ctx, _):
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto(url, wait_until="domcontentloaded", timeout=120_000)
        await page.wait_for_timeout(2500)
        cards = await page.evaluate(
            """() => [...document.querySelectorAll('a[data-marker="item-title"]')]
              .map(a => ({ href: a.href.split('?')[0], title: a.innerText.trim() }))
              .filter(x => /51|52|53|54|55|56|57|58|59|60|61|62|63|64|65/.test(x.title))"""
        )
        print("candidates:", json.dumps(cards[:5], ensure_ascii=False, indent=2))
        if not cards:
            return
        card = cards[0]
        listing = ApartmentListing(
            listing_id="probe",
            source="avito",
            url=card["href"],
            title=card["title"],
            price=0,
            area=None,
            floor=None,
            floors_total=None,
            metro_walk_min=None,
            address="",
            description="",
        )
        listing = await _enrich_listing(page, listing)
        print(
            json.dumps(
                {
                    "title": listing.title,
                    "elevator": listing.has_elevator,
                    "stove": listing.stove_type,
                    "facts": listing.raw_facts,
                },
                ensure_ascii=False,
                indent=2,
            )[:5000]
        )


if __name__ == "__main__":
    asyncio.run(main())
