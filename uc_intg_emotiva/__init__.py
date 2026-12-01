"""Emotiva video processor integration for Unfolded Circle Remote."""

import asyncio
import json
import logging
import os
import sys
from pathlib import Path


def _find_driver_json() -> str:
    candidates = [
        Path(getattr(sys, "_MEIPASS", "")) / "driver.json" if getattr(sys, "frozen", False) else None,
        Path(__file__).resolve().parent.parent / "driver.json",
        Path(sys.executable).resolve().parent.parent / "driver.json",
        Path.cwd() / "driver.json",
    ]
    for path in candidates:
        if path is not None and path.is_file():
            return str(path)
    return str(Path(__file__).resolve().parent.parent / "driver.json")


DRIVER_JSON = _find_driver_json()

try:
    with open(DRIVER_JSON, "r", encoding="utf-8") as f:
        __version__ = json.load(f).get("version", "0.0.0")
except (FileNotFoundError, json.JSONDecodeError):
    __version__ = "0.0.0"

__all__ = ["__version__", "main"]

_LOG = logging.getLogger(__name__)


async def _refresh_detected_sources(config_manager) -> None:
    """Read the input names from every configured processor so the remote entity lists them."""
    from uc_intg_emotiva.client import EmotivaClient

    async def refresh(device_config) -> None:
        client = EmotivaClient(device_config)
        try:
            detected = await client.detect_sources()
        except Exception as err:  # pylint: disable=broad-exception-caught
            _LOG.debug("Source detection failed for %s: %s", device_config.name, err)
            return
        finally:
            await client.close()
        if detected and detected != device_config.detected_sources:
            device_config.detected_sources = detected
            config_manager.update(device_config)

    devices = [cfg for cfg in config_manager.all() if cfg.enabled]
    if devices:
        _, pending = await asyncio.wait(
            [asyncio.ensure_future(refresh(cfg)) for cfg in devices], timeout=6
        )
        for task in pending:
            task.cancel()


async def main() -> None:
    from ucapi import DeviceStates
    from ucapi_framework import get_config_path

    from uc_intg_emotiva.config import EmotivaConfigManager, DeviceConfig, migrate_legacy_config
    from uc_intg_emotiva.driver import EmotivaDriver
    from uc_intg_emotiva.setup_flow import EmotivaSetupFlow

    level = os.getenv("UC_LOG_LEVEL", "INFO").upper()
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s | %(levelname)-8s | %(name)-28s | %(message)s",
    )
    logging.getLogger("websockets").setLevel(logging.WARNING)
    logging.getLogger("websockets.server").setLevel(logging.CRITICAL)
    logging.getLogger("lxml").setLevel(logging.WARNING)

    _LOG.info("Starting Emotiva integration v%s", __version__)

    driver = EmotivaDriver()
    config_path = get_config_path(driver.api.config_dir_path or "")
    migrate_legacy_config(config_path)
    config_manager = EmotivaConfigManager(
        config_path,
        add_handler=driver.on_device_added,
        remove_handler=driver.on_device_removed,
        config_class=DeviceConfig,
    )
    driver.config_manager = config_manager

    await _refresh_detected_sources(config_manager)

    setup_handler = EmotivaSetupFlow.create_handler(driver)
    await driver.api.init(DRIVER_JSON, setup_handler)
    await driver.register_all_device_instances(connect=False)

    device_count = len(list(config_manager.all()))
    await driver.api.set_device_state(
        DeviceStates.CONNECTED if device_count > 0 else DeviceStates.DISCONNECTED
    )
    _LOG.info("Emotiva integration started - %d device(s) configured", device_count)
    await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
