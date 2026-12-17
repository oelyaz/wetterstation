import functools
import http.client
import http.server
import pathlib
import tempfile
import threading
import unittest
from datetime import UTC, datetime, timedelta
from unittest import mock

from PIL import Image

import server
from server import BOTTOM, HEIGHT, LEFT, RIGHT, TOP, WIDTH, local, temperature_ticks
from server import render_forecast, render_markets, render_weather

NOW = datetime(2026, 1, 15, 12, 0)


def history(hours, celsius=lambda hour: -10 + hour):
    return [(NOW - timedelta(hours=24 - h), celsius(h)) for h in hours]


def forecast_from(start):
    return {
        "data_1h": {
            "time": [str(start + timedelta(hours=hour)) for hour in range(8)],
            "pictocode": [1, 1, 7, 16, 31, 27, 24, 35],
            "isdaylight": [1, 1, 1, 1, 1, 0, 0, 0],
            "temperature": [4.2, 12.0, -0.4, 31.5, 8.0, -12.6, 1.0, 0.0],
            "precipitation": [0.0, 0.0, 0.1, 4.2, 23.7, 8.0, 2.5, 0.0],
            "precipitation_probability": [0, 5, 20, 70, 100, 85, 60, 10],
        }
    }


def black_pixels(image, box):
    return image.crop(box).convert("L").histogram()[0]


class RenderTest(unittest.TestCase):
    def test_frame_has_the_size_the_firmware_expects(self):
        frame = render_weather((NOW, -12.3, 100.0, 1013.2), history([23.5, 24]), NOW).tobytes()
        self.assertEqual(len(frame), WIDTH * HEIGHT // 8)
        self.assertEqual(frame[40 * WIDTH // 8], 0xFF)  # white background is 1

    def test_wide_temperature_stays_left_of_the_other_values(self):
        image = render_weather((NOW, -12.3, 100.0, 1013.2), history([23.5, 24]), NOW)
        self.assertEqual(black_pixels(image, (515, 40, 540, 200)), 0)

    def test_banner_only_for_old_data(self):
        reading, points = (NOW, 1.0, 50.0, 1000.0), history([23.5, 24])
        fresh = render_weather(reading, points, NOW + timedelta(minutes=10))
        old = render_weather(reading, points, NOW + timedelta(minutes=31))
        self.assertEqual(black_pixels(fresh, (430, 0, 500, 44)), 0)
        self.assertEqual(black_pixels(old, (430, 0, 440, 44)), 440)
        self.assertEqual(old.tobytes(), render_weather(reading, points, NOW + timedelta(days=9)).tobytes())

    def test_line_breaks_at_a_data_gap(self):
        points = history([h / 2 for h in range(49) if not 16 < h < 32], lambda hour: 0.5)
        image = render_weather((NOW, 0.5, 50.0, 1000.0), points, NOW)
        third = (RIGHT - LEFT) // 3
        self.assertEqual(black_pixels(image, (LEFT + third + 5, TOP + 5, RIGHT - third - 5, BOTTOM - 5)), 0)
        self.assertGreater(black_pixels(image, (LEFT, TOP + 5, LEFT + third, BOTTOM - 5)), 0)

    def test_ticks_cover_the_values(self):
        self.assertEqual(temperature_ticks([20.0]), [20, 21])
        self.assertEqual(temperature_ticks([-3.2, 4.1]), [-4, -2, 0, 2, 4, 6])

    def test_local_time_follows_daylight_saving(self):
        self.assertEqual(local(datetime(2026, 1, 1, 12)).hour, 13)
        self.assertEqual(local(datetime(2026, 7, 1, 12)).hour, 14)

    def test_weather_screen_reads_the_database(self):
        with mock.patch.object(server.psycopg, "connect") as connect:
            result = connect.return_value.__enter__.return_value.execute.return_value
            result.fetchone.return_value = (NOW, 1.0, 50.0, 1000.0)
            result.fetchall.return_value = history([23.5, 24])
            self.assertEqual(len(server.weather(0).tobytes()), 48000)

    def test_forecast_starts_with_the_next_hour(self):
        now = NOW.replace(tzinfo=UTC)
        column = (20, 90, 120, 440)  # the first hour
        image = render_forecast(forecast_from(now), now + timedelta(minutes=10))
        self.assertGreater(black_pixels(image, (680, 90, 790, 440)), 0)  # 7 hours
        later = render_forecast(forecast_from(now), now + timedelta(minutes=70))
        self.assertEqual(black_pixels(later, (680, 90, 790, 440)), 0)  # 6 hours are left
        second = image.crop((130, 90, 230, 440))
        self.assertEqual(later.crop(column).tobytes(), second.tobytes())
        with self.assertRaises(LookupError):
            render_forecast(forecast_from(now), now + timedelta(hours=7))

    def test_every_hourly_pictocode_has_an_icon(self):
        self.assertEqual(sorted(server.ICONS), list(range(1, 36)))

    def test_one_missing_market_keeps_the_others(self):
        prices = [{"date": f"2026-01-{day:02}", "close": 1 + day / 100} for day in range(1, 15)]
        image = render_markets([("A", ".2f", None), ("B", ".2f", prices), ("C", ".2f", []), ("D", ".2f", prices)])
        self.assertEqual(black_pixels(image, (25, 130, 375, 225)), 0)
        self.assertGreater(black_pixels(image, (425, 130, 775, 225)), 0)

    def test_failed_request_keeps_the_old_data_and_waits(self):
        answers = [mock.mock_open(read_data=b"[1]")(), OSError("offline")]
        with (
            mock.patch.object(server, "urlopen", side_effect=answers) as urlopen,
            mock.patch.object(server, "responses", {}),
            mock.patch.object(server.time, "monotonic", side_effect=lambda: clock),
            mock.patch.object(server.traceback, "print_exc"),
        ):
            for clock, requests in ((5, 1), (8 * 3600, 1), (8 * 3600 + 5, 2), (11 * 3600, 2)):
                self.assertEqual(server.fetch_json("http://test"), [1])
                self.assertEqual(urlopen.call_count, requests)


class HandlerTest(unittest.TestCase):
    def setUp(self):
        folders = [tempfile.TemporaryDirectory() for _ in range(2)]
        for folder in folders:
            self.addCleanup(folder.cleanup)
        self.photos = pathlib.Path(folders[1].name)
        for patch in (mock.patch.object(server, "PHOTOS", self.photos), mock.patch.object(server.traceback, "print_exc")):
            patch.start()
            self.addCleanup(patch.stop)

        handler = functools.partial(server.Handler, directory=folders[0].name)
        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.addCleanup(self.http.server_close)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.addCleanup(self.http.shutdown)
        mock.patch.object(server.Handler, "log_message").start()
        self.addCleanup(mock.patch.stopall)

    def get(self, path, **headers):
        connection = http.client.HTTPConnection(*self.http.server_address)
        connection.request("GET", path, headers={name.replace("_", "-"): value for name, value in headers.items()})
        response = connection.getresponse()
        self.addCleanup(connection.close)
        return response, response.read()

    def test_photos_wrap_around_and_unchanged_photos_return_304(self):
        Image.new("L", (80, 48), 0).save(self.photos / "a.png")
        Image.new("L", (80, 48), 255).save(self.photos / "b.JPG")
        (self.photos / "._a.png").write_text("macOS metadata")
        response, black = self.get("/frame.bin?screen=-1&item=0")
        self.assertEqual((response.status, response.headers["X-Sleep-Seconds"]), (200, "86400"))
        self.assertEqual(black, bytes(48000))
        self.assertEqual(self.get("/frame.bin?screen=3&item=1")[1], b"\xff" * 48000)

        response, frame = self.get("/frame.bin?screen=7&item=2")
        self.assertEqual(frame, black)
        response, _ = self.get("/frame.bin?screen=3&item=2", If_Modified_Since=response.headers["Last-Modified"])
        self.assertEqual((response.status, response.headers["X-Sleep-Seconds"]), (304, "86400"))

    def test_landscape_photos_fill_the_panel_and_portrait_photos_stay_whole(self):
        Image.new("L", (400, 300), 0).save(self.photos / "a.png")
        Image.new("L", (300, 400), 0).save(self.photos / "b.png")
        self.assertEqual(self.get("/frame.bin?screen=3&item=0")[1], bytes(48000))
        portrait = Image.frombytes("1", (WIDTH, HEIGHT), self.get("/frame.bin?screen=3&item=1")[1])
        self.assertEqual(black_pixels(portrait, (0, 0, WIDTH, HEIGHT)), 360 * 480)

    def test_error_shows_after_a_screen_change_and_is_503_otherwise(self):
        response, frame = self.get("/frame.bin?screen=3")
        self.assertEqual((response.status, len(frame), response.headers["X-Sleep-Seconds"]), (200, 48000, None))
        response, _ = self.get("/frame.bin?screen=3", If_Modified_Since=response.headers["Last-Modified"])
        self.assertEqual(response.status, 503)

    def test_bar_marks_the_current_screen(self):
        for current in range(4):
            data = self.get(f"/frame.bin?screen={current}")[1]
            image = Image.frombytes("1", (WIDTH, HEIGHT), data)
            black = [black_pixels(image, (10 + 80 * index, 0, 14 + 80 * index, server.BAR)) for index in range(4)]
            self.assertEqual(black, [4 * server.BAR if index == current else 0 for index in range(4)])

    def test_bad_requests(self):
        self.assertEqual(self.get("/frame.bin?screen=x")[0].status, 400)
        self.assertEqual(self.get("/")[0].status, 404)


if __name__ == "__main__":
    unittest.main()
