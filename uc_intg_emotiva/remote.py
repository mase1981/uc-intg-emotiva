"""Emotiva remote entity."""

import asyncio
import logging
from typing import Any

from ucapi import StatusCodes, remote
from ucapi_framework import RemoteEntity

from uc_intg_emotiva.config import DeviceConfig
from uc_intg_emotiva.device import EmotivaDevice

_LOG = logging.getLogger(__name__)

FEATURES = [
    remote.Features.ON_OFF,
    remote.Features.TOGGLE,
    remote.Features.SEND_CMD,
]

BASE_COMMANDS = [
    "power_on",
    "power_off",
    "volume_up",
    "volume_down",
    "mute",
    "menu",
    "info",
    "up",
    "down",
    "left",
    "right",
    "enter",
    "input_up",
    "input_down",
]

BASIC_COMMANDS = {
    "power_on": ("power_on", None),
    "power_off": ("power_off", None),
    "volume_up": ("volume", "1"),
    "volume_down": ("volume", "-1"),
    "mute": ("mute", None),
    "menu": ("menu", None),
    "info": ("info", None),
    "up": ("up", None),
    "down": ("down", None),
    "left": ("left", None),
    "right": ("right", None),
    "enter": ("enter", None),
    "input_up": ("input_up", None),
    "input_down": ("input_down", None),
}

DIRECT_SOURCES = [f"source_{i}" for i in range(1, 9)]


def _source_command(name: str) -> str:
    return f"source_{name.lower().replace(' ', '_').replace('-', '_')}"


def _mode_command(name: str) -> str:
    return f"mode_{name.lower().replace(' ', '_').replace('-', '_').replace(':', '')}"


def build_command_list(device: EmotivaDevice) -> list[str]:
    client = device.client
    commands = list(BASE_COMMANDS)

    detected_sources = client.detected_sources
    if detected_sources:
        commands.extend(_source_command(detected_sources[key]) for key in sorted(detected_sources))
    else:
        commands.extend(DIRECT_SOURCES)

    commands.extend(_mode_command(mode) for mode in client.detected_modes)

    for channel in client.trim_channels:
        commands.append(f"trim_{channel}_up")
        commands.append(f"trim_{channel}_down")
    return commands


class EmotivaRemote(RemoteEntity):
    def __init__(self, device_config: DeviceConfig, device: EmotivaDevice):
        self._device = device
        super().__init__(
            f"remote_{device_config.device_id}",
            f"{device_config.name} Remote",
            FEATURES,
            {remote.Attributes.STATE: remote.States.UNKNOWN},
            simple_commands=build_command_list(device),
            cmd_handler=self._handle_command,
        )
        self.subscribe_to_device(device)

    async def sync_state(self) -> None:
        if self._device.state == "UNAVAILABLE":
            self.update({remote.Attributes.STATE: remote.States.UNAVAILABLE})
            return
        self.update({
            remote.Attributes.STATE: remote.States.ON if self._device.power else remote.States.OFF
        })

    async def _handle_command(
        self, entity: Any, cmd_id: str, params: dict[str, Any] | None
    ) -> StatusCodes:
        params = params or {}
        client = self._device.client
        send = self._device.send

        if cmd_id == remote.Commands.ON:
            return self._status(await send(client.power_on()))
        if cmd_id == remote.Commands.OFF:
            return self._status(await send(client.power_off()))
        if cmd_id == remote.Commands.TOGGLE:
            return self._status(await send(client.power_toggle()))

        try:
            delay = float(params.get("delay", 0) or 0) / 1000.0
        except (TypeError, ValueError):
            delay = 0.0

        if cmd_id == remote.Commands.SEND_CMD:
            command = params.get("command")
            if not command:
                return StatusCodes.BAD_REQUEST
            try:
                repeat = max(1, int(params.get("repeat", 1) or 1))
            except (TypeError, ValueError):
                repeat = 1
            commands = [str(command)] * repeat
        elif cmd_id == remote.Commands.SEND_CMD_SEQUENCE:
            sequence = params.get("sequence", [])
            if isinstance(sequence, str):
                sequence = sequence.split(",")
            commands = [str(item).strip() for item in (sequence or []) if str(item).strip()]
            if not commands:
                return StatusCodes.BAD_REQUEST
        else:
            return StatusCodes.NOT_IMPLEMENTED

        for index, command in enumerate(commands):
            if not await self._send_simple_command(command):
                return StatusCodes.SERVER_ERROR
            if delay > 0 and index < len(commands) - 1:
                await asyncio.sleep(delay)
        return StatusCodes.OK

    @staticmethod
    def _status(sent: bool) -> StatusCodes:
        return StatusCodes.OK if sent else StatusCodes.SERVER_ERROR

    async def _send_simple_command(self, command: str) -> bool:
        command = command.lower()
        client = self._device.client
        send = self._device.send

        if command.startswith("source_"):
            for source_cmd, source_name in client.detected_sources.items():
                if command == _source_command(source_name):
                    return await send(client.set_source_by_command(source_cmd))
            if command in DIRECT_SOURCES:
                return await send(client.set_source_by_command(command))
        elif command.startswith("mode_"):
            for mode_name in client.all_modes:
                if command == _mode_command(mode_name):
                    return await send(client.set_mode(mode_name))
        elif command.startswith("trim_"):
            for channel in client.trim_channels:
                if command == f"trim_{channel}_up":
                    return await send(client.trim_up(channel))
                if command == f"trim_{channel}_down":
                    return await send(client.trim_down(channel))
        elif command in BASIC_COMMANDS:
            name, value = BASIC_COMMANDS[command]
            return await send(client.send_command(name, value) if value else client.send_command(name))

        _LOG.warning("Unknown remote command: %s", command)
        return True


def create_remote(device_config: DeviceConfig, device: EmotivaDevice) -> list[EmotivaRemote]:
    if not device_config.enabled:
        return []
    return [EmotivaRemote(device_config, device)]
