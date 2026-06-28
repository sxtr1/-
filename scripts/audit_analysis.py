#!/usr/bin/env python3
"""Глубокий аудит качества оценок бота: старые vs новые расчёты, красные флаги."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from bot.analysis.analyzer import attach_market_analysis_batch
from bot.analysis.market import build_peer_index
from bot.models import ApartmentListing
from bot.settings import get_settings
from bot.storage import Storage


@dataclass
class AuditRow:
    dedupe_key: str
    search_mode: str
    title: str
    address: str
    price: int
    area: float | None
    old_flip: float
    new_flip: float
    old_net: float | None
    new_net: float | None
    old_good: bool
    new_good: bool
    comps: int
    confidence: str
    flags: list[str] = field(default_factory=list)


def _net_from_analysis(analysis: dict) -> float | None:
    market = analysis.get("market") or {}
    resale = market.get("resale") or {}
    val = resale.get("net_profit_pct")
    return float(val) if val is not None else None


def _reanalyze(listing: ApartmentListing, peer_index, peers) -> dict:
    attach_market_analysis_batch([listing], get_settings().criteria, peer_listings=peers)
    return listing.analysis or {}


def _flags_for(row: AuditRow, new_analysis: dict) -> list[str]:
    flags: list[str] = []
    market = new_analysis.get("market") or {}
    flip = row.new_flip
    net = row.new_net
    comps = row.comps
    conf = row.confidence

    if row.old_net is not None and net is not None and row.old_net - net > 15:
        flags.append(f"завышение маржи было {row.old_net:+.0f}% → стало {net:+.0f}%")
    if row.old_flip - row.new_flip >= 3:
        flags.append(f"flip завышен был {row.old_flip:g} → {row.new_flip:g}")
    if net is not None and net > 25:
        flags.append(f"фантазийная маржа {net:+.0f}%")
    if flip >= 7 and comps < 5:
        flags.append(f"flip {flip:g} при {comps} компах")
    if row.new_good and conf in {"none", "low"}:
        flags.append("is_good_deal при слабых компах")
    if market.get("is_margin_anomaly"):
        flags.append("аномалия маржи >30%")
    if market.get("needs_manual_verification"):
        flags.append("рынок/цена >1.35")
    if row.old_good and not row.new_good:
        flags.append("был «выгодный», теперь нет")

    pros = new_analysis.get("pros") or []
    blob = " ".join(pros).lower()
    reno = new_analysis.get("renovation") or {}
    if ("ремонт" in blob or "готов" in blob) and reno.get("state") in {None, "unknown"}:
        flags.append("упоминание ремонта без данных")

    if model not in {"", "mfi", "heuristic"} and flip > row.new_flip + 1:
        flags.append("расхождение оценок")

    return flags


def run_audit(*, save: bool = False) -> tuple[list[AuditRow], dict]:
    settings = get_settings()
    storage = Storage(settings.db_path)
    listings = storage.fetch_all_candidates()
    peers = storage.fetch_peer_listings(limit=8000)
    peer_index = build_peer_index(peers)

    rows: list[AuditRow] = []
    flag_counter: Counter = Counter()

    for listing in listings:
        old = listing.analysis or {}
        new = _reanalyze(listing, peer_index, peers)
        market = new.get("market") or {}

        fm = new.get("flip_model") or {}
        row = AuditRow(
            dedupe_key=listing.dedupe_key,
            search_mode=listing.raw_facts.get("search_mode") or "max_flip",
            title=listing.title[:80],
            address=(listing.address or "")[:60],
            price=listing.price,
            area=listing.area,
            old_flip=float(old.get("flip_score") or 0),
            new_flip=float(new.get("flip_score") or 0),
            old_net=_net_from_analysis(old),
            new_net=float(fm.get("net_roi_pct")) if fm else _net_from_analysis(new),
            old_good=bool(old.get("is_good_deal")),
            new_good=bool(new.get("is_good_deal")),
            comps=int(market.get("sample_size") or 0),
            confidence=str(market.get("market_confidence") or "none"),
        )
        row.flags = _flags_for(row, new)
        for f in row.flags:
            flag_counter[f.split()[0] if f else "other"] += 1
        rows.append(row)

        if save:
            listing.analysis = new
            storage.upsert_candidates([listing])

    summary = {
        "total": len(rows),
        "old_good_deals": sum(1 for r in rows if r.old_good),
        "new_good_deals": sum(1 for r in rows if r.new_good),
        "avg_old_flip": round(sum(r.old_flip for r in rows) / max(1, len(rows)), 2),
        "avg_new_flip": round(sum(r.new_flip for r in rows) / max(1, len(rows)), 2),
        "avg_old_net": _avg([r.old_net for r in rows]),
        "avg_new_net": _avg([r.new_net for r in rows]),
        "with_flags": sum(1 for r in rows if r.flags),
        "high_flip_low_comps": sum(1 for r in rows if r.new_flip >= 7 and r.comps < 5),
        "fantasy_margin": sum(1 for r in rows if r.new_net is not None and r.new_net > 25),
        "low_confidence": sum(1 for r in rows if r.confidence in {"none", "low"}),
        "flag_counter": dict(flag_counter.most_common(15)),
    }
    return rows, summary


def _avg(values: list[float | None]) -> float | None:
    nums = [v for v in values if v is not None]
    return round(sum(nums) / len(nums), 1) if nums else None


def print_report(rows: list[AuditRow], summary: dict, *, top: int = 15) -> None:
    print("\n" + "=" * 72)
    print("АУДИТ КАЧЕСТВА ОЦЕНОК БОТА")
    print("=" * 72)
    print(f"Всего в каталоге:     {summary['total']}")
    print(f"«Выгодных» было/стало: {summary['old_good_deals']} → {summary['new_good_deals']}")
    print(f"Flip avg было/стало:   {summary['avg_old_flip']} → {summary['avg_new_flip']}")
    print(f"Net% avg было/стало:   {summary['avg_old_net']} → {summary['avg_new_net']}")
    print(f"С красными флагами:    {summary['with_flags']}")
    print(f"Flip≥7 при comps<5:    {summary['high_flip_low_comps']}")
    print(f"Маржа >25% (фантазия): {summary['fantasy_margin']}")
    print(f"Слабая confidence:     {summary['low_confidence']}")

    score = 100
    score -= summary["fantasy_margin"] * 10
    score -= summary["high_flip_low_comps"] * 5
    score -= max(0, summary["old_good_deals"] - summary["new_good_deals"]) * 3
    score = max(0, min(100, score))
    print(f"\nОценка надёжности бота: {score}/100")

    if score >= 80:
        verdict = "Хорошо — после правок бот консервативен"
    elif score >= 50:
        verdict = "Средне — есть проблемные оценки, нужна ручная проверка топа"
    else:
        verdict = "Плохо — много завышений, не доверять flip/market без проверки"
    print(f"Вердикт: {verdict}")

    worst = sorted(
        rows,
        key=lambda r: (
            -len(r.flags),
            -(r.old_flip - r.new_flip),
            -(r.old_net or -999) + (r.new_net or 0),
        ),
    )[:top]

    print(f"\n--- Топ-{top} проблемных объявлений ---")
    for i, r in enumerate(worst, 1):
        if not r.flags and r.old_flip - r.new_flip < 2:
            continue
        print(f"\n{i}. {r.title}")
        print(f"   {r.price/1e6:.2f}M · {r.area}m² · {r.address}")
        print(f"   flip {r.old_flip:g}→{r.new_flip:g} · net {r.old_net}→{r.new_net}% · comps={r.comps} · {r.confidence}")
        for f in r.flags[:4]:
            print(f"   ⚠ {f}")

    print("\n--- Примеры из freed (если есть в базе) ---")
    for needle in ("брёхово", "брехово", "дрожжино", "салтыковск"):
        for r in rows:
            if needle in r.address.lower() or needle in r.title.lower():
                print(
                    f"• {r.address[:50]}: flip {r.old_flip:g}→{r.new_flip:g}, "
                    f"net {r.old_net}→{r.new_net}%, good {r.old_good}→{r.new_good}"
                )
                break


def main() -> None:
    parser = argparse.ArgumentParser(description="Аудит качества рыночных оценок")
    parser.add_argument("--save", action="store_true", help="Перезаписать candidates новым анализом")
    parser.add_argument("--json", type=Path, help="Сохранить отчёт в JSON")
    parser.add_argument("--top", type=int, default=15)
    args = parser.parse_args()

    rows, summary = run_audit(save=args.save)
    print_report(rows, summary, top=args.top)

    if args.json:
        args.json.write_text(
            json.dumps({"summary": summary, "rows": [r.__dict__ for r in rows]}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"\nJSON: {args.json}")


if __name__ == "__main__":
    main()
