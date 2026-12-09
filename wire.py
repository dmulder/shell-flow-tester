"""Private wire format between the terminal app and its browser child."""

import struct

WIDTH, HEIGHT = 800, 480
FRAME_LENGTH = struct.Struct("!I")
INPUT = struct.Struct("!BBHI")
MAX_FRAME = 2 * 1024 * 1024
MOVE, PRESS, RELEASE, KEY, ZOOM = range(1, 6)
SHIFT, CTRL, ALT = 1, 4, 8
MIN_ZOOM, MAX_ZOOM = 50, 250


class FrameReader:
    def __init__(self):
        self.buffer = bytearray()
        self.length = 0

    def feed(self, data):
        """Return the newest complete PNG, keeping any partial frame."""
        newest = None
        self.buffer.extend(data)
        while True:
            if not self.length:
                if len(self.buffer) < FRAME_LENGTH.size:
                    return newest
                self.length, = FRAME_LENGTH.unpack_from(self.buffer)
                del self.buffer[:FRAME_LENGTH.size]
                if not 0 < self.length <= MAX_FRAME:
                    raise ValueError("Invalid frame length from browser")
            if len(self.buffer) < self.length:
                return newest
            newest = bytes(self.buffer[:self.length])
            del self.buffer[:self.length]
            self.length = 0
