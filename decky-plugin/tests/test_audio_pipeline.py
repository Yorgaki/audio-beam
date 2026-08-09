from types import SimpleNamespace

import pytest

from backend import audio_pipeline as audio_pipeline_module
from backend.audio_pipeline import AudioPipeline, AudioPipelineError


class FakePactl:
    """Records every `pactl` invocation and answers with scripted results."""

    def __init__(self, responses: dict[tuple, str], failing: set[tuple] = frozenset()):
        self.calls: list[list[str]] = []
        self._responses = responses
        self._failing = failing

    def __call__(self, cmd, capture_output, text, env, timeout):
        args = cmd[1:]  # drop "pactl"
        self.calls.append(args)
        key = (args[0], args[1] if len(args) > 1 else None)
        if key in self._failing:
            return SimpleNamespace(returncode=1, stdout="", stderr=f"simulated failure for {key}")
        stdout = self._responses.get(key, "")
        return SimpleNamespace(returncode=0, stdout=stdout, stderr="")


@pytest.fixture
def fake_pactl(monkeypatch):
    fake = FakePactl(
        responses={
            ("get-default-sink", None): "alsa_output.builtin",
            ("load-module", "module-null-sink"): "50",
            ("load-module", "module-combine-sink"): "51",
            ("load-module", "module-rtp-send"): "52",
        }
    )
    monkeypatch.setattr(audio_pipeline_module.subprocess, "run", fake)
    return fake


def test_start_returns_stream_format_and_uses_combine_sink_by_default(fake_pactl):
    pipeline = AudioPipeline()

    result = pipeline.start("192.168.1.50", 6000, "George's Mac")

    assert result == {
        "sample_rate": 48000,
        "channels": 2,
        "encoding": "pcm_s16be",
        "sink": "AudioBeamCombined",
    }
    assert pipeline.is_streaming()
    assert pipeline.client_name == "George's Mac"


def test_start_sends_correct_rtp_send_arguments(fake_pactl):
    pipeline = AudioPipeline()
    pipeline.start("192.168.1.50", 6000, "Mac")

    rtp_call = next(c for c in fake_pactl.calls if c[:2] == ["load-module", "module-rtp-send"])
    assert "source=AudioBeamSink.monitor" in rtp_call
    assert "destination_ip=192.168.1.50" in rtp_call
    assert "port=6000" in rtp_call
    assert "format=s16be" in rtp_call
    # module-rtp-send takes destination_ip=, not destination= (a common mistake)
    assert not any(a.startswith("destination=") for a in rtp_call)


def test_local_playback_disabled_skips_combine_sink(fake_pactl):
    pipeline = AudioPipeline()
    pipeline.set_local_playback(False)

    result = pipeline.start("192.168.1.50", 6000, "Mac")

    assert result["sink"] == "AudioBeamSink"
    assert not any(c[:2] == ["load-module", "module-combine-sink"] for c in fake_pactl.calls)
    assert ["set-default-sink", "AudioBeamSink"] in fake_pactl.calls


def test_stop_unloads_modules_in_reverse_order_and_restores_default_sink(fake_pactl):
    pipeline = AudioPipeline()
    pipeline.start("192.168.1.50", 6000, "Mac")
    fake_pactl.calls.clear()

    pipeline.stop()

    unload_calls = [c for c in fake_pactl.calls if c[0] == "unload-module"]
    assert unload_calls == [["unload-module", "52"], ["unload-module", "51"], ["unload-module", "50"]]
    assert ["set-default-sink", "alsa_output.builtin"] in fake_pactl.calls
    assert not pipeline.is_streaming()
    assert pipeline.client_name is None


def test_failed_step_rolls_back_previously_loaded_modules(monkeypatch):
    fake = FakePactl(
        responses={
            ("get-default-sink", None): "alsa_output.builtin",
            ("load-module", "module-null-sink"): "50",
            ("load-module", "module-combine-sink"): "51",
        },
        failing={("load-module", "module-rtp-send")},
    )
    monkeypatch.setattr(audio_pipeline_module.subprocess, "run", fake)
    pipeline = AudioPipeline()

    with pytest.raises(AudioPipelineError):
        pipeline.start("192.168.1.50", 6000, "Mac")

    assert not pipeline.is_streaming()
    unload_calls = [c for c in fake.calls if c[0] == "unload-module"]
    assert unload_calls == [["unload-module", "51"], ["unload-module", "50"]]


def test_start_stops_existing_stream_first(fake_pactl):
    pipeline = AudioPipeline()
    pipeline.start("192.168.1.50", 6000, "Mac")
    fake_pactl.calls.clear()

    pipeline.start("192.168.1.99", 7000, "Other Mac")

    unload_calls = [c for c in fake_pactl.calls if c[0] == "unload-module"]
    assert len(unload_calls) == 3  # all 3 previous modules torn down before the new stream starts
    assert pipeline.client_name == "Other Mac"
