from __future__ import annotations

import asyncio
import logging

from bot.analysis import analyze_listings
from bot.collector import fetch_all_listings, pick_deals_for_mode
from bot.hub_server import IncomingStore
from bot.modes import all_modes, criteria_for_mode, unified_criteria, unified_scan_settings
from bot.settings import get_settings
from bot.storage import Storage

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

settings = get_settings()
storage = Storage(settings.db_path)
incoming = IncomingStore(settings.db_path)
_scan_lock = asyncio.Lock()


async def _process_mode(all_listings, mode, peers) -> tuple[str, int, int]:
    notify = await pick_deals_for_mode(
        all_listings,
        mode,
        settings.scan,
        peer_listings=peers + all_listings,
    )
    if not notify:
        return mode.id, 0, 0

    analyzed = await analyze_listings(
        notify,
        criteria_for_mode(mode),
        peer_listings=peers + all_listings,
        search_mode=mode.id,
    )

    if settings.scan.min_score_to_notify > 0:
        analyzed = [
            x
            for x in analyzed
            if x.analysis and float(x.analysis.get("score") or 0) >= settings.scan.min_score_to_notify
        ]

    saved = storage.upsert_candidates(analyzed)
    logger.info(
        "Mode %s: picks=%s analyzed=%s saved=%s catalog=%s",
        mode.id,
        len(notify),
        len(analyzed),
        saved,
        storage.count_candidates(search_mode=mode.id),
    )
    return mode.id, len(analyzed), saved


async def run_scan() -> None:
    if _scan_lock.locked():
        logger.warning("Scan already running — skip")
        return

    async with _scan_lock:
        logger.info("Scan worker started (pages=%s)", settings.max_pages_per_source)
        unified = unified_scan_settings(settings.scan)
        criteria = unified_criteria()
        peers = storage.fetch_peer_listings(limit=8000)

        all_listings = await fetch_all_listings(
            criteria,
            unified,
            sources=["cian", "avito"],
            max_pages=settings.max_pages_per_source,
            enrich_details=settings.enrich_details,
            peer_listings=peers,
            cian_segmented=settings.cian_segmented,
            cian_max_pages_per_query=settings.cian_max_pages_per_query,
        )
        storage.record_market_samples(all_listings)
        logger.info("Market DB: %s samples, parsed %s", storage.count_market_samples(), len(all_listings))

        pending = incoming.fetch_pending()
        seen_keys = {x.dedupe_key for x in all_listings}
        for item in pending:
            if item.dedupe_key not in seen_keys:
                all_listings.append(item)
                seen_keys.add(item.dedupe_key)

        # Три режима параллельно
        results = await asyncio.gather(
            *[_process_mode(all_listings, mode, peers) for mode in all_modes()],
            return_exceptions=True,
        )
        for item in results:
            if isinstance(item, Exception):
                logger.exception("Mode scan failed: %s", item)

        if pending:
            incoming.mark_delivered([x.dedupe_key for x in pending])

        if settings.auto_notify and settings.bot_token:
            try:
                from bot.notifier import auto_notify_after_scan

                await auto_notify_after_scan(storage, settings)
            except Exception as exc:
                logger.exception("Auto notify failed: %s", exc)

        logger.info("Scan worker done: market=%s", storage.count_market_samples())


async def main() -> None:
    from apscheduler.schedulers.asyncio import AsyncIOScheduler

    scheduler = AsyncIOScheduler()
    scheduler.add_job(
        run_scan,
        "interval",
        minutes=settings.check_interval_minutes,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=300,
    )
    scheduler.start()

    logger.info(
        "Scan worker: pages=%s interval=%sm enrich=%s",
        settings.max_pages_per_source,
        settings.check_interval_minutes,
        settings.scan.max_enrich_per_source,
    )

    asyncio.create_task(run_scan())

    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        scheduler.shutdown(wait=False)


if __name__ == "__main__":
    asyncio.run(main())
