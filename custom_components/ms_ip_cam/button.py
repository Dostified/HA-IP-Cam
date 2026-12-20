"""Button platform for Home Assistant IP Camera."""

from __future__ import annotations

from typing import Any

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import DOMAIN, HAIPCameraCoordinator


class CameraShutterButton(CoordinatorEntity[HAIPCameraCoordinator], ButtonEntity):
    """Triggers a still photo capture saved on the phone."""

    _attr_has_entity_name = True
    _attr_name = "Shutter Button"
    _attr_icon = "mdi:camera-iris"

    def __init__(self, coordinator: HAIPCameraCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry_id}_shutter"

    @property
    def device_info(self) -> dict[str, Any]:
        return {
            "identifiers": {(DOMAIN, self.coordinator.entry_id)},
        }

    async def async_press(self) -> None:
        """Handle the button press."""
        await self.coordinator.async_send_command("/shutter")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: HAIPCameraCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([CameraShutterButton(coordinator)])
