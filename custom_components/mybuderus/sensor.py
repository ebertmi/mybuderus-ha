"""Sensor entities for myBuderus."""
from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, ENERGY_SENSORS, SENSORS, MyBuderusSensorDescription
from .coordinator import MyBuderusCoordinator
from .energy import MyBuderusEnergyCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up myBuderus sensor entities from config entry."""
    coordinator: MyBuderusCoordinator = hass.data[DOMAIN][entry.entry_id]
    energy: MyBuderusEnergyCoordinator = hass.data[DOMAIN][f"{entry.entry_id}_energy"]
    async_add_entities(
        [MyBuderusSensor(coordinator, description, entry) for description in SENSORS]
        + [
            MyBuderusEnergySensor(energy, description, entry)
            for description in ENERGY_SENSORS
        ]
    )


def _device_info(gateway_id: str, entry: ConfigEntry) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, gateway_id)},
        name=entry.title,
        manufacturer="Bosch",
        model="myBuderus",
    )


class MyBuderusSensor(CoordinatorEntity[MyBuderusCoordinator], SensorEntity):
    """A single myBuderus sensor entity backed by the coordinator."""

    entity_description: MyBuderusSensorDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: MyBuderusCoordinator,
        description: MyBuderusSensorDescription,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = _device_info(coordinator.gateway_id, entry)

    @property
    def native_value(self):
        """Return the current sensor value from coordinator data."""
        if self.coordinator.data is None:
            return None
        return self.coordinator.data.get(self.entity_description.resource_path)


class MyBuderusEnergySensor(CoordinatorEntity[MyBuderusEnergyCoordinator], SensorEntity):
    """A kWh counter backed by the energy coordinator."""

    entity_description: MyBuderusSensorDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: MyBuderusEnergyCoordinator,
        description: MyBuderusSensorDescription,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = _device_info(coordinator.gateway_id, entry)

    @property
    def native_value(self) -> float | None:
        """Return the counter value from coordinator data."""
        if self.coordinator.data is None:
            return None
        return self.coordinator.data.get(self.entity_description.resource_path)

    @property
    def available(self) -> bool:
        """Unavailable until the counter has a value."""
        return super().available and self.native_value is not None
