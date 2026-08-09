from __future__ import annotations

import logging
import os
import subprocess

logger = logging.getLogger("audiobeam.audio_pipeline")

SAMPLE_RATE = 48000
CHANNELS = 2
SINK_NAME = "AudioBeamSink"
COMBINE_SINK_NAME = "AudioBeamCombined"


class AudioPipelineError(RuntimeError):
    pass


class AudioPipeline:
    """Owns the pactl module chain that mirrors system audio to an RTP destination.

    Chain: module-null-sink (capture point) -[monitor]-> module-rtp-send (network),
    optionally fanned out locally via module-combine-sink so Deck speakers keep
    playing too. Only the pulse-compatibility modules are used here - the native
    libpipewire-module-rtp-sink is known to reject a null-sink's float32 monitor.
    """

    def __init__(self, runtime_dir: str | None = None):
        # AudioBeam's plugin.json has no "root" flag, so decky-loader runs this
        # process as the Deck user (not root) - os.getuid() is therefore
        # already the right uid to find that user's PipeWire session socket
        # under, without hardcoding SteamOS's usual uid 1000 for "deck".
        self._runtime_dir = runtime_dir or f"/run/user/{os.getuid()}"
        self._loaded_module_ids: list[str] = []
        self._previous_default_sink: str | None = None
        self._local_playback = True
        self.client_name: str | None = None

    def set_local_playback(self, enabled: bool) -> None:
        self._local_playback = enabled

    def is_streaming(self) -> bool:
        return bool(self._loaded_module_ids)

    def _env(self) -> dict[str, str]:
        env = os.environ.copy()
        env["XDG_RUNTIME_DIR"] = self._runtime_dir
        return env

    def _pactl(self, *args: str) -> str:
        try:
            result = subprocess.run(
                ["pactl", *args],
                capture_output=True,
                text=True,
                env=self._env(),
                timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise AudioPipelineError(f"failed to run pactl {' '.join(args)}: {exc}") from exc
        if result.returncode != 0:
            raise AudioPipelineError(
                f"pactl {' '.join(args)} failed: {result.stderr.strip() or result.stdout.strip()}"
            )
        return result.stdout.strip()

    def _load_module(self, name: str, *args: str) -> str:
        output = self._pactl("load-module", name, *args)
        module_id = output.splitlines()[-1].strip() if output else ""
        if not module_id.isdigit():
            raise AudioPipelineError(f"unexpected pactl output loading {name}: {output!r}")
        self._loaded_module_ids.append(module_id)
        return module_id

    def _unload_all(self) -> None:
        for module_id in reversed(self._loaded_module_ids):
            try:
                self._pactl("unload-module", module_id)
            except AudioPipelineError as exc:
                logger.warning("failed to unload module %s: %s", module_id, exc)
        self._loaded_module_ids.clear()

    def start(self, receiver_ip: str, receiver_port: int, client_name: str) -> dict:
        if self.is_streaming():
            self.stop()

        try:
            self._previous_default_sink = self._pactl("get-default-sink")

            self._load_module(
                "module-null-sink",
                f"sink_name={SINK_NAME}",
                f"sink_properties=device.description={SINK_NAME}",
                f"rate={SAMPLE_RATE}",
                f"channels={CHANNELS}",
            )

            target_sink = SINK_NAME
            if self._local_playback and self._previous_default_sink:
                self._load_module(
                    "module-combine-sink",
                    f"sink_name={COMBINE_SINK_NAME}",
                    f"slaves={self._previous_default_sink},{SINK_NAME}",
                )
                target_sink = COMBINE_SINK_NAME
                self._pactl("set-default-sink", COMBINE_SINK_NAME)
            else:
                self._pactl("set-default-sink", SINK_NAME)

            self._load_module(
                "module-rtp-send",
                f"source={SINK_NAME}.monitor",
                f"destination_ip={receiver_ip}",
                f"port={receiver_port}",
                "format=s16be",
                f"rate={SAMPLE_RATE}",
                f"channels={CHANNELS}",
            )
        except AudioPipelineError:
            self._unload_all()
            raise

        self.client_name = client_name
        return {
            "sample_rate": SAMPLE_RATE,
            "channels": CHANNELS,
            "encoding": "pcm_s16be",
            "sink": target_sink,
        }

    def stop(self) -> None:
        if not self.is_streaming():
            return
        self._unload_all()
        if self._previous_default_sink:
            try:
                self._pactl("set-default-sink", self._previous_default_sink)
            except AudioPipelineError as exc:
                logger.warning("failed to restore default sink %s: %s", self._previous_default_sink, exc)
        self._previous_default_sink = None
        self.client_name = None
