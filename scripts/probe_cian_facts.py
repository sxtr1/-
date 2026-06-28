"""Extract Cian offer characteristics from page."""
import asyncio
import json
from pathlib import Path

from bot.browser.profiles import get_site
from bot.browser.session import USER_AGENT


async def main() -> None:
    from playwright.async_api import async_playwright

    site = get_site("cian")
    url = "https://www.cian.ru/sale/flat/326694464/"

    async with async_playwright() as pw:
        ctx = await pw.chromium.launch_persistent_context(
            user_data_dir=str(site.profile_dir),
            headless=True,
            locale="ru-RU",
            user_agent=USER_AGENT,
        )
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto(url, wait_until="domcontentloaded", timeout=120_000)
        await page.wait_for_timeout(4000)

        data = await page.evaluate(
            """() => {
              const pairs = [];
              document.querySelectorAll('[data-name="OfferSummaryInfoItem"], [data-name="ObjectFactItem"], li').forEach(el => {
                const t = (el.innerText || '').trim();
                if (t && t.length < 120) pairs.push(t);
              });
              const title = document.querySelector('h1')?.innerText || '';
              const price = document.querySelector('[data-name="OfferPrice"]')?.innerText || '';
              return { title, price, pairs: [...new Set(pairs)].slice(0, 80) };
            }"""
        )
        await ctx.close()

    print(json.dumps(data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
