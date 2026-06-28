from __future__ import annotations

from dataclasses import dataclass

from bot.analysis.market import compute_market_stats
from bot.filters import (
    FilterResult,
    apply_heuristics,
    infer_elevator_for_tall_building,
    matches_criteria,
    matches_wide_criteria,
)
from bot.models import ApartmentListing
from bot.settings import ScanSettings, SearchCriteria


@dataclass
class DealPick:
    listing: ApartmentListing
    tier: str  # strict | flip | cheap | bargain
    reasons: list[str]
    market_delta_pct: float | None = None
    net_profit_pct: float | None = None


def _market_delta(listing: ApartmentListing, peers: list[ApartmentListing]) -> float | None:
    stats = compute_market_stats(listing, peer_index=_peer_index(peers))
    return stats.price_vs_market_pct if stats else None


def _peer_index(peers: list[ApartmentListing]):
    from bot.analysis.market import build_peer_index

    return build_peer_index(peers)


# exported for mode_deals


def rank_listings(
    listings: list[ApartmentListing],
    criteria: SearchCriteria,
    scan: ScanSettings,
    *,
    peer_listings: list[ApartmentListing] | None = None,
) -> list[DealPick]:
    peers = list(peer_listings or []) + listings
    picks: list[DealPick] = []

    for listing in listings:
        listing = apply_heuristics(listing)
        infer_elevator_for_tall_building(listing)

        strict = matches_criteria(listing, criteria)
        wide = matches_wide_criteria(listing, scan, max_price=criteria.max_price)

        stats = compute_market_stats(listing, peer_index=_peer_index(peers))
        delta = stats.price_vs_market_pct if stats else None

        if strict.ok:
            npct = stats.resale.net_profit_pct if stats and stats.resale else None
            picks.append(
                DealPick(
                    listing=listing,
                    tier="strict",
                    reasons=["идеально по критериям"],
                    market_delta_pct=delta,
                    net_profit_pct=npct,
                )
            )
            continue

        if not wide.ok:
            continue

        if stats and stats.resale and stats.resale.net_profit_pct >= scan.min_net_profit_pct:
            picks.append(
                DealPick(
                    listing=listing,
                    tier="flip",
                    reasons=[
                        f"перепродажа ~{stats.resale.net_profit_pct:+.0f}% ({stats.resale.net_profit_estimate:,} ₽)".replace(",", " ")
                    ]
                    + wide.warnings[:1],
                    market_delta_pct=delta,
                    net_profit_pct=stats.resale.net_profit_pct,
                )
            )
            continue

        if stats and stats.price_vs_market_pct <= scan.cheap_deal_pct:
            picks.append(
                DealPick(
                    listing=listing,
                    tier="cheap",
                    reasons=[f"дешевле рынка {stats.price_vs_market_pct:+.0f}%"] + wide.warnings[:2],
                    market_delta_pct=delta,
                )
            )
            continue

        if stats and stats.deal_score >= scan.min_deal_score:
            picks.append(
                DealPick(
                    listing=listing,
                    tier="bargain",
                    reasons=[f"score сделки {stats.deal_score:g}"] + wide.warnings[:2],
                    market_delta_pct=delta,
                )
            )

    # Dedupe by listing, prefer strict > cheap > bargain
    tier_rank = {"strict": 0, "flip": 1, "cheap": 2, "bargain": 3}
    best: dict[str, DealPick] = {}
    for pick in picks:
        key = pick.listing.dedupe_key
        if key not in best or tier_rank[pick.tier] < tier_rank[best[key].tier]:
            best[key] = pick

    ordered = sorted(
        best.values(),
        key=lambda p: (
            tier_rank[p.tier],
            -(p.net_profit_pct if p.net_profit_pct is not None else -999),
            p.market_delta_pct if p.market_delta_pct is not None else 999,
        ),
    )

    # Добираем до лимита самыми дешёвыми vs рынок
    if len(ordered) < scan.max_notify_per_scan:
        used = {p.listing.dedupe_key for p in ordered}
        extras: list[DealPick] = []
        for listing in listings:
            listing = apply_heuristics(listing)
            if listing.dedupe_key in used:
                continue
            wide = matches_wide_criteria(listing, scan, max_price=criteria.max_price)
            if not wide.ok:
                continue
            stats = compute_market_stats(listing, peer_index=_peer_index(peers))
            delta = stats.price_vs_market_pct if stats else 0.0
            extras.append(
                DealPick(
                    listing=listing,
                    tier="bargain",
                    reasons=[f"₽/м² vs рынок {delta:+.0f}%"] + wide.warnings[:2],
                    market_delta_pct=delta if stats else None,
                    net_profit_pct=stats.resale.net_profit_pct if stats and stats.resale else None,
                )
            )
        extras.sort(
            key=lambda p: (
                p.net_profit_pct if p.net_profit_pct is not None else -999,
                p.market_delta_pct if p.market_delta_pct is not None else 999,
            ),
            reverse=True,
        )
        ordered.extend(extras[: scan.max_notify_per_scan - len(ordered)])

    return ordered[: scan.max_notify_per_scan]


def enrich_priority(
    listings: list[ApartmentListing],
    criteria: SearchCriteria,
    scan: ScanSettings,
    *,
    peer_listings: list[ApartmentListing] | None = None,
) -> list[ApartmentListing]:
    """Listings worth opening detail pages for (sorted, capped)."""
    peers = list(peer_listings or []) + listings
    scored: list[tuple[float, ApartmentListing]] = []

    for listing in listings:
        listing = apply_heuristics(listing)
        wide = matches_wide_criteria(listing, scan, max_price=criteria.max_price)
        if not wide.ok:
            continue

        strict = matches_criteria(listing, criteria)
        stats = compute_market_stats(listing, peer_index=_peer_index(peers))
        priority = 0.0
        if strict.ok:
            priority -= 100
        if stats:
            priority += stats.price_vs_market_pct
            priority -= stats.deal_score * 2
        if listing.has_elevator is None or listing.stove_type is None:
            priority -= 5
        scored.append((priority, listing))

    scored.sort(key=lambda x: x[0])
    return [x[1] for x in scored[: scan.max_enrich_per_source]]
