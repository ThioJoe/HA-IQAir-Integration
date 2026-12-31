"""Constants for the IQAir Cloud integration."""
from typing import Final
from datetime import timedelta

DOMAIN: Final = "iqair_cloud"
SCAN_INTERVAL = timedelta(seconds=30)
LIVE_SCAN_INTERVAL = timedelta(minutes=5)  # Used while receiving live updates

# --- Configuration Keys ---
CONF_EMAIL: Final = "email"
CONF_PASSWORD: Final = "password"
CONF_LOGIN_TOKEN: Final = "login_token"
CONF_X_API_TOKEN: Final = "x_api_token"
CONF_SHARE_CODE: Final = "share_code"
CONF_DEVICE_ID: Final = "device_id"
CONF_SERIAL_NUMBER: Final = "serial_number"
CONF_API_ENDPOINT: Final = "api_endpoint"
CONF_DEVICE_PREFIX: Final = "device_prefix"

# --- API Service Choices ---
API_SERVICE_UI2: Final = "grpc.ui2.v1.UI2Service"
API_SERVICE_KLR: Final = "grpc.klr.v1.KLRService"

# --- Defaults ---
DEFAULT_API_ENDPOINT: Final = API_SERVICE_UI2
DEFAULT_DEVICE_PREFIX: Final = "UI2"

# --- gRPC API Details ---
GRPC_API_BASE_URL: Final = "https://cloud-api.iqair.io/"
GRPC_API_HEADERS: Final = {
    "Content-Type": "application/grpc-web-text",
    "X-User-Agent": "grpc-web-javascript/0.1",
    "Accept": "application/grpc-web-text",
}
GRPC_LISTEN_HEADERS: Final = {
    **GRPC_API_HEADERS,
    "Content-Type": "application/grpc-web+proto",
    "Accept": "application/grpc-web+proto",
    "Accept-Encoding": "identity",
}

# --- App API Details ---
APP_API_BASE_URL: Final = "https://app-api.airvisual.com/api/v5"
APP_API_SIGNIN_URL: Final = f"{APP_API_BASE_URL}/auth/signin/email"
APP_API_DEVICES_URL: Final = f"{APP_API_BASE_URL}/user/devices"
APP_API_DEVICE_TOKEN_URL: Final = f"{APP_API_BASE_URL}/user/devices/token"
APP_API_DEVICE_URL: Final = APP_API_BASE_URL + "/devices/purifier/{share_code}"
APP_API_IDENTIFY_URL: Final = (
    APP_API_BASE_URL + "/devices/purifier/{model}/{share_code}/blink"
)
IDENTIFY_BLINKS: Final = 20  # The same as the app, which takes about 10 seconds
IDENTIFY_TIMEOUT: Final = 30
APP_API_HEADERS: Final = {
    "x-app-version": "7.6.0.8.3",
    "x-app-package": "global-store-prod",
    "x-device-platform": "iOS",
    "x-units-temperature": "fahrenheit",
    "x-units-distance": "miles",
    "x-units-pressure": "hg",
    "x-aqi-index": "us",
    "x-user-lang": "en-US",
}

# --- x-api-token Generation ---
# Base64 of the token's fixed first 16 and last 32 bytes. The 16 bytes between them are random.
X_API_TOKEN_START: Final = "Hu/FAo/FejEFaG2utqqqWQ=="
X_API_TOKEN_END: Final = "H6BXjYw1Q2mQ0cHQFb1KLO34EQaTtb9doykF7BMMNCk="

# --- API Endpoints ---
ENDPOINT_FAN_SPEED: Final = "/SetFanSpeed"
ENDPOINT_POWER: Final = "/SetPowerMode"
ENDPOINT_LIGHT_INDICATOR: Final = "/SetLightIndicator"
ENDPOINT_LIGHT_LEVEL: Final = "/SetLightLevel"
ENDPOINT_AUTO_MODE: Final = "/SetAutoMode"
ENDPOINT_AUTO_MODE_PROFILE: Final = "/SetAutoModeProfile"
ENDPOINT_LOCKS: Final = "/SetDefaultLocks"
ENDPOINT_LISTEN_EVENTS: Final = "/ListenEvents"

# --- gRPC Payload Fields ---
FIELD_POWER: Final = 0x10
FIELD_FAN_SPEED: Final = 0x18
FIELD_FAN_SPEED_PERCENT: Final = 0x10
FIELD_LIGHT_INDICATOR: Final = 0x10
FIELD_LIGHT_LEVEL: Final = 0x10
FIELD_AUTO_MODE: Final = 0x10
FIELD_AUTO_MODE_PROFILE: Final = 0x10
FIELD_LOCKS: Final = 0x10

# --- Live Updates (ListenEvents) ---
LISTEN_IDLE_TIMEOUT: Final = 300  # Seconds without any data before reconnecting
LISTEN_RETRY_MIN: Final = 5
LISTEN_RETRY_MAX: Final = 300
LISTEN_STABLE_TIME: Final = 60  # Connections shorter than this count as failed
EVENT_COMMAND_STATUS: Final = 1
EVENT_COMMAND_FAILED: Final = 2
# Field number of each event, and the name the App API uses for the same value
EVENT_FIELDS: Final = {
    API_SERVICE_UI2: {
        2: "powerMode",
        3: "fanSpeed",
        4: "airQuality",
        6: "lightIndicatorEnabled",
        8: "autoModeEnabled",
        9: "autoModeProfile",
        13: "lightLevel",
        16: "isLocksEnabled",
        17: "featureSet",
    },
    API_SERVICE_KLR: {
        2: "powerMode",
        3: "fanSpeed",
        4: "airQuality",
        6: "lightIndicatorEnabled",
        8: "autoModeEnabled",
        9: "autoModeProfile",
        13: "lightLevel",
        16: "isLocksEnabled",
        19: "featureSet",
    },
}
EVENT_FAN_SPEED_PERCENT: Final = 1
EVENT_FAN_SPEED_LEVEL: Final = 2
EVENT_FEATURE_SPEED_IN_PERCENT: Final = 9
EVENT_AIR_QUALITY_JSON: Final = 1

# --- Mappings ---
LIGHT_LEVEL_MAP: Final = {1: "Low", 2: "Medium", 3: "High"}
AUTO_MODE_PROFILE_MAP: Final = {1: "Quiet", 2: "Balanced", 3: "Max"}