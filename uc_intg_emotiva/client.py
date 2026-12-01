"""
Emotiva Device Client Implementation

:copyright: (c) 2025 by Meir Miyara.
:license: MPL-2.0, see LICENSE for more details.
"""

import asyncio
import logging
import socket
from typing import Any, Callable, Dict, List, Optional

from lxml import etree

from uc_intg_emotiva.config import DeviceConfig

_LOG = logging.getLogger(__name__)

_LISTENER_LOCKS: Dict[int, asyncio.Lock] = {}


class _ControlProtocol(asyncio.DatagramProtocol):
    def error_received(self, exc: Exception) -> None:
        _LOG.debug("UDP control error: %s", exc)


class _SharedListener(asyncio.DatagramProtocol):
    """One notification socket per port, shared by every processor using that port."""

    instances: Dict[int, "_SharedListener"] = {}

    def __init__(self, port: int):
        self.port = port
        self.transport: Optional[asyncio.DatagramTransport] = None
        self.clients: List["EmotivaClient"] = []

    @classmethod
    async def attach(cls, port: int, client: "EmotivaClient") -> None:
        loop = asyncio.get_running_loop()
        lock = _LISTENER_LOCKS.setdefault(id(loop), asyncio.Lock())
        async with lock:
            listener = cls.instances.get(port)
            if listener is None or listener.transport is None or listener.transport.is_closing():
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                try:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    sock.bind(("", port))
                    sock.setblocking(False)
                except OSError:
                    sock.close()
                    raise
                listener = cls(port)
                listener.transport, _ = await loop.create_datagram_endpoint(lambda: listener, sock=sock)
                cls.instances[port] = listener
                _LOG.info("Notification listener bound to port %d", port)
            if client not in listener.clients:
                listener.clients.append(client)

    @classmethod
    def detach(cls, port: int, client: "EmotivaClient") -> None:
        listener = cls.instances.get(port)
        if listener is None:
            return
        if client in listener.clients:
            listener.clients.remove(client)
        if not listener.clients:
            cls.instances.pop(port, None)
            if listener.transport is not None:
                listener.transport.close()
            _LOG.info("Notification listener on port %d closed", port)

    def datagram_received(self, data: bytes, addr) -> None:
        targets = self.clients
        if len(targets) > 1:
            matching = [c for c in targets if c.ip_address == addr[0]]
            targets = matching or targets
        for client in list(targets):
            try:
                client.handle_notification(data)
            except Exception as err:  # pylint: disable=broad-exception-caught
                _LOG.debug("Notification handling error: %s", err)

    def error_received(self, exc: Exception) -> None:
        _LOG.debug("Notification listener error: %s", exc)


class EmotivaClient:
    XML_HEADER = '<?xml version="1.0" encoding="utf-8"?>'.encode("utf-8")
    DISCOVER_REQ_PORT = 7000
    DISCOVER_RESP_PORT = 7001

    def __init__(self, device_config: DeviceConfig):
        self._device_config = device_config
        self._ip = device_config.ip_address
        self._control_port = device_config.control_port
        self._notify_port = device_config.notify_port
        self._protocol_version = device_config.protocol_version
        self._name = device_config.name
        self._model = device_config.model
        
        self._control: Optional[asyncio.DatagramTransport] = None
        self._io_lock = asyncio.Lock()
        self._listening = False
        self._notify_callback: Optional[Callable] = None
        self._current_state: Dict[str, Any] = {}
        self.last_rx = 0.0
        self._rx_event = asyncio.Event()
        
        self._volume_max = 11
        self._volume_min = -80
        self._volume_range = self._volume_max - self._volume_min
        self._muted = False
        
        self._modes = self._get_sound_modes_for_model(self._model)
        self._sources = self._get_available_sources()
        self._detected_sources: Dict[str, str] = dict(getattr(device_config, "detected_sources", None) or {})
        self._trim_channels = self._get_trim_channels_for_model(self._model)
        
        self._notify_events = {
            "power", "zone2_power", "source", "mode", "volume",
            "audio_input", "audio_bits", "audio_bitstream",
            "video_input", "video_format", "video_space",
            "center", "subwoofer", "surround", "back", "width", "height"
        }
        
        for i in range(1, 9):
            self._notify_events.add(f"input_{i}")
        
        self._all_events = {
            "power", "source", "dim", "mode", "speaker_preset",
            "center", "subwoofer", "surround", "back", "width", "height", "volume",
            "loudness", "treble", "bass", "zone2_power", "zone2_volume",
            "zone2_input", "tuner_band", "tuner_channel", "tuner_signal",
            "tuner_program", "tuner_RDS", "audio_input", "audio_bitstream",
            "audio_bits", "video_input", "video_format", "video_space"
        }
        
        for i in range(1, 9):
            self._all_events.add(f"input_{i}")
        
        for ev in self._notify_events:
            self._current_state[ev] = None

    def _get_sound_modes_for_model(self, model: str) -> Dict[str, list]:
        stripped_model = model.replace(" ", "").replace("-", "").replace("_", "").upper()[:4]
        
        if stripped_model == "XMC1":
            return {
                "Stereo": ["stereo", "mode_stereo", True],
                "Direct": ["direct", "mode_direct", True],
                "Dolby": ["dolby", "mode_dolby", True],
                "DTS": ["dts", "mode_dts", True],
                "All Stereo": ["all_stereo", "mode_all_stereo", True],
                "Auto": ["auto", "mode_auto", True],
                "Reference Stereo": ["reference_stereo", "mode_ref_stereo", True],
                "Surround": ["surround_mode", "mode_surround", True],
                "PLIIx Music": ["dolby", "mode_dolby", True],
                "PLIIx Movie": ["dolby", "mode_dolby", True],
                "dts Neo:6 Cinema": ["dts", "mode_dts", True],
                "dts Neo:6 Music": ["dts", "mode_dts", True],
            }
        elif stripped_model == "XMC2":
            return {
                "Stereo": ["stereo", "mode_stereo", True],
                "Direct": ["direct", "mode_direct", True],
                "Dolby": ["dolby", "mode_dolby", True],
                "DTS": ["dts", "mode_dts", True],
                "All Stereo": ["all_stereo", "mode_all_stereo", True],
                "Auto": ["auto", "mode_auto", True],
                "Reference Stereo": ["reference_stereo", "mode_ref_stereo", True],
                "Surround": ["surround_mode", "mode_surround", True],
                "Dolby ATMOS": ["dolby", "mode_dolby", True],
                "dts Neural:X": ["dts", "mode_dts", True],
                "Dolby Surround": ["dolby", "mode_dolby", True],
            }
        elif stripped_model in ["RMC1", "RMC1L"]:
            return {
                "Stereo": ["stereo", "mode_stereo", True],
                "Direct": ["direct", "mode_direct", True],
                "Dolby": ["dolby", "mode_dolby", True],
                "DTS": ["dts", "mode_dts", True],
                "All Stereo": ["all_stereo", "mode_all_stereo", True],
                "Auto": ["auto", "mode_auto", True],
                "Reference Stereo": ["reference_stereo", "mode_ref_stereo", True],
                "Surround": ["surround_mode", "mode_surround", True],
                "Dolby Surround": ["dolby", "mode_dolby", True],
                "Dolby ATMOS": ["dolby", "mode_dolby", True],
                "dts Neural:X": ["dts", "mode_dts", True],
            }
        else:
            return {
                "Stereo": ["stereo", "mode_stereo", True],
                "Direct": ["direct", "mode_direct", True],
                "Dolby": ["dolby", "mode_dolby", True],
                "DTS": ["dts", "mode_dts", True],
                "All Stereo": ["all_stereo", "mode_all_stereo", True],
                "Auto": ["auto", "mode_auto", True],
                "Reference Stereo": ["reference_stereo", "mode_ref_stereo", True],
                "Surround": ["surround_mode", "mode_surround", True],
            }

    def _get_available_sources(self) -> Dict[str, str]:
        return {
            "source_1": "Input 1", "source_2": "Input 2", "source_3": "Input 3",
            "source_4": "Input 4", "source_5": "Input 5", "source_6": "Input 6",
            "source_7": "Input 7", "source_8": "Input 8",
            "analog1": "Analog 1", "analog2": "Analog 2", "analog3": "Analog 3",
            "analog4": "Record In", "analog5": "Analog 5", "analog71": "Analog 7.1",
            "ARC": "HDMI ARC",
            "coax1": "Coax 1", "coax2": "Coax 2", "coax3": "Coax 3", "coax4": "AES/EBU",
            "hdmi1": "HDMI 1", "hdmi2": "HDMI 2", "hdmi3": "HDMI 3", "hdmi4": "HDMI 4",
            "hdmi5": "HDMI 5", "hdmi6": "HDMI 6", "hdmi7": "HDMI 7", "hdmi8": "HDMI 8",
            "optical1": "Optical 1", "optical2": "Optical 2", "optical3": "Optical 3", "optical4": "Optical 4",
            "source_tuner": "Tuner", "usb_stream": "USB Stream",
        }

    def _get_trim_channels_for_model(self, model: str) -> Dict[str, str]:
        stripped_model = model.replace(" ", "").replace("-", "").replace("_", "").upper()[:4]
        
        if stripped_model == "XMC1":
            return {
                "center": "Center",
                "subwoofer": "Subwoofer",
                "surround": "Surround",
                "back": "Back"
            }
        elif stripped_model == "XMC2":
            return {
                "center": "Center",
                "subwoofer": "Subwoofer",
                "surround": "Surround",
                "back": "Back",
                "width": "Width",
                "height": "Height"
            }
        elif stripped_model in ["RMC1", "RMC1L"]:
            return {
                "center": "Center",
                "subwoofer": "Subwoofer",
                "surround": "Surround",
                "back": "Back",
                "width": "Width",
                "height": "Height"
            }
        else:
            return {
                "center": "Center",
                "subwoofer": "Subwoofer",
                "surround": "Surround",
                "back": "Back"
            }

    async def request_input_names(self) -> None:
        await self.update_events([f"input_{i}" for i in range(1, 9)] + ["mode"])

    def clear_rx(self) -> None:
        self._rx_event.clear()

    async def wait_for_rx(self, timeout: float) -> bool:
        try:
            await asyncio.wait_for(self._rx_event.wait(), timeout)
            return True
        except asyncio.TimeoutError:
            return False

    async def detect_sources(self, timeout: float = 2.0) -> Dict[str, str]:
        """Open the client, read the input names and return the detected sources."""
        await self.open()
        self.clear_rx()
        await self.subscribe_events()
        await self.request_input_names()
        if await self.wait_for_rx(timeout):
            await asyncio.sleep(0.3)
        return dict(self._detected_sources)

    async def open(self) -> None:
        await self._ensure_control()
        if not self._listening:
            await _SharedListener.attach(self._notify_port, self)
            self._listening = True

    async def _ensure_control(self) -> None:
        async with self._io_lock:
            if self._control is None or self._control.is_closing():
                loop = asyncio.get_running_loop()
                self._control, _ = await loop.create_datagram_endpoint(
                    _ControlProtocol, remote_addr=(self._ip, self._control_port)
                )
                _LOG.debug("UDP control connection established to %s:%d", self._ip, self._control_port)

    async def close(self) -> None:
        if self._listening:
            _SharedListener.detach(self._notify_port, self)
            self._listening = False
        async with self._io_lock:
            if self._control is not None:
                self._control.close()
                self._control = None

    async def _udp_send(self, req) -> bool:
        for attempt in range(2):
            try:
                await self._ensure_control()
                self._control.sendto(req)
                return True
            except (OSError, AttributeError) as err:
                _LOG.debug("UDP send failed (attempt %d): %s", attempt + 1, err)
                async with self._io_lock:
                    if self._control is not None:
                        self._control.close()
                        self._control = None
        _LOG.error("Cannot send UDP request to %s:%d", self._ip, self._control_port)
        return False

    async def subscribe_events(self):
        _LOG.debug("Subscribing to events: %s", self._notify_events)
        msg = self.format_request(
            "emotivaSubscription",
            [(ev, None) for ev in self._notify_events],
            {"protocol": "3.0"} if self._protocol_version == 3.0 else {}
        )
        return await self._udp_send(msg)

    async def unsubscribe_events(self):
        _LOG.debug("Unsubscribing from events: %s", self._all_events)
        msg = self.format_request(
            "emotivaUnsubscribe",
            [(ev, None) for ev in self._all_events],
            {"protocol": "3.0"} if self._protocol_version == 3.0 else {}
        )
        return await self._udp_send(msg)

    async def update_events(self, events):
        msg = self.format_request(
            "emotivaUpdate",
            [(ev, {}) for ev in events],
            {"protocol": "3.0"} if self._protocol_version == 3 else {}
        )
        return await self._udp_send(msg)

    async def send_command(self, command: str, value: str = "0") -> bool:
        msg = self.format_request(
            "emotivaControl",
            [(command, {"value": str(value), "ack": "no"})],
            {"protocol": "3.0"} if self._protocol_version == 3 else {}
        )
        return await self._udp_send(msg)

    async def power_on(self):
        return await self.send_command("power_on")

    async def power_off(self):
        return await self.send_command("power_off")

    async def power_toggle(self):
        if self.power:
            return await self.power_off()
        return await self.power_on()

    async def volume_up(self):
        return await self.send_command("volume", "1")

    async def volume_down(self):
        return await self.send_command("volume", "-1")

    def percent_to_volume(self, percent: float) -> float:
        return (percent / 100.0) * self._volume_range + self._volume_min

    async def set_volume(self, vol: float):
        return await self.send_command("set_volume", str(vol))

    async def mute_toggle(self):
        return await self.send_command("mute")

    async def set_mute(self, enable: bool):
        mute_cmd = "mute_on" if enable else "mute_off"
        return await self.send_command(mute_cmd)

    async def set_source(self, source: str):
        source_key = None
        for key, value in self._sources.items():
            if value == source:
                source_key = key
                break
        
        if source_key:
            return await self.send_command(source_key)
        _LOG.error(f"Source '{source}' not found")
        return False

    async def set_source_by_command(self, source_command: str):
        return await self.send_command(source_command)

    async def set_mode(self, mode: str):
        if mode not in self._modes:
            _LOG.error(f"Mode '{mode}' not found")
            return False
        
        mode_cmd = self._modes[mode][0]
        if not mode_cmd:
            _LOG.error(f"Mode '{mode}' has no command")
            return False

        sent = await self.send_command(mode_cmd)

        if "music" in mode.lower():
            await asyncio.sleep(0.25)
            await self.send_command("music")
        elif "Movie" in mode or "cinema" in mode.lower():
            await asyncio.sleep(0.25)
            await self.send_command("movie")
        return sent

    async def set_mode_by_command(self, mode_command: str):
        return await self.send_command(mode_command)

    async def trim_up(self, channel: str):
        return await self.send_command(channel, "1")

    async def trim_down(self, channel: str):
        return await self.send_command(channel, "-1")

    async def set_trim(self, channel: str, value: float):
        return await self.send_command(f"set_{channel}", str(value))

    async def input_next(self):
        return await self.send_command("input_up")
    
    async def input_previous(self):
        return await self.send_command("input_down")

    def set_notify_callback(self, callback: Callable):
        self._notify_callback = callback

    def handle_notification(self, data: bytes):
        decoded_data = data.decode("utf-8", errors="ignore")
        if "emotivaUnsubscribe" in decoded_data:
            return
        resp = self._parse_response(data)
        self._handle_status(resp)
        self.last_rx = asyncio.get_running_loop().time()
        self._rx_event.set()
        if self._notify_callback:
            self._notify_callback()

    def clear_power(self):
        self._current_state["power"] = None

    def _handle_status(self, resp):
        _LOG.debug("Handling status update")
        for elem in resp:
            if not isinstance(elem.tag, str):
                continue
            if elem.tag == "property":
                elem.tag = elem.get("name")
            
            if elem.tag not in self._current_state and not elem.tag.startswith("mode_"):
                continue
            
            val = (elem.get("value") or "").strip()
            visible = (elem.get("visible") or "").strip()
            
            if elem.tag.startswith("mode_"):
                for mode_name, mode_data in self._modes.items():
                    if mode_data[1] == elem.tag:
                        mode_data[2] = True if visible == "true" else False
                        self._modes[mode_name] = mode_data
            
            if elem.tag.startswith("input_") and visible != "true":
                continue
            
            if elem.tag == "volume":
                if val == "Mute":
                    self._muted = True
                    continue
                self._muted = False
            
            if val:
                self._current_state[elem.tag] = val
                _LOG.debug("State updated: %s = %s", elem.tag, val)
            
            if elem.tag.startswith("input_"):
                num = elem.tag[6:]
                source_key = f"source_{num}"
                self._sources[source_key] = val
                if val and val.strip():
                    self._detected_sources[source_key] = val

    @classmethod
    def _parse_response(cls, data):
        try:
            parser = etree.XMLParser(ns_clean=True, recover=True)
            root = etree.XML(data, parser)
        except etree.ParseError as e:
            _LOG.debug("XML parse error: %s", e)
            return etree.Element("empty")
        if root is None:
            return etree.Element("empty")
        return root

    @classmethod
    def format_request(cls, pkt_type, req, pkt_attrs=None):
        if pkt_attrs is None:
            pkt_attrs = {}
        output = cls.XML_HEADER
        builder = etree.TreeBuilder()
        builder.start(pkt_type, pkt_attrs)
        for cmd, params in req:
            builder.start(cmd, params if params else {})
            builder.end(cmd)
        builder.end(pkt_type)
        pkt = builder.close()
        return output + etree.tostring(pkt)

    @property
    def name(self):
        return self._name

    @property
    def model(self):
        return self._model

    @property
    def ip_address(self):
        return self._ip

    @property
    def power(self):
        return self._current_state.get("power") == "On"

    @property
    def volume(self):
        value = self._current_state.get("volume")
        if value:
            try:
                return float(value.replace(" ", ""))
            except ValueError:
                return None
        return None

    @property
    def volume_level(self):
        volume = self.volume
        if volume is not None:
            return max(0.0, min(1.0, (volume - self._volume_min) / self._volume_range))
        return None

    @property
    def mute(self):
        return self._muted

    @property
    def source(self):
        return self._current_state.get("source")

    @property
    def sources(self):
        return tuple(self._sources.values())

    @property
    def detected_sources(self):
        return self._detected_sources

    @property
    def mode(self):
        return self._current_state.get("mode", "")

    @property
    def available_modes(self):
        return tuple(mode for mode, data in self._modes.items() if data[2])

    @property
    def all_modes(self):
        return tuple(self._modes.keys())

    @property
    def detected_modes(self):
        return [mode for mode, data in self._modes.items() if data[2]]

    @property
    def trim_channels(self):
        return self._trim_channels

    @property
    def current_state(self):
        return self._current_state
