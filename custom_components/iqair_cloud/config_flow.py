"""Config flow for IQAir Cloud."""
import logging
from typing import Any

import httpx
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_PASSWORD
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    DOMAIN,
    CONF_EMAIL,
    CONF_LOGIN_TOKEN,
    CONF_X_API_TOKEN,
    CONF_SHARE_CODE,
    CONF_DEVICE_ID,
    CONF_SERIAL_NUMBER,
    CONF_API_ENDPOINT,
    CONF_DEVICE_PREFIX,
    DEFAULT_API_ENDPOINT,
    DEFAULT_DEVICE_PREFIX,
    APP_API_HEADERS,
    API_SERVICE_UI2,
    API_SERVICE_KLR,
)
from .api import IQAirApiClient, async_signin, generate_x_api_token
from .exceptions import CannotConnect, InvalidAuth, NoDevicesFound

_LOGGER = logging.getLogger(__name__)

OTHER_ACCOUNT = "other_account"


async def create_state_client(
    hass: HomeAssistant, login_token: str, x_api_token: str
) -> httpx.AsyncClient:
    """Create the httpx state client in a thread-safe way."""

    def _create_client() -> httpx.AsyncClient:
        """Create the httpx client."""
        return httpx.AsyncClient(
            headers={
                **APP_API_HEADERS,
                "x-api-token": x_api_token,
                "x-login-token": login_token,
            }
        )

    return await hass.async_add_executor_job(_create_client)


async def validate_connection(
    hass: HomeAssistant, login_token: str, x_api_token: str
) -> list[dict[str, Any]]:
    """Validate the user input allows us to connect."""
    state_client = await create_state_client(hass, login_token, x_api_token)
    api_client = IQAirApiClient(
        command_client=None,  # Not needed for validation
        state_client=state_client,
        listen_client=None,  # Not needed for validation
        serial_number=None,
        endpoint=DEFAULT_API_ENDPOINT,
        device_prefix=DEFAULT_DEVICE_PREFIX,
    )

    try:
        devices = await api_client.async_get_devices()
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 401:
            raise InvalidAuth from exc
        raise CannotConnect from exc
    except httpx.RequestError as exc:
        raise CannotConnect from exc
    finally:
        await state_client.aclose()

    # The account can also have air quality monitors, which can't be controlled
    devices = [dev for dev in devices if dev.get("type", "purifier") == "purifier"]
    if not devices:
        raise NoDevicesFound

    return devices


def is_same_device(entry: config_entries.ConfigEntry, device: dict[str, Any]) -> bool:
    """Check whether an entry is for this device."""
    if entry.data.get(CONF_DEVICE_ID) == device["id"]:
        return True
    # Entries from older versions got their device ID from a different API
    entry_serial = entry.data.get(CONF_SERIAL_NUMBER)
    device_serial = device.get("serialNumber")
    if not entry_serial or not device_serial:
        return False
    return entry_serial.split("_")[-1].lower() == device_serial.split("_")[-1].lower()


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for IQAir Cloud."""

    VERSION = 1
    _user_input: dict[str, Any] = {}
    _devices: list[dict[str, Any]] = []
    _using_saved_login = False

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> "IQAirOptionsFlowHandler":
        """Get the options flow for this handler."""
        return IQAirOptionsFlowHandler()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the initial step."""
        if await self._async_use_saved_login():
            return await self.async_step_select_device()
        return await self.async_step_credentials()

    async def _async_use_saved_login(self) -> bool:
        """Try the logins of existing entries, to add another device without signing in."""
        entries = self._async_current_entries()
        for entry in entries:
            if CONF_X_API_TOKEN not in entry.data:
                continue
            login = {key: entry.data[key] for key in (CONF_X_API_TOKEN, CONF_LOGIN_TOKEN)}
            try:
                devices = await validate_connection(
                    self.hass, login[CONF_LOGIN_TOKEN], login[CONF_X_API_TOKEN]
                )
            except (CannotConnect, InvalidAuth, NoDevicesFound):
                continue
            self._devices = [
                device
                for device in devices
                if not any(is_same_device(other, device) for other in entries)
            ]
            if self._devices:
                self._user_input = login
                self._using_saved_login = True
                return True
        return False

    def _share_login(self) -> None:
        """Save the new login to every entry whose device is on the account."""
        for entry in self._async_current_entries():
            device = next((dev for dev in self._devices if is_same_device(entry, dev)), None)
            if device is None:
                continue
            changed = self.hass.config_entries.async_update_entry(
                entry,
                data={
                    **entry.data,
                    **self._user_input,
                    CONF_SHARE_CODE: device.get("sharingCode") or device["id"],
                },
            )
            # Loaded entries already reload when they are changed
            if not changed or entry.state is not config_entries.ConfigEntryState.LOADED:
                self.hass.config_entries.async_schedule_reload(entry.entry_id)

    async def async_step_credentials(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the email and password step."""
        errors: dict[str, str] = {}
        if user_input is not None:
            session = async_get_clientsession(self.hass)
            # Only generated once, then saved with the entry and reused
            if CONF_X_API_TOKEN not in self._user_input:
                self._user_input = {CONF_X_API_TOKEN: generate_x_api_token()}
            signin_data = await async_signin(
                session,
                user_input[CONF_EMAIL],
                user_input[CONF_PASSWORD],
                self._user_input[CONF_X_API_TOKEN],
            )

            if signin_data:
                self._user_input[CONF_LOGIN_TOKEN] = signin_data["loginToken"]

                try:
                    self._devices = await validate_connection(
                        self.hass,
                        self._user_input[CONF_LOGIN_TOKEN],
                        self._user_input[CONF_X_API_TOKEN],
                    )
                    self._share_login()
                    if self.source == config_entries.SOURCE_REAUTH and any(
                        is_same_device(self._get_reauth_entry(), device)
                        for device in self._devices
                    ):
                        return self.async_abort(reason="reauth_successful")
                    return await self.async_step_select_device()
                except CannotConnect:
                    errors["base"] = "cannot_connect"
                except InvalidAuth:
                    errors["base"] = "invalid_auth"
                except NoDevicesFound:
                    errors["base"] = "no_devices"
            else:
                errors["base"] = "invalid_auth"

        return self.async_show_form(
            step_id="credentials",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_EMAIL): str,
                    vol.Required(CONF_PASSWORD): str,
                }
            ),
            errors=errors,
        )

    async def async_step_select_device(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the device selection step."""
        if user_input is not None:
            device_id = user_input[CONF_DEVICE_ID]
            if device_id == OTHER_ACCOUNT:
                self._user_input = {}
                self._using_saved_login = False
                return await self.async_step_credentials()
            device = next(dev for dev in self._devices if dev["id"] == device_id)
            device_name = device["name"]
            serial_number = device.get("serialNumber")
            share_code = device.get("sharingCode") or device_id

            if self.context.get("source") == config_entries.SOURCE_REAUTH:
                existing_entry = self.hass.config_entries.async_get_entry(
                    self.context["entry_id"]
                )
                self.hass.config_entries.async_update_entry(
                    existing_entry,
                    data={
                        **existing_entry.data,
                        **self._user_input,
                        CONF_SERIAL_NUMBER: serial_number
                        or existing_entry.data.get(CONF_SERIAL_NUMBER),
                        CONF_SHARE_CODE: share_code,
                    },
                )
                await self.hass.config_entries.async_reload(existing_entry.entry_id)
                return self.async_abort(reason="reauth_successful")

            await self.async_set_unique_id(device_id)
            self._abort_if_unique_id_configured()

            data = {
                **self._user_input,
                CONF_DEVICE_ID: device_id,
                CONF_SERIAL_NUMBER: serial_number,
                CONF_SHARE_CODE: share_code,
            }

            return self.async_create_entry(title=device_name, data=data)

        device_options = {dev["id"]: dev["name"] for dev in self._devices}
        if self._using_saved_login:
            device_options[OTHER_ACCOUNT] = "Use a different IQAir account"
        return self.async_show_form(
            step_id="select_device",
            data_schema=vol.Schema({vol.Required(CONF_DEVICE_ID): vol.In(device_options)}),
        )

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> FlowResult:
        """Handle re-authentication."""
        if CONF_X_API_TOKEN in entry_data:
            self._user_input = {CONF_X_API_TOKEN: entry_data[CONF_X_API_TOKEN]}
        return await self.async_step_credentials()


class IQAirOptionsFlowHandler(config_entries.OptionsFlow):
    """Handle an options flow for IQAir Cloud."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Manage the options."""
        if user_input is not None:
            # Handle Service Selection
            if user_input["service_select"] == "custom":
                api_endpoint = user_input.get("custom_service")
                if not api_endpoint:
                     # Fallback to default if custom selected but left empty
                     api_endpoint = DEFAULT_API_ENDPOINT
            else:
                api_endpoint = user_input["service_select"]

            # Handle Prefix Selection
            if user_input["prefix_select"] == "custom":
                prefix = user_input.get("custom_prefix")
                if not prefix:
                    prefix = DEFAULT_DEVICE_PREFIX
            else:
                prefix = user_input["prefix_select"]

            data = {
                CONF_API_ENDPOINT: api_endpoint,
                CONF_DEVICE_PREFIX: prefix,
            }

            if user_input.get("update_credentials"):
                self.config_entry.async_start_reauth(self.hass)

            return self.async_create_entry(title="", data=data)

        # Retrieve current values from options, falling back to defaults
        current_endpoint = self.config_entry.options.get(
            CONF_API_ENDPOINT, DEFAULT_API_ENDPOINT
        )
        current_prefix = self.config_entry.options.get(
            CONF_DEVICE_PREFIX, DEFAULT_DEVICE_PREFIX
        )

        # Determine dropdown states
        if current_endpoint == API_SERVICE_UI2:
            service_select = API_SERVICE_UI2
        elif current_endpoint == API_SERVICE_KLR:
            service_select = API_SERVICE_KLR
        else:
            service_select = "custom"

        if current_prefix == "UI2":
            prefix_select = "UI2"
        elif current_prefix == "KLR":
            prefix_select = "KLR"
        else:
            prefix_select = "custom"

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required("service_select", default=service_select): vol.In(
                        {
                            API_SERVICE_UI2: "Default (Multigas/UI2)",
                            API_SERVICE_KLR: "Atem X (KLR)",
                            "custom": "Custom",
                        }
                    ),
                    vol.Optional(
                        "custom_service", description={"suggested_value": current_endpoint}
                    ): str,
                    vol.Required("prefix_select", default=prefix_select): vol.In(
                        {
                            "UI2": "Default (Multigas/UI2)",
                            "KLR": "Atem X (KLR)",
                            "custom": "Custom",
                        }
                    ),
                    vol.Optional(
                        "custom_prefix", description={"suggested_value": current_prefix}
                    ): str,
                    vol.Optional("update_credentials", default=False): bool,
                }
            ),
        )