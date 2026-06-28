"""Probe Avito listing detail params."""
import asyncio
import json

from bot.browser.context import open_site_context
from bot.settings import AVITO_SEARCH_URL, SearchCriteria


async def main() -> None:
    c = SearchCriteria()
    url = AVITO_SEARCH_URL.format(max_price=c.max_price)
    async with open_site_context("avito") as (ctx, _):
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto(url, wait_until="domcontentloaded", timeout=120_000)
        await page.wait_for_timeout(3000)
        href = await page.eval_on_selector(
            'a[data-marker="item-title"]',
            "el => el.href.split('?')[0]",
        )
        await page.goto(href, wait_until="domcontentloaded", timeout=120_000)
        await page.wait_for_timeout(4000)
        data = await page.evaluate(
            """() => {
              const params = [];
              document.querySelectorAll(
                'li.params-paramsList__item, [data-marker="item-params"] li, [data-marker="item-params"] span'
              ).forEach(el => {
                const t = el.innerText.trim();
                if (t) params.push(t);
              });
              const body = document.body.innerText;
              const kw = body.split('\\n').filter(l => /лифт|плит|газ|элект/i.test(l)).slice(0, 30);
              return { title: document.querySelector('h1')?.innerText, params, kw, href: location.href };
            }"""
        )
        print(json.dumps(data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
