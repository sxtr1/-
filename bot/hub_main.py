from __future__ import annotations

import asyncio
import logging

from bot.hub_server import IncomingStore, start_hub_server
from bot.settings import get_settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

settings = get_settings()
incoming = IncomingStore(settings.db_path)


async def main() -> None:
    """Только ingest API — лёгкий процесс, не блокируется сканом."""
    hub_runner = await start_hub_server(settings, incoming)
    logger.info(
        "Hub ingest on http://%s:%s (scan — отдельный процесс scan_worker)",
        settings.agent_host,
        settings.agent_port,
    )
    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        await hub_runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
