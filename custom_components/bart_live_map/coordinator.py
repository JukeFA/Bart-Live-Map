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
    ETD_UPDATE_INTERVAL,
    GTFS_SCHEDULE_URL,
    TRIP_UPDATES_URL,
    UPDATE_INTERVAL,
)
from .etd import (
    ETDAuthError,
    ETDRequestError,
    add_car_counts,
    age_etd_estimates,
    async_fetch_etd_estimates,
)
from .gtfs import build_snapshot, parse_static_feed

_LOGGER = logging.getLogger(__name__)
_SCHEDULE_REFRESH_INTERVAL = timedelta(hours=24)


class BartLiveMapCoordinator(DataUpdateCoordinator):
    """Fetch BART GTFS data and estimate active train positions."""

    def __init__(self, hass: HomeAssistant, api_key: str | None = None) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self._session = async_get_clientsession(hass)
        self._api_key = api_key.strip() if api_key else None
        self._last_etd_error: str | None = None
        self._etd_estimates: list[dict] = []
        self._etd_loaded_at: datetime | None = None
        self._etd_error: str | None = None
        self._static_feed: dict | None = None
        self._schedule_loaded_at: datetime | None = None

    async def _fetch(self, url: str) -> bytes:
        """Fetch a BART feed, preserving HTTP and transport errors."""
        async with self._session.get(
            url, timeout=aiohttp.ClientTimeout(total=45)
        ) as response:
            response.raise_for_status()
            return await response.read()

    async def _async_get_etd_estimates(
        self, now: datetime
    ) -> tuple[list[dict], str, str | None]:
        """Return cached or fresh ETD estimates and their availability status."""
        if self._api_key is None:
            return [], "not_configured", None

        if (
            self._etd_loaded_at is None
            or now - self._etd_loaded_at >= ETD_UPDATE_INTERVAL
        ):
            try:
                self._etd_estimates = await async_fetch_etd_estimates(
                    self._session, self._api_key
                )
            except ETDAuthError:
                self._etd_estimates = []
                self._etd_error = "Invalid BART API key"
                self._log_etd_error(self._etd_error)
            except ETDRequestError as err:
                self._etd_estimates = []
                self._etd_error = str(err)
                self._log_etd_error(self._etd_error)
            else:
                if self._last_etd_error is not None:
                    _LOGGER.info("BART ETD car-count data is available again")
                self._last_etd_error = None
                self._etd_error = None
            self._etd_loaded_at = now

        elapsed_minutes = (now - self._etd_loaded_at).total_seconds() / 60
        estimates = age_etd_estimates(self._etd_estimates, elapsed_minutes)
        status = "error" if self._etd_error else "available"
        return estimates, status, self._etd_error

    def _log_etd_error(self, message: str) -> None:
        if message != self._last_etd_error:
            _LOGGER.warning("BART ETD car-count data unavailable: %s", message)
        self._last_etd_error = message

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

            if self._api_key is None:
                trip_updates, alerts = await asyncio.gather(
                    self._fetch(TRIP_UPDATES_URL),
                    self._fetch(ALERTS_URL),
                )
                etd_estimates = []
                etd_status = "not_configured"
                etd_error = None
            else:
                trip_updates, alerts, etd_result = await asyncio.gather(
                    self._fetch(TRIP_UPDATES_URL),
                    self._fetch(ALERTS_URL),
                    self._async_get_etd_estimates(now),
                )
                etd_estimates, etd_status, etd_error = etd_result

            snapshot = build_snapshot(
                self._static_feed, trip_updates, alerts, now.timestamp()
            )
            add_car_counts(snapshot["trains"], etd_estimates)
            matched_count = sum(
                train["car_count"] is not None for train in snapshot["trains"]
            )
            snapshot["car_count_status"] = {
                "state": etd_status,
                "error": etd_error,
                "matched": matched_count,
                "total": len(snapshot["trains"]),
                "last_updated": (
                    self._etd_loaded_at.isoformat()
                    if etd_status != "not_configured" and self._etd_loaded_at
                    else None
                ),
            }
            return snapshot
        except (
            aiohttp.ClientError,
            DecodeError,
            TimeoutError,
            ValueError,
            OSError,
            zipfile.BadZipFile,
        ) as err:
            raise UpdateFailed(f"Unable to update BART data: {err}") from err
