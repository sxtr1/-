"""Quick probe of Cian search page structure."""
import asyncio
import json
import re
from pathlib import Path

from bot.browser.profiles import get_site
from bot.browser.session import USER_AGENT


async def main() -> None:
    from playwright.async_api import async_playwright

    site = get_site("cian")
    url = (
        "https://www.cian.ru/cat.php?"
        "deal_type=sale&engine_version=2&offer_type=flat&region=1"
        "&maxprice=19700000&minarea=44&foot_min=12&only_foot=2"
        "&floornl=2&incity=1"  # incity = inside MKAD attempt
    )

    async with async_playwright() as pw:
        ctx = await pw.chromium.launch_persistent_context(
            user_data_dir=str(site.profile_dir),
            headless=True,
            locale="ru-RU",
            user_agent=USER_AGENT,
        )
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        api_payloads: list[dict] = []

        async def on_response(resp):
            if "cian.ru" not in resp.url:
                return
            if resp.request.resource_type not in {"xhr", "fetch"}:
                return
            if "search" in resp.url.lower() or "offers" in resp.url.lower() or "catalog" in resp.url.lower():
                try:
                    body = await resp.json()
                    api_payloads.append({"url": resp.url, "keys": list(body.keys()) if isinstance(body, dict) else type(body).__name__})
                except Exception:
                    pass

        page.on("response", on_response)
        await page.goto(url, wait_until="domcontentloaded", timeout=120_000)
        await page.wait_for_timeout(5000)

        html = await page.content()
        cards = await page.locator('[data-name="CardComponent"]').count()
        offers_in_html = len(re.findall(r'/sale/flat/\d+', html))

        out = Path("data/probe_cian.json")
        out.write_text(json.dumps({
            "url": page.url,
            "cards": cards,
            "offer_links": offers_in_html,
            "api_calls": api_payloads[:15],
            "title": await page.title(),
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        print(out.read_text(encoding="utf-8"))
        await ctx.close()


if __name__ == "__main__":
    asyncio.run(main())
