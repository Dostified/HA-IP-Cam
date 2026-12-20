"""Config flow for Home Assistant IP Camera with Zeroconf auto-discovery."""

from __future__ import annotations

import asyncio
import ipaddress
import logging
from typing import Any
from urllib.parse import quote, unquote, urlparse

from aiohttp import BasicAuth, ClientError, ClientTimeout
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.helpers.aiohttp_client import async_get_clientsession

try:
    from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
except ImportError:  # Home Assistant < 2024.x
    from homeassistant.components.zeroconf import ZeroconfServiceInfo  # type: ignore[no-redef]

from .coordinator import DOMAIN

_LOGGER = logging.getLogger(__name__)

SERVICE_TYPE = "_msipcam._tcp.local."
DEFAULT_RTSP_PORT = 8554
DEFAULT_HTTP_PORT = 8080
HTTP_PORT_CANDIDATES = (8080, 8081, 8082, 8083, 8084, 8085, 8088, 8090)
DEFAULT_RTSP_PATH = "/live"
MANUAL_OPTION = "__manual__"


def _build_rtsp_url(
    ip: str,
    rtsp_port: int = DEFAULT_RTSP_PORT,
    rtsp_path: str = DEFAULT_RTSP_PATH,
    username: str | None = None,
    password: str | None = None,
) -> str:
    """Build a properly encoded RTSP URL without duplicating ports."""
    path = rtsp_path if rtsp_path.startswith("/") else f"/{rtsp_path}"
    if username and password:
        enc_user = quote(username, safe="")
        enc_pass = quote(password, safe="")
        return f"rtsp://{enc_user}:{enc_pass}@{ip}:{rtsp_port}{path}"
    return f"rtsp://{ip}:{rtsp_port}{path}"


def _parse_user_address(raw: str) -> dict[str, Any] | None:
    """Parse either a bare IP/host (optionally :port) or a full rtsp:// URL."""
    value = raw.strip()
    if not value:
        return None

    has_scheme = "://" in value
    candidate = value if has_scheme else f"rtsp://{value}"
    parsed = urlparse(candidate)
    if parsed.scheme != "rtsp" or not parsed.hostname:
        return None

    explicit_port = parsed.port is not None
    explicit_path = bool(parsed.path and parsed.path != "/")

    return {
        "ip_address": parsed.hostname,
        "rtsp_port": parsed.port or DEFAULT_RTSP_PORT,
        "rtsp_path": parsed.path if explicit_path else DEFAULT_RTSP_PATH,
        "explicit_port": explicit_port,
        "explicit_path": explicit_path,
        "username": unquote(parsed.username) if parsed.username is not None else "",
        "password": unquote(parsed.password) if parsed.password is not None else "",
    }


def _extract_ipv4(discovery_info: ZeroconfServiceInfo) -> str | None:
    """Prefer IPv4 address from Zeroconf discovery info."""
    host = getattr(discovery_info, "host", None)
    if host:
        try:
            if isinstance(ipaddress.ip_address(host), ipaddress.IPv4Address):
                return host
        except ValueError:
            return host

    for addr in getattr(discovery_info, "ip_addresses", []) or []:
        if getattr(addr, "version", None) == 4:
            return str(addr)
    return host


def _decode_txt_value(props: dict[Any, Any], key: str, default: str = "") -> str:
    """Safely read a TXT record value from Zeroconf properties."""
    val = props.get(key)
    if val is None:
        return default
    if isinstance(val, bytes):
        return val.decode("utf-8", errors="ignore")
    return str(val)


async def _async_discover_cameras(hass, timeout: float = 1.8) -> dict[str, dict[str, Any]]:
    """Actively browse for running MS IP Cam apps on the local network."""
    discovered: dict[str, dict[str, Any]] = {}
    try:
        from homeassistant.components import zeroconf as ha_zeroconf
        from zeroconf import ServiceStateChange
        from zeroconf.asyncio import AsyncServiceBrowser

        aiozc = await ha_zeroconf.async_get_async_instance(hass)
        pending: list[tuple[str, str]] = []
        found_event = asyncio.Event()

        def _on_state_change(zeroconf, service_type, name, state_change):
            if state_change in (ServiceStateChange.Added, ServiceStateChange.Updated):
                pending.append((service_type, name))
                found_event.set()

        browser = AsyncServiceBrowser(
            aiozc.zeroconf,
            [SERVICE_TYPE],
            handlers=[_on_state_change],
        )
        try:
            try:
                await asyncio.wait_for(found_event.wait(), timeout=timeout)
                # Brief extra window to collect multiple phones on the same Wi-Fi.
                await asyncio.sleep(0.4)
            except TimeoutError:
                pass

            for service_type, name in list(pending):
                info = await aiozc.async_get_service_info(service_type, name, timeout=1500)
                if not info:
                    continue
                ipv4s = [a for a in info.parsed_addresses() if ":" not in a]
                ip = ipv4s[0] if ipv4s else (info.parsed_addresses()[0] if info.parsed_addresses() else None)
                if not ip:
                    continue

                raw_props = {
                    (k.decode("utf-8", errors="ignore") if isinstance(k, bytes) else str(k)): v
                    for k, v in (info.properties or {}).items()
                }
                http_port = int(_decode_txt_value(raw_props, "http_port", str(info.port or DEFAULT_HTTP_PORT)) or DEFAULT_HTTP_PORT)
                rtsp_port = int(_decode_txt_value(raw_props, "rtsp_port", str(DEFAULT_RTSP_PORT)) or DEFAULT_RTSP_PORT)
                rtsp_path = _decode_txt_value(raw_props, "rtsp_path", DEFAULT_RTSP_PATH) or DEFAULT_RTSP_PATH
                device_id = _decode_txt_value(raw_props, "device_id", f"{ip}:{http_port}")
                device_name = _decode_txt_value(raw_props, "name", f"MS IP Cam ({ip})")
                auth_required = _decode_txt_value(raw_props, "auth", "0") == "1"

                discovered[device_id] = {
                    "device_id": device_id,
                    "device_name": device_name,
                    "ip_address": ip,
                    "http_port": http_port,
                    "rtsp_port": rtsp_port,
                    "rtsp_path": rtsp_path,
                    "auth_required": auth_required,
                }
        finally:
            await browser.async_cancel()
    except Exception as err:
        _LOGGER.debug("Active mDNS scan skipped/failed: %s", err)

    return discovered


class HAIPCameraConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle config flow for Home Assistant IP Camera."""

    VERSION = 1

    def __init__(self) -> None:
        self._discovered_devices: dict[str, dict[str, Any]] = {}
        self._camera_info: dict[str, Any] = {}
        self._last_manual_value: str = ""
        self._last_username: str = ""
        self._cred_error: str | None = None

    async def _async_probe_status(self, ip: str, http_port: int) -> dict[str, Any] | None:
        """Query the phone's /status endpoint and verify it belongs to MS IP Cam."""
        session = async_get_clientsession(self.hass)
        try:
            async with session.get(
                f"http://{ip}:{http_port}/status",
                timeout=ClientTimeout(total=3),
            ) as response:
                if response.status != 200:
                    return None
                data = await response.json(content_type=None)
                if not isinstance(data, dict):
                    return None
                # Ignore unrelated local servers (e.g. another app on port 8080).
                if "mode" not in data or "lens" not in data:
                    return None
                return data
        except (ClientError, TimeoutError, ValueError):
            return None

    async def _async_verify_credentials(
        self, ip: str, http_port: int, username: str, password: str
    ) -> bool:
        """Verify RTSP credentials against /auth without waking the camera."""
        session = async_get_clientsession(self.hass)
        try:
            async with session.get(
                f"http://{ip}:{http_port}/auth",
                auth=BasicAuth(username, password),
                timeout=ClientTimeout(total=5),
            ) as response:
                if response.status == 200:
                    return True
                if response.status == 404:
                    # Older Android app version without /auth endpoint; accept and proceed.
                    return True
                return False
        except (ClientError, TimeoutError):
            return False

    def _create_camera_entry(
        self,
        username: str = "",
        password: str = "",
    ):
        info = self._camera_info
        ip = info["ip_address"]
        http_port = int(info.get("http_port", DEFAULT_HTTP_PORT))
        rtsp_port = int(info.get("rtsp_port", DEFAULT_RTSP_PORT))
        rtsp_path = info.get("rtsp_path", DEFAULT_RTSP_PATH)
        device_id = info.get("device_id") or f"{ip}:{http_port}"
        device_name = info.get("device_name") or f"MS IP Cam ({ip})"

        rtsp_url = _build_rtsp_url(
            ip=ip,
            rtsp_port=rtsp_port,
            rtsp_path=rtsp_path,
            username=username or None,
            password=password or None,
        )

        data = {
            "device_id": device_id,
            "device_name": device_name,
            "ip_address": ip,
            "http_port": http_port,
            "rtsp_port": rtsp_port,
            "rtsp_path": rtsp_path,
            "rtsp_url": rtsp_url,
            "username": username,
            "password": password,
        }
        return self.async_create_entry(title=device_name, data=data)

    async def _async_prepare_camera(
        self,
        ip: str,
        http_port: int,
        rtsp_port: int,
        rtsp_path: str,
        explicit_port: bool = False,
        explicit_path: bool = False,
        username: str = "",
        password: str = "",
        fallback_device_id: str | None = None,
        fallback_device_name: str | None = None,
    ) -> tuple[bool, dict[str, Any] | None]:
        """Contact /status and populate self._camera_info without overwriting user-specified URL parts."""
        ports_to_try = [http_port] + [p for p in HTTP_PORT_CANDIDATES if p != http_port]
        status: dict[str, Any] | None = None
        matched_port = http_port
        for candidate_port in ports_to_try:
            status = await self._async_probe_status(ip, candidate_port)
            if status is not None:
                matched_port = candidate_port
                break
        if status is None:
            return False, None
        http_port = matched_port

        if not explicit_port and status.get("rtsp_port"):
            try:
                rtsp_port = int(status["rtsp_port"])
            except (TypeError, ValueError):
                pass

        if not explicit_path and status.get("rtsp_path"):
            rtsp_path = str(status["rtsp_path"])

        device_id = str(status.get("device_id") or fallback_device_id or f"{ip}:{http_port}")
        device_name = str(status.get("device_name") or fallback_device_name or f"MS IP Cam ({ip})")
        auth_required = bool(status.get("auth_required", False))

        self._camera_info = {
            "device_id": device_id,
            "device_name": device_name,
            "ip_address": ip,
            "http_port": http_port,
            "rtsp_port": rtsp_port,
            "rtsp_path": rtsp_path,
            "auth_required": auth_required,
            "username": username,
            "password": password,
        }
        return True, status

    async def _async_continue_after_probe(self):
        """Proceed to credentials step ONLY if auth is enabled; otherwise finish setup."""
        info = self._camera_info
        await self.async_set_unique_id(info["device_id"])
        self._abort_if_unique_id_configured()

        if info.get("auth_required"):
            user = info.get("username", "")
            pwd = info.get("password", "")
            if user and pwd:
                ok = await self._async_verify_credentials(
                    info["ip_address"], info["http_port"], user, pwd
                )
                if ok:
                    return self._create_camera_entry(username=user, password=pwd)
                self._last_username = user
                self._cred_error = "invalid_auth"
            return await self.async_step_credentials()

        return self._create_camera_entry()

    async def async_step_zeroconf(self, discovery_info: ZeroconfServiceInfo):
        """Handle automatic mDNS discovery from the MS IP Cam Android app."""
        ip = _extract_ipv4(discovery_info)
        if not ip:
            return self.async_abort(reason="cannot_connect")

        props = discovery_info.properties or {}
        http_port = int(
            _decode_txt_value(props, "http_port", str(discovery_info.port or DEFAULT_HTTP_PORT))
            or DEFAULT_HTTP_PORT
        )
        rtsp_port = int(
            _decode_txt_value(props, "rtsp_port", str(DEFAULT_RTSP_PORT))
            or DEFAULT_RTSP_PORT
        )
        rtsp_path = _decode_txt_value(props, "rtsp_path", DEFAULT_RTSP_PATH) or DEFAULT_RTSP_PATH
        txt_device_id = _decode_txt_value(props, "device_id") or None
        txt_name = _decode_txt_value(props, "name") or None

        ok, _status = await self._async_prepare_camera(
            ip=ip,
            http_port=http_port,
            rtsp_port=rtsp_port,
            rtsp_path=rtsp_path,
            fallback_device_id=txt_device_id,
            fallback_device_name=txt_name,
        )
        if not ok:
            return self.async_abort(reason="cannot_connect")

        info = self._camera_info
        unique_id = info["device_id"]
        await self.async_set_unique_id(unique_id)

        # If this phone is already configured and its DHCP IP changed, update automatically.
        for existing in self._async_current_entries():
            if existing.unique_id == unique_id:
                saved_user = existing.data.get("username", "")
                saved_pass = existing.data.get("password", "")
                if not saved_user and existing.data.get("rtsp_url"):
                    parsed_old = _parse_user_address(existing.data["rtsp_url"])
                    if parsed_old:
                        saved_user = parsed_old["username"]
                        saved_pass = parsed_old["password"]
                updated_url = _build_rtsp_url(
                    ip=info["ip_address"],
                    rtsp_port=info["rtsp_port"],
                    rtsp_path=info["rtsp_path"],
                    username=saved_user or None,
                    password=saved_pass or None,
                )
                self._abort_if_unique_id_configured(
                    updates={
                        "ip_address": info["ip_address"],
                        "http_port": info["http_port"],
                        "rtsp_port": info["rtsp_port"],
                        "rtsp_path": info["rtsp_path"],
                        "rtsp_url": updated_url,
                        "device_name": info["device_name"],
                    }
                )

        self._abort_if_unique_id_configured()
        self.context["title_placeholders"] = {"name": info["device_name"]}

        if info.get("auth_required"):
            return await self.async_step_credentials()
        return await self.async_step_zeroconf_confirm()

    async def async_step_zeroconf_confirm(self, user_input: dict[str, Any] | None = None):
        """Confirm auto-discovered camera (when auth is disabled)."""
        info = self._camera_info
        if user_input is not None:
            return self._create_camera_entry()

        return self.async_show_form(
            step_id="zeroconf_confirm",
            description_placeholders={
                "name": info.get("device_name", "MS IP Cam"),
                "ip": info.get("ip_address", ""),
            },
        )

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        """Auto-scan the network first; let user pick a detected phone or enter URL manually."""
        errors: dict[str, str] = {}

        if user_input is not None:
            selected = user_input.get("device", MANUAL_OPTION)
            if selected == MANUAL_OPTION:
                return await self.async_step_manual()

            dev = self._discovered_devices.get(selected)
            if not dev:
                return await self.async_step_manual()

            ok, _status = await self._async_prepare_camera(
                ip=dev["ip_address"],
                http_port=dev["http_port"],
                rtsp_port=dev["rtsp_port"],
                rtsp_path=dev["rtsp_path"],
                fallback_device_id=dev["device_id"],
                fallback_device_name=dev["device_name"],
            )
            if not ok:
                errors["base"] = "cannot_connect"
            else:
                return await self._async_continue_after_probe()
        else:
            all_found = await _async_discover_cameras(self.hass)
            configured_ids = {e.unique_id for e in self._async_current_entries()}
            self._discovered_devices = {
                dev_id: dev for dev_id, dev in all_found.items() if dev_id not in configured_ids
            }
            if not self._discovered_devices:
                # No phones auto-detected right now; go straight to clean empty manual input.
                return await self.async_step_manual()

        options: dict[str, str] = {
            dev_id: f"{dev['device_name']} ({dev['ip_address']})"
            for dev_id, dev in self._discovered_devices.items()
        }
        options[MANUAL_OPTION] = "Enter IP address or RTSP URL manually"

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required("device"): vol.In(options)}),
            errors=errors,
        )

    async def async_step_manual(self, user_input: dict[str, Any] | None = None):
        """Manual setup: accepts a bare IP or full RTSP URL with NO hardcoded address or duplicate port field."""
        errors: dict[str, str] = {}

        if user_input is not None:
            raw_value = str(user_input.get("connection_url", "")).strip()
            self._last_manual_value = raw_value
            parsed = _parse_user_address(raw_value)

            if parsed is None:
                errors["base"] = "invalid_rtsp_url"
            else:
                ok, _status = await self._async_prepare_camera(
                    ip=parsed["ip_address"],
                    http_port=DEFAULT_HTTP_PORT,
                    rtsp_port=parsed["rtsp_port"],
                    rtsp_path=parsed["rtsp_path"],
                    explicit_port=parsed["explicit_port"],
                    explicit_path=parsed["explicit_path"],
                    username=parsed["username"],
                    password=parsed["password"],
                )
                if not ok:
                    errors["base"] = "cannot_connect"
                else:
                    return await self._async_continue_after_probe()

        # No hardcoded IP/URL — preserve only what the user actually typed if re-showing on error.
        return self.async_show_form(
            step_id="manual",
            data_schema=vol.Schema(
                {
                    vol.Required("connection_url", default=self._last_manual_value): str,
                }
            ),
            errors=errors,
        )

    async def async_step_credentials(self, user_input: dict[str, Any] | None = None):
        """Prompt ONLY for username & password when authentication is enabled on the phone."""
        errors: dict[str, str] = {}
        if self._cred_error:
            errors["base"] = self._cred_error
            self._cred_error = None

        info = self._camera_info

        if user_input is not None:
            username = str(user_input.get("username", "")).strip()
            password = str(user_input.get("password", ""))
            self._last_username = username

            ok = await self._async_verify_credentials(
                info["ip_address"], info["http_port"], username, password
            )
            if ok:
                return self._create_camera_entry(username=username, password=password)
            errors["base"] = "invalid_auth"

        return self.async_show_form(
            step_id="credentials",
            data_schema=vol.Schema(
                {
                    vol.Required("username", default=self._last_username): str,
                    vol.Required("password"): str,
                }
            ),
            description_placeholders={
                "name": info.get("device_name", "MS IP Cam"),
                "ip": info.get("ip_address", ""),
            },
            errors=errors,
        )
