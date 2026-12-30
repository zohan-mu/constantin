"""Generate clips whose cuts and beats are known, for the tests and the sample output."""

from __future__ import annotations

import subprocess
import tempfile
import wave
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .media import AUDIO_RATE

WIDTH, HEIGHT = 180, 320


@dataclass
class Clip:
    duration: float
    cuts: list[float]
    fps: int = 30
    bpm: float | None = None  # None means no music
    first_beat: float = 0.2
    movement: float = 20.0  # how fast each shot drifts, in pixels per second
    captions: list[tuple[float, float, str]] = field(default_factory=list)  # start, end, text
    flash_at: float | None = None
    fade_out: float = 0.0  # seconds
    letterbox: bool = False
    seed: int = 1

    @property
    def beats(self) -> list[float]:
        if self.bpm is None:
            return []
        return list(np.arange(self.first_beat, self.duration, 60 / self.bpm))


def _scene(rng: np.random.Generator) -> np.ndarray:
    """A soft random picture, larger than the frame so that the shot can move across it."""
    coarse = rng.integers(20, 236, (14, 10, 3)).astype(float)
    rows = np.linspace(0, 12.99, HEIGHT * 2)
    cols = np.linspace(0, 8.99, WIDTH * 2)
    r, c = rows.astype(int), cols.astype(int)
    fr, fc = (rows - r)[:, None, None], (cols - c)[None, :, None]
    top = coarse[r][:, c] * (1 - fc) + coarse[r][:, c + 1] * fc
    bottom = coarse[r + 1][:, c] * (1 - fc) + coarse[r + 1][:, c + 1] * fc
    return (top * (1 - fr) + bottom * fr).astype(np.uint8)


def _frames(clip: Clip) -> np.ndarray:
    rng = np.random.default_rng(clip.seed)
    count = round(clip.duration * clip.fps)
    times = np.arange(count) / clip.fps
    # A tiny margin keeps a cut at exactly 2.0 s on frame 60 despite rounding.
    shots = np.searchsorted(np.asarray(clip.cuts) - 1e-6, times, side="right")
    scenes = [_scene(rng) for _ in range(len(clip.cuts) + 1)]
    starts = [0.0, *clip.cuts]
    frames = np.empty((count, HEIGHT, WIDTH, 3), np.uint8)
    for i, (time, shot) in enumerate(zip(times, shots)):
        travel = int((time - starts[shot]) * clip.movement)
        # Pan there and back: jumping to the start again would be an extra cut.
        x = WIDTH - abs(travel % (2 * WIDTH) - WIDTH)
        y = x // 2
        frames[i] = scenes[shot][y:y + HEIGHT, x:x + WIDTH]
        if clip.flash_at is not None and 0 <= time - clip.flash_at + 1e-6 < 2 / clip.fps:
            frames[i] = 255
        if clip.fade_out:
            level = min(1.0, max(0.0, (clip.duration - time) / clip.fade_out))
            frames[i] = (frames[i] * level).astype(np.uint8)
    if clip.letterbox:
        band = (HEIGHT - WIDTH * 9 // 16) // 2
        frames[:, :band] = 0
        frames[:, -band:] = 0
    return frames


def music(clip: Clip, bpm: float) -> np.ndarray:
    """A drum on each beat, a quieter hat between beats, and a held chord."""
    rng = np.random.default_rng(clip.seed)
    t = np.arange(round(clip.duration * AUDIO_RATE)) / AUDIO_RATE
    audio = 0.05 * np.sin(2 * np.pi * np.outer((220.0, 277.2, 329.6), t)).sum(axis=0)
    drum_t = np.arange(int(0.15 * AUDIO_RATE)) / AUDIO_RATE
    drum = 0.7 * np.sin(2 * np.pi * 70 * drum_t) * np.exp(-drum_t * 25)
    drum += 0.2 * rng.standard_normal(len(drum_t)) * np.exp(-drum_t * 120)
    hat = 0.08 * rng.standard_normal(len(drum_t)) * np.exp(-drum_t * 90)
    half = 30 / bpm
    for beat in clip.beats:
        for start, sound in ((beat, drum), (beat + half, hat)):
            at = int(start * AUDIO_RATE)
            piece = audio[at:at + len(sound)]
            piece += sound[:len(piece)]
    return audio


def write_clip(clip: Clip, path: Path, extra: list[str] | None = None) -> Path:
    """Render the clip. `extra` adds ffmpeg output options, such as a different frame rate."""
    filters = [
        f"drawtext=font=DejaVu Sans:text='{text}':fontsize=22:fontcolor=white:borderw=2"
        f":x=(w-tw)/2:y=h*0.72:enable='gte(t,{start})*lt(t,{end})'"
        for start, end, text in clip.captions
    ] or ["null"]
    with tempfile.TemporaryDirectory() as folder:
        sound: list[str] = []
        if clip.bpm is not None:
            wav = Path(folder) / "music.wav"
            with wave.open(str(wav), "wb") as out:
                out.setnchannels(1)
                out.setsampwidth(2)
                out.setframerate(AUDIO_RATE)
                out.writeframes((np.clip(music(clip, clip.bpm), -1, 1) * 32767).astype("<i2").tobytes())
            sound = ["-i", str(wav)]
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo",
             "-pix_fmt", "rgb24", "-s", f"{WIDTH}x{HEIGHT}", "-r", str(clip.fps), "-i", "-",
             *sound, "-vf", ",".join(filters), "-c:v", "libx264", "-preset", "veryfast",
             "-crf", "24", "-pix_fmt", "yuv420p", *(extra or []), str(path)],
            input=_frames(clip).tobytes(), check=True,
        )
    return path
