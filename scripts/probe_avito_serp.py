"""Diagnose Avito SERP selectors."""
import asyncio
import json

from bot.browser.context import open_site_context


async def main() -> None:
    url = "https://www.avito.ru/moskva/kvartiry/prodam?pmax=19700000&s=104"
    async with open_site_context("avito") as (ctx, _):
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto(url, wait_until="domcontentloaded", timeout=120_000)
        try:
            await page.wait_for_selector('[data-marker="item"], [data-marker="catalog-serp"]', timeout=15_000)
        except Exception:
            pass
        await page.wait_for_timeout(4000)
        data = await page.evaluate(
            """() => {
              const counts = {};
              for (const sel of [
                '[data-marker="item"]',
                '[data-marker="catalog-serp"] [data-marker="item"]',
                '[itemtype="http://schema.org/Product"]',
                'div[data-item-id]',
                'a[data-marker="item-title"]',
              ]) counts[sel] = document.querySelectorAll(sel).length;
              const sample = document.querySelector('[data-marker="item"]');
              return {
                url: location.href,
                title: document.title,
                counts,
                sampleText: sample ? sample.innerText.slice(0, 200) : null,
                blocked: document.body.innerText.includes('Доступ ограничен') || document.body.innerText.includes('captcha'),
              };
            }"""
        )
        print(json.dumps(data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
