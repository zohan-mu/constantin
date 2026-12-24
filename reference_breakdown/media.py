"""Everything that talks to ffmpeg."""

from __future__ import annotations

import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

FRAME_SIZE = 64
AUDIO_RATE = 22050


class MediaError(Exception):
    """A file could not be read as video."""


@dataclass
class Frames:
    """Small RGB copies of every frame, with the time each one is shown.

    Times are on the file's own clock, which the audio shares.
    """

    images: np.ndarray  # (n, FRAME_SIZE, FRAME_SIZE, 3), uint8
    times: np.ndarray  # (n,), seconds

    @property
    def start(self) -> float:
        return float(self.times[0])

    @property
    def end(self) -> float:
        """When the last frame stops being shown."""
        if len(self.times) < 2:
            return self.start
        return float(self.times[-1] + np.median(np.diff(self.times)))

    @property
    def duration(self) -> float:
        return self.end - self.start


def _error_line(stderr: str) -> str:
    lines = [line for line in stderr.splitlines() if line.strip()]
    return lines[-1] if lines else "ffmpeg gave no reason"


def read_frames(path: Path) -> Frames:
    """Decode every frame once, keeping real timestamps.

    Downloaded clips often have a variable frame rate, so a frame's time can't be
    worked out from its number.
    """
    size = FRAME_SIZE
    # A file rather than a pipe: ffmpeg writes both outputs at once, and reading
    # one to the end while the other fills up would deadlock.
    with tempfile.TemporaryFile("w+", errors="replace") as log:
        result = subprocess.run(
            ["ffmpeg", "-nostdin", "-hide_banner", "-i", str(path), "-map", "0:V:0",
             "-vf", f"scale={size}:{size}:flags=area,format=rgb24,showinfo=checksum=0",
             "-fps_mode", "passthrough", "-f", "rawvideo", "-"],
            stdout=subprocess.PIPE, stderr=log,
        )
        log.seek(0)
        stderr = log.read()
    times = np.array([float(t) for t in re.findall(r"\bn: *\d+ .*?pts_time:(-?[\d.]+)", stderr)])
    images = np.frombuffer(result.stdout, np.uint8)
    count = images.size // (size * size * 3)
    if result.returncode != 0 or count == 0:
        raise MediaError(f"{path.name}: no readable video ({_error_line(stderr)})")
    if count != len(times):
        raise MediaError(f"{path.name}: got {count} frames but {len(times)} timestamps")
    return Frames(images.reshape(count, size, size, 3), times)


def read_audio(path: Path) -> np.ndarray | None:
    """Mono audio on the same clock as the frames, or None if there is no audio track."""
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
         "-of", "csv=p=0", str(path)],
        capture_output=True, text=True,
    )
    if not probe.stdout.strip():
        return None
    result = subprocess.run(
        # first_pts=0 pads a late audio track so sample 0 is time 0.
        ["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-map", "0:a:0", "-ac", "1",
         "-af", f"aresample={AUDIO_RATE}:async=1:first_pts=0", "-f", "f32le", "-"],
        capture_output=True,
    )
    if result.returncode != 0:
        raise MediaError(f"{path.name}: {_error_line(result.stderr.decode(errors='replace'))}")
    return np.frombuffer(result.stdout, np.float32)


def save_still(path: Path, time: float, target: Path, width: int = 360) -> None:
    """Save the first frame shown at or after `time`."""
    result = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{max(time, 0):.4f}", "-i", str(path),
         "-map", "0:V:0", "-frames:v", "1", "-vf", f"scale={width}:-2", "-q:v", "4", str(target)],
        capture_output=True, text=True,
    )
    if result.returncode != 0 or not target.exists():
        raise MediaError(f"{path.name}: no still at {time:.2f}s ({_error_line(result.stderr)})")
