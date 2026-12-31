"""The IQAir Cloud integration."""
from __future__ import annotations
import asyncio
from typing import Any

import httpx
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import IQAirApiClient
from .const import (
    DOMAIN,
    CONF_LOGIN_TOKEN,
    CONF_X_API_TOKEN,
    CONF_SHARE_CODE,
    CONF_SERIAL_NUMBER,
    CONF_API_ENDPOINT,
    CONF_DEVICE_PREFIX,
    DEFAULT_API_ENDPOINT,
    DEFAULT_DEVICE_PREFIX,
    APP_API_HEADERS,
    GRPC_API_HEADERS,
    GRPC_LISTEN_HEADERS,
    LISTEN_IDLE_TIMEOUT,
)
from .coordinator import IQAirDataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.BUTTON,
    Platform.FAN,
    Platform.SWITCH,
    Platform.SELECT,
    Platform.SENSOR,
]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up IQAir Cloud from a config entry."""
    hass.data.setdefault(DOMAIN, {})
    if CONF_X_API_TOKEN not in entry.data:
        raise ConfigEntryAuthFailed("Sign in again to switch to the IQAir app API")
    login_token = entry.data[CONF_LOGIN_TOKEN]
    x_api_token = entry.data[CONF_X_API_TOKEN]
    share_code = entry.data[CONF_SHARE_CODE]
    serial_number = entry.data[CONF_SERIAL_NUMBER]

    # Retrieve options or defaults
    api_endpoint = entry.options.get(CONF_API_ENDPOINT, DEFAULT_API_ENDPOINT)
    device_prefix = entry.options.get(CONF_DEVICE_PREFIX, DEFAULT_DEVICE_PREFIX)

    def _create_clients() -> tuple[
        httpx.AsyncClient, httpx.AsyncClient, httpx.AsyncClient
    ]:
        """Create the httpx clients in a thread-safe way."""
        command_client = httpx.AsyncClient(
            http2=True,
            headers=GRPC_API_HEADERS,
        )
        state_client = httpx.AsyncClient(
            headers={
                **APP_API_HEADERS,
                "x-api-token": x_api_token,
                "x-login-token": login_token,
            }
        )
        listen_client = httpx.AsyncClient(
            http2=True,
            headers=GRPC_LISTEN_HEADERS,
            timeout=httpx.Timeout(10, read=LISTEN_IDLE_TIMEOUT),
        )
        return command_client, state_client, listen_client

    command_client, state_client, listen_client = await hass.async_add_executor_job(
        _create_clients
    )

    api_client = IQAirApiClient(
        command_client=command_client,
        state_client=state_client,
        listen_client=listen_client,
        serial_number=serial_number,
        endpoint=api_endpoint,
        device_prefix=device_prefix,
    )

    coordinator = IQAirDataUpdateCoordinator(
        hass, api=api_client, share_code=share_code
    )

    hass.data[DOMAIN][entry.entry_id] = {
        "api_client": api_client,
        "coordinator": coordinator,
    }

    await coordinator.async_config_entry_first_refresh()

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    entry.add_update_listener(update_listener)

    listen_task = entry.async_create_background_task(
        hass, coordinator.async_listen(), "iqair_cloud_listen"
    )

    async def async_close_clients() -> None:
        """Close the httpx clients."""
        listen_task.cancel()
        await asyncio.wait([listen_task])
        await listen_client.aclose()
        await command_client.aclose()
        await state_client.aclose()

    entry.async_on_unload(async_close_clients)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        hass.data[DOMAIN].pop(entry.entry_id)

    return unload_ok


async def update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Handle options update."""
    await hass.config_entries.async_reload(entry.entry_id)