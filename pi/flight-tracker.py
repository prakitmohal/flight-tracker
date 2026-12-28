import argparse
import configparser
import datetime
import sys
import time
from collections import namedtuple

import geopy.distance
import requests

import aeroapi
import board as board_module
import renderer
import routes
import web_server

##########################################################
# User Configurable Settings

# Alert distance and high-altitude cutoff are configured in the web UI (saved in settings.json).

# Set False to disable all AeroAPI network lookups.
AEROAPI_ENABLED = False

# Schedule uses the Raspberry Pi's local timezone.
DISPLAY_END_TIME = datetime.time(21, 0)

# How often to refresh the display, in seconds.
refresh_interval_seconds = 5
SLOW_OPERATION_LOG_THRESHOLD_SECONDS = 0.25
WEB_PORT = web_server.DEFAULT_PORT

############################################################

FEEDER_DATA_PATH = "/data/aircraft.json"
RECEIVER_DATA_PATH = "/data/receiver.json"
BOARD_URL = "http://matrix-driver.local"

Plane = namedtuple("Plane", [
    "flightNum", "distance", "altitude", "aircraft", "airline",
    "lat", "lon", "track", "registration", "speed", "baro_rate",
])
Message = namedtuple("Message", [
    "flightNum", "altitude", "airline", "aircraft", "origin",
    "destination", "track", "registration", "distance", "speed",
    "baro_rate",
], defaults=(None,))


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
    quiet_start = _time_str_to_minutes(settings.get(f"chimeQuietStart_{day}", ""))
    quiet_end = _time_str_to_minutes(settings.get(f"chimeQuietEnd_{day}", ""))
    if quiet_start is None or quiet_end is None or quiet_start == quiet_end:
        return True
    now_min = now.hour * 60 + now.minute
    if quiet_start < quiet_end:
        quiet = quiet_start <= now_min < quiet_end
    else:
        quiet = now_min >= quiet_start or now_min < quiet_end
    return not quiet


def flight_key(plane):
    return (
        (plane.flightNum or "").strip().upper(),
        (plane.registration or "").strip().upper(),
    )


def show_message(board, message, duration=None, timings=None):
    frame = renderer.render(message, timings=timings)
    board.send_frame(frame, timings=timings)
    marquee = renderer.build_marquee_payload(message)
    if marquee is not None:
        params, payload_hex = marquee
        board.send_marquee(params, payload_hex, timings=timings)
    if duration is not None:
        time.sleep(duration)


def display_flight_once(board, message, display_duration=0):
    print(message)
    try:
        show_message(board, message, display_duration)
    except requests.RequestException as e:
        print("Board update failed:", e)


def load_config():
    key_config = configparser.ConfigParser()
    key_config.read("keys.ini")
    k = key_config["settings"]
    config = {
        "aeroapi_key": k.get("aeroApiKey", "").strip(),
        "aeroapi_quota": k.get("aeroApiQuota", "").strip(),
        "feeder_url": "http://" + k["localIp"] + FEEDER_DATA_PATH,
        "location_url": "http://" + k["localIp"] + RECEIVER_DATA_PATH,
        "board_url": k.get("boardUrl", BOARD_URL).strip() or BOARD_URL,
    }
    location_url = config["location_url"]
    try:
        response = requests.get(location_url, timeout=10)
        response.raise_for_status()
        receiver = response.json()
        config["my_coords"] = (float(receiver["lat"]), float(receiver["lon"]))
        print("Location is lat/lon:", config["my_coords"])
        
    except (requests.RequestException, KeyError, TypeError, ValueError) as e:
        raise RuntimeError("Could not read receiver location from feeder") from e
    return config


def run_single_flight(callsign, board, feeder_session, feeder_url, my_coords, parser):
    flight_run_time = datetime.datetime.now()
    if not is_display_scheduled(flight_run_time):
        print("The display is outside its scheduled hours; one-off display skipped.")
        return 0
    try:
        board.set_display_power(True)
    except requests.RequestException as e:
        print("Board display power update failed:", e)
        return 1
    board.blank_screen()
    try:
        response = feeder_session.get(feeder_url, timeout=10)
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError) as e:
        print("Could not read aircraft feeder:", e)
        return 1

    callsign = callsign.strip().upper()
    if not callsign:
        parser.error("--flight requires a non-empty callsign")

    aircraft_data = next(
        (plane for plane in data.get("aircraft", [])
         if (plane.get("flight") or "").strip().upper() == callsign),
        None,
    )

    if aircraft_data is None:
        print(f"{callsign} was not found in the current ADS-B feed.")
        return 1
    if any(aircraft_data.get(key) is None for key in ("lat", "lon", "alt_baro")):
        print(f"{callsign} is in the feed but is missing position or altitude data.")
        return 1

    origin, destination = routes.lookup_route(
        callsign, aircraft_data["lat"], aircraft_data["lon"],
        aircraft_data.get("track"),
    )
    origin, destination = routes.apply_overrides(origin, destination)
    distance = round(geopy.distance.distance(
        my_coords, (aircraft_data["lat"], aircraft_data["lon"])).nm, 1)
    message = Message(
        callsign,
        aircraft_data["alt_baro"],
        aircraft_data.get("ownOp"),
        aircraft_data.get("desc") or aircraft_data.get("t"),
        origin,
        destination,
        aircraft_data.get("track"),
        aircraft_data.get("r"),
        distance,
        aircraft_data.get("gs"),
        aircraft_data.get("baro_rate"),
    )
    flight_run_time = datetime.datetime.now()
    if not is_display_scheduled(flight_run_time):
        print("The display schedule ended before the one-off flight was ready.")
        board.blank_screen()
        try:
            board.set_display_power(False)
        except requests.RequestException as e:
            print("Board display power update failed:", e)
        return 0

    display_end = datetime.datetime.combine(
        flight_run_time.date(), DISPLAY_END_TIME
    )
    display_duration = min(
        30, max(0, (display_end - flight_run_time).total_seconds())
    )
    display_flight_once(board, message, display_duration=display_duration)
    if not is_display_scheduled(datetime.datetime.now()):
        board.blank_screen()
        try:
            board.set_display_power(False)
        except requests.RequestException as e:
            print("Board display power update failed:", e)
    return 0


def parse_planes(data, my_coords):
    flight_data = []
    for entry in data["aircraft"]:
        if "lat" in entry and "alt_baro" in entry:
            flight_num = (entry.get("flight") or "").strip()
            if not flight_num:
                flight_num = (entry.get("r") or "").strip()

            data_coords = (entry["lat"], entry["lon"])
            distance = round(geopy.distance.distance(my_coords, data_coords).nm, 1)
            aircraft = entry.get("desc") or entry.get("t")
            airline = entry.get("ownOp")

            flight_data.append(Plane(
                flight_num, distance, entry["alt_baro"], aircraft, airline,
                data_coords[0], data_coords[1], entry.get("track"),
                entry.get("r"), entry.get("gs"), entry.get("baro_rate"),
            ))
    return flight_data


def push_incremental_update(board, frame, signature, last_signature, timings):
    if (
        last_signature is None
        or signature[1] != last_signature[1]
        or signature[6:] != last_signature[6:]
    ):
        board.send_frame(frame, preserve_marquee=True, timings=timings)
        return

    flight_line_changed = (
        signature[0] != last_signature[0]
        or signature[2] != last_signature[2]
    )
    altitude_heading_changed = signature[3:5] != last_signature[3:5]
    route_changed = signature[5] != last_signature[5]
    top_box = (renderer.DYNAMIC_TEXT_X, 0, renderer.W, renderer.ROUTE_Y - 5)
    route_box = (
        renderer.DYNAMIC_TEXT_X, renderer.ROUTE_Y - 5,
        renderer.W, renderer.ROUTE_REGION_BOTTOM,
    )

    if route_changed and (flight_line_changed or altitude_heading_changed):
        board.send_dynamic_region(frame, top_box, timings=timings)
        board.send_region(frame, route_box, timings=timings)
    elif route_changed:
        board.send_region(frame, route_box, timings=timings)
    elif flight_line_changed or altitude_heading_changed:
        board.send_dynamic_region(frame, top_box, timings=timings)


def main():
    parser = argparse.ArgumentParser()
    display_mode = parser.add_mutually_exclusive_group()
    display_mode.add_argument(
        "--flight", metavar="CALLSIGN",
        help="look up a callsign in the current ADS-B feed and display it once",
    )
    display_mode.add_argument(
        "--blank", action="store_true",
        help="blank the LED display and exit",
    )
    args = parser.parse_args()

    config = load_config()
    aeroapi_key = config["aeroapi_key"]
    aeroapi_quota = config["aeroapi_quota"]
    feeder_url = config["feeder_url"]
    my_coords = config["my_coords"]
    board_url = config["board_url"]

    board = board_module.BoardClient(board_url, width=renderer.W, height=renderer.H)
    feeder_session = requests.Session()

    if args.blank:
        if board.blank_screen():
            print("Board blanked.")
            return 0
        return 1

    renderer.init_font()
    routes.init()

    if args.flight:
        return run_single_flight(
            args.flight, board, feeder_session, feeder_url, my_coords, parser
        )

    displayed_flight_key = None
    last_display_signature = None
    alert_state = None
    aeroapi_alert_active = False
    aeroapi_routes = {}
    display_power_active = None
    tracking_was_active = False
    stopped_initialized = False
    stopped_announced = False
    scheduled_paused_announced = False
    tracker_state = web_server.TrackerState()
    tracker_settings = web_server.TrackerSettings()
    autostart = tracker_settings.get().get("trackingAutostart", True)
    tracker_settings.update({"trackingActive": autostart})
    if autostart:
        tracker_state.wake()
    sys.stdout = web_server.Tee(web_server.log_sink, sys.stdout)

    try:
        web_server.start_in_background(
            board_url,
            port=WEB_PORT,
            tracker_state=tracker_state,
            tracker_settings=tracker_settings,
        )
    except OSError as e:
        print(f"Web UI failed to start on port {WEB_PORT}: {e}")

    while True:
        iteration_started = time.monotonic()
        timings = {
            "route": 0.0,
            "render": 0.0,
            "encode": 0.0,
            "board_post": 0.0,
            "marquee_post": 0.0,
            "region_encode": 0.0,
            "region_post": 0.0,
            "dynamic_encode": 0.0,
            "dynamic_post": 0.0,
            "alert_post": 0.0,
            "aeroapi_lookup": 0.0,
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

        if not current_settings["trackingActive"]:
            if display_power_active:
                try:
                    board.blank_screen()
                    board.set_display_power(False)
                except requests.RequestException as e:
                    print("Board display power update failed:", e)
                display_power_active = False
                stopped_initialized = True
                displayed_flight_key = None
                last_display_signature = None
                alert_state = None
            elif not stopped_initialized:
                try:
                    board.blank_screen()
                    board.set_display_power(False)
                except requests.RequestException as e:
                    print("Board display power update failed:", e)
                stopped_initialized = True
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

        if current_settings["trackingActive"] and not display_scheduled:
            if display_power_active:
                try:
                    board.blank_screen()
                    board.set_display_power(False)
                except requests.RequestException as e:
                    print("Board display power update failed:", e)
                display_power_active = False
                displayed_flight_key = None
                last_display_signature = None
                alert_state = None
            if not scheduled_paused_announced:
                print("Outside scheduled display hours; pausing.")
                scheduled_paused_announced = True
            tracker_state.wait(max(0, refresh_interval_seconds))
            continue

        scheduled_paused_announced = False

        resumed = tracker_state.consume_resume()
        if resumed:
            displayed_flight_key = None
            last_display_signature = None
            alert_state = None
        paused = tracker_state.is_paused()

        heartbeat_started = time.monotonic()
        try:
            board.send_heartbeat(display_scheduled)
        except requests.RequestException as e:
            print("Board heartbeat failed:", e)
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
        try:
            response = feeder_session.get(feeder_url, timeout=10)
            response.raise_for_status()
            data = response.json()
        except (requests.RequestException, ValueError) as e:
            print("Could not read aircraft feeder:", e)
            tracker_state.wait(
                max(0, refresh_interval_seconds - (time.monotonic() - iteration_started))
            )
            continue
        fetch_seconds = time.monotonic() - fetch_started

        scan_started = time.monotonic()
        flight_data = parse_planes(data, my_coords)
        selected_plane = None
        closest = min(flight_data, key=lambda plane: plane.distance, default=None)
        nearby = closest is not None and closest.distance <= alert_distance_nm

        displayed_plane = next(
            (plane for plane in flight_data
             if flight_key(plane) == displayed_flight_key),
            None,
        ) if displayed_flight_key is not None else None

        if closest is not None:
            print(datetime.datetime.fromtimestamp(data["now"]).strftime("%Y-%m-%d %I:%M:%S %p\n"))
            print(closest)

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

        restart_marquee = (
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

        border_active = nearby and display_scheduled
        high_altitude_alert = border_active and high_altitude_alert
        if (
            aeroapi_enabled
            and border_active
            and not high_altitude_alert
            and not aeroapi_alert_active
        ):
            aeroapi_started = time.monotonic()
            try:
                if selected_plane is not None:
                    route_key = flight_key(selected_plane)
                    if route_key not in aeroapi_routes:
                        aeroapi_route = aeroapi.lookup_route_if_allowed(
                            aeroapi_key,
                            aeroapi_quota,
                            selected_plane.flightNum,
                            selected_plane.registration,
                        )
                        if aeroapi_route is not None:
                            aeroapi_routes[route_key] = aeroapi_route
            except (requests.RequestException, ValueError) as e:
                print("AeroAPI lookup failed:", e)
            timings["aeroapi_lookup"] = time.monotonic() - aeroapi_started
        aeroapi_alert_active = (
            aeroapi_enabled and border_active and not high_altitude_alert
        )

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
        timings["alert_post"] = time.monotonic() - alert_started

        display_started = time.monotonic()
        if paused:
            pass
        elif display_scheduled and selected_plane is not None:
            flight_num = selected_plane.flightNum
            origin = ""
            destination = ""

            if flight_num:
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
                selected_plane.baro_rate,
            )

            with tracker_state.board_lock:
                if not tracker_state.is_paused():
                    try:
                        if restart_marquee:
                            print("\nGathering info on flight", flight_num)
                            show_message(board, message, timings=timings)
                            displayed_flight_key = flight_key(selected_plane)
                            last_display_signature = renderer.display_signature(message)
                        else:
                            signature = renderer.display_signature(message)
                            if signature != last_display_signature:
                                frame = renderer.render(message, timings=timings)
                                push_incremental_update(
                                    board, frame, signature, last_display_signature, timings
                                )
                                last_display_signature = signature
                    except requests.RequestException as e:
                        print("Board update failed:", e)
                        displayed_flight_key = None
                        last_display_signature = None
        elif display_scheduled and (last_display_signature is not None or resumed):
            with tracker_state.board_lock:
                if not tracker_state.is_paused() and board.blank_screen():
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
                f"render {timings['render']:.2f}s, "
                f"encode {timings['encode']:.2f}s, "
                f"frame POST {timings['board_post']:.2f}s, "
                f"marquee POST {timings['marquee_post']:.2f}s, "
                f"region encode {timings['region_encode']:.2f}s, "
                f"region POST {timings['region_post']:.2f}s, "
                f"dynamic encode {timings['dynamic_encode']:.2f}s, "
                f"dynamic POST {timings['dynamic_post']:.2f}s, "
                f"AeroAPI lookup GETs {timings['aeroapi_lookup']:.2f}s, "
                f"alert GET {timings['alert_post']:.2f}s, "
                f"power GET {timings['power_post']:.2f}s, "
                f"heartbeat GET {timings['heartbeat_post']:.2f}s)"
            )
        tracker_state.wait(max(0, refresh_interval_seconds - iteration_seconds))


if __name__ == "__main__":
    raise SystemExit(main())
