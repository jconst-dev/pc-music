"""Playback controller for the dashboard; state is read back from the engines.

``pause``/``resume`` reuse the sequencer, which freezes the scheduler beat
clock and releases held notes. ``stop`` pauses and sends all-notes-off; it
does not shut the application down. The reported state comes from the
scheduler snapshot and the audio pipeline, never from the requested action.
"""

from __future__ import annotations

import threading
from typing import Any

ACTIONS = ("play", "pause", "resume", "stop")


class PlaybackController:
    def __init__(self, audio: Any) -> None:
        self.audio = audio
        self.sequencer: Any | None = None
        self._lock = threading.Lock()
        self._stopped = False
        self.last_action: str | None = None

    def attach(self, sequencer: Any) -> None:
        self.sequencer = sequencer

    def apply(self, action: str) -> dict[str, Any]:
        if action not in ACTIONS:
            raise ValueError("Ação deve ser play, pause, resume ou stop.")
        with self._lock:
            sequencer = self.sequencer
            if sequencer is None:
                raise RuntimeError("O sequenciador ainda não foi iniciado.")
            if action in {"pause", "stop"}:
                sequencer.pause()
                if action == "stop":
                    all_off = getattr(self.audio, "all_notes_off", None)
                    if callable(all_off):
                        all_off()
                self._stopped = action == "stop"
            else:
                sequencer.resume()
                self._stopped = False
            self.last_action = action
        return self.state()

    def state(self) -> dict[str, Any]:
        sequencer = self.sequencer
        audio_state = None
        diagnostics = getattr(self.audio, "get_diagnostics", None)
        if callable(diagnostics):
            try:
                audio_state = diagnostics().state
            except Exception:
                audio_state = "error"
        if sequencer is None:
            return {
                "state": "initializing",
                "audio_state": audio_state,
                "last_action": self.last_action,
            }
        scheduler = getattr(sequencer, "scheduler", None)
        paused = bool(scheduler is not None and scheduler.snapshot().paused)
        if audio_state == "failed":
            state = "error"
        elif paused and self._stopped:
            state = "stopped"
        elif paused:
            state = "paused"
        else:
            state = "playing"
        return {
            "state": state,
            "scheduler_paused": paused,
            "audio_state": audio_state,
            "audio_available": audio_state not in {None, "disabled", "failed"},
            "last_action": self.last_action,
        }
