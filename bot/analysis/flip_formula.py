from __future__ import annotations

from dataclasses import asdict, dataclass

from bot.analysis.market import MarketStats, apply_confidence_caps
from bot.analysis.renovation import RenovationEstimate, detect_renovation_state, renovation_cost
from bot.models import ApartmentListing

MIN_FLIP_PRICE = 2_000_000
MAX_ARV_TO_PURCHASE = 1.28
MAX_ANNUALIZED_ROI = 45.0
MAX_NET_ROI = 22.0
HOLDING_MONTHS = 5
TAX_RATE = 0.13
TRANSACTION_PCT = 0.06
SELLING_DISCOUNT_PCT = 0.025
HOLDING_COST_PCT_PER_MONTH = 0.004
SEVENTY_RULE_MAX = 0.70
SEVENTY_RULE_IDEAL = 0.65


@dataclass
class FlipDealModel:
    """MARIA Flip Index (MFI) — полная модель сделки для flip."""

    arv_base: int
    arv_conservative: int
    arv_optimistic: int
    purchase: int
    reno_cost: int
    reno_state: str
    transaction_costs: int
    tax_reserve: int
    holding_costs: int
    selling_discount: int
    total_investment: int
    net_profit: int
    net_roi_pct: float
    net_margin_pct: float
    annualized_roi_pct: float
    seventy_rule_ratio: float
    passes_70_rule: bool
    mfi_score: float
    mfi_grade: str
    components: dict
    scenario: str

    def to_dict(self) -> dict:
        return asdict(self)


def _grade(score: float) -> str:
    if score >= 90:
        return "A+"
    if score >= 80:
        return "A"
    if score >= 70:
        return "B+"
    if score >= 60:
        return "B"
    if score >= 50:
        return "C"
    if score >= 40:
        return "D"
    return "F"


def _arv_from_market(market: MarketStats, area: float) -> tuple[int, int, int]:
    ppm_med = market.market_median_m2
    comp = market.comp_analysis or {}
    p25 = int(comp.get("adjusted_p25_m2") or ppm_med * 0.97)
    p75 = int(comp.get("adjusted_p75_m2") or ppm_med * 1.03)
    reference_cap = int(round(market.reference_m2 * area * 1.08))
    base = min(int(round(ppm_med * area)), reference_cap)
    conservative = int(round(min(p25, ppm_med) * area * (1 - SELLING_DISCOUNT_PCT)))
    optimistic = min(int(round(p75 * area)), reference_cap)
    return conservative, base, optimistic


def compute_flip_deal(
    listing: ApartmentListing,
    market: MarketStats,
    renovation: RenovationEstimate | dict | None = None,
) -> FlipDealModel | None:
    if not listing.area or listing.price < MIN_FLIP_PRICE:
        return None

    area = listing.area
    purchase = listing.price
    reno_state = detect_renovation_state(listing)
    reno_cost = 0
    if isinstance(renovation, dict):
        reno_state = renovation.get("state") or reno_state
        reno_cost = int(renovation.get("cost") or 0)
    elif isinstance(renovation, RenovationEstimate):
        reno_state = renovation.state
        reno_cost = renovation.cost
    if reno_cost == 0 and reno_state != "ready":
        reno_cost, _ = renovation_cost(area, reno_state)

    arv_cons, arv_base, arv_opt = _arv_from_market(market, area)
    arv_hard_cap = int(purchase * MAX_ARV_TO_PURCHASE)
    arv_base = min(arv_base, arv_hard_cap)
    arv_cons = min(arv_cons, arv_hard_cap)
    arv_opt = min(arv_opt, arv_hard_cap)

    if reno_state == "ready":
        sell_price = arv_base
        scenario = "ready"
    elif reno_state in {"full", "cosmetic", "unknown"}:
        sell_price = arv_base
        scenario = "with_reno"
    else:
        sell_price = arv_base
        scenario = "base"

    selling_discount = int(round(sell_price * SELLING_DISCOUNT_PCT))
    net_sell = sell_price - selling_discount

    tx_buy = int(round(purchase * TRANSACTION_PCT / 2))
    tx_sell = int(round(net_sell * TRANSACTION_PCT / 2))
    transaction_costs = tx_buy + tx_sell

    holding_costs = int(round(purchase * HOLDING_COST_PCT_PER_MONTH * HOLDING_MONTHS))

    taxable_base = max(0, net_sell - purchase - reno_cost - transaction_costs)
    tax_reserve = int(round(taxable_base * TAX_RATE))

    total_investment = purchase + reno_cost + transaction_costs + holding_costs + tax_reserve
    net_profit = net_sell - total_investment
    net_roi_pct = round(net_profit / total_investment * 100, 1) if total_investment > 0 else 0.0
    net_margin_pct = round(net_profit / purchase * 100, 1) if purchase > 0 else 0.0
    annualized_roi_pct = round(net_roi_pct / HOLDING_MONTHS * 12, 1) if HOLDING_MONTHS else net_roi_pct

    if net_roi_pct > MAX_NET_ROI or annualized_roi_pct > MAX_ANNUALIZED_ROI:
        net_profit = int(min(net_profit, purchase * MAX_NET_ROI / 100))
        net_roi_pct = min(net_roi_pct, MAX_NET_ROI)
        annualized_roi_pct = min(annualized_roi_pct, MAX_ANNUALIZED_ROI)
        market.is_margin_anomaly = True

    seventy_ratio = (purchase + reno_cost) / arv_base if arv_base > 0 else 1.0
    passes_70 = seventy_ratio <= SEVENTY_RULE_MAX

    components = _mfi_components(
        listing=listing,
        market=market,
        net_roi_pct=net_roi_pct,
        annualized_roi_pct=annualized_roi_pct,
        seventy_ratio=seventy_ratio,
        passes_70=passes_70,
        net_profit=net_profit,
    )
    mfi_score = round(sum(components.values()), 1)
    mfi_score = max(0.0, min(100.0, mfi_score))

    return FlipDealModel(
        arv_base=arv_base,
        arv_conservative=arv_cons,
        arv_optimistic=arv_opt,
        purchase=purchase,
        reno_cost=reno_cost,
        reno_state=reno_state,
        transaction_costs=transaction_costs,
        tax_reserve=tax_reserve,
        holding_costs=holding_costs,
        selling_discount=selling_discount,
        total_investment=total_investment,
        net_profit=net_profit,
        net_roi_pct=net_roi_pct,
        net_margin_pct=net_margin_pct,
        annualized_roi_pct=annualized_roi_pct,
        seventy_rule_ratio=round(seventy_ratio, 3),
        passes_70_rule=passes_70,
        mfi_score=mfi_score,
        mfi_grade=_grade(mfi_score),
        components=components,
        scenario=scenario,
    )


def _mfi_components(
    *,
    listing: ApartmentListing,
    market: MarketStats,
    net_roi_pct: float,
    annualized_roi_pct: float,
    seventy_ratio: float,
    passes_70: bool,
    net_profit: int,
) -> dict[str, float]:
    # 1. ROI (25) — годовая доходность, 40%+ годовых = max (t-j.ru benchmark)
    roi_pts = min(25.0, max(0.0, annualized_roi_pct / 40 * 25))

    # 2. Правило 70% (20) — vladis.ru ARV rule
    if seventy_ratio <= SEVENTY_RULE_IDEAL:
        rule_pts = 20.0
    elif seventy_ratio <= SEVENTY_RULE_MAX:
        rule_pts = 15.0 - (seventy_ratio - SEVENTY_RULE_IDEAL) / 0.05 * 5
    elif seventy_ratio <= 0.80:
        rule_pts = 8.0 - (seventy_ratio - SEVENTY_RULE_MAX) / 0.10 * 8
    else:
        rule_pts = 0.0

    # 3. Качество компов (20) — РБК: 7-10 аналогов
    conf = market.market_confidence
    comp_pts = {"high": 20.0, "medium": 14.0, "low": 7.0, "none": 0.0}.get(conf, 0.0)
    if market.sample_size >= 10:
        comp_pts = min(20.0, comp_pts + 2)
    comp_data = market.comp_analysis or {}
    iqr = float(comp_data.get("iqr_pct") or 20)
    if iqr <= 10:
        comp_pts = min(20.0, comp_pts + 2)
    elif iqr > 20:
        comp_pts = max(0.0, comp_pts - 3)

    # 4. Позиция цены (15)
    delta = market.price_vs_market_pct
    if delta <= -12:
        price_pts = 15.0
    elif delta <= -8:
        price_pts = 12.0
    elif delta <= -3:
        price_pts = 8.0
    elif delta <= 5:
        price_pts = 5.0
    else:
        price_pts = 0.0

    # 5. Локация / ликвидность (10)
    loc_pts = 5.0
    metro = listing.metro_walk_min
    if metro is not None:
        if metro <= 8:
            loc_pts += 3.0
        elif metro <= 12:
            loc_pts += 1.5
        else:
            loc_pts -= 1.0
    if listing.has_elevator:
        loc_pts += 1.0
    loc_pts = max(0.0, min(10.0, loc_pts))

    # 6. Риск-резерв (10 старт, штрафы)
    risk_pts = 10.0
    if market.needs_manual_verification:
        risk_pts -= 4.0
    if market.is_margin_anomaly:
        risk_pts -= 5.0
    if net_profit < 0:
        risk_pts -= 6.0
    if market.sample_size < 5:
        risk_pts -= 3.0
    blob = f"{listing.title} {listing.description}".lower()
    if any(x in blob for x in ("аукцион", "фонд реноваци", "залог", "обременен")):
        risk_pts -= 4.0
    risk_pts = max(0.0, min(10.0, risk_pts))

    return {
        "roi": round(roi_pts, 1),
        "rule_70": round(rule_pts, 1),
        "comps": round(comp_pts, 1),
        "price_position": round(price_pts, 1),
        "location": round(loc_pts, 1),
        "risk": round(risk_pts, 1),
    }


def mfi_to_flip_score(mfi: FlipDealModel, market: MarketStats) -> float:
    """0-10 шкала для совместимости с ботом."""
    base = mfi.mfi_score / 10.0
    return apply_confidence_caps(base, market)
