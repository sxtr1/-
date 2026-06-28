"""Capture all Cian XHR responses during search."""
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
    hits: list[dict] = []

    async with async_playwright() as pw:
        ctx = await pw.chromium.launch_persistent_context(
            user_data_dir=str(site.profile_dir),
            headless=True,
            locale="ru-RU",
            user_agent=USER_AGENT,
        )
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()

        async def on_response(resp):
            if resp.request.resource_type not in {"xhr", "fetch"}:
                return
            if "cian.ru" not in resp.url:
                return
            try:
                body = await resp.json()
                preview = json.dumps(body, ensure_ascii=False)[:500]
            except Exception:
                preview = "<non-json>"
            hits.append({"url": resp.url, "preview": preview})

        page.on("response", on_response)
        await page.goto(URL, wait_until="networkidle", timeout=120_000)
        await page.wait_for_timeout(3000)

        card_text = await page.locator('[data-name="CardComponent"]').first.inner_text()
        card_html = await page.locator('[data-name="CardComponent"]').first.inner_html()

        await ctx.close()

    Path("data/probe_cian_xhr.json").write_text(
        json.dumps(hits, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    Path("data/probe_cian_card.txt").write_text(card_text, encoding="utf-8")
    Path("data/probe_cian_card.html").write_text(card_html[:8000], encoding="utf-8")
    print(f"xhr hits: {len(hits)}")
    for h in hits:
        print(h["url"][:120])


if __name__ == "__main__":
    asyncio.run(main())
