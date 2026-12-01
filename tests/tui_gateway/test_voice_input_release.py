"""The Windows gateway releases input on voice-mode teardown (#161255)."""

import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tui_gateway import server


@pytest.mark.platforms("windows")
@pytest.mark.parametrize("capture", ["recording", "idle", "opening"])
def test_voice_toggle_off_closes_the_windows_microphone(monkeypatch, capture):
    from hermes_cli import voice
    from speech.voice import mode

    streams = []
    opening = threading.Event()
    allow_open = threading.Event()

    def wait_for_voice_off():
        opening.set()
        assert allow_open.wait(5)

    def open_microphone(**kwargs):
        stream = Mock()
        if capture == "opening" and not streams:
            stream.start.side_effect = wait_for_voice_off
        streams.append(stream)
        return stream

    audio = SimpleNamespace(
        InputStream=open_microphone,
        query_devices=lambda *a, **kw: {"default_samplerate": 16000},
    )
    monkeypatch.setattr(mode, "_import_audio", lambda: (audio, None))
    monkeypatch.setattr(mode.AudioRecorder, "_open_live_session", lambda *_: None)
    monkeypatch.setattr(voice, "_play_beep", lambda **_: None)
    monkeypatch.setattr(voice, "_continuous_recorder", None)
    monkeypatch.setattr(voice, "_continuous_active", False)
    monkeypatch.setattr(voice, "_continuous_stopping", False)
    monkeypatch.setattr(voice, "_continuous_no_speech_count", 0)
    monkeypatch.setattr(voice, "_continuous_callbacks", voice._NO_CALLBACKS)
    monkeypatch.setattr(server, "_load_cfg", dict)
    monkeypatch.setattr(server, "_tts_stream_stop", lambda **_: None)
    monkeypatch.setattr(server, "_tts_lease_async", lambda *_: None)
    monkeypatch.setenv("HERMES_VOICE", "0")
    monkeypatch.setenv("HERMES_VOICE_TTS", "0")

    def rpc(method, action):
        return server.handle_request({"id": method, "method": method, "params": {"action": action}})["result"]

    assert rpc("voice.toggle", "on")["enabled"] is True
    if capture == "opening":
        with ThreadPoolExecutor(max_workers=1) as worker:
            start = worker.submit(rpc, "voice.record", "start")
            try:
                assert opening.wait(5)
                assert rpc("voice.toggle", "off")["enabled"] is False
            finally:
                allow_open.set()
            assert start.result(timeout=5)["status"] == "busy"
    else:
        assert rpc("voice.record", "start")["status"] == "recording"
        if capture == "idle":
            voice._continuous_on_silence()
            assert voice.is_continuous_active() is False
            streams[0].close.assert_not_called()
        assert rpc("voice.toggle", "off")["enabled"] is False

    streams[0].close.assert_called_once()
    assert rpc("voice.toggle", "on")["enabled"] is True
    assert rpc("voice.record", "start")["status"] == "recording"
    assert len(streams) == 2
    rpc("voice.toggle", "off")
    streams[1].close.assert_called_once()
