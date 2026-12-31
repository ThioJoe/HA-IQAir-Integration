"""Data update coordinator for the IQAir Cloud integration."""
from typing import Any
import asyncio
import copy
import logging
import time

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    DOMAIN,
    SCAN_INTERVAL,
    LIVE_SCAN_INTERVAL,
    LISTEN_RETRY_MIN,
    LISTEN_RETRY_MAX,
    LISTEN_STABLE_TIME,
)
from .api import IQAirApiClient, set_speed_percent
from .exceptions import CannotConnect, InvalidAuth

_LOGGER = logging.getLogger(__name__)


class IQAirDataUpdateCoordinator(DataUpdateCoordinator):
    """Class to manage fetching IQAir data."""

    def __init__(self, hass: HomeAssistant, api: IQAirApiClient, share_code: str):
        """Initialize."""
        self.api = api
        self.share_code = share_code
        # Values from live updates, which are newer than anything fetched
        self._live_state: dict[str, dict[str, Any]] = {"remote": {}, "featureSet": {}}
        super().__init__(
            hass,
            logger=_LOGGER,
            name=DOMAIN,
            update_interval=SCAN_INTERVAL,
        )

    async def _async_update_data(self) -> dict[str, Any]:
        """Update data via library."""
        try:
            data = await self.api.async_get_device_state(self.share_code)
            if not data:
                raise UpdateFailed("Device not found or API error")
            _LOGGER.debug("Full 'remote' data: %s", data.get("remote"))
            return self._with_live_state(data)
        except InvalidAuth as err:
            raise ConfigEntryAuthFailed from err

    def update_from_command(self, update_data: dict[str, Any]):
        """Update coordinator data from a command response."""
        if self.data and update_data:
            new_data = copy.deepcopy(self.data)
            new_data["remote"].update(update_data)
            if self._live_state["remote"]:
                self._live_state["remote"].update(update_data)
            self.async_set_updated_data(new_data)

    def _with_live_state(self, data: dict[str, Any]) -> dict[str, Any]:
        """Return a copy of the data with the values from live updates applied."""
        new_data = copy.deepcopy(data)
        for key, values in self._live_state.items():
            if values:
                new_data[key] = {**(new_data.get(key) or {}), **values}
        set_speed_percent(new_data.get("remote") or {})
        return new_data

    @callback
    def _handle_live_state(self, state: dict[str, dict[str, Any]]) -> None:
        """Apply a live update."""
        _LOGGER.debug("Live update: %s", state)
        self.update_interval = LIVE_SCAN_INTERVAL
        for key, values in self._live_state.items():
            values.update(state.get(key, {}))
        new_data = self._with_live_state(self.data)
        if measurement := state.get("currentMeasurement"):
            # Not kept as live state, since fetched measurements are just as recent
            new_data["currentMeasurement"] = {
                **(new_data.get("currentMeasurement") or {}),
                **measurement,
            }
        if new_data != self.data or not self.last_update_success:
            self.async_set_updated_data(new_data)

    async def async_listen(self) -> None:
        """Keep listening for live updates, reconnecting whenever they end."""
        if not self.api.supports_live_updates:
            return
        retry_delay = LISTEN_RETRY_MIN
        while True:
            started = time.monotonic()
            try:
                await self.api.async_listen_events(self._handle_live_state)
                _LOGGER.debug("Live updates ended, reconnecting")
            except InvalidAuth:
                # This makes Home Assistant ask the user to sign in again
                await self.async_refresh()
                return
            except CannotConnect as err:
                _LOGGER.debug("%s. Retrying in %s seconds", err, retry_delay)
            finally:
                # Rely on fetching the state again until live updates resume
                self.update_interval = SCAN_INTERVAL
                self._live_state["remote"] = {}

            if time.monotonic() - started >= LISTEN_STABLE_TIME:
                retry_delay = LISTEN_RETRY_MIN
            else:
                await self.async_request_refresh()
            await asyncio.sleep(retry_delay)
            retry_delay = min(retry_delay * 2, LISTEN_RETRY_MAX)