"""Dump Cian API response sample."""
import asyncio
import json
from pathlib import Path

from bot.browser.profiles import get_site
from bot.browser.session import USER_AGENT

URL = (
    "https://www.cian.ru/cat.php?"
    "deal_type=sale&engine_version=2&offer_type=flat&region=1"
    "&maxprice=19700000&minarea=44&foot_min=12&only_foot=2"
    "&floornl=2&incity=1"
)


async def main() -> None:
    from playwright.async_api import async_playwright

    site = get_site("cian")
    captured = {}

    async with async_playwright() as pw:
        ctx = await pw.chromium.launch_persistent_context(
            user_data_dir=str(site.profile_dir),
            headless=True,
            locale="ru-RU",
            user_agent=USER_AGENT,
        )
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()

        async def on_response(resp):
            if "get-infinite-search-result-desktop" in resp.url:
                try:
                    captured["body"] = await resp.json()
                except Exception:
                    pass

        page.on("response", on_response)
        await page.goto(URL, wait_until="domcontentloaded", timeout=120_000)
        await page.wait_for_timeout(6000)
        await ctx.close()

    body = captured.get("body", {})
    infinite = body.get("infiniteSearchResult")
    if isinstance(infinite, list):
        offers = infinite
    elif isinstance(infinite, dict):
        offers = infinite.get("items") or infinite.get("offersSerialized") or []
    else:
        offers = []
    sample = offers[:3] if offers else body

    out = Path("data/probe_cian_api.json")
    out.write_text(json.dumps(sample, ensure_ascii=False, indent=2)[:120000], encoding="utf-8")
    print(f"items: {len(offers)}")
    if offers:
        first = offers[0]
        print("first keys:", list(first.keys()) if isinstance(first, dict) else type(first))
        if isinstance(first, dict) and "offer" in first:
            print("offer keys:", list(first["offer"].keys())[:30])


if __name__ == "__main__":
    asyncio.run(main())
