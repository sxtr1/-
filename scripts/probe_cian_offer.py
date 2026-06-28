"""Probe single Cian offer page for structured data."""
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
    payloads = []

    async with async_playwright() as pw:
        ctx = await pw.chromium.launch_persistent_context(
            user_data_dir=str(site.profile_dir),
            headless=True,
            locale="ru-RU",
            user_agent=USER_AGENT,
        )
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()

        async def on_response(resp):
            if "cian.ru" not in resp.url or resp.request.resource_type not in {"xhr", "fetch"}:
                return
            if any(x in resp.url for x in ("offer", "object", "card", "detail")):
                try:
                    payloads.append({"url": resp.url, "body": await resp.json()})
                except Exception:
                    pass

        page.on("response", on_response)
        await page.goto(url, wait_until="domcontentloaded", timeout=120_000)
        await page.wait_for_timeout(5000)

        html = await page.content()
        ld = re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
        facts = await page.locator('[data-name="OfferFactItem"]').all_inner_texts()

        await ctx.close()

    Path("data/probe_cian_offer.json").write_text(
        json.dumps({"payloads": payloads[:5], "ld": ld[:2], "facts": facts}, ensure_ascii=False, indent=2)[:100000],
        encoding="utf-8",
    )
    print("payloads", len(payloads))
    print("facts", facts[:20])


if __name__ == "__main__":
    asyncio.run(main())
