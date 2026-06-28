"""Quick probe of Avito search page structure."""
import asyncio
import json
import re
from pathlib import Path

from bot.browser.profiles import get_site
from bot.browser.session import USER_AGENT


async def main() -> None:
    from playwright.async_api import async_playwright

    site = get_site("avito")
    # Moscow, buy flat, price to 19.7M, area from 44
    url = (
        "https://www.avito.ru/moskva/kvartiry/prodam"
        "?pmax=19700000&pmin=0&s=104"
        "&params[499]=5257"  # area from - need to check
    )

    async with async_playwright() as pw:
        ctx = await pw.chromium.launch_persistent_context(
            user_data_dir=str(site.profile_dir),
            headless=True,
            locale="ru-RU",
            user_agent=USER_AGENT,
        )
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto(
            "https://www.avito.ru/moskva/kvartiry/prodam?pmax=19700000",
            wait_until="domcontentloaded",
            timeout=120_000,
        )
        await page.wait_for_timeout(5000)

        html = await page.content()
        items = len(re.findall(r'/moskva/kvartiry/', html))

        out = Path("data/probe_avito.json")
        out.write_text(json.dumps({
            "url": page.url,
            "kvartiry_refs": items,
            "title": await page.title(),
            "item_cards": await page.locator('[data-marker="item"]').count(),
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        print(out.read_text(encoding="utf-8"))
        await ctx.close()


if __name__ == "__main__":
    asyncio.run(main())
