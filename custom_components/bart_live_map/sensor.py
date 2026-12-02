from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
    DataUpdateCoordinator,
)

from .const import DOMAIN


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the train data sensor."""
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([BartLiveMapSensor(coordinator, entry)])


class BartLiveMapSensor(CoordinatorEntity, SensorEntity):
    """Expose estimated train positions and map data for the dashboard card."""

    _attr_has_entity_name = True
    _attr_name = "Live trains"
    _attr_icon = "mdi:train"

    def __init__(self, coordinator: DataUpdateCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_live_trains"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="BART Live Map",
            manufacturer="BART open data",
            configuration_url="https://www.bart.gov/schedules/developers/gtfs-realtime",
        )

    @property
    def native_value(self) -> int:
        """Return the number of trains with an estimated current position."""
        return len(self.coordinator.data["trains"])

    @property
    def extra_state_attributes(self) -> dict:
        """Return map paths, station points, train estimates, and service alerts."""
        return self.coordinator.data
