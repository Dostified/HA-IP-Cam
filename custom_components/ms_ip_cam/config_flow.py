"""Config flow for Home Assistant IP Camera."""

from __future__ import annotations

from urllib.parse import urlparse

from aiohttp import ClientError, ClientTimeout
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.helpers.aiohttp_client import async_get_clientsession

DOMAIN = "ha_ip_camera"


class HAIPCameraConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle config flow for Home Assistant IP Camera."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors: dict[str, str] = {}
        if user_input is not None:
            rtsp_url = user_input["rtsp_url"].strip()
            http_port = int(user_input["http_port"])

            parsed_url = urlparse(rtsp_url)
            ip_address = parsed_url.hostname

            if parsed_url.scheme != "rtsp" or not ip_address:
                errors["base"] = "invalid_rtsp_url"
            else:
                await self.async_set_unique_id(f"{ip_address}:{http_port}")
                self._abort_if_unique_id_configured()

                try:
                    session = async_get_clientsession(self.hass)
                    async with session.get(
                        f"http://{ip_address}:{http_port}/status",
                        timeout=ClientTimeout(total=5),
                    ) as response:
                        if response.status == 200:
                            data = await response.json(content_type=None)
                            if isinstance(data, dict):
                                user_input["rtsp_url"] = rtsp_url
                                user_input["http_port"] = http_port
                                user_input["ip_address"] = ip_address
                                return self.async_create_entry(
                                    title=f"Home Assistant IP Camera ({ip_address})",
                                    data=user_input,
                                )
                        errors["base"] = "cannot_connect"
                except (ClientError, TimeoutError, ValueError):
                    errors["base"] = "cannot_connect"

        data_schema = vol.Schema(
            {
                vol.Required(
                    "rtsp_url",
                    default="rtsp://192.168.1.100:8554/live",
                ): str,
                vol.Required("http_port", default=8080): int,
            }
        )

        return self.async_show_form(
            step_id="user",
            data_schema=data_schema,
            errors=errors,
        )
