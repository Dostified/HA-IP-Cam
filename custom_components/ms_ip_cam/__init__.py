"""Home Assistant IP Camera integration."""

from __future__ import annotations

from urllib.parse import urlparse

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from .coordinator import DOMAIN, HAIPCameraCoordinator

PLATFORMS = ["camera", "switch", "select", "button"]
SW_VERSION = "2.2.0"


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Home Assistant IP Camera from a config entry."""
    hass.data.setdefault(DOMAIN, {})

    rtsp_url = entry.data["rtsp_url"]
    http_port = int(entry.data.get("http_port", 8080))
    ip_address = entry.data.get("ip_address") or urlparse(rtsp_url).hostname or "0.0.0.0"

    coordinator = HAIPCameraCoordinator(
        hass=hass,
        entry_id=entry.entry_id,
        rtsp_url=rtsp_url,
        ip_address=ip_address,
        http_port=http_port,
    )
    await coordinator.async_config_entry_first_refresh()

    hass.data[DOMAIN][entry.entry_id] = coordinator

    device_registry = dr.async_get(hass)
    device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name=f"Home Assistant IP Camera ({ip_address})",
        manufacturer="Mukesh Saw",
        model="Android IP Camera",
        sw_version=SW_VERSION,
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return unload_ok
