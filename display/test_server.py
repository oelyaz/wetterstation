"""Serves a test pattern at http://<this machine>:8000/frame.bin to check the display firmware.

Expected on the panel: white background, black border, black square at the top left,
and a diagonal from the top left to the bottom right.
"""

import functools
import http.server
import pathlib
import tempfile

WIDTH, HEIGHT = 800, 480


def is_black(x, y):
    border = x < 4 or x >= WIDTH - 4 or y < 4 or y >= HEIGHT - 4
    square = 40 <= x < 120 and 40 <= y < 120
    diagonal = abs(x * HEIGHT - y * WIDTH) < 2 * WIDTH
    return border or square or diagonal


def frame():
    data = bytearray(b"\xff" * (WIDTH * HEIGHT // 8))
    for y in range(HEIGHT):
        for x in range(WIDTH):
            if is_black(x, y):
                data[(y * WIDTH + x) // 8] &= ~(0x80 >> x % 8)
    return bytes(data)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        pathlib.Path(folder, "frame.bin").write_bytes(frame())
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=folder)
        print("Serving the test pattern on port 8000, Ctrl+C to stop")
        http.server.ThreadingHTTPServer(("", 8000), handler).serve_forever()
