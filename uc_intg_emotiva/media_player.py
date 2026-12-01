"""Emotiva media player entity."""

import logging
from typing import Any

from ucapi import StatusCodes, media_player
from ucapi_framework import MediaPlayerEntity

from uc_intg_emotiva.config import DeviceConfig
from uc_intg_emotiva.device import EmotivaDevice

_LOG = logging.getLogger(__name__)

FEATURES = [
    media_player.Features.ON_OFF,
    media_player.Features.TOGGLE,
    media_player.Features.VOLUME,
    media_player.Features.VOLUME_UP_DOWN,
    media_player.Features.MUTE_TOGGLE,
    media_player.Features.MUTE,
    media_player.Features.UNMUTE,
    media_player.Features.SELECT_SOURCE,
    media_player.Features.SELECT_SOUND_MODE,
]


class EmotivaMediaPlayer(MediaPlayerEntity):
    def __init__(self, device_config: DeviceConfig, device: EmotivaDevice):
        self._device = device
        super().__init__(
            f"mp_{device_config.device_id}",
            f"{device_config.name} Media Player",
            FEATURES,
            {
                media_player.Attributes.STATE: media_player.States.UNKNOWN,
                media_player.Attributes.VOLUME: 0,
                media_player.Attributes.MUTED: False,
                media_player.Attributes.SOURCE: "",
                media_player.Attributes.SOURCE_LIST: device.source_list,
                media_player.Attributes.SOUND_MODE: "",
                media_player.Attributes.SOUND_MODE_LIST: device.sound_mode_list,
            },
            device_class=media_player.DeviceClasses.RECEIVER,
            options={media_player.Options.VOLUME_STEPS: 100},
            cmd_handler=self._handle_command,
        )
        self.subscribe_to_device(device)

    async def sync_state(self) -> None:
        dev = self._device
        if dev.state == "UNAVAILABLE":
            self.update({media_player.Attributes.STATE: media_player.States.UNAVAILABLE})
            return
        self.update({
            media_player.Attributes.STATE: media_player.States.ON if dev.power else media_player.States.OFF,
            media_player.Attributes.VOLUME: dev.volume_percent,
            media_player.Attributes.MUTED: dev.muted,
            media_player.Attributes.SOURCE: dev.source,
            media_player.Attributes.SOURCE_LIST: dev.source_list,
            media_player.Attributes.SOUND_MODE: dev.sound_mode,
            media_player.Attributes.SOUND_MODE_LIST: dev.sound_mode_list,
        })

    async def _handle_command(
        self, entity: Any, cmd_id: str, params: dict[str, Any] | None
    ) -> StatusCodes:
        params = params or {}
        client = self._device.client
        send = self._device.send
        match cmd_id:
            case media_player.Commands.ON:
                sent = await send(client.power_on())
            case media_player.Commands.OFF:
                sent = await send(client.power_off())
            case media_player.Commands.TOGGLE:
                sent = await send(client.power_toggle())
            case media_player.Commands.VOLUME:
                if "volume" not in params:
                    return StatusCodes.BAD_REQUEST
                try:
                    percent = float(params["volume"])
                except (TypeError, ValueError):
                    return StatusCodes.BAD_REQUEST
                sent = await send(client.set_volume(client.percent_to_volume(percent)))
            case media_player.Commands.VOLUME_UP:
                sent = await send(client.volume_up())
            case media_player.Commands.VOLUME_DOWN:
                sent = await send(client.volume_down())
            case media_player.Commands.MUTE_TOGGLE:
                sent = await send(client.mute_toggle())
            case media_player.Commands.MUTE:
                sent = await send(client.set_mute(True))
            case media_player.Commands.UNMUTE:
                sent = await send(client.set_mute(False))
            case media_player.Commands.SELECT_SOURCE:
                if "source" not in params:
                    return StatusCodes.BAD_REQUEST
                sent = await send(client.set_source(params["source"]))
            case media_player.Commands.SELECT_SOUND_MODE:
                if "mode" not in params:
                    return StatusCodes.BAD_REQUEST
                sent = await send(client.set_mode(params["mode"]))
            case _:
                return StatusCodes.NOT_IMPLEMENTED
        return StatusCodes.OK if sent else StatusCodes.SERVER_ERROR


def create_media_player(device_config: DeviceConfig, device: EmotivaDevice) -> list[EmotivaMediaPlayer]:
    if not device_config.enabled:
        return []
    return [EmotivaMediaPlayer(device_config, device)]
