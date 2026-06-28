from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from bot.config import PROFILES_DIR, SESSIONS_DIR


@dataclass(frozen=True)
class SiteConfig:
    key: str
    title: str
    login_url: str
    check_url: str
    profile_dir: Path
    session_file: Path


SITES: dict[str, SiteConfig] = {
    "cian": SiteConfig(
        key="cian",
        title="Циан",
        login_url="https://www.cian.ru/authenticate/",
        check_url="https://www.cian.ru/",
        profile_dir=PROFILES_DIR / "cian",
        session_file=SESSIONS_DIR / "cian.json",
    ),
    "avito": SiteConfig(
        key="avito",
        title="Авито",
        login_url="https://www.avito.ru/#login?authsrc=h",
        check_url="https://www.avito.ru/",
        profile_dir=PROFILES_DIR / "avito",
        session_file=SESSIONS_DIR / "avito.json",
    ),
}


def get_site(name: str) -> SiteConfig:
    key = name.strip().lower()
    if key not in SITES:
        known = ", ".join(sorted(SITES))
        raise ValueError(f"Неизвестный сайт: {name!r}. Доступны: {known}")
    return SITES[key]
