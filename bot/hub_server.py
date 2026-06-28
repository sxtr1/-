from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from aiohttp import web

from bot.models import ApartmentListing
from bot.storage import Storage

logger = logging.getLogger(__name__)


class IncomingStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS incoming_listings (
                    dedupe_key TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    received_at TEXT NOT NULL,
                    delivered INTEGER NOT NULL DEFAULT 0
                )
                """
            )

    def upsert_many(self, listings: list[ApartmentListing]) -> int:
        now = datetime.now(timezone.utc).isoformat()
        added = 0
        with self._connect() as conn:
            for listing in listings:
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO incoming_listings
                    (dedupe_key, source, payload, received_at, delivered)
                    VALUES (?, ?, ?, ?, 0)
                    """,
                    (
                        listing.dedupe_key,
                        listing.source,
                        json.dumps(asdict(listing), ensure_ascii=False),
                        now,
                    ),
                )
                added += cur.rowcount
        return added

    def fetch_pending(self) -> list[ApartmentListing]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT dedupe_key, payload FROM incoming_listings
                WHERE delivered = 0
                ORDER BY received_at ASC
                """
            ).fetchall()
        out: list[ApartmentListing] = []
        for row in rows:
            data = json.loads(row["payload"])
            data.setdefault("raw_facts", {})
            data.setdefault("analysis", None)
            out.append(ApartmentListing(**data))
        return out

    def mark_delivered(self, dedupe_keys: list[str]) -> None:
        if not dedupe_keys:
            return
        with self._connect() as conn:
            conn.executemany(
                "UPDATE incoming_listings SET delivered = 1 WHERE dedupe_key = ?",
                [(k,) for k in dedupe_keys],
            )


def listing_from_dict(data: dict) -> ApartmentListing:
    payload = dict(data)
    payload.setdefault("raw_facts", {})
    payload.setdefault("analysis", None)
    return ApartmentListing(**payload)


async def handle_ingest(request: web.Request) -> web.Response:
    settings = request.app["settings"]
    incoming: IncomingStore = request.app["incoming"]

    secret = request.headers.get("X-Hub-Secret", "")
    if settings.hub_secret and secret != settings.hub_secret:
        return web.json_response({"error": "unauthorized"}, status=401)

    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid json"}, status=400)

    raw_items = body.get("listings") or body
    if not isinstance(raw_items, list):
        return web.json_response({"error": "listings must be array"}, status=400)

    listings = [listing_from_dict(item) for item in raw_items]
    added = incoming.upsert_many(listings)
    logger.info("Hub ingested %s new listings from agent (%s total in batch)", added, len(listings))
    return web.json_response({"ok": True, "added": added, "received": len(listings)})


async def handle_health(_request: web.Request) -> web.Response:
    return web.json_response({"ok": True})


def create_hub_app(settings, incoming: IncomingStore) -> web.Application:
    app = web.Application()
    app["settings"] = settings
    app["incoming"] = incoming
    app.router.add_post("/api/listings", handle_ingest)
    app.router.add_get("/health", handle_health)
    return app


async def start_hub_server(settings, incoming: IncomingStore):
    app = create_hub_app(settings, incoming)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, settings.agent_host, settings.agent_port)
    await site.start()
    logger.info("Hub ingest server on http://%s:%s", settings.agent_host, settings.agent_port)
    return runner
