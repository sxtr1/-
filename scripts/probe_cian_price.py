"""Probe Cian card price structure."""
import asyncio
import json
from bot.browser.context import open_site_context
from bot.settings import CIAN_SEARCH_URL, SearchCriteria

async def main():
    c = SearchCriteria()
    url = CIAN_SEARCH_URL.format(max_price=c.max_price, min_area=44, metro_min=12, min_floor=2)
    async with open_site_context("cian") as (ctx, _):
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto(url, wait_until="domcontentloaded", timeout=120000)
        await page.wait_for_timeout(3000)
        sample = await page.evaluate("""() => {
          const card = document.querySelector('[data-name="CardComponent"]');
          if (!card) return null;
          const priceEl = card.querySelector('[data-mark="MainPrice"], [data-testid="price-amount"], span[class*="price"]');
          return {
            text: card.innerText.slice(0, 500),
            priceEl: priceEl?.innerText,
            html: card.innerHTML.slice(0, 2000),
          };
        }""")
        print(json.dumps(sample, ensure_ascii=False, indent=2)[:4000])

asyncio.run(main())
