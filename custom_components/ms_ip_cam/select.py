"""Select entities for Home Assistant IP Camera."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import DOMAIN, HAIPCameraCoordinator

DEFAULT_LENSES = ["Main", "Front", "Ultrawide", "Telephoto"]


class HACamSelectEntity(CoordinatorEntity[HAIPCameraCoordinator], SelectEntity):
    """Base select entity backed by the shared camera coordinator."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: HAIPCameraCoordinator) -> None:
        super().__init__(coordinator)

    @property
    def device_info(self) -> dict[str, Any]:
        return {
            "identifiers": {(DOMAIN, self.coordinator.entry_id)},
        }


class HACamLensSelect(HACamSelectEntity):
    """Lens selection entity for Home Assistant IP Camera."""

    _attr_name = "Lens Switcher"
    _attr_icon = "mdi:camera-flip"

    def __init__(self, coordinator: HAIPCameraCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry_id}_lens"

    @property
    def options(self) -> list[str]:
        data = self.coordinator.data or {}
        lenses = data.get("available_lenses")
        if isinstance(lenses, list) and lenses:
            return [str(label) for label in lenses]
        return DEFAULT_LENSES

    @property
    def current_option(self) -> str | None:
        data = self.coordinator.data or {}
        lens = str(data.get("lens", "main")).lower()
        for option in self.options:
            if option.lower() == lens:
                return option
        return self.options[0] if self.options else None

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_send_command(f"/lens?type={quote(option.lower())}")
        await self.coordinator.async_request_refresh()


class HACamModeSelect(HACamSelectEntity):
    """Operating mode selection (On-Demand vs Always On)."""

    _attr_name = "Operating Mode"
    _attr_icon = "mdi:cog"
    _attr_options = ["On-Demand", "Always On (24/7)"]

    def __init__(self, coordinator: HAIPCameraCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry_id}_mode"

    @property
    def current_option(self) -> str:
        data = self.coordinator.data or {}
        mode = data.get("mode", "on_demand")
        return "Always On (24/7)" if mode == "always_on" else "On-Demand"

    async def async_select_option(self, option: str) -> None:
        mode_param = "always_on" if option == "Always On (24/7)" else "on_demand"
        await self.coordinator.async_send_command(f"/mode?type={mode_param}")
        await self.coordinator.async_request_refresh()


class HACamOrientationSelect(HACamSelectEntity):
    """Orientation selection entity for Home Assistant IP Camera."""

    _attr_name = "Camera Orientation"
    _attr_icon = "mdi:screen-rotation"
    _attr_options = ["Landscape", "Portrait"]

    def __init__(self, coordinator: HAIPCameraCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry_id}_orientation"

    @property
    def current_option(self) -> str:
        data = self.coordinator.data or {}
        orientation = data.get("orientation", "landscape")
        return "Portrait" if orientation == "portrait" else "Landscape"

    async def async_select_option(self, option: str) -> None:
        orientation_param = "portrait" if option == "Portrait" else "landscape"
        await self.coordinator.async_send_command(f"/orientation?type={orientation_param}")
        await self.coordinator.async_request_refresh()


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: HAIPCameraCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        HACamLensSelect(coordinator),
        HACamModeSelect(coordinator),
        HACamOrientationSelect(coordinator),
    ])
