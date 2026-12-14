"""Strict context contract. Client signals are claims, not trusted proximity attestation."""
import math
import re

CONTRACT = "IRIAEGIS_CONTEXT_V1"
MODES = {"OFF", "GPS", "WIFI", "BOTH", "ANY"}


def bssid(value):
    return (
        isinstance(value, str)
        and re.fullmatch(r"[0-9a-fA-F]{2}(:[0-9a-fA-F]{2}){5}", value)
        and value.lower() not in {"02:00:00:00:00:00", "00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff"}
    )


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def coordinates(lat, lon):
    return number(lat) and number(lon) and -90 <= lat <= 90 and -180 <= lon <= 180


def policy(value):
    keys = {"contract", "mode", "lat", "lon", "radius_m", "bssids", "min_rssi"}
    if (
        not isinstance(value, dict)
        or set(value) - keys
        or not {"contract", "mode", "bssids"} <= set(value)
        or value["contract"] != CONTRACT
        or not isinstance(value["mode"], str)
        or value["mode"] not in MODES
    ):
        raise ValueError("Invalid context policy")
    value = {k: value.get(k) for k in keys}
    points = value["bssids"]
    if (
        not isinstance(points, list)
        or len(points) > 32
        or not all(bssid(b) for b in points)
        or len({b.lower() for b in points}) != len(points)
    ):
        raise ValueError("Invalid Mesh BSSID list")
    minimum = value["min_rssi"]
    if minimum is not None and (type(minimum) is not int or not -100 <= minimum <= -20):
        raise ValueError("Invalid RSSI threshold")
    if value["mode"] in {"GPS", "BOTH", "ANY"} and (
        not coordinates(value["lat"], value["lon"])
        or not number(value["radius_m"])
        or not 10 <= value["radius_m"] <= 2000
    ):
        raise ValueError("Invalid geofence")
    if value["mode"] in {"WIFI", "BOTH", "ANY"} and not points:
        raise ValueError("Missing classroom BSSIDs")
    if value["lat"] is not None and (not number(value["lat"]) or not -90 <= value["lat"] <= 90):
        raise ValueError("Invalid coordinate field")
    if value["lon"] is not None and (not number(value["lon"]) or not -180 <= value["lon"] <= 180):
        raise ValueError("Invalid coordinate field")
    if value["radius_m"] is not None and (
        not number(value["radius_m"]) or not 10 <= value["radius_m"] <= 2000
    ):
        raise ValueError("Invalid coordinate field")
    return {**value, "bssids": [b.lower() for b in points]}


def evidence(value):
    allowed = {"lat", "lon", "accuracy", "age_ms", "bssid", "rssi", "wifi_age_ms", "mock"}
    if not isinstance(value, dict) or set(value) - allowed:
        raise ValueError("Invalid context signals")
    for key in ("lat", "lon", "accuracy"):
        if value.get(key) is not None and not number(value[key]):
            raise ValueError("Invalid context number")
    for key in ("age_ms", "rssi", "wifi_age_ms"):
        if value.get(key) is not None and type(value[key]) is not int:
            raise ValueError("Invalid context integer")
    if value.get("mock") is not None and type(value["mock"]) is not bool:
        raise ValueError("Invalid mock indicator")
    if value.get("bssid") is not None and not bssid(value["bssid"]):
        raise ValueError("Invalid observed BSSID")
    return value


def assess(p, e):
    p, e = policy(p), evidence(e)
    if p["mode"] == "OFF":
        return "PASS"
    if e.get("mock") is True:
        return "MOCK_LOCATION"
    gps = "PASS"
    if not coordinates(e.get("lat"), e.get("lon")) or e.get("accuracy") is None or e.get("mock") is None:
        gps = "LOCATION_MISSING"
    elif e.get("age_ms") is None or not 0 <= e["age_ms"] <= 30000:
        gps = "LOCATION_STALE"
    elif p["radius_m"] is None or not 0 < e["accuracy"] <= min(100, p["radius_m"]):
        gps = "LOCATION_INACCURATE"
    elif p["lat"] is not None and p["lon"] is not None:
        a, b = math.radians(p["lat"]), math.radians(e["lat"])
        delta = math.radians(e["lon"] - p["lon"])
        h = math.sin((b - a) / 2) ** 2 + math.cos(a) * math.cos(b) * math.sin(delta / 2) ** 2
        distance = 6371000 * 2 * math.asin(math.sqrt(max(0, min(1, h))))
        if distance + e["accuracy"] > p["radius_m"]:
            gps = "OUTSIDE_RADIUS"
    wifi = "PASS"
    if not bssid(e.get("bssid")):
        wifi = "WIFI_MISSING"
    elif e.get("wifi_age_ms") is None or not 0 <= e["wifi_age_ms"] <= 30000:
        wifi = "WIFI_STALE"
    elif e["bssid"].lower() not in p["bssids"]:
        wifi = "WIFI_MISMATCH"
    elif p["min_rssi"] is not None and (
        e.get("rssi") is None or not -127 <= e["rssi"] <= -1 or e["rssi"] < p["min_rssi"]
    ):
        wifi = "WIFI_WEAK"
    if p["mode"] == "GPS":
        return gps
    if p["mode"] == "WIFI":
        return wifi
    if p["mode"] == "ANY":
        return (
            "PASS"
            if "PASS" in (gps, wifi)
            else gps
            if gps == "OUTSIDE_RADIUS"
            else wifi
            if wifi in {"WIFI_MISMATCH", "WIFI_WEAK"}
            else gps
        )
    return gps if gps != "PASS" else wifi
