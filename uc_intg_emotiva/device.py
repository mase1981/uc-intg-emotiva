"""Emotiva processor device: UDP control, UDP notifications, polling keep-alive."""

import asyncio
import logging
from typing import Any

from ucapi_framework import PollingDevice

from uc_intg_emotiva.client import EmotivaClient
from uc_intg_emotiva.config import DeviceConfig

_LOG = logging.getLogger(__name__)

POLL_INTERVAL = 10
REPLY_TIMEOUT = 2.0
MISSED_POLLS_BEFORE_OFF = 3
POLL_EVENTS = [
    "power", "volume", "source", "mode",
    "audio_input", "audio_bitstream", "video_input", "video_format",
]


class EmotivaDevice(PollingDevice):
    def __init__(self, device_config: DeviceConfig, **kwargs: Any) -> None:
        super().__init__(device_config, poll_interval=POLL_INTERVAL, **kwargs)
        self._device_config = device_config
        self._client = EmotivaClient(device_config)
        self._client.set_notify_callback(self._on_notification)
        self._connect_lock = asyncio.Lock()
        self._client_lock = asyncio.Lock()
        self._state = "UNAVAILABLE"
        self._missed_polls = 0

    @property
    def identifier(self) -> str:
        return self._device_config.device_id

    @property
    def name(self) -> str:
        return self._device_config.name

    @property
    def address(self) -> str:
        return self._device_config.ip_address

    @property
    def log_id(self) -> str:
        return f"{self.name} ({self.address})"

    @property
    def state(self) -> str:
        return self._state

    @property
    def client(self) -> EmotivaClient:
        return self._client

    @property
    def power(self) -> bool:
        return self._client.power

    @property
    def volume_percent(self) -> int:
        level = self._client.volume_level
        return int(level * 100) if level is not None else 0

    @property
    def muted(self) -> bool:
        return self._client.mute

    @property
    def source(self) -> str:
        return self._client.source or ""

    @property
    def source_list(self) -> list[str]:
        return list(self._client.sources)

    @property
    def sound_mode(self) -> str:
        return self._client.mode or ""

    @property
    def sound_mode_list(self) -> list[str]:
        return list(self._client.all_modes)

    def value(self, key: str) -> str | None:
        return self._client.current_state.get(key)

    async def connect(self) -> bool:
        async with self._connect_lock:
            connected = await super().connect()
        if connected:
            self.push_update()
        return connected

    async def establish_connection(self) -> None:
        await self._refresh()

    async def poll_device(self) -> None:
        await self._refresh()

    async def disconnect(self) -> None:
        async with self._connect_lock:
            async with self._client_lock:
                try:
                    await self._client.unsubscribe_events()
                except Exception as err:  # pylint: disable=broad-exception-caught
                    _LOG.debug("[%s] Unsubscribe failed: %s", self.log_id, err)
                await self._client.close()
            self._state = "UNAVAILABLE"
            await super().disconnect()

    def _on_notification(self) -> None:
        self._missed_polls = 0
        self._apply_state()
        self.push_update()

    def _apply_state(self) -> None:
        self._state = "ON" if self._client.power else "OFF"

    async def _refresh(self) -> None:
        heard = False
        try:
            async with self._client_lock:
                await self._client.open()
                self._client.clear_rx()
                await self._client.subscribe_events()
                await self._client.request_input_names()
                await self._client.update_events(POLL_EVENTS)
                heard = await self._client.wait_for_rx(REPLY_TIMEOUT)
        except OSError as err:
            _LOG.warning("[%s] Cannot reach the network socket: %s", self.log_id, err)

        if heard:
            self._missed_polls = 0
        else:
            self._missed_polls += 1
            if self._missed_polls == MISSED_POLLS_BEFORE_OFF:
                _LOG.warning("[%s] No reply from the processor", self.log_id)
                self._client.clear_power()
            elif self._missed_polls > MISSED_POLLS_BEFORE_OFF:
                self._client.clear_power()
        self._apply_state()
        self._persist_sources()
        self.push_update()

    def _persist_sources(self) -> None:
        detected = dict(self._client.detected_sources)
        if detected and detected != self._device_config.detected_sources:
            try:
                self.update_config(detected_sources=detected)
            except Exception as err:  # pylint: disable=broad-exception-caught
                _LOG.debug("[%s] Cannot persist detected sources: %s", self.log_id, err)

    async def send(self, coro) -> bool:
        try:
            return bool(await coro)
        except Exception as err:  # pylint: disable=broad-exception-caught
            _LOG.error("[%s] Command failed: %s", self.log_id, err)
            return False
