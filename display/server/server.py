"""Renders the screens for the e-paper display: weather, forecast, markets, and photos.

GET /frame.bin?screen=0&item=0 is the raw 1-bit frame for the display, /frame.png is the same image for a browser.
Screen and item count up and down without a limit, and the server wraps them around.

Environment: PGHOST, PGDATABASE, PGUSER, PGPASSWORD, METEOBLUE_API_KEY, and EODHD_API_KEY.
Mount the photos at /photos.
"""

import functools
import http.server
import json
import math
import os
import pathlib
import tempfile
import textwrap
import threading
import time
import traceback
from datetime import UTC, date, datetime, timedelta
from urllib.parse import parse_qsl, urlsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

import psycopg
from PIL import Image, ImageDraw, ImageFont, ImageOps

WIDTH, HEIGHT = 800, 480
BLACK, WHITE = 0, 1
BAR = 44  # height of the bar with the screen icons
LEFT, TOP, RIGHT, BOTTOM = 70, 250, 770, 435  # chart area
TIMEZONE = ZoneInfo(os.environ.get("TZ", "Europe/Berlin"))
MAX_GAP = timedelta(minutes=30)
DAY = timedelta(hours=24)
PHOTOS = pathlib.Path("/photos")
PHOTO_TYPES = {".bmp", ".gif", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}

FORECAST_URL = "https://my.meteoblue.com/packages/basic-1h?lat=48.137&lon=11.575&asl=520&timeformat=iso8601&apikey="
MARKETS_URL = "https://eodhd.com/api/eod/{}?fmt=json&api_token="
MARKETS = {  # title: (symbol, number format)
    "ESGV in USD": ("ESGV.US", ",.2f"),
    "EMXF in USD": ("EMXF.US", ",.2f"),
    "DAX": ("GDAXI.INDX", ",.0f"),
    "1 EUR in USD": ("EURUSD.FOREX", ".4f"),
}
# Meteoblue's hourly pictocodes, as the parts of the icon.
ICONS = {
    "sun": (1, 2, 3, 4, 5, 6, 13, 14, 15),
    "sun cloud": (7, 8, 9, 10, 11, 12),
    "fog": (16, 17, 18),
    "cloud": (19, 20, 21, 22),
    "cloud rain": (23, 25, 33),
    "cloud snow": (24, 26, 29, 34),
    "cloud rain bolt": (27, 28, 30),
    "sun cloud rain": (31,),
    "sun cloud snow": (32,),
    "cloud rain snow": (35,),
}
ICONS = {code: parts for parts, codes in ICONS.items() for code in codes}

# The subscriber stores battery messages as rows without any values, so skip those.
LATEST = """
    SELECT timestamp, celsius, humidity_rh, hpa FROM climate
    WHERE num_nulls(celsius, humidity_rh, hpa) = 0 ORDER BY id DESC LIMIT 1
"""
HISTORY = """
    SELECT date_bin('10 minutes', timestamp, TIMESTAMP '2000-01-01') AS bin, avg(celsius) FROM climate
    WHERE celsius IS NOT NULL AND timestamp > %s GROUP BY bin ORDER BY bin
"""


def read_database():
    with psycopg.connect(connect_timeout=3) as connection:
        latest = connection.execute(LATEST).fetchone()
        if latest is None:
            raise LookupError("The climate table has no readings")
        return latest, connection.execute(HISTORY, [latest[0] - DAY]).fetchall()


responses = {}  # URL: (when to fetch again, data)


def fetch_json(url):
    """Returns None if there has never been a successful response.

    The waiting times keep 4 EODHD symbols within 20 requests per day, and Meteoblue within 10 million credits per year.
    """
    due, data = responses.get(url, (0, None))
    if time.monotonic() < due:
        return data
    try:
        with urlopen(Request(url, headers={"User-Agent": "weather-display"}), timeout=3) as response:
            data = json.load(response)
        wait = timedelta(hours=8)
    except (OSError, ValueError):
        traceback.print_exc()  # keep the old data
        wait = timedelta(hours=3)
    responses[url] = time.monotonic() + wait.total_seconds(), data
    return data


def local(timestamp):
    """The database stores UTC without a time zone."""
    return timestamp.replace(tzinfo=UTC).astimezone(TIMEZONE)


def temperature_ticks(values):
    low, high = min(values), max(values)
    step = next(s for s in (1, 2, 5, 10, 20, 50) if (high - low) / s <= 4)
    first, last = math.floor(low / step), math.ceil(high / step)
    return [step * i for i in range(first, max(last, first + 1) + 1)]


def draw_chart(draw, end, history):
    font = ImageFont.load_default(20)
    ticks = temperature_ticks([celsius for _, celsius in history])

    def x(timestamp):
        return RIGHT - (end - timestamp) / DAY * (RIGHT - LEFT)

    def y(celsius):
        return BOTTOM - (celsius - ticks[0]) / (ticks[-1] - ticks[0]) * (BOTTOM - TOP)

    draw.text((LEFT, TOP - 18), "Temperature in °C, last 24 hours", BLACK, font, anchor="ls")
    for tick in ticks:
        draw.point([(dot, round(y(tick))) for dot in range(LEFT, RIGHT + 1, 5)], BLACK)
        draw.text((LEFT - 10, y(tick)), str(tick), BLACK, font, anchor="rm")

    hour = end.replace(minute=0, second=0, microsecond=0)
    for timestamp in (hour - timedelta(hours=h) for h in range(24)):
        if local(timestamp).hour % 6 == 0:
            draw.line([(x(timestamp), BOTTOM), (x(timestamp), BOTTOM + 6)], BLACK)
            draw.text((x(timestamp), BOTTOM + 12), f"{local(timestamp):%H:%M}", BLACK, font, anchor="mt")

    for (start, a), (stop, b) in zip(history, history[1:]):
        if stop - start <= MAX_GAP:
            draw.line([(x(start), y(a)), (x(stop), y(b))], BLACK, width=3)


def new_image():
    image = Image.new("1", (WIDTH, HEIGHT), WHITE)
    return image, ImageDraw.Draw(image)


def render_weather(latest, history, now):
    timestamp, celsius, humidity, pressure = latest
    image, draw = new_image()
    label, value = ImageFont.load_default(20), ImageFont.load_default(48)

    draw.text((30, 170), f"{celsius:z.1f} °C", BLACK, ImageFont.load_default(130), anchor="ls")
    for top, name, text in ((65, "Humidity", f"{humidity:.0f}%"), (145, "Pressure", f"{pressure:.0f} hPa")):
        draw.text((540, top), name, BLACK, label, anchor="ls")
        draw.text((540, top + 45), text, BLACK, value, anchor="ls")

    when = local(timestamp)
    text, color = f"{when:%b} {when.day}, {when:%H:%M}", BLACK
    if now - timestamp > MAX_GAP:
        draw.rectangle((430, 0, WIDTH, BAR), BLACK)
        text, color = f"No new data since {text}", WHITE
    draw.text((RIGHT, BAR / 2), text, color, label, anchor="rm")

    draw_chart(draw, timestamp, history)
    return image


def draw_icon(draw, x, y, parts):
    """Draws a weather icon of about 90x90 pixels around (x, y)."""
    cx, cy, radius = (x + 16, y - 18, 15) if "cloud" in parts else (x, y, 20)
    if "moon" in parts:
        draw.circle((cx, cy), radius + 6, BLACK)
        draw.circle((cx - radius * 0.6, cy - radius * 0.4), radius + 1, WHITE)
    if "sun" in parts:
        for angle in range(0, 360, 45):
            dx, dy = math.cos(math.radians(angle)), math.sin(math.radians(angle))
            near, far = radius + 6, radius + 15
            draw.line([(cx + near * dx, cy + near * dy), (cx + far * dx, cy + far * dy)], BLACK, width=3)
        draw.circle((cx, cy), radius, WHITE, BLACK, width=3)
    if "cloud" in parts:
        # The same shape twice, the second time smaller and white, leaves an outline.
        for inset, color in ((0, BLACK), (3, WHITE)):
            draw.circle((x - 20, y + 4), 15 - inset, color)
            draw.circle((x + 2, y - 5), 21 - inset, color)
            draw.circle((x + 24, y + 5), 14 - inset, color)
            draw.rounded_rectangle((x - 35 + inset, y + inset, x + 38 - inset, y + 19 - inset), 9, color)
    if "fog" in parts:
        for dy in (-18, -6, 6, 18):
            draw.line([(x - 34, y + dy), (x + 34, y + dy)], BLACK, width=4)
    for index, dx in enumerate((-20, 2, 24)):
        if "bolt" in parts and index == 1:
            draw.line([(x + 6, y + 20), (x - 4, y + 32), (x + 6, y + 32), (x - 4, y + 45)], BLACK, width=3)
        elif "snow" in parts and ("rain" not in parts or index == 1):
            draw.circle((x + dx, y + 27), 3, BLACK)
            draw.circle((x + dx - 6, y + 38), 3, BLACK)
        elif "rain" in parts:
            draw.line([(x + dx, y + 24), (x + dx - 8, y + 40)], BLACK, width=3)


def render_forecast(forecast, now):
    columns = ("time", "pictocode", "isdaylight", "temperature", "precipitation", "precipitation_probability")
    hours = zip(*(forecast["data_1h"][column] for column in columns))
    hours = [(datetime.fromisoformat(time), *values) for time, *values in hours]
    hours = [hour for hour in hours if hour[0] > now][:7]
    if not hours:
        raise LookupError("The forecast has no hours from now on")

    image, draw = new_image()
    small, medium, large = (ImageFont.load_default(size) for size in (20, 32, 46))
    draw.text((RIGHT, BAR / 2), "Munich, next 7 hours", BLACK, small, anchor="rm")
    for index, (hour, code, daylight, celsius, rain, probability) in enumerate(hours):
        x = 70 + 110 * index
        if index:
            draw.line([(x - 55, 90), (x - 55, 440)], BLACK)
        draw.text((x, 125), f"{hour.astimezone(TIMEZONE):%H:%M}", BLACK, medium, anchor="ms")
        icon = ICONS.get(code, "")
        draw_icon(draw, x, 210, icon if daylight else icon.replace("sun", "moon"))
        draw.text((x, 330), f"{celsius:z.0f}°", BLACK, large, anchor="ms")
        draw.text((x, 395), f"{rain:.1f} mm", BLACK, small, anchor="ms")
        draw.text((x, 425), f"{probability:.0f}%", BLACK, small, anchor="ms")
    return image


def render_markets(markets):
    """Takes a list of (title, number format, daily prices from oldest to newest)."""
    image, draw = new_image()
    small, large = ImageFont.load_default(20), ImageFont.load_default(44)
    height = (HEIGHT - BAR) // 2
    draw.line([(WIDTH / 2, BAR), (WIDTH / 2, HEIGHT)], BLACK)
    draw.line([(0, BAR + height), (WIDTH, BAR + height)], BLACK)
    for index, (title, style, prices) in enumerate(markets):
        left, top = index % 2 * 400 + 25, BAR + index // 2 * height
        right = left + 350
        draw.text((left, top + 30), title, BLACK, small, anchor="ls")
        prices = [(date.fromisoformat(row["date"]), row["close"]) for row in prices or [] if row["close"]]
        if len(prices) < 2:
            draw.text((left, top + 74), "No data", BLACK, large, anchor="ls")
            continue

        end, last = prices[-1]
        prices = [(day, close) for day, close in prices if end - day <= timedelta(days=92)]
        start, low, high = prices[0][0], min(close for _, close in prices), max(close for _, close in prices)
        draw.text((right, top + 30), f"{end:%b} {end.day}", BLACK, small, anchor="rs")
        draw.text((left, top + 74), f"{last:{style}}", BLACK, large, anchor="ls")
        draw.text((right, top + 74), f"{last / prices[-2][1] - 1:+.2%}", BLACK, ImageFont.load_default(30), anchor="rs")
        line = [
            (
                left + (day - start) / (end - start) * 350,
                top + 177 - (close - low) / ((high - low) or 1) * 85,
            )
            for day, close in prices
        ]
        draw.line(line, BLACK, width=2)
        draw.text((left, top + 206), f"Since {start:%b} {start.day}", BLACK, small, anchor="ls")
        draw.text((right, top + 206), f"{low:{style}} to {high:{style}}", BLACK, small, anchor="rs")
    return image


def render_photo(path):
    with Image.open(path) as photo:
        photo = ImageOps.exif_transpose(photo).convert("L")
    if photo.width > photo.height:
        photo = ImageOps.fit(photo, (WIDTH, HEIGHT))  # fills the panel, cuts off the edges
    else:
        photo = ImageOps.pad(photo, (WIDTH, HEIGHT), color=255)  # too much of a portrait photo would get lost
    return photo.convert("1")  # dithers the gray tones


def render_error(error):
    image, draw = new_image()
    text = textwrap.fill(f"{type(error).__name__}: {error}", 60, max_lines=8)
    draw.text((30, 110), "This screen isn't available", BLACK, ImageFont.load_default(32), anchor="ls")
    draw.multiline_text((30, 140), text, BLACK, ImageFont.load_default(20), spacing=10)
    return image


def draw_thermometer(draw, x, y, ink, paper):
    draw.rounded_rectangle((x - 5, y - 16, x + 5, y + 8), 5, paper, ink, width=2)
    draw.circle((x, y + 9), 8, ink)
    draw.line([(x, y - 6), (x, y + 9)], ink, width=4)


def draw_cloud(draw, x, y, ink, paper):
    draw.circle((x - 9, y + 3), 8, ink)
    draw.circle((x + 1, y - 4), 11, ink)
    draw.circle((x + 11, y + 3), 8, ink)
    draw.rectangle((x - 9, y + 3, x + 11, y + 11), ink)


def draw_line_chart(draw, x, y, ink, paper):
    draw.line([(x - 16, y - 14), (x - 16, y + 14), (x + 17, y + 14)], ink, width=3)
    draw.line([(x - 10, y + 7), (x - 3, y - 2), (x + 4, y + 3), (x + 15, y - 11)], ink, width=3)


def draw_picture(draw, x, y, ink, paper):
    draw.rectangle((x - 18, y - 14, x + 18, y + 14), paper, ink, width=3)
    draw.circle((x + 8, y - 5), 3, ink)
    draw.polygon([(x - 14, y + 11), (x - 5, y - 5), (x + 3, y + 5), (x + 7, y + 1), (x + 14, y + 11)], ink)


def draw_bar(image, current):
    """Draws the icon of each screen, with the current one on a black background."""
    draw = ImageDraw.Draw(image)
    draw.line([(0, BAR), (WIDTH, BAR)], BLACK)
    for index, (_, _, icon) in enumerate(SCREENS):
        x = 50 + 80 * index
        ink, paper = BLACK, WHITE
        if index == current:
            ink, paper = WHITE, BLACK
            draw.rectangle((x - 40, 0, x + 39, BAR), BLACK)
        icon(draw, x, BAR // 2, ink, paper)


def weather(item):
    return render_weather(*read_database(), datetime.now(UTC).replace(tzinfo=None))


def forecast(item):
    data = fetch_json(FORECAST_URL + os.environ["METEOBLUE_API_KEY"])
    if data is None:
        raise LookupError("Meteoblue sent no forecast, see the server log")
    return render_forecast(data, datetime.now(UTC))


def markets(item):
    key = os.environ["EODHD_API_KEY"]
    return render_markets(
        [(title, style, fetch_json(MARKETS_URL.format(symbol) + key)) for title, (symbol, style) in MARKETS.items()]
    )


def photo(item):
    paths = sorted(p for p in PHOTOS.glob("[!.]*") if p.suffix.lower() in PHOTO_TYPES)
    if not paths:
        raise LookupError(f"No photos in {PHOTOS}")
    return render_photo(paths[item % len(paths)])


# The seconds are the time until the display checks the screen again. A button wakes it earlier.
# None is 1 minute after the next full hour, when the forecast moves on.
# SCREEN_COUNT in main.cpp must match the length.
SCREENS = [
    (weather, 600, draw_thermometer),
    (forecast, None, draw_cloud),
    (markets, 3600, draw_line_chart),
    (photo, 86400, draw_picture),
]


class Handler(http.server.SimpleHTTPRequestHandler):
    lock = threading.Lock()
    sleep_seconds = None

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path not in ("/frame.bin", "/frame.png"):
            self.send_error(404)
            return
        query = dict(parse_qsl(url.query))
        try:
            screen, item = int(query.get("screen", 0)), int(query.get("item", 0))
        except ValueError:
            self.send_error(400)
            return

        screen %= len(SCREENS)
        render, sleep_seconds, _ = SCREENS[screen]
        with self.lock:
            try:
                image = render(item)
                if render is not photo:  # photos use the whole panel
                    draw_bar(image, screen)
                self.update_frame(screen, image)
                self.sleep_seconds = sleep_seconds or 3660 - int(time.time()) % 3600
            except Exception as error:
                traceback.print_exc()
                if "If-Modified-Since" in self.headers:
                    self.send_error(503)  # the display keeps its current image
                    return
                image = render_error(error)
                draw_bar(image, screen)
                self.update_frame(screen, image)
        self.path = f"/{screen}{url.path[-4:]}"
        super().do_GET()

    def end_headers(self):
        if self.sleep_seconds:
            self.send_header("X-Sleep-Seconds", str(self.sleep_seconds))
        super().end_headers()

    def update_frame(self, screen, image):
        frame = pathlib.Path(self.directory, f"{screen}.bin")
        # An unchanged file keeps its modification time, so the base class answers 304.
        if frame.exists() and frame.read_bytes() == image.tobytes():
            return
        image.save(frame.with_suffix(".png"))
        new = frame.with_name("new")
        new.write_bytes(image.tobytes())
        new.replace(frame)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        handler = functools.partial(Handler, directory=folder)
        http.server.ThreadingHTTPServer(("", 8000), handler).serve_forever()
