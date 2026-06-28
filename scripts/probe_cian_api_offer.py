"""Try Cian offer API with session cookies."""
import asyncio
import json

from bot.browser.profiles import get_site
from bot.browser.session import USER_AGENT


async def main() -> None:
    from playwright.async_api import async_playwright

    site = get_site("cian")
    async with async_playwright() as pw:
        ctx = await pw.chromium.launch_persistent_context(
            user_data_dir=str(site.profile_dir),
            headless=True,
            locale="ru-RU",
            user_agent=USER_AGENT,
        )
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto("https://www.cian.ru/", wait_until="domcontentloaded", timeout=60_000)

        for endpoint in [
            "https://api.cian.ru/offers/v1/get-offer/?ids=326694464",
            "https://api.cian.ru/1.4/ios/search-offers/?id=326694464",
        ]:
            result = await page.evaluate(
                """async (url) => {
                  const r = await fetch(url, { credentials: 'include' });
                  return { url, status: r.status, body: (await r.text()).slice(0, 4000) };
                }""",
                endpoint,
            )
            print(json.dumps(result, ensure_ascii=False, indent=2)[:2500])
            print("---")

        await ctx.close()


if __name__ == "__main__":
    asyncio.run(main())
