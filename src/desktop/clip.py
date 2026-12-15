"""Keep a bounded, chronological sequence of foreground client frames in RAM."""

from collections import deque

import numpy as np


class RecentFrames:
    """Capture owns each array. Neither this queue nor its readers edit the frames."""

    interval_ms = 125
    max_seconds = 1.0
    max_bytes = 48 * 1024 * 1024

    def __init__(self):
        self.frames = deque(maxlen=8)

    def clear(self):
        self.frames.clear()

    def recent(self, stamp):
        if self.frames and stamp < self.frames[-1][0]:
            self.clear()
        while self.frames and stamp - self.frames[0][0] >= self.max_seconds:
            self.frames.popleft()
        return tuple(image for t, image in reversed(self.frames) if t < stamp)

    def due(self, stamp):
        self.recent(stamp)
        return not self.frames or stamp - self.frames[-1][0] >= 0.070

    def push(self, stamp, image):
        if not isinstance(image, np.ndarray) or not image.size or image.nbytes > self.max_bytes:
            self.clear()
            return
        if self.frames and self.frames[-1][1].shape != image.shape:
            self.clear()
        if not self.due(stamp):
            self.frames.pop()
        while self.frames and (len(self.frames) + 1) * image.nbytes > self.max_bytes:
            self.frames.popleft()
        self.frames.append((stamp, image))
