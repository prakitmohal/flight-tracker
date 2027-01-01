"""Connection settings shared by the tracker and web UI."""
import configparser
import ipaddress
import math
import re
from urllib.parse import urlsplit

import requests

DEFAULTS = {
    "feederHost": "", "feederPort": "", "matrixHost": "matrix-driver.local",
    "aeroApiKey": "", "aeroApiQuota": "",
}


def text(value):
    if not isinstance(value, str) or not value.isascii() or not value.isprintable():
        raise ValueError("Expected plain text")
    return value.strip()


def port(value):
    value = text(str(value))
    if value and (not value.isdigit() or not 1 <= int(value) <= 65535):
        raise ValueError("Port must be between 1 and 65535")
    return value


def host(value):
    value = text(value)
    if not value:
        return ""
    if re.fullmatch(r"[0-9.]+", value):
        return str(ipaddress.IPv4Address(value))
    if len(value) > 253 or not all(
        re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", part)
        for part in value.split(".")
    ):
        raise ValueError("Enter a hostname or IPv4 address without http:// or a path")
    return value


def matrix(value):
    name, sep, number = text(value).partition(":")
    name = host(name)
    if sep and not (name and port(number)):
        raise ValueError("Invalid matrix address")
    return name + sep + number.strip()


def quota(value):
    value = text(str(value))
    if value and (not re.fullmatch(r"[0-9]+(?:[.][0-9]+)?", value)
                  or not math.isfinite(float(value))):
        raise ValueError("Enter a non-negative spending threshold")
    return value


VALIDATORS = dict(feederHost=host, feederPort=port, matrixHost=matrix,
                  aeroApiKey=text, aeroApiQuota=quota)


def migrate(path):
    if not path.exists():
        return {}
    legacy = configparser.ConfigParser(interpolation=None)
    try:
        with path.open(encoding="utf-8-sig") as f:
            legacy.read_file(f)
        old = legacy["settings"]
        feeder = urlsplit("//" + old.get("localIp", ""))
        board = old.get("boardUrl", "") or "http://matrix-driver.local"
        values = dict(feederHost=feeder.hostname or "",
                      feederPort=str(feeder.port or 80) if feeder.hostname else "",
                      matrixHost=urlsplit(board).netloc,
                      aeroApiKey=old.get("aeroApiKey", ""),
                      aeroApiQuota=old.get("aeroApiQuota", ""))
        return {k: VALIDATORS[k](v) for k, v in values.items()}
    except (OSError, configparser.Error, KeyError, ValueError):
        print("Could not import legacy settings. Configure devices in Connections.")
        return {}


def ready(values):
    return all(values[k] for k in ("feederHost", "feederPort", "matrixHost"))


def board_url(values):
    return "http://" + values["matrixHost"] if values["matrixHost"] else ""


def feeder_url(values):
    return f"http://{values['feederHost']}:{values['feederPort']}/data"


def read_json(url):
    response = requests.get(url, timeout=5, allow_redirects=False)
    response.raise_for_status()
    return response.json()


def location(values):
    data = read_json(feeder_url(values) + "/receiver.json")
    lat, lon = float(data["lat"]), float(data["lon"])
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("Invalid coordinates")
    return lat, lon


def receiver_site(values):
    """Pair the required receiver coordinates with optional ADSB.im altitude (m)."""
    coords = location(values)
    try:
        response = requests.get(f"http://{values['feederHost']}/api/base_info",
                                timeout=2, allow_redirects=False)
        response.raise_for_status()
        raw = response.json()["alt"]
        if isinstance(raw, bool):
            return coords, None
        altitude = float(raw)
        return coords, altitude if math.isfinite(altitude) else None
    except (requests.RequestException, KeyError, TypeError, ValueError, OverflowError):
        return coords, None


def probe(device, values):
    if device == "feeder" and values["feederHost"] and values["feederPort"]:
        location(values)
        if isinstance(read_json(feeder_url(values) + "/aircraft.json")["aircraft"], list):
            return "Feeder connected"
    elif device == "matrix" and values["matrixHost"]:
        if "on" in read_json(board_url(values) + "/status"):
            return "Matrix connected"
    raise ValueError("Incomplete configuration or invalid response")
