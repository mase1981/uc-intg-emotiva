"""Emotiva setup flow."""

import logging
import re
from typing import Any

from ucapi import RequestUserInput
from ucapi_framework import BaseSetupFlow

from uc_intg_emotiva.client import EmotivaClient
from uc_intg_emotiva.config import DeviceConfig

_LOG = logging.getLogger(__name__)

DEFAULT_CONTROL_PORT = 7002
DEFAULT_NOTIFY_PORT = 7003
_HOST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-]*$")


def _port(value: Any, default: int) -> int | None:
    if value is None or value == "":
        return default
    try:
        port = int(float(value))
    except (TypeError, ValueError):
        return None
    return port if 1 <= port <= 65535 else None


class EmotivaSetupFlow(BaseSetupFlow[DeviceConfig]):
    def get_manual_entry_form(self, error: str = "") -> RequestUserInput:
        settings: list[dict[str, Any]] = []
        if error:
            settings.append({
                "id": "error",
                "label": {"en": "Error"},
                "field": {"label": {"value": {"en": error}}},
            })
        settings.extend([
            {
                "id": "info",
                "label": {"en": "Emotiva Processor"},
                "field": {"label": {"value": {"en": (
                    "Enter the IP address of your Emotiva processor (XMC-1, XMC-2, RMC-1, RMC-1L). "
                    "The defaults for the control and notification ports work for most setups."
                )}}},
            },
            {
                "id": "host",
                "label": {"en": "IP Address"},
                "field": {"text": {"value": ""}},
            },
            {
                "id": "name",
                "label": {"en": "Name (optional)"},
                "field": {"text": {"value": ""}},
            },
            {
                "id": "control_port",
                "label": {"en": "Control Port"},
                "field": {"number": {"value": DEFAULT_CONTROL_PORT, "min": 1, "max": 65535}},
            },
            {
                "id": "notify_port",
                "label": {"en": "Notification Port"},
                "field": {"number": {"value": DEFAULT_NOTIFY_PORT, "min": 1, "max": 65535}},
            },
        ])
        return RequestUserInput({"en": "Emotiva Processor Setup"}, settings)

    async def query_device(self, input_values: dict[str, Any]) -> DeviceConfig | RequestUserInput:
        host = str(input_values.get("host", "")).strip()
        if not host:
            return self.get_manual_entry_form("IP address is required.")
        if not _HOST_RE.match(host):
            return self.get_manual_entry_form(f"'{host}' is not a valid IP address or host name.")

        control_port = _port(input_values.get("control_port"), DEFAULT_CONTROL_PORT)
        notify_port = _port(input_values.get("notify_port"), DEFAULT_NOTIFY_PORT)
        if control_port is None or notify_port is None:
            return self.get_manual_entry_form("Ports must be numbers between 1 and 65535.")

        name = str(input_values.get("name", "")).strip() or f"Emotiva Processor ({host})"
        device_config = DeviceConfig(
            device_id=f"emotiva_{host.replace('.', '_')}",
            name=name,
            ip_address=host,
            model="Unknown",
            control_port=control_port,
            notify_port=notify_port,
            protocol_version=3.0,
        )

        client = EmotivaClient(device_config)
        try:
            device_config.detected_sources = await client.detect_sources()
        except OSError as err:
            return self.get_manual_entry_form(f"Cannot reach {host}: {err}")
        finally:
            await client.close()
        if not client.last_rx:
            _LOG.warning("No reply from %s during setup; continuing", host)
        return device_config
