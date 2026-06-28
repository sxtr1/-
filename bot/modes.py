from __future__ import annotations

from dataclasses import dataclass

from bot.settings import SearchCriteria, ScanSettings

MODE_MAX_FLIP = "max_flip"
MODE_MERGED = "merged"
MODE_LARGE = "large"

MAX_SCAN_PRICE = 38_000_000


@dataclass(frozen=True)
class SearchMode:
    id: str
    button: str
    title: str
    hint: str
    max_price: int
    min_area: float
    wide_min_area: float
    min_net_profit_pct: float
    max_picks: int


MODES: dict[str, SearchMode] = {
    MODE_MAX_FLIP: SearchMode(
        id=MODE_MAX_FLIP,
        button="🔥 Макс. профит",
        title="Максимальный профит с перепродажи",
        hint="Flip с учётом ремонта и отделки · до 19.7 млн · от 44 м²",
        max_price=19_700_000,
        min_area=44.0,
        wide_min_area=44.0,
        min_net_profit_pct=3.0,
        max_picks=25,
    ),
    MODE_MERGED: SearchMode(
        id=MODE_MERGED,
        button="🔀 Объединённые",
        title="Бывшие две квартиры в одну",
        hint="Дешевле ₽/м² · объединённые/смежные · до 38 млн · от 55 м²",
        max_price=MAX_SCAN_PRICE,
        min_area=55.0,
        wide_min_area=55.0,
        min_net_profit_pct=5.0,
        max_picks=20,
    ),
    MODE_LARGE: SearchMode(
        id=MODE_LARGE,
        button="🏢 От 95 м²",
        title="Большие квартиры от 95 м²",
        hint="Flip на просторных лотах · до 38 млн",
        max_price=MAX_SCAN_PRICE,
        min_area=95.0,
        wide_min_area=95.0,
        min_net_profit_pct=3.0,
        max_picks=20,
    ),
}


def all_modes() -> list[SearchMode]:
    return list(MODES.values())


def get_mode(mode_id: str) -> SearchMode:
    if mode_id not in MODES:
        raise KeyError(f"Unknown mode: {mode_id}")
    return MODES[mode_id]


def unified_criteria() -> SearchCriteria:
    """Один широкий проход по всем режимам."""
    return SearchCriteria(
        max_price=MAX_SCAN_PRICE,
        min_area=44.0,
        max_metro_walk_min=12,
        min_floor=2,
        require_elevator=True,
        require_electric_stove=True,
    )


def unified_scan_settings(base: ScanSettings) -> ScanSettings:
    return ScanSettings(
        wide_scan=True,
        wide_min_area=44.0,
        cheap_deal_pct=base.cheap_deal_pct,
        min_deal_score=base.min_deal_score,
        min_net_profit_pct=base.min_net_profit_pct,
        max_notify_per_scan=max(m.max_picks for m in MODES.values()),
        max_enrich_per_source=base.max_enrich_per_source,
        min_score_to_notify=base.min_score_to_notify,
    )


def criteria_for_mode(mode: SearchMode) -> SearchCriteria:
    return SearchCriteria(
        max_price=mode.max_price,
        min_area=mode.min_area,
        max_metro_walk_min=12,
        min_floor=2,
        require_elevator=True,
        require_electric_stove=True,
    )


def scan_for_mode(mode: SearchMode, base: ScanSettings) -> ScanSettings:
    return ScanSettings(
        wide_scan=True,
        wide_min_area=mode.wide_min_area,
        cheap_deal_pct=base.cheap_deal_pct,
        min_deal_score=base.min_deal_score,
        min_net_profit_pct=mode.min_net_profit_pct,
        max_notify_per_scan=mode.max_picks,
        max_enrich_per_source=base.max_enrich_per_source,
        min_score_to_notify=base.min_score_to_notify,
    )
