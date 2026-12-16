#!/usr/bin/env python3
"""
Govee sunlight: makes a Govee light follow the day like the sun, using the
Govee Developer API (openapi.api.govee.com).

Change the scheduled times, color, etc in the SCHEDULE variable below
Ex schedule:
  09:00  80%  warm yellow-orange   (fades to noon)
  12:00  40%  soft yellow          (fades to 17:00)
  17:00  30%  warm orange          (fixed until 23:00)
  23:00   4%  warm orange          (fixed overnight)

Usage:
  # Put your key in a .env file next to this script,
  # or set it in your shell:
  export GOVEE_API_KEY="your-key"
  python3 govee_sunlight.py --list                       # find your device id + sku
  python3 govee_sunlight.py --dry-run                    # print the day's curve
  python3 govee_sunlight.py --device ... --sku ... --status   # show current colour + brightness
  python3 govee_sunlight.py --device AA:BB:.. --sku H6199
  python3 govee_sunlight.py --device ... --sku ... --once --at 09:00

Only the Python standard library is used.
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta

API_BASE = "https://openapi.api.govee.com/router/api/v1"
POWER = ("devices.capabilities.on_off", "powerSwitch")
BRIGHTNESS = ("devices.capabilities.range", "brightness")
COLOR = ("devices.capabilities.color_setting", "colorRgb")

# (hour, minute, brightness %, colour, fade to the next entry?) keyframes, in time order.
# With fade False the setting stays fixed until the next entry.
SCHEDULE = [
    (9, 0, 100, 0xFF8723, False),
    (13, 0, 88, 0xFF8723, False),
    (23, 0, 3, 0xFF8723, False),
]
DAY = 24 * 60


def load_dotenv():
    """Read KEY=value lines from a .env file in the current folder or next to this
    script. Variables already set in the environment take priority."""
    here = os.path.dirname(os.path.abspath(__file__))
    for folder in dict.fromkeys([os.getcwd(), here]):
        path = os.path.join(folder, ".env")
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                name, value = line.split("=", 1)
                name = name.strip().removeprefix("export ").strip()
                value = value.strip().strip('"').strip("'")
                os.environ.setdefault(name, value)


class Govee:
    def __init__(self, api_key):
        self.api_key = api_key

    def _request(self, method, path, body=None, retries=3):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            API_BASE + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json", "Govee-API-Key": self.api_key},
        )
        for attempt in range(retries):
            try:
                with urllib.request.urlopen(req, timeout=15) as resp:
                    return json.loads(resp.read().decode() or "{}")
            except urllib.error.HTTPError as e:
                if e.code == 401:
                    sys.exit("Govee API returned 401: the API key is invalid.")
                if e.code == 429 and attempt < retries - 1:
                    time.sleep(2 ** attempt * 2)  # rate limited: back off
                    continue
                raise RuntimeError(f"HTTP {e.code}: {e.read().decode(errors='replace')}")
            except urllib.error.URLError as e:
                if attempt < retries - 1:
                    time.sleep(2)
                    continue
                raise RuntimeError(f"Network error: {e}")

    def devices(self):
        return self._request("GET", "/user/devices").get("data", [])

    def control(self, sku, device, cap_type, instance, value):
        body = {
            "requestId": str(uuid.uuid4()),
            "payload": {
                "sku": sku,
                "device": device,
                "capability": {"type": cap_type, "instance": instance, "value": value},
            },
        }
        result = self._request("POST", "/device/control", body)
        if result.get("code") not in (200, None):
            raise RuntimeError(f"Control failed: {result.get('msg') or result.get('message') or result}")
        return result

    def state(self, sku, device):
        """Return the device's current state as {instance: value}, e.g.
        {"online": True, "powerSwitch": 1, "brightness": 40, "colorRgb": 16758884}."""
        body = {"requestId": str(uuid.uuid4()), "payload": {"sku": sku, "device": device}}
        result = self._request("POST", "/device/state", body)
        if result.get("code") not in (200, None):
            raise RuntimeError(f"State query failed: {result.get('msg') or result.get('message') or result}")
        caps = result.get("payload", {}).get("capabilities", [])
        return {c.get("instance"): c.get("state", {}).get("value") for c in caps}

    def set_power(self, sku, device, on):
        return self.control(sku, device, *POWER, 1 if on else 0)

    def set_brightness(self, sku, device, pct):
        return self.control(sku, device, *BRIGHTNESS, pct)

    def set_color(self, sku, device, rgb):
        return self.control(sku, device, *COLOR, rgb)


def has_capability(device_info, cap_type, instance):
    return any(c.get("type") == cap_type and c.get("instance") == instance
               for c in device_info.get("capabilities", []))


def blend_rgb(a, b, t):
    """Mix two 0xRRGGBB colours; t=0 gives a, t=1 gives b."""
    out = 0
    for shift in (16, 8, 0):
        ca, cb = a >> shift & 0xFF, b >> shift & 0xFF
        out |= round(ca + (cb - ca) * t) << shift
    return out


def schedule_points(sunrise):
    """Keyframes as (minute of day, brightness, rgb), plus the start of the sunrise
    ramp, which holds the night setting until it begins."""
    points = [(h * 60 + m, b, c, fade) for h, m, b, c, fade in SCHEDULE]
    if sunrise > 0:
        first, last = points[0], points[-1]
        points.insert(0, ((first[0] - sunrise) % DAY, last[1], last[2], True))
        points.sort()
    return points


def light_state(now, sunrise=30):
    """Return (brightness %, rgb) the light should have at datetime `now`."""
    minute = now.hour * 60 + now.minute + now.second / 60
    points = schedule_points(sunrise)
    for (t0, b0, c0, fade), (t1, b1, c1, _) in zip(points, points[1:]):
        if t0 <= minute < t1:
            if not fade:
                return b0, c0
            f = (minute - t0) / (t1 - t0)
            return max(1, min(100, round(b0 + (b1 - b0) * f))), blend_rgb(c0, c1, f)
    # Between the last point and the first one (across midnight): hold the last setting.
    _, b, c, _ = points[-1]
    return b, c


def list_devices(govee):
    devices = govee.devices()
    if not devices:
        print("No devices found on this account.")
        return
    for d in devices:
        print(f"{d.get('deviceName', '?'):25} sku={d.get('sku')}  device={d.get('device')}")


def show_status(govee, sku, device, sunrise):
    """Print the light's current power, brightness and colour, next to what the
    schedule wants right now."""
    state = govee.state(sku, device)
    online = state.get("online")
    power = state.get("powerSwitch")
    brightness = state.get("brightness")
    rgb = state.get("colorRgb")
    kelvin = state.get("colorTemperatureK")

    print(f"Online:      {'unknown' if online in (None, '') else ('yes' if online else 'no')}")
    print(f"Power:       {'unknown' if power in (None, '') else ('on' if power else 'off')}")
    print(f"Brightness:  {'unknown' if brightness in (None, '') else f'{brightness}%'}")
    if kelvin:  # the light is in white (colour temperature) mode, not RGB
        print(f"Colour:      white, {kelvin} K")
    elif isinstance(rgb, int):
        r, g, b = rgb >> 16 & 0xFF, rgb >> 8 & 0xFF, rgb & 0xFF
        swatch = f"\033[48;2;{r};{g};{b}m    \033[0m" if sys.stdout.isatty() else ""
        print(f"Colour:      #{rgb:06X}  (R {r}, G {g}, B {b})  {swatch}".rstrip())
    else:
        print("Colour:      unknown")

    want_b, want_c = light_state(datetime.now(), sunrise)
    print(f"Schedule:    {want_b}%  #{want_c:06X}  (what it should be at {datetime.now():%H:%M})")


def print_curve(sunrise):
    start = datetime(2000, 1, 1)
    for i in range(0, DAY, 30):
        t = start + timedelta(minutes=i)
        b, c = light_state(t, sunrise)
        print(f"{t:%H:%M}  {b:3d}%  #{c:06X}")


def parse_hhmm(text):
    try:
        t = datetime.strptime(text, "%H:%M")
    except ValueError:
        raise argparse.ArgumentTypeError("use HH:MM, e.g. 09:00")
    return datetime.now().replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)


def sleep_to_next_minute():
    """Sleep until just after the next minute boundary."""
    time.sleep(60 - (time.time() % 60) + 0.3)


def main():
    p = argparse.ArgumentParser(description="Make a Govee light follow the sun through the day.")
    load_dotenv()
    p.add_argument("--api-key", default=os.environ.get("GOVEE_API_KEY"),
                   help="Govee API key. Prefer GOVEE_API_KEY in .env or your shell: "
                        "keys typed here end up in your shell history")
    p.add_argument("--list", action="store_true", help="List devices and exit")
    p.add_argument("--device", help="Device id (MAC-style string from --list)")
    p.add_argument("--sku", help="Device model, e.g. H6199")
    p.add_argument("--sunrise", type=int, default=30, metavar="MIN",
                   help="Minutes to ramp up before the first keyframe (default 30, 0 to jump)")
    p.add_argument("--resync", type=int, default=15, metavar="MIN",
                   help="Resend power, brightness and colour every MIN minutes, in case the "
                        "lights were changed in the app or lost power (default 15, 0 to disable)")
    p.add_argument("--dry-run", action="store_true",
                   help="Print the target brightness and colour through the day and exit")
    p.add_argument("--status", action="store_true",
                   help="Show the light's current power, brightness and colour, and exit")
    p.add_argument("--once", action="store_true", help="Set the light once and exit")
    p.add_argument("--at", type=parse_hhmm, metavar="HH:MM",
                   help="With --once: set the light as if it were this time")
    args = p.parse_args()

    if args.dry_run:
        print_curve(args.sunrise)
        return
    if args.at and not args.once:
        sys.exit("--at only works together with --once.")
    if not args.api_key:
        sys.exit("No API key found. Copy .env.example to .env and add your key, "
                 "or set GOVEE_API_KEY.")
    govee = Govee(args.api_key)

    if args.list:
        list_devices(govee)
        return
    if not (args.device and args.sku):
        sys.exit("Pass --device and --sku (run with --list to find them).")
    if args.status:
        try:
            show_status(govee, args.sku, args.device, args.sunrise)
        except RuntimeError as e:
            sys.exit(f"Could not read the light's state: {e}")
        return

    info = next((d for d in govee.devices() if d.get("device") == args.device), None)
    if info is None:
        print("Warning: device not found in your device list; trying anyway.", flush=True)
    else:
        for cap, name in ((BRIGHTNESS, "brightness"), (COLOR, "colour")):
            if not has_capability(info, *cap):
                sys.exit(f"This device does not report {name} control.")

    sent_brightness = sent_color = None
    powered = False
    last_full = 0.0
    print("Sunlight schedule running. Ctrl+C to stop.", flush=True)
    try:
        while True:
            now = args.at or datetime.now()
            if args.resync and time.time() - last_full >= args.resync * 60:
                sent_brightness = sent_color = None  # forget the cache: resend everything
                powered = False
            full = sent_brightness is None and sent_color is None
            brightness, color = light_state(now, args.sunrise)
            calls = 0
            try:
                if not powered:
                    govee.set_power(args.sku, args.device, True)
                    powered = True
                    calls += 1
                    time.sleep(0.6)  # stay well under the per-device rate limit
                if brightness != sent_brightness:
                    govee.set_brightness(args.sku, args.device, brightness)
                    sent_brightness = brightness
                    calls += 1
                    time.sleep(0.6)
                if color != sent_color:
                    govee.set_color(args.sku, args.device, color)
                    sent_color = color
                    calls += 1
                if full:
                    last_full = time.time()
                if calls:
                    print(f"{now:%H:%M}  brightness {brightness}%  colour #{color:06X}  "
                          f"({calls} API call(s){', full resend' if full else ''})", flush=True)
            except RuntimeError as e:
                print(f"{now:%H:%M}  update failed: {e}  (will retry)", flush=True)
                sent_brightness = sent_color = None  # unknown state: resend everything
                powered = False
                time.sleep(10)
                continue
            if args.once:
                return
            sleep_to_next_minute()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
