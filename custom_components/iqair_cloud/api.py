"""API client for the IQAir Cloud service."""
import asyncio
import base64
import json
import logging
import os
import re
import struct
import time
from collections.abc import Callable
from typing import Any

import aiohttp
import httpx

from .const import (
    GRPC_API_BASE_URL,
    APP_API_HEADERS,
    APP_API_SIGNIN_URL,
    APP_API_DEVICES_URL,
    APP_API_DEVICE_URL,
    APP_API_DEVICE_TOKEN_URL,
    APP_API_IDENTIFY_URL,
    IDENTIFY_BLINKS,
    IDENTIFY_TIMEOUT,
    X_API_TOKEN_START,
    X_API_TOKEN_END,
    ENDPOINT_FAN_SPEED,
    ENDPOINT_POWER,
    ENDPOINT_AUTO_MODE,
    ENDPOINT_AUTO_MODE_PROFILE,
    ENDPOINT_LIGHT_INDICATOR,
    ENDPOINT_LIGHT_LEVEL,
    ENDPOINT_LOCKS,
    ENDPOINT_LISTEN_EVENTS,
    EVENT_AIR_QUALITY_JSON,
    EVENT_COMMAND_FAILED,
    EVENT_COMMAND_STATUS,
    EVENT_FAN_SPEED_LEVEL,
    EVENT_FAN_SPEED_PERCENT,
    EVENT_FEATURE_SPEED_IN_PERCENT,
    EVENT_FIELDS,
    FIELD_POWER,
    FIELD_FAN_SPEED,
    FIELD_FAN_SPEED_PERCENT,
    FIELD_LIGHT_INDICATOR,
    FIELD_LIGHT_LEVEL,
    FIELD_AUTO_MODE,
    FIELD_AUTO_MODE_PROFILE,
    FIELD_LOCKS,
)
from .exceptions import CannotConnect, InvalidAuth

_LOGGER = logging.getLogger(__name__)

# gRPC status codes that mean the device token was rejected
GRPC_AUTH_ERRORS = ("7", "16")  # PERMISSION_DENIED, UNAUTHENTICATED

# App API messages that mean the login token was rejected
LOGIN_ERRORS = ("wrong_login_token", "auth_required")


def generate_x_api_token() -> str:
    """Generate an x-api-token with a random middle part."""
    token = (
        base64.b64decode(X_API_TOKEN_START)
        + os.urandom(16)
        + base64.b64decode(X_API_TOKEN_END)
    )
    return base64.b64encode(token).decode("utf-8")


def _is_login_rejected(response: httpx.Response) -> bool:
    """Check for a rejected login token, which the App API reports as HTTP 400."""
    try:
        return response.json()["data"]["message"] in LOGIN_ERRORS
    except (LookupError, TypeError, ValueError):
        return False


def _get_grpc_status(response: httpx.Response) -> str | None:
    """Get the gRPC status code, which is in either the headers or the trailers frame."""
    if "grpc-status" in response.headers:
        return response.headers["grpc-status"]
    body = b"".join(
        base64.b64decode(part)
        for part in re.findall(r"[A-Za-z0-9+/]+=*", response.text)
    )
    match = re.search(rb"grpc-status:\s*(\d+)", body, re.IGNORECASE)
    return match.group(1).decode("utf-8") if match else None


def _decode_protobuf(data: bytes) -> dict[int, Any]:
    """Decode a protobuf message into its field numbers and raw values."""
    fields: dict[int, Any] = {}
    position = 0

    def read_varint() -> int:
        nonlocal position
        value = shift = 0
        while True:
            byte = data[position]
            position += 1
            value |= (byte & 0x7F) << shift
            if byte < 0x80:
                return value
            shift += 7

    while position < len(data):
        field, wire_type = divmod(read_varint(), 8)
        if wire_type == 0:
            fields[field] = read_varint()
            continue
        if wire_type == 2:
            length = read_varint()
        elif wire_type in (1, 5):
            length = 8 if wire_type == 1 else 4
        else:
            raise ValueError(f"Unknown protobuf wire type {wire_type}")
        fields[field] = data[position : position + length]
        position += length

    return fields


def set_speed_percent(remote: dict[str, Any]) -> None:
    """Look up the speed percentage, if only the speed level is known."""
    speed_level = remote.get("speedLevel")
    man_speed_table = remote.get("manSpeedTable") or []
    if (
        not remote.get("speedPercent")
        and speed_level
        and speed_level <= len(man_speed_table)
    ):
        remote["speedPercent"] = man_speed_table[speed_level - 1]


def _decode_grpc_response(base64_string: str) -> str:
    """Decodes a gRPC-Web Base64 response into a human-readable string."""
    if not base64_string:
        return "  [Empty Response Body]"

    # Split concatenated base64 strings into frames
    delimited_input = re.sub(r"(=+)([A-Za-z0-9+/])", r"\1\n\2", base64_string)
    base64_frames = [frame for frame in delimited_input.split("\n") if frame]
    if not base64_frames and base64_string:
        base64_frames.append(base64_string)

    decoded_output = []
    for frame_b64 in base64_frames:
        try:
            frame_bytes = base64.b64decode(frame_b64)
            if len(frame_bytes) < 5:
                decoded_output.append(
                    f"  [Invalid Frame: Too short ({len(frame_bytes)} bytes)]"
                )
                continue

            frame_type = frame_bytes[0]
            # Unpack the 4-byte length header (big-endian)
            length = struct.unpack(">I", frame_bytes[1:5])[0]
            payload = frame_bytes[5:]

            if frame_type == 0x00:
                frame_type_str = "DATA (0x00)"
                # Data payload is binary, show as hex
                payload_str = " ".join(f"{b:02x}" for b in payload)
            elif frame_type == 0x80:
                frame_type_str = "TRAILERS (0x80)"
                # Trailers payload is text
                payload_str = f"'{payload.decode('utf-8').strip()}'"
            else:
                frame_type_str = f"Unknown (0x{frame_type:02x})"
                payload_str = " ".join(f"{b:02x}" for b in payload)

            decoded_output.append(
                f"  [Frame: {frame_type_str}, Length: {length}, Payload: {payload_str}]"
            )

        except Exception as e:
            decoded_output.append(f"  [Decoding Error: {e}]")

    return "\n".join(decoded_output)


class IQAirApiClient:
    """A client to communicate with the IQAir Cloud APIs."""

    def __init__(
        self,
        command_client: httpx.AsyncClient,
        state_client: httpx.AsyncClient,
        listen_client: httpx.AsyncClient,
        serial_number: str | None,
        endpoint: str,
        device_prefix: str,
    ):
        """Initialize the API client."""
        self._command_client = command_client
        self._state_client = state_client
        self._listen_client = listen_client
        self._serial_number = serial_number
        self._endpoint = endpoint
        self._device_prefix = device_prefix
        self._device_id: str | None = None
        self._device_token: str | None = None
        self._device_token_expiration: float = 0
        self._device_token_lock = asyncio.Lock()
        self._login_rejected = False

    def _check_login(self, response: httpx.Response) -> None:
        """Raise an error if the login was rejected."""
        if _is_login_rejected(response):
            # The next state update will then ask the user to sign in again
            self._login_rejected = True
            raise InvalidAuth("The IQAir login has expired. Sign in again.")

    async def _async_get_device_token(self, rejected_token: str | None = None) -> str:
        """Get the token for controlling the device, renewing it if expired or rejected."""
        async with self._device_token_lock:
            if (
                self._device_token
                and self._device_token != rejected_token
                and time.time() < self._device_token_expiration
            ):
                return self._device_token

            try:
                response = await self._state_client.post(
                    APP_API_DEVICE_TOKEN_URL, json={"devicesID": [self._device_id]}
                )
                self._check_login(response)
                response.raise_for_status()
                token_data = response.json()["data"]["tokens"][0]
                self._device_token = token_data["token"]
                self._device_token_expiration = float(token_data["expirationDate"])
            except (httpx.HTTPError, LookupError, TypeError, ValueError) as e:
                raise CannotConnect(f"Could not get a device token: {e!r}") from e

            return self._device_token

    async def _post_command(self, url: str, payload: str) -> httpx.Response:
        """Post a command, retrying once with a new device token if it was rejected."""
        token = await self._async_get_device_token()
        response = await self._command_client.post(
            url, content=payload, headers={"Authorization": f"Bearer {token}"}
        )
        if (
            response.status_code in (401, 403)
            or _get_grpc_status(response) in GRPC_AUTH_ERRORS
        ):
            token = await self._async_get_device_token(rejected_token=token)
            response = await self._command_client.post(
                url, content=payload, headers={"Authorization": f"Bearer {token}"}
            )
        return response

    def _build_payload(self, field: int, value: int | None = None) -> str:
        """Build the gRPC payload."""
        if not self._serial_number:
            raise ValueError("Serial number is not set")

        # The payload uses the serial number without the prefix (e.g. "UI2_" or "KLR_")
        prefix = f"{self._device_prefix}_"
        sn_part = self._serial_number.replace(prefix, "").lower().encode("utf-8")
        payload_bytes = bytearray([0x0A, len(sn_part)]) + sn_part

        if value is not None:
            payload_bytes += bytearray([field, value])

        # Frame the payload
        length = len(payload_bytes)
        frame = struct.pack(">I", length)  # 4-byte length
        framed_payload = bytearray([0x00]) + frame + payload_bytes  # 1-byte type

        return base64.b64encode(framed_payload).decode("utf-8")

    async def _send_command(
        self, endpoint: str, payload: str, context: str | None = None
    ) -> dict[str, Any] | None:
        """Send a command request to the gRPC API and return the new state."""
        url = f"{GRPC_API_BASE_URL}{self._endpoint}{endpoint}"
        context_str = f" ({context})" if context else ""
        try:
            response = await self._post_command(url, payload)
            response.raise_for_status()
            grpc_status = _get_grpc_status(response)
            if grpc_status not in (None, "0"):
                _LOGGER.error(
                    "Command to %s failed%s. gRPC status: %s, Message: %s",
                    url,
                    context_str,
                    grpc_status,
                    response.headers.get("grpc-message")
                    or _decode_grpc_response(response.text),
                )
                return None
            decoded_response = _decode_grpc_response(response.text)
            _LOGGER.debug(
                "Command to %s successful%s. Status: %s, Version: %s\nRequest Body: %s\nResponse Body:\n%s",
                url,
                context_str,
                response.status_code,
                response.http_version,
                payload,
                decoded_response,
            )

            # Parse the response to extract the new state
            delimited_input = re.sub(r"(=+)([A-Za-z0-9+/])", r"\1\n\2", response.text)
            base64_frames = [frame for frame in delimited_input.split("\n") if frame]
            if not base64_frames and response.text:
                base64_frames.append(response.text)

            new_state = {}
            if not base64_frames:
                return {}

            first_frame_b64 = base64_frames[0]
            frame_bytes = base64.b64decode(first_frame_b64)

            # Check for empty payload which indicates "off" for some switches
            if len(frame_bytes) == 5:
                if endpoint == ENDPOINT_LIGHT_INDICATOR:
                    return {"lightIndicatorEnabled": False}
                if endpoint == ENDPOINT_AUTO_MODE:
                    return {"autoModeEnabled": False}
                if endpoint == ENDPOINT_LOCKS:
                    return {"isLocksEnabled": False}

            if len(frame_bytes) > 6 and frame_bytes[0] == 0x00:  # DATA Frame
                value = frame_bytes[6]
                if endpoint == ENDPOINT_POWER:
                    new_state = {"powerMode": value}
                elif endpoint == ENDPOINT_FAN_SPEED:
                    new_state = {"speedLevel": value}
                elif endpoint == ENDPOINT_LIGHT_LEVEL:
                    new_state = {"lightLevel": value, "lightIndicatorEnabled": True}
                elif endpoint == ENDPOINT_LIGHT_INDICATOR:
                    new_state = {"lightIndicatorEnabled": value == 1}
                elif endpoint == ENDPOINT_AUTO_MODE:
                    new_state = {"autoModeEnabled": value == 1}
                elif endpoint == ENDPOINT_AUTO_MODE_PROFILE:
                    new_state = {"autoModeProfile": value}
                elif endpoint == ENDPOINT_LOCKS:
                    new_state = {"isLocksEnabled": value == 1}

            return new_state

        except (httpx.RequestError, base64.binascii.Error, IndexError, ValueError) as e:
            _LOGGER.error(
                "Error sending or parsing command to %s%s: %s", url, context_str, e
            )
            return None

    async def set_power(
        self, is_on: bool, context: str | None = None
    ) -> dict[str, Any] | None:
        """Set the power state of the device."""
        value = 2 if is_on else 3
        payload = self._build_payload(FIELD_POWER, value)
        return await self._send_command(ENDPOINT_POWER, payload, context=context)

    async def set_fan_speed(
        self, speed_level: int, context: str | None = None
    ) -> dict[str, Any] | None:
        """Set the fan speed of the device."""
        if not 1 <= speed_level <= 6:
            _LOGGER.error("Invalid fan speed level: %s", speed_level)
            return None
        payload = self._build_payload(FIELD_FAN_SPEED, speed_level)
        return await self._send_command(ENDPOINT_FAN_SPEED, payload, context=context)

    async def set_fan_speed_percent(
        self, percentage: int, context: str | None = None
    ) -> dict[str, Any] | None:
        """Set the fan speed of the device by percentage."""
        if not 0 <= percentage <= 100:
            _LOGGER.error("Invalid fan speed percentage: %s", percentage)
            return None
        payload = self._build_payload(FIELD_FAN_SPEED_PERCENT, percentage)
        return await self._send_command(ENDPOINT_FAN_SPEED, payload, context=context)

    async def set_light_indicator(self, is_on: bool) -> dict[str, Any] | None:
        """Set the light indicator state."""
        value = 1 if is_on else None
        payload = self._build_payload(FIELD_LIGHT_INDICATOR, value)
        return await self._send_command(ENDPOINT_LIGHT_INDICATOR, payload)

    async def set_light_level(self, level: int) -> dict[str, Any] | None:
        """Set the light brightness level."""
        if level not in [1, 2, 3]:
            _LOGGER.error("Invalid light level: %s", level)
            return None
        payload = self._build_payload(FIELD_LIGHT_LEVEL, level)
        return await self._send_command(ENDPOINT_LIGHT_LEVEL, payload)

    async def set_auto_mode(self, is_on: bool) -> dict[str, Any] | None:
        """Set the auto mode state."""
        value = 1 if is_on else None
        payload = self._build_payload(FIELD_AUTO_MODE, value)
        return await self._send_command(ENDPOINT_AUTO_MODE, payload)

    async def set_auto_mode_profile(self, profile_id: int) -> dict[str, Any] | None:
        """Set the auto mode profile."""
        if profile_id not in [1, 2, 3]:
            _LOGGER.error("Invalid auto mode profile ID: %s", profile_id)
            return None
        payload = self._build_payload(FIELD_AUTO_MODE_PROFILE, profile_id)
        return await self._send_command(ENDPOINT_AUTO_MODE_PROFILE, payload)

    async def set_lock(self, is_on: bool) -> dict[str, Any] | None:
        """Set the control panel lock state."""
        value = 1 if is_on else None
        payload = self._build_payload(FIELD_LOCKS, value)
        return await self._send_command(ENDPOINT_LOCKS, payload)

    async def async_get_devices(self) -> list[dict[str, Any]]:
        """Fetch all devices from the App API."""
        data = await self._async_get_app_api(APP_API_DEVICES_URL)
        return (data or {}).get("devices") or []

    async def _async_get_app_api(self, url: str) -> dict[str, Any] | None:
        """Fetch the 'data' part of an App API response."""
        try:
            response = await self._state_client.get(url)
            response.raise_for_status()
            return response.json().get("data")
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 401 or _is_login_rejected(e.response):
                _LOGGER.error(
                    "Authentication error fetching devices. Your login token may have expired. Please re-authenticate the integration."
                )
                raise InvalidAuth from e
            _LOGGER.error("Error fetching devices from %s: %s", url, e)
            raise
        except (httpx.RequestError, ValueError) as e:
            _LOGGER.error("Error fetching devices from %s: %s", url, e)
            return None

    async def async_get_device_state(self, share_code: str) -> dict[str, Any] | None:
        """Fetch state for a specific device."""
        if self._login_rejected:
            raise InvalidAuth
        try:
            device = await self._async_get_app_api(
                APP_API_DEVICE_URL.format(share_code=share_code)
            )
        except httpx.HTTPStatusError:
            return None
        if not device:
            return None

        self._device_id = device.get("id")
        self._serial_number = self._serial_number or device.get("serialNumber")

        # The App API gives the speed as a level, so look up its percentage
        set_speed_percent(device.get("remote") or {})

        return device

    async def async_identify(self, share_code: str, model: str) -> None:
        """Make the device's light blink."""
        try:
            response = await self._state_client.patch(
                APP_API_IDENTIFY_URL.format(model=model.lower(), share_code=share_code),
                params={"blinkNumber": IDENTIFY_BLINKS},
                timeout=IDENTIFY_TIMEOUT,
            )
            self._check_login(response)
            response.raise_for_status()
        except httpx.HTTPError as e:
            raise CannotConnect(f"Could not make the device blink: {e!r}") from e

    @property
    def supports_live_updates(self) -> bool:
        """Return whether the events of the device's API service are known."""
        return self._endpoint in EVENT_FIELDS

    async def async_listen_events(
        self, on_state: Callable[[dict[str, dict[str, Any]]], None]
    ) -> None:
        """Pass on state changes as they happen, until the connection or token ends."""
        token = await self._async_get_device_token()
        url = f"{GRPC_API_BASE_URL}{self._endpoint}{ENDPOINT_LISTEN_EVENTS}"
        payload = base64.b64decode(self._build_payload(0))  # Only the serial number

        def check_status(status: str | None) -> None:
            if status in GRPC_AUTH_ERRORS:
                self._device_token = None  # Get a new one for the next attempt
            if status not in (None, "0"):
                raise CannotConnect(f"Live updates ended with gRPC status {status}")

        try:
            async with (
                asyncio.timeout(max(0, self._device_token_expiration - time.time())),
                self._listen_client.stream(
                    "POST",
                    url,
                    content=payload,
                    headers={"Authorization": f"Bearer {token}"},
                ) as response,
            ):
                if response.status_code in (401, 403):
                    self._device_token = None
                response.raise_for_status()
                check_status(response.headers.get("grpc-status"))

                buffer = b""
                async for chunk in response.aiter_bytes():
                    buffer += chunk
                    while len(buffer) >= 5:
                        end = 5 + struct.unpack(">I", buffer[1:5])[0]
                        if len(buffer) < end:
                            break
                        frame_type, message, buffer = buffer[0], buffer[5:end], buffer[end:]
                        if frame_type == 0x00:  # DATA Frame
                            on_state(self._parse_event(message))
                        elif match := re.search(rb"grpc-status:\s*(\d+)", message, re.IGNORECASE):
                            check_status(match.group(1).decode("utf-8"))
        except (TimeoutError, httpx.ReadTimeout):
            return  # The token expired or the connection went quiet
        except httpx.HTTPError as e:
            raise CannotConnect(f"Live updates failed: {e!r}") from e

    def _parse_event(self, message: bytes) -> dict[str, dict[str, Any]]:
        """Convert an event to the same format as the App API's device state."""
        remote: dict[str, Any] = {}
        feature_set: dict[str, Any] = {}
        measurement: dict[str, Any] = {}
        try:
            fields = _decode_protobuf(message)
            if fields.get(EVENT_COMMAND_STATUS) == EVENT_COMMAND_FAILED:
                return {}
            for field, key in EVENT_FIELDS[self._endpoint].items():
                if field not in fields:
                    continue
                # Protobuf leaves out values that are 0 or false
                event = _decode_protobuf(fields[field])
                if key == "fanSpeed":
                    remote["speedPercent"] = event.get(EVENT_FAN_SPEED_PERCENT, 0)
                    remote["speedLevel"] = event.get(EVENT_FAN_SPEED_LEVEL, 0)
                elif key == "featureSet":
                    feature_set["isFanSpeedControlInPercent"] = bool(
                        event.get(EVENT_FEATURE_SPEED_IN_PERCENT)
                    )
                elif key == "airQuality":
                    data = json.loads(event.get(EVENT_AIR_QUALITY_JSON, b"{}"))
                    if isinstance(data, dict) and isinstance(data.get("pollutants"), list):
                        measurement = data
                elif key.endswith("Enabled"):
                    remote[key] = bool(event.get(1))
                else:
                    remote[key] = event.get(1, 0)
        except (IndexError, TypeError, ValueError) as e:
            _LOGGER.debug("Could not read event %s: %r", message.hex(), e)
            return {}
        return {
            "remote": remote,
            "featureSet": feature_set,
            "currentMeasurement": measurement,
        }


async def async_signin(
    session: aiohttp.ClientSession, email: str, password: str, x_api_token: str
) -> dict[str, Any] | None:
    """Sign in to get the login token."""
    try:
        response = await session.post(
            APP_API_SIGNIN_URL,
            json={"email": email, "password": password},
            headers={**APP_API_HEADERS, "x-api-token": x_api_token},
        )
        response.raise_for_status()
        return (await response.json())["data"]
    except aiohttp.ClientResponseError as e:
        if e.status in (400, 401):  # Typically invalid credentials
            _LOGGER.error("Sign-in failed: Invalid email or password.")
        else:
            _LOGGER.error("Sign-in failed with status %s", e.status)
        return None
    except (aiohttp.ClientError, LookupError, ValueError) as e:
        _LOGGER.error("Error during sign-in: %s", e)
        return None