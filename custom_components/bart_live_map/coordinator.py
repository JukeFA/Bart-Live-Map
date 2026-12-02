import asyncio
import logging
import zipfile
from datetime import UTC, datetime, timedelta

import aiohttp
from google.protobuf.message import DecodeError
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
)

from .const import (
    ALERTS_URL,
    DOMAIN,
    GTFS_SCHEDULE_URL,
    TRIP_UPDATES_URL,
    UPDATE_INTERVAL,
)
from .gtfs import build_snapshot, parse_static_feed

_LOGGER = logging.getLogger(__name__)
_SCHEDULE_REFRESH_INTERVAL = timedelta(hours=24)


class BartLiveMapCoordinator(DataUpdateCoordinator):
    """Fetch BART GTFS data and estimate active train positions."""

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self._session = async_get_clientsession(hass)
        self._static_feed: dict | None = None
        self._schedule_loaded_at: datetime | None = None

    async def _fetch(self, url: str) -> bytes:
        """Fetch a BART feed, preserving HTTP and transport errors."""
        async with self._session.get(
            url, timeout=aiohttp.ClientTimeout(total=45)
        ) as response:
            response.raise_for_status()
            return await response.read()

    async def _async_update_data(self) -> dict:
        """Refresh schedule data when needed and poll both realtime feeds."""
        try:
            now = datetime.now(UTC)
            if (
                self._static_feed is None
                or self._schedule_loaded_at is None
                or now - self._schedule_loaded_at >= _SCHEDULE_REFRESH_INTERVAL
            ):
                schedule = await self._fetch(GTFS_SCHEDULE_URL)
                self._static_feed = await self.hass.async_add_executor_job(
                    parse_static_feed, schedule
                )
                self._schedule_loaded_at = now

            trip_updates, alerts = await asyncio.gather(
                self._fetch(TRIP_UPDATES_URL),
                self._fetch(ALERTS_URL),
            )
            return build_snapshot(
                self._static_feed, trip_updates, alerts, now.timestamp()
            )
        except (
            aiohttp.ClientError,
            DecodeError,
            TimeoutError,
            ValueError,
            OSError,
            zipfile.BadZipFile,
        ) as err:
            raise UpdateFailed(f"Unable to update BART data: {err}") from err
