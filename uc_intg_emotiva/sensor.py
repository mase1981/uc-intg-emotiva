"""Emotiva status sensors."""

from ucapi import sensor
from ucapi_framework import SensorEntity

from uc_intg_emotiva.config import DeviceConfig
from uc_intg_emotiva.device import EmotivaDevice

SENSORS = [
    ("audio_input", "Audio Input"),
    ("audio_bitstream", "Audio Format"),
    ("video_input", "Video Input"),
    ("video_format", "Video Format"),
]


class EmotivaSensor(SensorEntity):
    def __init__(self, device_config: DeviceConfig, device: EmotivaDevice, key: str, label: str):
        self._device = device
        self._key = key
        super().__init__(
            f"sensor.{device_config.device_id}.{key}",
            f"{device_config.name} {label}",
            [],
            {sensor.Attributes.STATE: sensor.States.UNKNOWN, sensor.Attributes.VALUE: ""},
            device_class=sensor.DeviceClasses.CUSTOM,
        )
        self.subscribe_to_device(device)

    async def sync_state(self) -> None:
        if self._device.state == "UNAVAILABLE":
            self.update({sensor.Attributes.STATE: sensor.States.UNAVAILABLE})
            return
        value = self._device.value(self._key)
        if not value:
            self.update({sensor.Attributes.STATE: sensor.States.UNKNOWN, sensor.Attributes.VALUE: ""})
            return
        self.update({sensor.Attributes.STATE: sensor.States.ON, sensor.Attributes.VALUE: value})


def create_sensors(device_config: DeviceConfig, device: EmotivaDevice) -> list[EmotivaSensor]:
    if not device_config.enabled:
        return []
    return [EmotivaSensor(device_config, device, key, label) for key, label in SENSORS]
