"""Camera platform for Home Assistant IP Camera."""

from __future__ import annotations

from typing import Any

from homeassistant.components.camera import Camera, CameraEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import SW_VERSION
from .coordinator import DOMAIN, HAIPCameraCoordinator


class MyProCamera(CoordinatorEntity[HAIPCameraCoordinator], Camera):
    """Home Assistant IP Camera supporting On-Demand and Always-On streaming."""

    _attr_has_entity_name = True
    _attr_name = "Camera Feed"
    _attr_supported_features = CameraEntityFeature.STREAM
    _attr_brand = "Mukesh Saw"
    _attr_model = "Android IP Camera"

    def __init__(self, coordinator: HAIPCameraCoordinator) -> None:
        CoordinatorEntity.__init__(self, coordinator)
        Camera.__init__(self)
        self._attr_unique_id = f"{coordinator.entry_id}_camera"

    @property
    def device_info(self) -> dict[str, Any]:
        return {
            "identifiers": {(DOMAIN, self.coordinator.entry_id)},
            "name": f"Home Assistant IP Camera ({self.coordinator.ip_address})",
            "manufacturer": "Mukesh Saw",
            "model": "Android IP Camera",
            "sw_version": SW_VERSION,
        }

    @property
    def is_on(self) -> bool:
        """Keep entity active/tappable so On-Demand streams can be started from HA/HomeKit."""
        return True

    @property
    def is_streaming(self) -> bool:
        data = self.coordinator.data or {}
        return bool(data.get("is_streaming", False))

    @property
    def is_recording(self) -> bool:
        data = self.coordinator.data or {}
        return bool(data.get("is_recording", False))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data or {}
        orientation = data.get("orientation", "landscape")
        is_landscape = orientation == "landscape"
        width = data.get("stream_width", 1280 if is_landscape else 720)
        height = data.get("stream_height", 720 if is_landscape else 1280)
        return {
            "mode": data.get("mode", "on_demand"),
            "is_recording": bool(data.get("is_recording", False)),
            "is_streaming": bool(data.get("is_streaming", False)),
            "server_active": bool(data.get("server_active", False)),
            "client_count": int(data.get("client_count", 0)),
            "lens": data.get("lens", "main"),
            "orientation": orientation,
            "stream_width": width,
            "stream_height": height,
            "aspect_ratio": "16:9" if is_landscape else "9:16",
            "rotation": 0,
        }

    async def stream_source(self) -> str:
        """Wake camera if in On-Demand standby, then return the RTSP stream source."""
        data = self.coordinator.data or {}
        if data.get("mode", "on_demand") == "on_demand" and not data.get("server_active", False):
            await self.coordinator.async_wake()
        return self.coordinator.rtsp_url

    async def async_camera_image(
        self, width: int | None = None, height: int | None = None
    ) -> bytes | None:
        """Return a JPEG snapshot without waking an idle On-Demand camera."""
        return await self.coordinator.async_fetch_snapshot()


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: HAIPCameraCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([MyProCamera(coordinator)])
