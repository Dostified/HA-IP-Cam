"""Coordinator for Home Assistant IP Camera."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from aiohttp import ClientError, ClientTimeout
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

_LOGGER = logging.getLogger(__name__)
DOMAIN = "ms_ip_cam"
POLL_INTERVAL = timedelta(seconds=15)


class HAIPCameraCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Shared coordinator that polls the Android camera once per interval."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        rtsp_url: str,
        ip_address: str,
        http_port: int,
        device_name: str | None = None,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{entry_id}",
            update_interval=POLL_INTERVAL,
        )
        self.entry_id = entry_id
        self.rtsp_url = rtsp_url
        self.ip_address = ip_address
        self.http_port = http_port
        self.device_name = device_name or f"Home Assistant IP Camera ({ip_address})"
        self._base_url = f"http://{ip_address}:{http_port}"

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch live status JSON from the Android app."""
        session = async_get_clientsession(self.hass)
        try:
            async with session.get(
                f"{self._base_url}/status",
                timeout=ClientTimeout(total=5),
            ) as response:
                if response.status != 200:
                    raise UpdateFailed(f"HTTP {response.status} from {self._base_url}/status")
                data = await response.json(content_type=None)
                if not isinstance(data, dict):
                    raise UpdateFailed("Invalid JSON payload from camera status endpoint")
                return data
        except (ClientError, TimeoutError, ValueError) as err:
            raise UpdateFailed(f"Error communicating with camera at {self.ip_address}: {err}") from err

    async def async_send_command(self, path: str, timeout: float = 5.0) -> str:
        """Send a control command to the Android app and verify HTTP 200."""
        session = async_get_clientsession(self.hass)
        url = f"{self._base_url}{path}"
        try:
            async with session.get(url, timeout=ClientTimeout(total=timeout)) as response:
                body = await response.text()
                if response.status != 200:
                    raise HomeAssistantError(
                        f"Camera command {path} failed with HTTP {response.status}: {body}"
                    )
                return body
        except HomeAssistantError:
            raise
        except (ClientError, TimeoutError) as err:
            raise HomeAssistantError(
                f"Failed to send command {path} to camera at {self.ip_address}: {err}"
            ) from err

    async def async_wake(self) -> bool:
        """Ask the Android app to warm up the camera pipeline before opening RTSP."""
        session = async_get_clientsession(self.hass)
        try:
            async with session.get(
                f"{self._base_url}/wake",
                timeout=ClientTimeout(total=10),
            ) as response:
                if response.status == 200:
                    data = await response.json(content_type=None)
                    return bool(data.get("ready", False))
                _LOGGER.warning("Camera /wake returned HTTP %s", response.status)
                return False
        except (ClientError, TimeoutError, ValueError) as err:
            _LOGGER.debug("Camera /wake failed (RTSP wake proxy will handle connect): %s", err)
            return False

    async def async_fetch_snapshot(self) -> bytes | None:
        """Fetch a JPEG snapshot without waking an idle On-Demand camera."""
        session = async_get_clientsession(self.hass)
        try:
            async with session.get(
                f"{self._base_url}/snapshot",
                timeout=ClientTimeout(total=5),
            ) as response:
                if response.status == 200:
                    return await response.read()
                _LOGGER.debug("Snapshot request returned HTTP %s", response.status)
                return None
        except (ClientError, TimeoutError) as err:
            _LOGGER.debug("Snapshot request failed for %s: %s", self.ip_address, err)
            return None
