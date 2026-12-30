"""Find hard cuts.

Each frame is compared with the one before it. A cut is a change that is large, spread
across the picture, and much bigger than the changes just before and just after it. That
last part is what separates a cut from a fast pan, where every frame changes a lot.

Dissolves, fades and wipes change the picture gradually and are not counted.
"""

from __future__ import annotations

import numpy as np

from .media import Frames

GRID = 8  # the frame is compared in GRID x GRID blocks
MIN_CHANGE = 4.0  # smallest change that can be a cut, on a 0-255 scale
RATIO = 2.0  # a cut must be this many times bigger than nearby movement
NEIGHBOURS = 6  # frames looked at on each side to judge nearby movement
MIN_SHOT = 0.1  # seconds; closer changes count as one cut
MAX_FLASH = 0.15  # seconds; longer than this is a shot, not a flash
CAPTION_SHARE = 0.25  # share of blocks ignored because a caption may fill them
STILL_BLOCK = 4.0  # a block that never changes more than this is a static border
DUPLICATE = 0.2  # a change this small means the frame was repeated


def _block_change(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Mean change per block between two stacks of frames: (n, GRID * GRID)."""
    diff = np.abs(a.astype(np.int16) - b.astype(np.int16)).mean(axis=3)
    n, height, width = diff.shape
    blocks = diff.reshape(n, GRID, height // GRID, GRID, width // GRID)
    return blocks.mean(axis=(2, 4)).reshape(n, GRID * GRID)


def _active_blocks(changes: np.ndarray) -> np.ndarray:
    """Leave out static borders, such as black bars around a landscape clip."""
    active = changes.max(axis=0) > STILL_BLOCK
    # When little of the frame ever changes it is a still with captions, not bars.
    if active.mean() < 0.3:
        return np.ones_like(active)
    return active


def _spread_change(changes: np.ndarray) -> np.ndarray:
    """Average change per frame after dropping the blocks that changed most.

    A caption popping on changes a few blocks a lot. A cut changes most of them.
    """
    keep = max(1, round(changes.shape[1] * (1 - CAPTION_SHARE)))
    return np.sort(changes, axis=1)[:, :keep].mean(axis=1)


def _movement(change: np.ndarray, index: int) -> float:
    """Typical change near a frame, taking the busier side."""
    sides = (change[max(0, index - NEIGHBOURS):index], change[index + 1:index + 1 + NEIGHBOURS])
    # Repeated frames (24 fps in a 60 fps file) would make real movement look like nothing.
    moving = [side[side > DUPLICATE] for side in sides]
    return max((float(np.median(side)) for side in moving if side.size), default=0.0)


def find_cuts(frames: Frames) -> list[float]:
    """Times, on the file's clock, of the first frame of each new shot."""
    images, times = frames.images, frames.times
    if len(images) < 2:
        return []
    changes = np.concatenate([
        _block_change(images[i + 1:i + 257], images[i:i + 257][:len(images[i + 1:i + 257])])
        for i in range(0, len(images) - 1, 256)
    ])
    active = _active_blocks(changes)
    # change[i] is the change on arriving at frame i.
    change = np.concatenate([[0.0], _spread_change(changes[:, active])])

    def difference(a: int, b: int) -> float:
        blocks = _block_change(images[a:a + 1], images[b:b + 1])[:, active]
        return float(_spread_change(blocks)[0])

    cuts: list[int] = []
    skip_until = -np.inf
    for i in np.flatnonzero(change >= MIN_CHANGE).tolist():
        if times[i] < skip_until or change[i] < RATIO * _movement(change, i):
            continue
        # A flash comes straight back to the picture that was there before it.
        back = next((j for j in range(i + 1, len(images))
                     if times[j] - times[i] > MAX_FLASH or difference(i - 1, j) < change[i] / 3),
                    None)
        if back is not None and times[back] - times[i] <= MAX_FLASH:
            skip_until = times[back] + 1e-6
            continue
        if cuts and times[i] - times[cuts[-1]] < MIN_SHOT:
            continue
        cuts.append(i)
    return [float(times[i]) for i in cuts]
