"""Configuration for the Emotiva integration."""

import json
import logging
import os
import shutil
import tempfile
from dataclasses import dataclass, field
from typing import Any

from ucapi_framework import BaseConfigManager

_LOG = logging.getLogger(__name__)

_CONFIG_FILENAME = "config.json"


@dataclass
class DeviceConfig:
    device_id: str = ""
    name: str = ""
    ip_address: str = ""
    model: str = "Unknown"
    control_port: int = 7002
    notify_port: int = 7003
    protocol_version: float = 3.0
    enabled: bool = True
    detected_sources: dict[str, str] = field(default_factory=dict)


class EmotivaConfigManager(BaseConfigManager[DeviceConfig]):
    def deserialize_device(self, data: Any) -> DeviceConfig | None:
        if not isinstance(data, dict) or not data.get("device_id"):
            return None
        return self.deserialize_device_auto(data, DeviceConfig)


def migrate_legacy_config(config_dir: str) -> bool:
    """Convert the pre-framework {"devices": [...]} file to the framework list format."""
    path = os.path.join(config_dir, _CONFIG_FILENAME)
    try:
        with open(path, "r", encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, ValueError):
        return False

    if not isinstance(data, dict) or not isinstance(data.get("devices"), list):
        return False

    devices = [device for device in data["devices"] if isinstance(device, dict)]
    try:
        shutil.copy2(path, f"{path}.legacy.bak")
        fd, tmp_path = tempfile.mkstemp(dir=config_dir, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(devices, file, ensure_ascii=False)
        os.replace(tmp_path, path)
    except OSError as err:
        _LOG.error("Cannot migrate configuration file: %s", err)
        return False

    _LOG.info("Migrated configuration with %d device(s) to the new format", len(devices))
    return True
