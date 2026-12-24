import os
import math
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo

import swisseph as swe
from flask import Flask, jsonify, request, send_from_directory
from dotenv import load_dotenv

load_dotenv()
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# static_folder=None: do NOT serve the whole project folder (that would expose app.py / .env).
app = Flask(__name__, static_folder=None)
DEFAULT_LAT = float(os.getenv("LATITUDE", "16.766256"))
DEFAULT_LON = float(os.getenv("LONGITUDE", "81.481834"))
IST = ZoneInfo("Asia/Kolkata")

@app.get("/")
def index():
    return send_from_directory(BASE_DIR, "kukkuta_shastra_pro.html")

@app.get("/assets/<path:filename>")
def assets(filename):
    # Only the assets/ folder (logo, icons) is public.
    return send_from_directory(os.path.join(BASE_DIR, "assets"), filename, max_age=86400)

# Offline calculations: Swiss Ephemeris, Moshier mode (no data files), Lahiri ayanamsa.
NAKSHATRAS = [
    "Ashwini", "Bharani", "Krittika", "Rohini", "Mrigashira", "Ardra", "Punarvasu",
    "Pushya", "Ashlesha", "Magha", "Purva Phalguni", "Uttara Phalguni", "Hasta",
    "Chitra", "Swati", "Vishakha", "Anuradha", "Jyeshtha", "Mula", "Purva Ashadha",
    "Uttara Ashadha", "Shravana", "Dhanishta", "Shatabhisha", "Purva Bhadrapada",
    "Uttara Bhadrapada", "Revati",
]
LORDS = ["Ketu", "Venus", "Sun", "Moon", "Mars", "Rahu", "Jupiter", "Saturn", "Mercury"]
TITHIS = [
    "Pratipada", "Dwitiya", "Tritiya", "Chaturthi", "Panchami", "Shashthi", "Saptami",
    "Ashtami", "Navami", "Dashami", "Ekadashi", "Dwadashi", "Trayodashi", "Chaturdashi",
]

def julian_day(dt):
    u = dt.astimezone(ZoneInfo("UTC"))
    return swe.julday(u.year, u.month, u.day, u.hour + u.minute / 60 + u.second / 3600)

def sidereal_longitude(jd, body):
    # Set on every call: the sidereal mode can be per-thread, and Flask is threaded.
    swe.set_sid_mode(swe.SIDM_LAHIRI)
    values, _ = swe.calc_ut(jd, body, swe.FLG_MOSEPH | swe.FLG_SIDEREAL)
    return values[0] % 360

def nakshatra_at(dt):
    moon = sidereal_longitude(julian_day(dt), swe.MOON)
    span = 360 / 27
    index = int(moon // span) % 27
    return {"name": NAKSHATRAS[index], "pada": int((moon % span) // (span / 4)) + 1,
            "lord": LORDS[index % 9]}

def tithi_at(dt):
    jd = julian_day(dt)
    angle = (sidereal_longitude(jd, swe.MOON) - sidereal_longitude(jd, swe.SUN)) % 360
    index = int(angle // 12)  # 0-29
    paksha = "Shukla" if index < 15 else "Krishna"
    name = "Purnima" if index == 14 else "Amavasya" if index == 29 else TITHIS[index % 15]
    return {"name": name, "paksha": paksha}

def sun_times(day, lat, lon):
    """Sunrise/sunset (upper limb, with refraction) as 24-hour IST HH:MM."""
    start = julian_day(datetime(day.year, day.month, day.day, tzinfo=IST))
    out = {}
    for key, event in (("sunrise", swe.CALC_RISE), ("sunset", swe.CALC_SET)):
        status, times = swe.rise_trans(start, swe.SUN, event, (lon, lat, 0), 1013.25, 15, swe.FLG_MOSEPH)
        if status != 0 or not 0 <= times[0] - start < 1:
            raise swe.Error(f"No {key} on {day} at this location")
        y, m, d, hours = swe.revjul(times[0])
        utc = datetime(y, m, d, tzinfo=ZoneInfo("UTC")) + timedelta(hours=hours, seconds=30)
        out[key] = utc.astimezone(IST).strftime("%H:%M")
    return out

def calculate(endpoint, local_dt, lat, lon):
    """Return the same shapes the page's server code previously received."""
    if endpoint == "nakshatra":
        return nakshatra_at(local_dt)
    if endpoint == "full":
        return {"tithi": tithi_at(local_dt), "nakshatra": nakshatra_at(local_dt)}
    return sun_times(local_dt.date(), lat, lon)

def get_nakshatra_object(result):
    # Dedicated /nakshatra endpoint can return its data directly or nested.
    value = result.get("nakshatra", result)
    return value if isinstance(value, dict) else {}

def parse_transition(value, day):
    """Accept ISO datetime or local clock text from the provider; never estimate a transition."""
    if not value:
        return None
    if isinstance(value, dict):
        value = value.get("datetime") or value.get("date_time") or value.get("time") or value.get("value")
    if not value:
        return None
    text = str(value).strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo:
            return parsed.astimezone(IST)
        return parsed.replace(tzinfo=IST)
    except ValueError:
        pass
    for fmt in ("%H:%M:%S", "%H:%M", "%I:%M %p", "%I:%M:%S %p"):
        try:
            t = datetime.strptime(text, fmt).time()
            return datetime.combine(day, t, tzinfo=IST)
        except ValueError:
            continue
    return None


def lookup_nakshatra(at, lat, lon, tz):
    result = calculate("nakshatra", at, lat, lon)
    obj = get_nakshatra_object(result)
    return (obj.get("name") or result.get("name"), obj, result)

def find_api_transition(start_dt, start_name, day_end, lat, lon, tz):
    """Find the next calculated Nakshatra change; binary-search to minute if no end time is supplied."""
    cursor = start_dt
    step = timedelta(hours=2)
    while cursor < day_end:
        probe = min(cursor + step, day_end)
        name, _, _ = lookup_nakshatra(probe, lat, lon, tz)
        if name and name != start_name:
            lo, hi = cursor, probe
            # Locate the first minute whose API Nakshatra differs from start_name.
            for _ in range(12):
                if (hi - lo).total_seconds() <= 60:
                    break
                mid = lo + (hi - lo) / 2
                mid = mid.replace(second=0, microsecond=0)
                mid_name, _, _ = lookup_nakshatra(mid, lat, lon, tz)
                if mid_name == start_name:
                    lo = mid
                else:
                    hi = mid
            return hi.replace(second=0, microsecond=0)
        cursor = probe
    return None

def get_end_time(nak_obj, result):
    for source in (nak_obj, result):
        for key in ("end_time", "endTime", "ends_at", "end_datetime", "end_datetime_local", "transition_time"):
            if source.get(key):
                return source[key]
    return None

@app.get("/api/panchang")
def panchang():
    try:
        chosen = date.fromisoformat(request.args.get("date", date.today().isoformat()))
        lat = float(request.args.get("latitude", DEFAULT_LAT))
        lon = float(request.args.get("longitude", DEFAULT_LON))
        tz = 5.5  # IST
        if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError("latitude/longitude out of range")
        midnight = datetime(chosen.year, chosen.month, chosen.day, 0, 1, tzinfo=IST)
        morning = datetime(chosen.year, chosen.month, chosen.day, 6, 0, tzinfo=IST)

        # Main daily Panchang values (weekday/tithi and a fallback current nakshatra).
        result = calculate("full", morning, lat, lon)
        tithi = result.get("tithi", {}) or {}
        full_nak = result.get("nakshatra", {}) or {}

        # Build the selected day's Nakshatra intervals by calculating at intervals.
        # Transition times are located by search.
        day_start = datetime(chosen.year, chosen.month, chosen.day, 0, 0, tzinfo=IST)
        day_end = day_start + timedelta(days=1)

        def api_name(at):
            name, obj, raw = lookup_nakshatra(at, lat, lon, tz)
            return name, obj, raw

        first_name, first_obj, first_raw = api_name(day_start + timedelta(minutes=1))
        if not first_name:
            first_name = full_nak.get("name")

        transitions = []
        if first_name:
            active_name = first_name
            cursor = day_start
            step = timedelta(hours=2)
            while cursor < day_end:
                probe = min(cursor + step, day_end - timedelta(minutes=1))
                probe_name, _, _ = api_name(probe)
                if probe_name and probe_name != active_name:
                    lo, hi = cursor, probe
                    # Binary search the API-reported transition to the nearest minute.
                    for _ in range(14):
                        if (hi - lo).total_seconds() <= 60:
                            break
                        mid = lo + (hi - lo) / 2
                        mid = mid.replace(second=0, microsecond=0)
                        mid_name, _, _ = api_name(mid)
                        if mid_name == active_name:
                            lo = mid
                        else:
                            hi = mid
                    boundary = hi.replace(second=0, microsecond=0)
                    transitions.append({"at": boundary, "name": probe_name})
                    active_name = probe_name
                cursor = probe
                if cursor >= day_end - timedelta(minutes=1):
                    break

        def label_time(dt):
            if not dt:
                return "API సమయం లేదు"
            prefix = "నిన్న " if dt.date() < chosen else ("రేపు " if dt.date() > chosen else "")
            return prefix + dt.strftime("%I:%M %p").lstrip("0")

        items = []
        if first_name:
            # If the same Nakshatra was already active before midnight, find its real start.
            first_start = day_start
            back_cursor = day_start
            back_name = first_name
            for _ in range(12):
                probe = back_cursor - timedelta(hours=2)
                prev_name, _, _ = api_name(probe)
                if prev_name and prev_name != first_name:
                    lo, hi = probe, back_cursor
                    for _ in range(14):
                        if (hi - lo).total_seconds() <= 60:
                            break
                        mid = (lo + (hi - lo) / 2).replace(second=0, microsecond=0)
                        mid_name, _, _ = api_name(mid)
                        if mid_name == prev_name:
                            lo = mid
                        else:
                            hi = mid
                    first_start = hi.replace(second=0, microsecond=0)
                    break
                back_cursor = probe
            boundaries = [x["at"] for x in transitions]
            names = [first_name] + [x["name"] for x in transitions]
            starts = [first_start] + boundaries
            ends = boundaries + [day_end]
            for idx, name in enumerate(names):
                # Keep only Nakshatras active for at least part of the selected local date.
                if starts[idx] < day_end and ends[idx] > day_start:
                    items.append({
                        "name": name,
                        "start_time": label_time(starts[idx]),
                        "end_time": label_time(ends[idx]),
                        "start_datetime": starts[idx].isoformat(),
                        "end_datetime": ends[idx].isoformat(),
                    })

        sun = calculate("sun-times", morning, lat, lon)
        sunrise = sun["sunrise"]
        sunset = sun["sunset"]

        return jsonify({
            "nakshatra": {"name": full_nak.get("name") or (items[0]["name"] if items else None), "pada": full_nak.get("pada"), "lord": full_nak.get("lord")},
            "nakshatras": items,
            "tithi": {"name": tithi.get("name"), "paksha": tithi.get("paksha")},
            "sun": {"sunrise": sunrise, "sunset": sunset},
            "source": "Swiss Ephemeris (offline)",
        })
    except swe.Error as exc:
        return jsonify({"error": "Panchang calculation failed", "details": str(exc)}), 500
    except (ValueError, TypeError) as exc:
        return jsonify({"error": "Invalid request", "details": str(exc)}), 400

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
