from __future__ import annotations

import logging
from pathlib import Path

from playwright.async_api import BrowserContext, Page

logger = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


async def save_session(context: BrowserContext, session_file: Path) -> None:
    session_file.parent.mkdir(parents=True, exist_ok=True)
    await context.storage_state(path=str(session_file))
    logger.info("Сессия сохранена: %s", session_file)


async def is_cian_logged_in(page: Page) -> bool:
    url = page.url.lower()
    if "authenticate" in url or "login" in url:
        return False

    checks = [
        '[data-name="UserAvatar"]',
        'a[href*="my.cian.ru"]',
        '[data-testid="header-user-menu"]',
        'button:has-text("Мои объявления")',
    ]
    for selector in checks:
        try:
            if await page.locator(selector).first.count() > 0:
                if await page.locator(selector).first.is_visible():
                    return True
        except Exception:
            continue

    try:
        has_login = await page.locator('a:has-text("Войти"), button:has-text("Войти")').first.is_visible()
        return not has_login
    except Exception:
        return False


async def is_avito_logged_in(page: Page) -> bool:
    checks = [
        '[data-marker="header/user-menu"]',
        '[data-marker="header/username-button"]',
        'a[href*="/profile"]',
    ]
    for selector in checks:
        try:
            loc = page.locator(selector).first
            if await loc.count() > 0 and await loc.is_visible():
                return True
        except Exception:
            continue

    try:
        login_btn = page.locator('[data-marker="header/login-button"]').first
        if await login_btn.count() > 0 and await login_btn.is_visible():
            return False
    except Exception:
        pass

    try:
        has_login_text = await page.locator('a:has-text("Вход и регистрация")').first.is_visible()
        return not has_login_text
    except Exception:
        return False


async def is_logged_in(site_key: str, page: Page) -> bool:
    if site_key == "cian":
        return await is_cian_logged_in(page)
    if site_key == "avito":
        return await is_avito_logged_in(page)
    return False
