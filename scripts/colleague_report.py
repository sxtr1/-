#!/usr/bin/env python3
"""Отчёт для коллег: MARIA Flip Index + топ сделок + методология."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from bot.analysis.analyzer import attach_market_analysis_batch
from bot.analysis.flip_formula import compute_flip_deal
from bot.analysis.market import build_peer_index, compute_market_stats
from bot.analysis.renovation import compute_renovation_flip
from bot.modes import MODES
from bot.settings import get_settings
from bot.storage import Storage


def reprocess_all(storage: Storage) -> list:
    settings = get_settings()
    peers = storage.fetch_peer_listings(limit=8000)
    listings = storage.fetch_all_candidates()
    attach_market_analysis_batch(listings, settings.criteria, peer_listings=peers)
    storage.upsert_candidates(listings)
    return listings


def build_report(listings: list) -> dict:
    grades: dict[str, int] = {}
    mfi_scores = []
    good = []
    top: list[dict] = []

    for listing in listings:
        a = listing.analysis or {}
        fm = a.get("flip_model") or {}
        m = a.get("market") or {}
        if not fm:
            continue
        mfi = float(fm.get("mfi_score") or 0)
        grade = fm.get("mfi_grade") or "F"
        grades[grade] = grades.get(grade, 0) + 1
        mfi_scores.append(mfi)
        if a.get("is_good_deal"):
            good.append(listing)
        top.append(
            {
                "title": listing.title,
                "address": listing.address,
                "price": listing.price,
                "area": listing.area,
                "url": listing.url,
                "mode": listing.raw_facts.get("search_mode"),
                "mfi": mfi,
                "grade": grade,
                "flip_score": a.get("flip_score"),
                "net_profit": fm.get("net_profit"),
                "net_roi_pct": fm.get("net_roi_pct"),
                "annualized_roi_pct": fm.get("annualized_roi_pct"),
                "passes_70_rule": fm.get("passes_70_rule"),
                "seventy_rule_ratio": fm.get("seventy_rule_ratio"),
                "arv_base": fm.get("arv_base"),
                "comps": m.get("sample_size"),
                "confidence": m.get("market_confidence"),
                "components": fm.get("components"),
                "is_good_deal": a.get("is_good_deal"),
            }
        )

    top.sort(key=lambda x: (-x["mfi"], -(x["net_roi_pct"] or 0)))
    avg_mfi = round(sum(mfi_scores) / len(mfi_scores), 1) if mfi_scores else 0

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "methodology": {
            "name": "MARIA Flip Index (MFI)",
            "version": "2.0",
            "sources": [
                "Правило 70% ARV (Vladis, T-J)",
                "P&L: покупка + ремонт + сделка 6% + НДФЛ 13% + простой 5 мес.",
                "Comps: 7-10 аналогов, hedonic-корректировки (РБК, sales comparison)",
                "ROI годовой: net ROI × 12/5",
            ],
            "weights": {
                "roi": "25 — годовая доходность (40%+ = max)",
                "rule_70": "20 — (покупка+ремонт)/ARV ≤ 70%",
                "comps": "20 — качество и плотность аналогов",
                "price_position": "15 — дисконт к рынку",
                "location": "10 — метро, лифт",
                "risk": "10 — штрафы за аукцион, аномалии, мало компов",
            },
            "grades": "A+ ≥90 · A ≥80 · B+ ≥70 · B ≥60 · C ≥50 · D ≥40 · F <40",
        },
        "summary": {
            "total_analyzed": len(mfi_scores),
            "avg_mfi": avg_mfi,
            "grade_distribution": grades,
            "good_deals": len(good),
            "passes_70_rule": sum(1 for t in top if t.get("passes_70_rule")),
        },
        "top_deals": top[:15],
        "good_deals": [
            {
                "title": x.title,
                "address": x.address,
                "price": x.price,
                "mfi": (x.analysis or {}).get("flip_model", {}).get("mfi_score"),
                "grade": (x.analysis or {}).get("flip_model", {}).get("mfi_grade"),
                "url": x.url,
            }
            for x in sorted(good, key=lambda l: -((l.analysis or {}).get("flip_model", {}).get("mfi_score") or 0))[:10]
        ],
    }


def render_markdown(report: dict) -> str:
    s = report["summary"]
    m = report["methodology"]
    lines = [
        "# MARIA Flip Index — отчёт для инвестора",
        "",
        f"*Сгенерировано: {report['generated_at'][:19]} UTC*",
        "",
        "## Методология",
        "",
        f"**{m['name']} v{m['version']}** — композитный индекс 0–100 для flip-сделок в Москве.",
        "",
        "### Источники",
    ]
    for src in m["sources"]:
        lines.append(f"- {src}")
    lines.append("")
    lines.append("### Веса компонентов")
    for k, v in m["weights"].items():
        lines.append(f"- **{k}**: {v}")
    lines.append("")
    lines.append(f"### Шкала: {m['grades']}")
    lines.append("")
    lines.append("## Сводка по каталогу")
    lines.append("")
    lines.append(f"| Метрика | Значение |")
    lines.append(f"|---------|----------|")
    lines.append(f"| Проанализировано | {s['total_analyzed']} |")
    lines.append(f"| Средний MFI | {s['avg_mfi']}/100 |")
    lines.append(f"| Проходят правило 70% | {s['passes_70_rule']} |")
    lines.append(f"| Рекомендовано (good deal) | {s['good_deals']} |")
    lines.append("")
    lines.append("### Распределение оценок")
    for grade in ["A+", "A", "B+", "B", "C", "D", "F"]:
        if grade in s["grade_distribution"]:
            lines.append(f"- **{grade}**: {s['grade_distribution'][grade]}")
    lines.append("")
    lines.append("## Топ-15 по MFI")
    lines.append("")
    for i, d in enumerate(report["top_deals"], 1):
        lines.append(f"### {i}. {d['title'][:60]}")
        lines.append(f"- **Адрес:** {d['address']}")
        lines.append(f"- **Цена:** {d['price']:,} ₽ · {d['area']} м²".replace(",", " "))
        lines.append(f"- **MFI:** {d['mfi']}/100 ({d['grade']}) · flip {d['flip_score']}/10")
        lines.append(
            f"- **P&L:** {d['net_profit']:,} ₽ · ROI {d['net_roi_pct']:+.1f}% · "
            f"годовых ~{d['annualized_roi_pct']:+.1f}%".replace(",", " ")
        )
        lines.append(f"- **ARV:** {d['arv_base']:,} ₽ · 70% rule: {d['seventy_rule_ratio']:.0%} {'✅' if d['passes_70_rule'] else '❌'}".replace(",", " "))
        lines.append(f"- **Компы:** {d['comps']} ({d['confidence']})")
        if d.get("components"):
            c = d["components"]
            lines.append(
                f"- **Скоринг:** ROI {c.get('roi')} + comps {c.get('comps')} + "
                f"70% {c.get('rule_70')} + цена {c.get('price_position')} + "
                f"локация {c.get('location')} + риск {c.get('risk')}"
            )
        lines.append(f"- [ЦИАН/Avito]({d['url']})")
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--save", action="store_true", help="Пересчитать и сохранить в БД")
    parser.add_argument("--md", type=Path, default=Path("data/colleague_report.md"))
    parser.add_argument("--json", type=Path, default=Path("data/colleague_report.json"))
    args = parser.parse_args()

    storage = Storage(get_settings().db_path)
    if args.save:
        listings = reprocess_all(storage)
    else:
        listings = storage.fetch_all_candidates()

    report = build_report(listings)
    args.json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    args.md.write_text(render_markdown(report), encoding="utf-8")

    print(render_markdown(report))
    print(f"\n---\nСохранено: {args.md} и {args.json}")


if __name__ == "__main__":
    main()
