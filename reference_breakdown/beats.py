"""Find music beats and measure how closely cuts land on them."""

from __future__ import annotations

import numpy as np

from .media import AUDIO_RATE

TOLERANCE = 0.07  # seconds; the usual allowance when scoring beat trackers
HOP = 256
MIN_CLARITY = 0.3
FAST_TEMPO = 150  # bpm; above this the tracker is often counting half-beats
ONSET_LAG = 0.02  # seconds the tracker runs late, measured on clips with known beats


def find_beats(audio: np.ndarray | None) -> tuple[list[float], float | None]:
    """Beat times, and how regular the pulse is from 0 to 1.

    A beat tracker returns beats for anything, speech included. The clarity value shows
    whether there was a steady pulse to find, and below MIN_CLARITY no beats are returned.
    """
    if audio is None or len(audio) < 4 * AUDIO_RATE or float(np.abs(audio).max()) < 1e-3:
        return [], None
    import librosa  # slow to import, and not needed for silent clips

    onset = librosa.onset.onset_strength(y=audio, sr=AUDIO_RATE, hop_length=HOP)
    tempo, beats = librosa.beat.beat_track(
        onset_envelope=onset, sr=AUDIO_RATE, hop_length=HOP, trim=True)
    clarity = _clarity(onset, float(np.atleast_1d(tempo)[0]))
    beats = _drop_half_beats(beats, audio)
    if clarity < MIN_CLARITY:
        return [], clarity
    times = librosa.frames_to_time(beats, sr=AUDIO_RATE, hop_length=HOP) - ONSET_LAG
    return [float(t) for t in times if t >= 0], clarity


def _drop_half_beats(beats: np.ndarray, audio: np.ndarray) -> np.ndarray:
    """Undo double-time tracking, where every other beat found is only a quiet hat."""
    if len(beats) < 4 or 60 * AUDIO_RATE / HOP / np.median(np.diff(beats)) < FAST_TEMPO:
        return beats
    # Loudness, because onset strength is on a log scale and rates a hat close to a drum.
    window = int(0.08 * AUDIO_RATE)
    loudness = np.array([np.square(audio[beat * HOP:beat * HOP + window]).sum() for beat in beats])
    even, odd = float(np.median(loudness[::2])), float(np.median(loudness[1::2]))
    if min(even, odd) > 0.5 * max(even, odd):
        return beats
    return beats[::2] if even > odd else beats[1::2]


def _clarity(onset: np.ndarray, tempo: float) -> float:
    """How well the onsets repeat one beat later: 0 is not at all, 1 is perfectly."""
    if tempo <= 0:
        return 0.0
    centred = onset - onset.mean()
    lag = 60.0 / tempo * AUDIO_RATE / HOP
    lags = range(max(1, int(lag * 0.96)), int(lag * 1.04) + 2)
    scores = []
    for step in lags:
        a, b = centred[:-step], centred[step:]
        scale = float(np.sqrt((a**2).sum() * (b**2).sum()))
        scores.append(float((a * b).sum()) / scale if scale else 0.0)
    return max(0.0, min(1.0, max(scores)))


def sync(cuts: list[float], beats: list[float]) -> dict[str, float] | None:
    """Compare cuts with beats, or None when there is nothing to compare.

    `expected_by_chance` is the share that would land on a beat if the cuts ignored the
    music. At 120 bpm that is already 28%, so the raw share means little without it.
    """
    if not cuts or len(beats) < 2:
        return None
    offsets = np.abs(np.asarray(cuts)[:, None] - np.asarray(beats)[None, :]).min(axis=1)
    interval = float(np.median(np.diff(beats)))
    return {
        "median_offset_ms": round(float(np.median(offsets)) * 1000),
        "on_beat_share": round(float((offsets <= TOLERANCE).mean()), 3),
        "expected_by_chance": round(min(1.0, 2 * TOLERANCE / interval), 3),
    }
