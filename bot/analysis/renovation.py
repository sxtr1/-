from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from bot.models import ApartmentListing

RENO_READY_RE = re.compile(
    r"\b(евроремонт|дизайнерск\w*\s+ремонт|ремонт\s+под\s+ключ|"
    r"отличн\w*\s+состояни|с\s+ремонтом|готов\w*\s+к\s+прожив|"
    r"современн\w*\s+ремонт|качественн\w*\s+ремонт)\b",
    re.I,
)
RENO_FULL_RE = re.compile(
    r"\b(требует\s+ремонта|нужен\s+ремонт|без\s+отделки|черновая|"
    r"под\s+чистовую|аварийн\w*\s+состояни|старое\s+состояни|"
    r"к\s+капитальному|полный\s+ремонт|нежилое\s+состояни)\b",
    re.I,
)
RENO_COSMETIC_RE = re.compile(
    r"\b(косметическ\w*\s+ремонт|косметик|обновить\s+ремонт|"
    r"минимальн\w*\s+ремонт|жилое\s+состояни)\b",
    re.I,
)

# Москва, грубая оценка 2026
COST_COSMETIC_PPM = 12_000
COST_FULL_PPM = 35_000


@dataclass
class RenovationEstimate:
    state: str  # ready | cosmetic | full | unknown
    cost: int
    cost_per_m2: int
    net_profit_with_reno: int | None = None
    net_profit_pct_with_reno: float | None = None
    net_profit_ready: int | None = None
    net_profit_pct_ready: float | None = None
    worth_renovating: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


def detect_renovation_state(listing: ApartmentListing) -> str:
    blob = " ".join(
        [
            listing.title or "",
            listing.description or "",
            listing.address or "",
            " ".join(f"{k} {v}" for k, v in listing.raw_facts.items()),
        ]
    ).lower()

    if RENO_FULL_RE.search(blob):
        return "full"
    if RENO_COSMETIC_RE.search(blob):
        return "cosmetic"
    if RENO_READY_RE.search(blob):
        return "ready"
    if "без ремонта" in blob and "треб" not in blob:
        return "full"
    return "unknown"


def renovation_cost(area: float, state: str) -> tuple[int, int]:
    if state == "ready":
        return 0, 0
    ppm = COST_FULL_PPM if state == "full" else COST_COSMETIC_PPM
    if state == "unknown":
        ppm = COST_COSMETIC_PPM
    cost = int(round(area * ppm))
    return cost, ppm


def compute_renovation_flip(
    listing: ApartmentListing,
    *,
    price: int,
    market_value: int,
    transaction_cost_pct: float = 0.06,
) -> RenovationEstimate:
    area = listing.area or 0.0
    state = detect_renovation_state(listing)
    reno_cost, ppm = renovation_cost(area, state)

    def _net(buy_price: int, sell_value: int, extra_cost: int = 0) -> tuple[int, float]:
        costs = int(round(buy_price * transaction_cost_pct / 2 + sell_value * transaction_cost_pct / 2))
        profit = sell_value - buy_price - costs - extra_cost
        pct = round(profit / buy_price * 100, 1) if buy_price > 0 else 0.0
        return profit, pct

    ready_profit, ready_pct = _net(price, market_value, 0)
    with_reno_profit, with_reno_pct = _net(price, market_value, reno_cost)

    worth = state in {"full", "cosmetic", "unknown"} and with_reno_profit > ready_profit and with_reno_pct >= 3

    return RenovationEstimate(
        state=state,
        cost=reno_cost,
        cost_per_m2=ppm,
        net_profit_with_reno=with_reno_profit,
        net_profit_pct_with_reno=with_reno_pct,
        net_profit_ready=ready_profit,
        net_profit_pct_ready=ready_pct,
        worth_renovating=worth,
    )
