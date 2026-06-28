"""Find embedded offer JSON on Cian page."""
import asyncio
import json
import re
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

        scripts = await page.evaluate(
            """() => {
              const out = [];
              for (const s of document.querySelectorAll('script')) {
                const t = s.textContent || '';
                if (t.includes('totalArea') || t.includes('lift') || t.includes('balconiesType')) {
                  out.push(t.slice(0, 3000));
                }
              }
              return out;
            }"""
        )

        all_text = await page.evaluate(
            """() => document.body.innerText"""
        )

        await ctx.close()

    Path("data/probe_cian_embed.txt").write_text("\n---\n".join(scripts), encoding="utf-8")
    for kw in ["Лифт", "лифт", "Плита", "газ", "электр", "этаж", "апартам", "доля"]:
        if kw.lower() in all_text.lower():
            print("found keyword:", kw)


if __name__ == "__main__":
    asyncio.run(main())
