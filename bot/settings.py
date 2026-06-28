from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from bot.config import DATA_DIR, ROOT

load_dotenv(ROOT / ".env")


@dataclass(frozen=True)
class SearchCriteria:
    max_price: int = 19_700_000
    min_area: float = 44.0
    max_metro_walk_min: int = 12
    min_floor: int = 2
    inside_mkad: bool = True
    require_elevator: bool = True
    require_electric_stove: bool = True
    exclude_apartments: bool = True
    exclude_shares: bool = True


@dataclass(frozen=True)
class ScanSettings:
    wide_scan: bool = True
    wide_min_area: float = 30.0
    cheap_deal_pct: float = -5.0
    min_deal_score: float = 6.5
    min_net_profit_pct: float = 3.0
    max_notify_per_scan: int = 40
    max_enrich_per_source: int = 80
    min_score_to_notify: float = 0.0


@dataclass(frozen=True)
class Settings:
    bot_token: str
    criteria: SearchCriteria
    scan: ScanSettings
    db_path: Path
    check_interval_minutes: int
    telegram_proxy: str | None
    run_mode: str
    hub_url: str | None
    hub_secret: str | None
    agent_host: str
    agent_port: int
    enrich_details: bool
    max_pages_per_source: int
    cian_segmented: bool = True
    cian_max_pages_per_query: int = 54
    auto_notify: bool = False
    auto_notify_min_flip: float = 6.0


def get_settings() -> Settings:
    return Settings(
        bot_token=os.getenv("BOT_TOKEN", "").strip(),
        criteria=SearchCriteria(),
        scan=ScanSettings(
            wide_scan=os.getenv("WIDE_SCAN", "1") != "0",
            wide_min_area=float(os.getenv("WIDE_MIN_AREA", "30")),
            cheap_deal_pct=float(os.getenv("CHEAP_DEAL_PCT", "-5")),
            min_deal_score=float(os.getenv("MIN_DEAL_SCORE", "6.5")),
            min_net_profit_pct=float(os.getenv("MIN_NET_PROFIT_PCT", "3")),
            max_notify_per_scan=int(os.getenv("MAX_NOTIFY_PER_SCAN", "40")),
            max_enrich_per_source=int(os.getenv("MAX_ENRICH_PER_SOURCE", "80")),
            min_score_to_notify=float(os.getenv("MIN_SCORE_TO_NOTIFY", "0")),
        ),
        db_path=DATA_DIR / "apartments.db",
        check_interval_minutes=int(os.getenv("CHECK_INTERVAL_MINUTES", "10")),
        telegram_proxy=os.getenv("TELEGRAM_PROXY") or None,
        run_mode=os.getenv("RUN_MODE", "hub").strip().lower(),
        hub_url=os.getenv("HUB_URL", "").strip() or None,
        hub_secret=os.getenv("HUB_SECRET", "").strip() or None,
        agent_host=os.getenv("AGENT_HOST", "0.0.0.0"),
        agent_port=int(os.getenv("AGENT_PORT", "8787")),
        enrich_details=os.getenv("ENRICH_DETAILS", "1") != "0",
        max_pages_per_source=int(os.getenv("MAX_PAGES_PER_SOURCE", "54")),
        cian_segmented=os.getenv("CIAN_SEGMENTED", "1") != "0",
        cian_max_pages_per_query=int(os.getenv("CIAN_MAX_PAGES_PER_QUERY", "54")),
        auto_notify=os.getenv("AUTO_NOTIFY", "0") != "0",
        auto_notify_min_flip=float(os.getenv("AUTO_NOTIFY_MIN_FLIP", "6")),
    )


CIAN_SEARCH_URL = (
    "https://www.cian.ru/cat.php?"
    "deal_type=sale&engine_version=2&offer_type=flat&region=1"
    "&maxprice={max_price}&minarea={min_area}"
    "&foot_min={metro_min}&only_foot=2"
    "&floornl={min_floor}&incity=1"
)

CIAN_WIDE_SEARCH_URL = (
    "https://www.cian.ru/cat.php?"
    "deal_type=sale&engine_version=2&offer_type=flat&region=1"
    "&maxprice={max_price}&incity=1"
)

CIAN_WIDE_SEGMENT_URL = (
    "https://www.cian.ru/cat.php?"
    "deal_type=sale&engine_version=2&offer_type=flat&region=1"
    "&incity=1&minprice={min_price}&maxprice={max_price}"
)

CIAN_MAX_PAGES_PER_QUERY = 54


def cian_price_segments(max_price: int) -> list[tuple[int, int, str]]:
    return [
        (3_000_000, 10_000_000, "3-10M"),
        (10_000_000, 19_700_000, "10-19.7M"),
        (19_700_000, max_price, f"19.7-{max_price // 1_000_000}M"),
    ]


def build_cian_filtered_url(
    criteria: SearchCriteria,
    *,
    min_price: int,
    max_price: int,
    rooms: int | None = None,
) -> str:
    url = (
        "https://www.cian.ru/cat.php?"
        "deal_type=sale&engine_version=2&offer_type=flat&region=1&incity=1"
        f"&minprice={min_price}&maxprice={max_price}"
        f"&minarea={int(criteria.min_area)}"
        f"&foot_min={criteria.max_metro_walk_min}&only_foot=2"
        f"&floornl={criteria.min_floor}"
    )
    if rooms is not None:
        url += f"&room{rooms}=1"
    return url


def cian_scan_plan(criteria: SearchCriteria) -> list[tuple[str, str, bool]]:
    plan: list[tuple[str, str, bool]] = []

    for rooms in (1, 2, 3, 4):
        url = build_cian_filtered_url(
            criteria,
            min_price=10_000_000,
            max_price=min(criteria.max_price, 19_700_000),
            rooms=rooms,
        )
        plan.append((url, f"flip-{rooms}k", False))

    url = build_cian_filtered_url(
        criteria,
        min_price=10_000_000,
        max_price=min(criteria.max_price, 19_700_000),
        rooms=5,
    )
    plan.append((url, "flip-5k+", False))

    if criteria.max_price > 19_700_000:
        url = build_cian_filtered_url(
            criteria,
            min_price=19_700_000,
            max_price=criteria.max_price,
        )
        plan.append((url, "flip-large", False))

    for min_p, max_p, label in cian_price_segments(criteria.max_price):
        wide_url = CIAN_WIDE_SEGMENT_URL.format(min_price=min_p, max_price=max_p)
        plan.append((wide_url, f"wide-{label}", True))

    return plan


def avito_price_segments(max_price: int) -> list[tuple[int, int, str]]:
    return [
        (3_000_000, 10_000_000, "3-10M"),
        (10_000_000, 19_700_000, "10-19.7M"),
        (19_700_000, max_price, f"19.7-{max_price // 1_000_000}M"),
    ]


def build_avito_segment_url(min_price: int, max_price: int) -> str:
    return (
        "https://www.avito.ru/moskva/kvartiry/prodam"
        f"?pmin={min_price}&pmax={max_price}&s=104"
    )


AVITO_SEARCH_URL = (
    "https://www.avito.ru/moskva/kvartiry/prodam"
    "?pmax={max_price}&s=104"
    "&params[499]=5257"
    "&params[110688]=458589"
)

AVITO_WIDE_SEARCH_URL = (
    "https://www.avito.ru/moskva/kvartiry/prodam"
    "?pmax={max_price}&s=104"
)
