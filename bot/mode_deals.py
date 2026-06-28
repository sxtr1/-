from __future__ import annotations

from bot.analysis.market import compute_market_stats
from bot.analysis.renovation import compute_renovation_flip
from bot.deals import DealPick, _peer_index, rank_listings
from bot.filters import (
    apply_heuristics,
    detect_merged_apartment,
    infer_elevator_for_tall_building,
    matches_criteria,
    matches_mode_wide,
)
from bot.models import ApartmentListing
from bot.modes import MODE_LARGE, MODE_MAX_FLIP, MODE_MERGED, SearchMode
from bot.settings import ScanSettings, SearchCriteria


def _effective_flip_profit(listing: ApartmentListing, stats) -> tuple[float | None, int | None]:
    if not stats or not stats.resale:
        return None, None
    reno = compute_renovation_flip(
        listing,
        price=listing.price,
        market_value=stats.resale.market_value,
    )
    listing.raw_facts["renovation"] = reno.to_dict()

    if reno.state == "ready":
        return reno.net_profit_pct_ready, reno.net_profit_ready
    if reno.worth_renovating and reno.net_profit_pct_with_reno is not None:
        return reno.net_profit_pct_with_reno, reno.net_profit_with_reno
    return reno.net_profit_pct_ready, reno.net_profit_ready


def rank_listings_for_mode(
    listings: list[ApartmentListing],
    mode: SearchMode,
    criteria: SearchCriteria,
    scan: ScanSettings,
    *,
    peer_listings: list[ApartmentListing] | None = None,
) -> list[DealPick]:
    peers = list(peer_listings or []) + listings
    peer_index = _peer_index(peers)
    picks: list[DealPick] = []

    for listing in listings:
        listing = apply_heuristics(listing)
        infer_elevator_for_tall_building(listing)

        wide = matches_mode_wide(
            listing,
            scan,
            max_price=mode.max_price,
            min_area=mode.min_area,
        )
        if not wide.ok:
            continue

        stats = compute_market_stats(listing, peer_index=peer_index, peer_listings=peers)
        delta = stats.price_vs_market_pct if stats else None
        net_pct, net_rub = _effective_flip_profit(listing, stats)

        if mode.id == MODE_MERGED:
            median = stats.market_median_m2 if stats else None
            is_merged, confidence, signals = detect_merged_apartment(
                listing,
                market_median_m2=median,
            )
            if not is_merged:
                continue
            listing.raw_facts["merged_confidence"] = confidence
            listing.raw_facts["merged_signals"] = signals
            reasons = [f"объединённая · {s}" for s in signals[:2]]
            if net_pct is not None:
                reasons.insert(0, f"flip ~{net_pct:+.0f}% ({net_rub:,} ₽)".replace(",", " "))
            picks.append(
                DealPick(
                    listing=listing,
                    tier="merged",
                    reasons=reasons,
                    market_delta_pct=delta,
                    net_profit_pct=net_pct,
                )
            )
            continue

        if mode.id == MODE_LARGE:
            if not listing.area or listing.area < mode.min_area:
                continue
            if net_pct is None or net_pct < mode.min_net_profit_pct:
                if not (stats and stats.price_vs_market_pct <= -5):
                    continue
            picks.append(
                DealPick(
                    listing=listing,
                    tier="large",
                    reasons=[
                        f"{listing.area:g} м² · flip ~{net_pct:+.0f}%" if net_pct else f"{listing.area:g} м²",
                    ]
                    + wide.warnings[:1],
                    market_delta_pct=delta,
                    net_profit_pct=net_pct,
                )
            )
            continue

        # MODE_MAX_FLIP — стандартные критерии + максимальный профит с учётом ремонта
        strict = matches_criteria(listing, criteria)
        if not strict.ok and (net_pct is None or net_pct < scan.min_net_profit_pct):
            continue

        reno = listing.raw_facts.get("renovation") or {}
        reno_note = ""
        if reno.get("state") == "ready":
            reno_note = " · готовая, без ремонта"
        elif reno.get("worth_renovating"):
            reno_note = f" · ремонт ~{reno.get('cost', 0):,} ₽".replace(",", " ")
        elif reno.get("state") in {"full", "cosmetic"}:
            reno_note = " · ремонт съест маржу"

        picks.append(
            DealPick(
                listing=listing,
                tier="flip" if strict.ok else "flip_reno",
                reasons=[
                    (f"после издержек ~{net_pct:+.0f}% ({net_rub:,} ₽)".replace(",", " ") if net_pct else "ниже рынка")
                    + reno_note
                ]
                + (["идеально по критериям"] if strict.ok else wide.warnings[:1]),
                market_delta_pct=delta,
                net_profit_pct=net_pct,
            )
        )

    if mode.id == MODE_MERGED:
        picks.sort(
            key=lambda p: (
                -float(p.listing.raw_facts.get("merged_confidence") or 0),
                -(p.net_profit_pct if p.net_profit_pct is not None else -999),
                p.market_delta_pct if p.market_delta_pct is not None else 999,
            ),
        )
    else:
        picks.sort(
            key=lambda p: (
                -(p.net_profit_pct if p.net_profit_pct is not None else -999),
                p.market_delta_pct if p.market_delta_pct is not None else 999,
            ),
        )

    best: dict[str, DealPick] = {}
    for pick in picks:
        key = pick.listing.dedupe_key
        if key not in best:
            best[key] = pick

    ordered = list(best.values())[: mode.max_picks]
    if ordered:
        return ordered

    if mode.id == MODE_MAX_FLIP:
        return rank_listings(listings, criteria, scan, peer_listings=peers)[: mode.max_picks]

    return []


def enrich_priority_for_mode(
    listings: list[ApartmentListing],
    mode: SearchMode,
    criteria: SearchCriteria,
    scan: ScanSettings,
    *,
    peer_listings: list[ApartmentListing] | None = None,
) -> list[ApartmentListing]:
    peers = list(peer_listings or []) + listings
    peer_index = _peer_index(peers)
    scored: list[tuple[float, ApartmentListing]] = []

    for listing in listings:
        listing = apply_heuristics(listing)
        wide = matches_mode_wide(
            listing,
            scan,
            max_price=mode.max_price,
            min_area=mode.wide_min_area,
        )
        if not wide.ok:
            continue

        stats = compute_market_stats(listing, peer_index=peer_index, peer_listings=peers)
        priority = stats.price_vs_market_pct if stats else 0.0

        if mode.id == MODE_MERGED:
            median = stats.market_median_m2 if stats else None
            is_merged, confidence, _ = detect_merged_apartment(listing, market_median_m2=median)
            if not is_merged:
                continue
            priority -= confidence * 40
        elif mode.id == MODE_LARGE:
            if not listing.area or listing.area < mode.min_area * 0.9:
                continue
            priority -= (listing.area or 0) / 10
        else:
            net_pct, _ = _effective_flip_profit(listing, stats)
            if net_pct is not None:
                priority -= net_pct * 2

        if listing.has_elevator is None or listing.stove_type is None:
            priority -= 5
        scored.append((priority, listing))

    scored.sort(key=lambda x: x[0])
    return [x[1] for x in scored[: scan.max_enrich_per_source]]
