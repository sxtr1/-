from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from playwright.async_api import BrowserContext, Playwright, async_playwright

from bot.browser.profiles import SiteConfig, get_site
from bot.browser.session import USER_AGENT


@asynccontextmanager
async def open_site_context(
    site_key: str,
    *,
    headless: bool = True,
) -> AsyncIterator[tuple[BrowserContext, SiteConfig]]:
    site = get_site(site_key)
    site.profile_dir.mkdir(parents=True, exist_ok=True)

    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(site.profile_dir),
            headless=headless,
            locale="ru-RU",
            viewport={"width": 1366, "height": 900},
            user_agent=USER_AGENT,
            args=["--disable-blink-features=AutomationControlled"],
        )
        try:
            yield context, site
        finally:
            await context.close()
