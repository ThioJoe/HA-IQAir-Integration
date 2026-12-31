"""Sensor platform for IQAir Cloud."""
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, CONF_DEVICE_ID
from .coordinator import IQAirDataUpdateCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the IQAir sensor entities."""
    coordinator: IQAirDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id][
        "coordinator"
    ]
    device_id = entry.data[CONF_DEVICE_ID]
    remote = coordinator.data.get("remote") or {}
    feature_set = coordinator.data.get("featureSet") or {}

    entities: list[SensorEntity] = [
        IQAirFilterSensor(coordinator, device_id, entry, filter_data)
        for filter_data in remote.get("filters") or []
        if filter_data.get("slot") is not None
    ]
    if feature_set.get("isHavingPmSensor"):
        entities.append(IQAirPM25Sensor(coordinator, device_id, entry))
        entities.append(IQAirAQISensor(coordinator, device_id, entry))
    async_add_entities(entities)


class IQAirSensor(SensorEntity):
    """Base class for IQAir Cloud sensors."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        coordinator: IQAirDataUpdateCoordinator,
        device_id: str,
        entry: ConfigEntry,
    ):
        """Initialize the sensor."""
        self.coordinator = coordinator
        self._attr_device_info = {
            "identifiers": {(DOMAIN, device_id)},
            "name": entry.title,
            "manufacturer": "IQAir",
        }

    @property
    def available(self) -> bool:
        """Return if entity is available."""
        return self.coordinator.last_update_success

    async def async_added_to_hass(self) -> None:
        """When entity is added to hass."""
        self.async_on_remove(
            self.coordinator.async_add_listener(self.async_write_ha_state)
        )


class IQAirFilterSensor(IQAirSensor):
    """The remaining life of a filter."""

    _attr_icon = "mdi:air-filter"
    _attr_native_unit_of_measurement = PERCENTAGE

    def __init__(
        self,
        coordinator: IQAirDataUpdateCoordinator,
        device_id: str,
        entry: ConfigEntry,
        filter_data: dict[str, Any],
    ):
        """Initialize the filter sensor."""
        super().__init__(coordinator, device_id, entry)
        self._slot = filter_data["slot"]
        filter_name = " + ".join(filter_data.get("filterMediums") or [])
        self._attr_name = f"{filter_name or f'Filter {self._slot}'} life"
        self._attr_unique_id = f"{device_id}_filter_{self._slot}_life"

    @property
    def _filter(self) -> dict[str, Any]:
        """Return the current data of this filter."""
        filters = (self.coordinator.data.get("remote") or {}).get("filters") or []
        return next((item for item in filters if item.get("slot") == self._slot), {})

    @property
    def native_value(self) -> int | None:
        """Return the remaining filter life."""
        if self._filter.get("isFilterUndetected"):
            return None
        return self._filter.get("healthPercent")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the estimated days left."""
        return {"days_left": self._filter.get("daysLeft")}


class IQAirAirQualitySensor(IQAirSensor):
    """Base class for readings from the device's own air quality sensor."""

    @property
    def available(self) -> bool:
        """Return if entity is available. Old readings of an offline device don't count."""
        return super().available and bool(self.coordinator.data.get("isConnected", True))

    @property
    def _measurement(self) -> dict[str, Any]:
        """Return the latest measurement."""
        return self.coordinator.data.get("currentMeasurement") or {}


class IQAirPM25Sensor(IQAirAirQualitySensor):
    """The PM2.5 concentration."""

    _attr_name = "PM2.5"
    _attr_device_class = SensorDeviceClass.PM25
    _attr_native_unit_of_measurement = "μg/m³"

    def __init__(
        self,
        coordinator: IQAirDataUpdateCoordinator,
        device_id: str,
        entry: ConfigEntry,
    ):
        """Initialize the PM2.5 sensor."""
        super().__init__(coordinator, device_id, entry)
        self._attr_unique_id = f"{device_id}_pm25"

    @property
    def native_value(self) -> float | None:
        """Return the PM2.5 concentration."""
        for pollutant in self._measurement.get("pollutants") or []:
            if pollutant.get("pollutant") == "pm25":
                return pollutant.get("conc")
        return None


class IQAirAQISensor(IQAirAirQualitySensor):
    """The US air quality index."""

    _attr_name = "Air Quality Index"
    _attr_device_class = SensorDeviceClass.AQI

    def __init__(
        self,
        coordinator: IQAirDataUpdateCoordinator,
        device_id: str,
        entry: ConfigEntry,
    ):
        """Initialize the air quality index sensor."""
        super().__init__(coordinator, device_id, entry)
        self._attr_unique_id = f"{device_id}_aqi"

    @property
    def native_value(self) -> int | None:
        """Return the US air quality index."""
        return self._measurement.get("aqius")
