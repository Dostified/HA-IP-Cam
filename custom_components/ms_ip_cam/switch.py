"""Switch platform for Home Assistant IP Camera."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import DOMAIN, HAIPCameraCoordinator


class FlashlightSwitch(CoordinatorEntity[HAIPCameraCoordinator], SwitchEntity):
    """Flashlight control for Home Assistant IP Camera."""

    _attr_has_entity_name = True
    _attr_name = "Flashlight"
    _attr_icon = "mdi:flashlight"

    def __init__(self, coordinator: HAIPCameraCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry_id}_flashlight"

    @property
    def device_info(self) -> dict[str, Any]:
        return {
            "identifiers": {(DOMAIN, self.coordinator.entry_id)},
        }

    @property
    def is_on(self) -> bool:
        data = self.coordinator.data or {}
        return bool(data.get("flash", False))

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_send_command("/flash?state=on")
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_send_command("/flash?state=off")
        await self.coordinator.async_request_refresh()


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: HAIPCameraCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([FlashlightSwitch(coordinator)])
