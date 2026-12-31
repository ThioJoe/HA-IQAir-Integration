"""Button platform for IQAir Cloud."""
from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, CONF_DEVICE_ID, CONF_SHARE_CODE
from .api import IQAirApiClient
from .coordinator import IQAirDataUpdateCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the IQAir button entity."""
    coordinator: IQAirDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id][
        "coordinator"
    ]
    api_client: IQAirApiClient = hass.data[DOMAIN][entry.entry_id]["api_client"]

    if model := coordinator.data.get("model"):
        async_add_entities([IQAirIdentifyButton(coordinator, api_client, entry, model)])


class IQAirIdentifyButton(ButtonEntity):
    """A button that makes the device's light blink."""

    _attr_has_entity_name = True
    _attr_name = "Identify (Blink)"
    _attr_should_poll = False
    _attr_device_class = ButtonDeviceClass.IDENTIFY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: IQAirDataUpdateCoordinator,
        api_client: IQAirApiClient,
        entry: ConfigEntry,
        model: str,
    ):
        """Initialize the button."""
        self.coordinator = coordinator
        self._api = api_client
        self._share_code = entry.data[CONF_SHARE_CODE]
        self._model = model
        device_id = entry.data[CONF_DEVICE_ID]
        self._attr_unique_id = f"{device_id}_identify"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, device_id)},
            "name": entry.title,
            "manufacturer": "IQAir",
        }

    @property
    def available(self) -> bool:
        """Return if entity is available."""
        return self.coordinator.last_update_success

    async def async_press(self) -> None:
        """Make the device's light blink."""
        await self._api.async_identify(self._share_code, self._model)

    async def async_added_to_hass(self) -> None:
        """When entity is added to hass."""
        self.async_on_remove(
            self.coordinator.async_add_listener(self.async_write_ha_state)
        )
