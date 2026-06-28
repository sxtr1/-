from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys

from bot.browser.profiles import SITES, get_site
from bot.browser.session import USER_AGENT, is_logged_in, save_session
from bot.config import SCREENSHOTS_DIR

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)


def _has_display() -> bool:
    if os.environ.get("WAYLAND_DISPLAY") or os.environ.get("XDG_SESSION_TYPE") in {"x11", "wayland"}:
        return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    return bool(os.environ.get("DISPLAY"))


async def interactive_login(site_key: str, *, wait_seconds: int = 600) -> bool:
    site = get_site(site_key)

    try:
        from playwright.async_api import async_playwright
    except ImportError:
        logger.error("Playwright не установлен. Запусти: pip install -r requirements.txt && playwright install chromium")
        return False

    site.profile_dir.mkdir(parents=True, exist_ok=True)

    print()
    print("=" * 60)
    print(f"  Профиль: {site.title} ({site.key})")
    print(f"  Папка профиля: {site.profile_dir}")
    print(f"  Файл сессии:   {site.session_file}")
    print("=" * 60)
    print()
    print("1. Сейчас откроется окно браузера Chromium.")
    print("2. Войди в свой аккаунт (телефон, SMS, 2FA — как обычно).")
    print("3. После входа скрипт сам сохранит сессию и закроет браузер.")
    print(f"4. Ожидание до {wait_seconds // 60} минут.")
    print()

    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(site.profile_dir),
            headless=False,
            locale="ru-RU",
            viewport={"width": 1366, "height": 900},
            user_agent=USER_AGENT,
            args=["--disable-blink-features=AutomationControlled"],
        )

        page = context.pages[0] if context.pages else await context.new_page()
        await page.goto(site.login_url, wait_until="domcontentloaded", timeout=90_000)
        await page.wait_for_timeout(1500)

        if await is_logged_in(site.key, page):
            await save_session(context, site.session_file)
            print(f"\n✓ Уже авторизован. Сессия {site.title} сохранена.\n")
            await context.close()
            return True

        deadline = asyncio.get_event_loop().time() + wait_seconds
        last_hint = ""

        while asyncio.get_event_loop().time() < deadline:
            if await is_logged_in(site.key, page):
                await page.goto(site.check_url, wait_until="domcontentloaded", timeout=90_000)
                await page.wait_for_timeout(1500)
                await save_session(context, site.session_file)
                print(f"\n✓ Вход в {site.title} успешен. Сессия сохранена.\n")
                await context.close()
                return True

            try:
                login_visible = "authenticate" in page.url.lower() or "login" in page.url.lower()
                hint = "ожидаем вход..." if login_visible else "проверяем авторизацию..."
                if hint != last_hint:
                    logger.info(hint)
                    last_hint = hint
            except Exception:
                pass

            await asyncio.sleep(2)

        SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)
        screenshot = SCREENSHOTS_DIR / f"{site.key}_login_failed.png"
        try:
            await page.screenshot(path=str(screenshot), full_page=True)
            logger.error("Время вышло. Скриншот: %s", screenshot)
        except Exception as exc:
            logger.error("Время вышло. Скриншот не сохранён: %s", exc)

        await context.close()
        return False


async def check_session(site_key: str) -> bool:
    site = get_site(site_key)

    if not site.session_file.exists() and not site.profile_dir.exists():
        print(f"✗ {site.title}: профиль не найден. Запусти: python -m bot.login {site.key}")
        return False

    try:
        from playwright.async_api import async_playwright
    except ImportError:
        logger.error("Playwright не установлен.")
        return False

    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(site.profile_dir),
            headless=True,
            locale="ru-RU",
            user_agent=USER_AGENT,
        )
        page = context.pages[0] if context.pages else await context.new_page()
        await page.goto(site.check_url, wait_until="domcontentloaded", timeout=90_000)
        await page.wait_for_timeout(2000)
        ok = await is_logged_in(site.key, page)
        await context.close()

    if ok:
        print(f"✓ {site.title}: сессия активна")
    else:
        print(f"✗ {site.title}: нужен повторный вход → python -m bot.login {site.key}")
    return ok


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Вход в Циан / Авито через Playwright и сохранение профиля.",
    )
    parser.add_argument(
        "site",
        nargs="?",
        choices=list(SITES.keys()) + ["all", "check"],
        help="cian, avito, all (оба по очереди) или check (проверить сессии)",
    )
    parser.add_argument(
        "--wait",
        type=int,
        default=600,
        help="Секунд ожидания ручного входа (по умолчанию 600)",
    )
    return parser


async def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    if not args.site:
        parser.print_help()
        print("\nПримеры:")
        print("  python -m bot.login cian")
        print("  python -m bot.login avito")
        print("  python -m bot.login all")
        print("  python -m bot.login check")
        raise SystemExit(0)

    if not _has_display() and args.site != "check":
        print(
            "\n⚠ Нет графического дисплея (DISPLAY).\n"
            "Запусти команду на компьютере с монитором, где видно окно браузера.\n",
            file=sys.stderr,
        )

    if args.site == "check":
        results = [await check_session(key) for key in SITES]
        raise SystemExit(0 if all(results) else 1)

    if args.site == "all":
        ok = True
        for key in SITES:
            if not await interactive_login(key, wait_seconds=args.wait):
                ok = False
        raise SystemExit(0 if ok else 1)

    ok = await interactive_login(args.site, wait_seconds=args.wait)
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    asyncio.run(main())
