from __future__ import annotations

import logging

# decky-loader injects the plugin runtime helper module. Newer releases name it
# `decky`; some older installs still expose it as `decky_plugin`. Support both
# so the plugin doesn't hard-fail on an older loader version.
try:
    import decky
except ImportError:  # pragma: no cover - depends on loader version
    import decky_plugin as decky  # type: ignore

from backend.audio_pipeline import AudioPipeline
from backend.control_server import ControlServer
from backend.mdns import MDNSResponder, DECK_NAME as MDNS_DECK_NAME
from backend.pairing import PairingManager
from backend.settings import SettingsStore

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("audiobeam")

SERVICE_TYPE = "_audiobeam._tcp.local."


class Plugin:
    async def _main(self) -> None:
        self.settings = SettingsStore(decky.DECKY_PLUGIN_SETTINGS_DIR)
        self.pairing = PairingManager()
        self.audio = AudioPipeline()
        self.audio.set_local_playback(bool(self.settings.get("local_playback")))
        control_port = int(self.settings.get("control_port"))
        self.control = ControlServer(self.pairing, self.audio, port=control_port)
        self.mdns = MDNSResponder(
            service_type=SERVICE_TYPE,
            instance_label=f"AudioBeam-{MDNS_DECK_NAME}",
            port=control_port,
            txt={"v": "1"},
        )
        self._enabled = False
        logger.info("AudioBeam plugin loaded")

    async def _unload(self) -> None:
        await self.disable_streaming()
        logger.info("AudioBeam plugin unloaded")

    async def _uninstall(self) -> None:
        pass

    async def enable_streaming(self) -> dict:
        if not self._enabled:
            self.pairing.new_pin()
            self.control.start()
            self.mdns.start()
            self._enabled = True
        return await self.get_status()

    async def disable_streaming(self) -> dict:
        if self._enabled:
            self.audio.stop()
            self.mdns.stop()
            self.control.stop()
            self.pairing.revoke_all()
            self._enabled = False
        return await self.get_status()

    async def get_status(self) -> dict:
        return {
            "enabled": self._enabled,
            "pin": self.pairing.current_pin if self._enabled else None,
            "streaming": self.audio.is_streaming(),
            "client_name": self.audio.client_name,
            "control_port": self.control.port,
            "local_playback": bool(self.settings.get("local_playback")),
        }

    async def regenerate_pin(self) -> dict:
        if self._enabled:
            self.pairing.new_pin()
        return await self.get_status()

    async def set_local_playback(self, enabled: bool) -> dict:
        self.settings.set("local_playback", bool(enabled))
        self.audio.set_local_playback(bool(enabled))
        return await self.get_status()
