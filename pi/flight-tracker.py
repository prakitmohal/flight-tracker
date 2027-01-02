import argparse
import math
import re
import signal
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import connections
import datetime
import sys
import time
from collections import namedtuple

import geopy.distance
import requests

import aeroapi
from identifiers import is_flight_number, is_registration
import board as board_module
import renderer
from display_files import DisplayFiles
import routes
import web_server

SLOW_OPERATION_LOG_THRESHOLD_SECONDS = 0.25
WEB_PORT = web_server.DEFAULT_PORT
FEED_GRACE_SECONDS = 15
MESSAGE_TIMEOUT_SECONDS = 59  # tar1090 seenTimeout plus one feeder refresh
HISTORY_TIMEOUT_SECONDS = 15 * 60
CALLSIGN_TIMEOUT_SECONDS = 10 * 60

############################################################

Plane = namedtuple("Plane", [
    "flightNum", "distance", "altitude", "aircraft", "airline",
    "lat", "lon", "track", "registration", "speed", "baro_rate",
    "type_code", "hex_code", "seen_pos", "has_callsign", "altitude_cached", "position_cached",
], defaults=("", "", None, False, False, False))
Message = namedtuple("Message", [
    "flightNum", "altitude", "airline", "aircraft", "origin",
    "destination", "track", "registration", "distance", "speed",
    "baro_rate", "type_code", "hex_code",
], defaults=(None, "", ""))


def is_high_altitude(altitude, threshold_ft):
    return renderer.is_numeric_altitude(altitude) and altitude >= threshold_ft


def _time_str_to_minutes(value):
    if not value:
        return None
    parts = value.strip().split(":")
    if len(parts) != 2:
        return None
    try:
        return int(parts[0]) * 60 + int(parts[1])
    except ValueError:
        return None


def is_display_scheduled(now, settings=None):
    if settings is None:
        settings = {}
    if settings.get("ignoreSchedule"):
        return True
    day = (now.weekday() + 1) % 7
    start = _time_str_to_minutes(settings.get(f"dispStart_{day}", "09:00"))
    end = _time_str_to_minutes(settings.get(f"dispEnd_{day}", "21:00"))
    if start is None or end is None or start == end:
        return False
    now_min = now.hour * 60 + now.minute
    if start < end:
        return start <= now_min < end
    return now_min >= start or now_min < end


def is_chime_scheduled(now, settings=None):
    if settings is None:
        settings = {}
    if not is_display_scheduled(now, settings):
        return False
    day = (now.weekday() + 1) % 7
    start = _time_str_to_minutes(settings.get(f"soundStart_{day}"))
    end = _time_str_to_minutes(settings.get(f"soundEnd_{day}"))
    if start is None or end is None:
        return False
    minute = now.hour * 60 + now.minute
    if start < end:
        return start <= minute < end
    # A wrapping interval covers both ends of this calendar day.
    # Equal endpoints allow sound throughout the display window.
    return minute >= start or minute < end


def flight_key(plane):
    return (
        (plane.flightNum or "").strip().upper(),
        (plane.registration or "").strip().upper(),
    )


def show_message(board, message, timings=None, *, new_flight=True,
                 signature=None, preview=None, chime_allowed=False):
    if signature is None:
        signature = renderer.display_signature(message)
    fields = dict(signature[0], newFlight=new_flight, chimeAllowed=chime_allowed)
    logo = renderer.load_logo(message)
    board.send_flight(fields, logo, timings=timings)
    if preview is not None:
        frame = renderer.render_fields(fields, logo, timings)
        preview.set_preview(frame, renderer.build_marquee_payload(message))


def display_flight_once(board, message, *, preview=None, chime_allowed=False):
    print(message)
    board.send_heartbeat(True)
    show_message(board, message, preview=preview, chime_allowed=chime_allowed)


def one_off_duration(now, settings):
    # A 30-second display can cross only one minute boundary, including midnight.
    if not is_display_scheduled(now, settings):
        return 0
    next_minute = now.replace(second=0, microsecond=0) + datetime.timedelta(minutes=1)
    if is_display_scheduled(next_minute, settings):
        return 30
    return min(30, (next_minute - now).total_seconds())


def show_snapshot(callsign, board, feeder_session, feeder_url, my_coords, state, settings):
    """Run on the tracker thread so normal updates cannot overwrite the snapshot."""
    response = feeder_session.get(feeder_url, timeout=10)
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict) or not isinstance(data.get("aircraft"), list):
        raise ValueError("Invalid aircraft feed")
    matches = parse_planes(data, my_coords, callsign=callsign)
    if not matches:
        return 0, f"No current position and altitude for {callsign} in the local feed."

    plane = matches[0]
    origin = destination = ""
    if is_flight_number(plane.flightNum, plane.registration):
        origin, destination = routes.lookup_route(callsign, plane.lat, plane.lon, plane.track)
        origin, destination = routes.apply_overrides(origin, destination)
    message = Message(
        plane.flightNum, plane.altitude, plane.airline, plane.aircraft, origin, destination,
        plane.track, plane.registration, plane.distance, plane.speed, plane.baro_rate,
        plane.type_code, plane.hex_code,
    )
    with state.board_lock:
        now = datetime.datetime.now()
        values = settings.get()
        duration = one_off_duration(now, values)
        if not duration:
            return 0, "Outside scheduled display hours. Flight not shown."
        if state.is_paused() or state.shutdown_requested.is_set():
            return 0, "Flight lookup interrupted."
        board.set_display_power(True)
        # A clear resets the ESP32 split-flap wheels to spaces.
        board.set_alert_border(False, False)
        state.set_border("off")
        display_flight_once(board, message, preview=state,
                            chime_allowed=is_chime_scheduled(now, values))

    return duration, f"Showing {callsign} for up to {duration:.0f} seconds."


def run_single_flight(callsign, board, feeder_session, feeder_url, my_coords, state, settings):
    active = settings.get()["trackingActive"]
    deadline = None
    requested = callsign
    while not state.shutdown_requested.is_set() and not state.is_paused():
        if requested:
            duration, status = show_snapshot(
                requested, board, feeder_session, feeder_url, my_coords, state, settings
            )
            if duration:
                callsign = requested
                deadline = time.monotonic() + duration
            elif deadline is None:
                return False, status, False
            # A missed replacement leaves the existing snapshot and deadline intact.
            state.lookup_status(status)

        remaining = deadline - time.monotonic()
        current = settings.get()
        if (remaining <= 0 or active != current["trackingActive"]
                or not is_display_scheduled(datetime.datetime.now(), current)):
            break
        state.wait(min(remaining, 1))
        requested = state.take_lookup()

    if deadline is None:
        return False, "Flight lookup interrupted.", False
    with state.board_lock:
        current = settings.get()
        handoff = (current["trackingActive"] and not state.is_paused()
                   and is_display_scheduled(datetime.datetime.now(), current))
        if not handoff and not state.is_paused():
            board.blank_screen()
            state.set_preview(None)
            board.set_display_power(False)
    return True, f"Finished showing {callsign}.", handoff


def valid_number(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def elevation_label(altitude_ft, distance_nm, antenna_m):
    """Approximate angle above the local horizontal for diagnostics only."""
    if antenna_m is None or not valid_number(altitude_ft):
        return "n/a"
    height_m = altitude_ft * 0.3048 - antenna_m
    if not distance_nm and not height_m:
        return "n/a"
    angle = math.degrees(math.atan2(height_m, distance_nm * 1852))
    return f"{angle:.2f} deg"


def switch_reason(previous_key, displayed, selected, rejected):
    if previous_key is None:
        return "initial" if selected else "outside_radius"
    if displayed is None:
        return rejected.get(previous_key, "missing_from_feed")
    if selected is None:
        return "outside_radius"
    if flight_key(selected) == previous_key:
        return "unchanged"
    return "closer_aircraft" if selected.distance < displayed.distance else "distance_tie"


def log_selection(timestamp, coords, antenna_m, plane, reason):
    stamp = datetime.datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %I:%M:%S %p")
    if plane is None:
        print(f"{stamp} No eligible aircraft switch_reason={reason}", flush=True)
        return
    bearing = routes.bearing(coords, (plane.lat, plane.lon))
    direction = f"{bearing:.1f} deg" if plane.distance else "n/a"
    angle = elevation_label(plane.altitude, plane.distance, antenna_m)
    print(stamp)
    print(plane, f"elevation={angle} bearing={direction} switch_reason={reason}", flush=True)


def adsb_row(entry):
    # tar1090 categorizes MLAT positions separately even on ADS-B addresses.
    source = entry.get("type")
    mlat = entry.get("mlat")
    if isinstance(mlat, list) and "lat" in mlat:
        return False
    if source is None:
        return entry.get("lat") is not None
    return isinstance(source, str) and source.startswith("adsb")


class AircraftHistory(dict):
    """Keep hidden aircraft available until tar1090's next history cleanup."""
    last_cleanup = None

    def expire(self, now):
        if self.last_cleanup is not None:
            if now < self.last_cleanup:
                self.clear()
            elif now - self.last_cleanup <= 60:
                return
        self.last_cleanup = now
        for address, row in list(self.items()):
            if not 0 <= now - row["last_seen"] <= HISTORY_TIMEOUT_SECONDS:
                del self[address]

    def missing_planes(self, now, present):
        """Keep absent rows visible only for the remaining message lifetime."""
        for address, row in self.items():
            if address in present:
                continue
            plane = row.get("plane")
            if plane is None:
                continue
            if not 0 <= now - row["last_seen"] < MESSAGE_TIMEOUT_SECONDS:
                del row["plane"]
                continue
            yield plane._replace(seen_pos=now - row["position"][2],
                                 position_cached=True, altitude_cached=plane.altitude != "")


def vertical_rate(entry):
    # A measured zero is meaningful and takes precedence over any fallback.
    for field in ("baro_rate", "geom_rate", "vert_rate"):
        if valid_number(entry.get(field)):
            return entry[field]
    return None


def parse_planes(data, my_coords, callsign=None, *, rejected=None, live_cache=None):
    # Live selection mirrors tar1090. Manual lookup still uses the raw snapshot.
    if live_cache is not None:
        now = float(data["now"])
        live_cache.expire(now)
        present = set()
    flight_data = []
    for entry in data.get("aircraft", []):
        if not isinstance(entry, dict):
            continue
        hex_code = entry.get("hex") if isinstance(entry.get("hex"), str) else ""
        address = hex_code.lower()
        # An explicit stale, invalid or non-ADS-B row supersedes a previous
        # snapshot too. Only completely absent aircraft can use missing_planes.
        if live_cache is not None:
            present.add(address)
            if address in live_cache:
                live_cache[address].pop("plane", None)
        if any(entry.get(k) is not None and not isinstance(entry[k], str)
               for k in ("flight", "r", "desc", "t", "ownOp")):
            continue
        flight_num = (entry.get("flight") or "").strip()
        if live_cache is not None and flight_num == "@@@@@@@@":
            flight_num = ""
        has_callsign = bool(flight_num)
        registration = (entry.get("r") or "").strip()
        if is_registration(flight_num, registration):
            flight_num = registration
            if callsign and not is_registration(callsign, registration):
                continue
        elif callsign and flight_num.upper() != callsign:
            continue

        age = entry.get("seen", entry.get("seen_pos", 0))
        if rejected is not None:
            key = (flight_num.upper(), registration.upper())
            rejected[key] = ("stale_message" if valid_number(age) and age >= MESSAGE_TIMEOUT_SECONDS
                             else "invalid_data")
        if not valid_number(age) or not 0 <= age < MESSAGE_TIMEOUT_SECONDS:
            continue
        lat, lon = entry.get("lat"), entry.get("lon")
        altitude = entry.get("alt_baro")
        cached_alt = cached_pos = False
        seen_pos = entry.get("seen_pos")
        if live_cache is not None:
            if not adsb_row(entry):
                if rejected is not None:
                    rejected[key] = "not_adsb"
                continue
            row = {}
            if re.fullmatch(r"~?[0-9a-f]{6}", address):
                row = live_cache.setdefault(address, {})
                previous_reg = row.get("registration", "")
                if registration and previous_reg and not is_registration(registration, previous_reg):
                    row.clear()
                row["last_seen"] = now - age
                if registration:
                    row["registration"] = registration

            # tar1090 timestamps the last supplied flight field independently
            # of message age. Reading a saved callsign never renews it.
            if has_callsign:
                row["callsign"] = flight_num
                row["flight_time"] = now
            elif "callsign" in row:
                if entry.get("flight") is not None or now - row["flight_time"] > CALLSIGN_TIMEOUT_SECONDS:
                    del row["callsign"]
                else:
                    flight_num = row["callsign"]
                    registration = registration or row.get("registration", "")

            # Position and altitude survive gaps until the entire record expires.
            if lat is None and lon is None and "position" in row:
                lat, lon, position_time = row["position"]
                seen_pos = now - position_time
                cached_pos = True
            if altitude is None:
                altitude = entry.get("altitude")
            if altitude is None:
                altitude = entry.get("alt_geom")
            if altitude == "ground" or valid_number(altitude):
                row["altitude"] = altitude
            elif altitude is None:
                cached_alt = "altitude" in row
                altitude = row.get("altitude", "")

            if not flight_num:
                flight_num = registration = hex_code.upper()
            if not flight_num:
                continue

        if not (valid_number(lat) and -90 <= lat <= 90
                and valid_number(lon) and -180 <= lon <= 180):
            continue
        if live_cache is not None and not cached_pos:
            row["position"] = lat, lon, now - (seen_pos if valid_number(seen_pos) else age)
        if altitude != "ground" and not valid_number(altitude) and not (
                live_cache is not None and altitude == ""):
            continue
        if any(entry.get(k) is not None and not valid_number(entry[k])
               for k in ("track", "gs")):
            continue

        if rejected is not None:
            rejected.pop(key, None)
        # OpenLayers uses a spherical Earth with a mean radius of 6371.0088 km.
        distance = geopy.distance.great_circle(my_coords, (lat, lon), radius=6371.0088).nm
        plane = Plane(
            flight_num, distance, altitude,
            entry.get("desc") or entry.get("t"), entry.get("ownOp"),
            lat, lon, entry.get("track"), registration, entry.get("gs"),
            vertical_rate(entry), entry.get("t") or "",
            hex_code, seen_pos, has_callsign, cached_alt, cached_pos,
        )
        flight_data.append(plane)
        if live_cache is not None and address in live_cache:
            row["plane"] = plane
    if live_cache is not None:
        flight_data.extend(live_cache.missing_planes(now, present))
    return flight_data


def clear_flight(board):
    try:
        board.set_alert_border(False, False)
    except requests.RequestException as exc:
        print("Could not clear alert border:", exc)
        board.blank_screen()
        return False
    return board.blank_screen()


def shutdown_board(board):
    try:
        clear_flight(board)
        board.set_display_power(False)
    except requests.RequestException as exc:
        print("Could not power down display:", exc)
    finally:
        board.session.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--blank", action="store_true",
        help="blank the LED display and exit",
    )
    args = parser.parse_args()

    tracker_settings = web_server.TrackerSettings()
    feeder_session = requests.Session()
    if args.blank:
        values = tracker_settings.get()
        if not values["matrixHost"]:
            parser.error("Configure the required devices in Connections first")
        board = board_module.BoardClient(connections.board_url(values))
        return 0 if board.blank_screen() else 1

    tracker_state = web_server.TrackerState()
    tracker_settings.startup()
    sys.stdout = web_server.Tee(web_server.log_sink, sys.stdout)

    try:
        server = web_server.start_in_background(
            port=WEB_PORT,
            tracker_state=tracker_state,
            tracker_settings=tracker_settings,
        )
    except OSError as e:
        print(f"Web UI failed to start on port {WEB_PORT}: {e}")
        return 1

    previous = signal.signal(signal.SIGTERM, lambda *_: tracker_state.request_shutdown())
    try:
        with ExitStack() as cleanup:
            cleanup.callback(feeder_session.close)
            cleanup.callback(server.server_close)
            cleanup.callback(server.shutdown)
            board_cleanup = cleanup.enter_context(ExitStack())
            track(tracker_state, tracker_settings, feeder_session, board_cleanup)
    except KeyboardInterrupt:
        print("Stopping tracker.")
    finally:
        signal.signal(signal.SIGTERM, previous)
    return 0


def track(tracker_state, tracker_settings, feeder_session, board_cleanup):
    worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="aeroapi")
    try:
        _track(tracker_state, tracker_settings, feeder_session, board_cleanup, worker)
    finally:
        worker.shutdown(cancel_futures=True)


def _track(tracker_state, tracker_settings, feeder_session, board_cleanup, worker):
    display_files = DisplayFiles()
    live_cache = AircraftHistory()
    pending_routes = {}
    lookup_settings = None
    board = None
    feeder_url = None
    my_coords = None
    routes_loaded = False
    displayed_flight_key = None
    last_display_signature = None
    alert_state = None
    aeroapi_alert_active = False
    aeroapi_routes = {}
    display_power_active = None
    snapshot_on_board = False
    tracking_was_active = False
    stopped_initialized = False
    stopped_announced = False
    scheduled_paused_announced = False
    failed_since = None
    cleared = False
    while not tracker_state.shutdown_requested.is_set():
        iteration_started = time.monotonic()
        timings = {
            "route": 0.0,
            "render": 0.0,
            "encode": 0.0,
            "board_post": 0.0,
            "alert_post": 0.0,
            "power_post": 0.0,
            "heartbeat_post": 0.0,
        }

        current_time = datetime.datetime.now()
        current_settings = tracker_settings.get()
        alert_distance_nm = current_settings["alertDistanceNm"]
        high_altitude_ft = current_settings["highAltitudeFt"]
        aeroapi_enabled = current_settings["aeroapiEnabled"]
        show_all_flights = current_settings["showAllFlights"]
        refresh_interval_seconds = current_settings["refreshIntervalSeconds"]
        display_scheduled = is_display_scheduled(current_time, current_settings)
        chime_scheduled = is_chime_scheduled(current_time, current_settings)

        if not current_settings["trackingActive"] or not display_scheduled:
            tracker_state.set_preview(None)
            tracker_state.set_feeder_error(None)
            failed_since = None
            cleared = False

        lookup = tracker_state.take_lookup()
        if lookup and (not display_scheduled or not connections.ready(current_settings)
                       or tracker_state.is_paused()):
            reason = ("Outside scheduled display hours." if not display_scheduled else
                      "Resume tracking after the current panel test first." if tracker_state.is_paused()
                      else "Configure the feeder and matrix first.")
            tracker_state.lookup_status(reason)
            lookup = None

        if not connections.ready(current_settings):
            tracker_state.wait(1)
            continue

        next_board = connections.board_url(current_settings)
        next_feed = connections.feeder_url(current_settings) + "/aircraft.json"
        if board is None or board.base_url != next_board or feeder_url != next_feed:
            if board is not None:
                board_cleanup.close()
            board = board_module.BoardClient(next_board)
            board_cleanup.callback(shutdown_board, board)
            tracker_state.scroll_speed = None
            tracker_state.set_preview(None)
            failed_since = None
            cleared = False
            tracker_state.set_feeder_error(None)
            snapshot_on_board = False
            live_cache = AircraftHistory()
            feeder_url = next_feed
            my_coords = None
            display_power_active = None
            stopped_initialized = not current_settings["trackingActive"]
            displayed_flight_key = last_display_signature = alert_state = None
            aeroapi_routes.clear()
            aeroapi_alert_active = False
        if lookup:
            try:
                if my_coords is None:
                    my_coords, antenna_m = connections.receiver_site(current_settings)
                if not routes_loaded:
                    renderer.init_font()
                    routes.init()
                    routes_loaded = True
                display_files.poll(iteration_started)
                changed, result, handoff = run_single_flight(
                    lookup, board, feeder_session, feeder_url, my_coords, tracker_state, tracker_settings
                )
            except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
                print("Flight lookup failed:", exc)
                changed, handoff = True, False
                result = f"Could not show {lookup}. Check the feeder and matrix connections."
            tracker_state.lookup_status(result)
            if not changed:
                continue
            displayed_flight_key = last_display_signature = alert_state = None
            snapshot_on_board = handoff
            display_power_active = True if handoff else None
            stopped_initialized = False
            aeroapi_alert_active = False
            continue

        aeroapi_key = current_settings["aeroApiKey"]
        aeroapi_quota = current_settings["aeroApiQuota"]

        stopped = not current_settings["trackingActive"]
        settings_key = (feeder_url, next_board, aeroapi_enabled, aeroapi_key, aeroapi_quota, stopped)
        if settings_key != lookup_settings:
            for future in pending_routes.values():
                future.cancel()
            pending_routes.clear()
            lookup_settings = settings_key
        if (stopped or not display_scheduled) and (
            display_power_active or (stopped and not stopped_initialized)
        ):
            with tracker_state.board_lock:
                try:
                    clear_flight(board)
                    board.set_display_power(False)
                except requests.RequestException as e:
                    print("Board display power update failed:", e)
            snapshot_on_board = False
            display_power_active = False
            stopped_initialized = True
            displayed_flight_key = last_display_signature = alert_state = None
            aeroapi_alert_active = False
            tracker_state.set_border("off")

        if stopped:
            if tracking_was_active:
                print("Tracking stopped.")
                tracking_was_active = False
            elif not stopped_announced:
                print("Tracking is stopped. Start it from the Dashboard.")
                stopped_announced = True
            tracker_state.wait(0.5)
            continue

        if not tracking_was_active:
            print("Tracking started.")
            tracking_was_active = True

        if not display_scheduled:
            if not scheduled_paused_announced:
                print("Outside scheduled display hours; pausing.")
                scheduled_paused_announced = True
            tracker_state.wait(max(0, refresh_interval_seconds))
            continue

        scheduled_paused_announced = False

        if my_coords is None:
            try:
                my_coords, antenna_m = connections.receiver_site(current_settings)
            except (OSError, KeyError, TypeError, ValueError, OverflowError):
                tracker_state.set_feeder_error("Cannot read the receiver location.")
                print("Could not read receiver location. Retrying in 5 seconds.")
                tracker_state.wait(5)
                continue
        if not routes_loaded:
            renderer.init_font()
            routes.init()
            routes_loaded = True
            continue

        if display_files.poll(iteration_started):
            # Logo pixels can change even when all transmitted text is identical.
            last_display_signature = None

        resumed = tracker_state.consume_resume()
        if resumed:
            snapshot_on_board = False
            tracker_state.set_preview(None)
            displayed_flight_key = None
            last_display_signature = None
            alert_state = None
        paused = tracker_state.is_paused()

        heartbeat_started = time.monotonic()
        try:
            board.send_heartbeat(display_scheduled)
        except requests.RequestException as e:
            print("Board heartbeat failed:", e)
            tracker_state.set_preview(None)
            display_power_active = None
            alert_state = None
            tracker_state.wait(max(1, refresh_interval_seconds))
            continue
        timings["heartbeat_post"] = time.monotonic() - heartbeat_started

        if paused:
            tracker_state.wait(
                max(0, refresh_interval_seconds - (time.monotonic() - iteration_started))
            )
            continue

        if display_scheduled != display_power_active:
            if not display_scheduled:
                board.blank_screen()
            power_started = time.monotonic()
            try:
                board.set_display_power(display_scheduled)
            except requests.RequestException as e:
                print("Board display power update failed:", e)
            else:
                display_power_active = display_scheduled
                displayed_flight_key = None
                last_display_signature = None
                if display_scheduled:
                    board.blank_screen()
            timings["power_post"] = time.monotonic() - power_started

        fetch_started = time.monotonic()
        timeout = 10
        if failed_since is not None and not cleared:
            # Keep a retry from blocking past the display's grace period.
            timeout = min(timeout, FEED_GRACE_SECONDS - (fetch_started - failed_since))
        if timeout <= 0:
            timeout = 10
            with tracker_state.board_lock:
                if not tracker_state.is_paused():
                    cleared = clear_flight(board)
                    tracker_state.set_preview(None)
                    displayed_flight_key = last_display_signature = alert_state = None
                    aeroapi_alert_active = False
        try:
            response = feeder_session.get(feeder_url, timeout=timeout)
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict) or not isinstance(data.get("aircraft"), list):
                raise ValueError("Invalid aircraft feed")
            timestamp = float(data["now"])
            if not math.isfinite(timestamp) or abs(time.time() - timestamp) > FEED_GRACE_SECONDS:
                raise ValueError("Aircraft timestamp is stale or clocks disagree")
            fetch_seconds = time.monotonic() - fetch_started
            scan_started = time.monotonic()
            rejected = {}
            flight_data = parse_planes(data, my_coords, rejected=rejected, live_cache=live_cache)
        except (requests.RequestException, ValueError, TypeError, KeyError, OverflowError) as e:
            if snapshot_on_board:
                with tracker_state.board_lock:
                    if not tracker_state.is_paused() and board.blank_screen():
                        snapshot_on_board = False
                        tracker_state.set_preview(None)
            tracker_state.set_feeder_error("No fresh aircraft data received.")
            if failed_since is None:
                print("Could not read aircraft feeder:", e)
                failed_since = fetch_started
            remaining = FEED_GRACE_SECONDS - (time.monotonic() - failed_since)
            retry = min(refresh_interval_seconds, 5)
            if remaining > 0:
                retry = min(retry, remaining)
            elif not cleared and fetch_started - failed_since < FEED_GRACE_SECONDS:
                retry = 0
            tracker_state.wait(retry)
            continue
        tracker_state.set_feeder_error(None)
        failed_since = None
        cleared = False

        selected_plane = None
        closest = min(flight_data, key=lambda plane: plane.distance, default=None)
        nearby = closest is not None and closest.distance <= alert_distance_nm

        displayed_plane = next(
            (plane for plane in flight_data
             if flight_key(plane) == displayed_flight_key),
            None,
        ) if displayed_flight_key is not None else None

        if closest is not None:
            if show_all_flights:
                selected_plane = closest
            elif nearby:
                displayed_is_nearby = (
                    displayed_plane is not None
                    and displayed_plane.distance <= alert_distance_nm
                )
                selected_plane = (
                    displayed_plane
                    if displayed_is_nearby
                    and displayed_plane.distance <= closest.distance
                    else closest
                )

        if closest is not None or displayed_flight_key is not None:
            reason = "paused" if paused else switch_reason(
                displayed_flight_key, displayed_plane, selected_plane, rejected)
            log_selection(timestamp, my_coords, antenna_m, selected_plane or closest, reason)

        new_flight = (
            selected_plane is not None
            and flight_key(selected_plane) != displayed_flight_key
        )
        high_altitude_alert = (
            nearby and closest is not None and is_high_altitude(closest.altitude, high_altitude_ft)
        )

        scan_seconds = time.monotonic() - scan_started
        present_flight_keys = {flight_key(plane) for plane in flight_data}
        aeroapi_routes = {
            key: route for key, route in aeroapi_routes.items()
            if key in present_flight_keys
        }

        # Only the refresh loop owns the route cache and updates the board.
        for key, future in list(pending_routes.items()):
            if key not in present_flight_keys:
                future.cancel()
            elif not future.done():
                continue
            else:
                try:
                    route = future.result()
                except (requests.RequestException, ValueError) as e:
                    print("AeroAPI lookup failed:", e)
                else:
                    if route is not None:
                        aeroapi_routes[key] = route
            del pending_routes[key]

        border_active = nearby and display_scheduled
        high_altitude_alert = border_active and high_altitude_alert

        alert_started = time.monotonic()
        next_alert_state = (
            "high_altitude" if high_altitude_alert
            else "normal" if border_active
            else "off"
        )
        with tracker_state.board_lock:
            paused = tracker_state.is_paused()
            if not paused and next_alert_state != alert_state:
                try:
                    board.set_alert_border(
                        border_active,
                        border_active and chime_scheduled and not high_altitude_alert,
                        high_altitude_alert,
                    )
                except requests.RequestException as e:
                    print("Board proximity alert failed:", e)
                else:
                    alert_state = next_alert_state
                    tracker_state.set_border(alert_state)
        timings["alert_post"] = time.monotonic() - alert_started

        has_flight_number = selected_plane is not None and is_flight_number(
            selected_plane.flightNum, selected_plane.registration
        )
        if (
            has_flight_number and aeroapi_enabled
            and border_active
            and not high_altitude_alert
            and not aeroapi_alert_active
        ):
            route_key = flight_key(selected_plane)
            if route_key not in aeroapi_routes and route_key not in pending_routes:
                pending_routes[route_key] = worker.submit(
                    aeroapi.lookup_route_if_allowed, aeroapi_key, aeroapi_quota,
                    selected_plane.flightNum, selected_plane.registration,
                    report=tracker_settings.record_usage,
                )
        aeroapi_alert_active = (
            has_flight_number and aeroapi_enabled and border_active and not high_altitude_alert
        )

        display_started = time.monotonic()
        if paused:
            pass
        elif display_scheduled and selected_plane is not None:
            flight_num = selected_plane.flightNum
            origin = ""
            destination = ""

            if has_flight_number:
                aeroapi_route = (
                    None if high_altitude_alert or not aeroapi_enabled
                    else aeroapi_routes.get(flight_key(selected_plane))
                )
                if aeroapi_route is not None:
                    origin, destination = aeroapi_route
                else:
                    route_started = time.monotonic()
                    origin, destination = routes.lookup_route(
                        flight_num, selected_plane.lat, selected_plane.lon,
                        selected_plane.track,
                    )
                    timings["route"] = time.monotonic() - route_started
                origin, destination = routes.apply_overrides(origin, destination)

            message = Message(
                flight_num, selected_plane.altitude, selected_plane.airline,
                selected_plane.aircraft, origin, destination,
                selected_plane.track, selected_plane.registration,
                selected_plane.distance, selected_plane.speed,
                selected_plane.baro_rate, selected_plane.type_code, selected_plane.hex_code,
            )

            with tracker_state.board_lock:
                if not tracker_state.is_paused():
                    try:
                        signature = renderer.display_signature(message)
                        if new_flight or signature != last_display_signature:
                            if new_flight:
                                print("\nGathering info on flight", flight_num)
                            show_message(board, message, timings=timings, new_flight=new_flight,
                                         signature=signature, preview=tracker_state,
                                         chime_allowed=chime_scheduled)
                            snapshot_on_board = False
                            displayed_flight_key = flight_key(selected_plane)
                            last_display_signature = signature
                    except requests.RequestException as e:
                        print("Board update failed:", e)
                        tracker_state.set_preview(None)
                        displayed_flight_key = None
                        last_display_signature = None
        elif display_scheduled and (snapshot_on_board or last_display_signature is not None or resumed):
            with tracker_state.board_lock:
                if not tracker_state.is_paused() and board.blank_screen():
                    snapshot_on_board = False
                    tracker_state.set_preview(None)
                    displayed_flight_key = None
                    last_display_signature = None
        elif not display_scheduled:
            displayed_flight_key = None
            last_display_signature = None

        display_seconds = time.monotonic() - display_started
        iteration_seconds = time.monotonic() - iteration_started
        slow_component, slow_seconds = max(timings.items(), key=lambda item: item[1])
        if (
            iteration_seconds > refresh_interval_seconds
            or slow_seconds >= SLOW_OPERATION_LOG_THRESHOLD_SECONDS
        ):
            summary = (
                f"Refresh overrun {iteration_seconds:.2f}s"
                if iteration_seconds > refresh_interval_seconds
                else (
                    f"Slow update: {slow_component} took {slow_seconds:.2f}s "
                    f"(loop {iteration_seconds:.2f}s)"
                )
            )
            print(
                f"{summary} "
                f"(feeder {fetch_seconds:.2f}s, scan {scan_seconds:.2f}s, "
                f"display {display_seconds:.2f}s; "
                f"route {timings['route']:.2f}s, "
                f"preview {timings['render']:.2f}s, "
                f"encode {timings['encode']:.2f}s, "
                f"flight POST {timings['board_post']:.2f}s, "
                f"alert GET {timings['alert_post']:.2f}s, "
                f"power GET {timings['power_post']:.2f}s, "
                f"heartbeat GET {timings['heartbeat_post']:.2f}s)"
            )
        tracker_state.wait(max(0, refresh_interval_seconds - iteration_seconds))


if __name__ == "__main__":
    raise SystemExit(main())
