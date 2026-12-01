"""Emotiva integration driver."""

from ucapi_framework import BaseIntegrationDriver

from uc_intg_emotiva.config import DeviceConfig
from uc_intg_emotiva.device import EmotivaDevice
from uc_intg_emotiva.media_player import create_media_player
from uc_intg_emotiva.remote import create_remote
from uc_intg_emotiva.sensor import create_sensors

_LEGACY_PREFIXES = (("mp_", "media_player"), ("remote_", "remote"))


class EmotivaDriver(BaseIntegrationDriver[EmotivaDevice, DeviceConfig]):
    def __init__(self) -> None:
        super().__init__(
            device_class=EmotivaDevice,
            entity_classes=[create_media_player, create_remote, create_sensors],
            driver_id="emotiva",
            require_connection_before_registry=False,
        )

    def entity_type_from_entity_id(self, entity_id: str) -> str | None:
        for prefix, entity_type in _LEGACY_PREFIXES:
            if entity_id.startswith(prefix):
                return entity_type
        return super().entity_type_from_entity_id(entity_id)

    def device_from_entity_id(self, entity_id: str) -> str | None:
        for prefix, _ in _LEGACY_PREFIXES:
            if entity_id.startswith(prefix):
                return entity_id[len(prefix):]
        return super().device_from_entity_id(entity_id)
