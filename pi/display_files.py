"""Check local display customizations independently of VRS updates."""
import csv
import os

import aircraft_names
import airlines
import renderer
import routes


def _stamp(file):
    try:
        stat = file.stat()
    except FileNotFoundError:
        return None
    return stat.st_mtime_ns, stat.st_size, stat.st_ino


def _logos():
    # Editing an existing PNG need not change the directory timestamp.
    try:
        with os.scandir(renderer.LOGO_DIR) as entries:
            return {entry.name: _stamp(entry) for entry in entries if entry.is_file()}
    except FileNotFoundError:
        return {}


class DisplayFiles:
    def __init__(self):
        self.next_check = 0
        self.stamps = {}
        self.logos = None

    def poll(self, now):
        if now < self.next_check:
            return False
        self.next_check = now + 30
        changed = False
        paths = [airlines.OVERRIDES / name for name in airlines.OVERRIDE_NAMES]
        for path in [*paths, routes.ROUTE_OVERRIDE_FILE, aircraft_names.NAME_FILE]:
            try:
                stamp = _stamp(path)
                if path in self.stamps and self.stamps[path] == stamp:
                    continue
                if path == routes.ROUTE_OVERRIDE_FILE:
                    routes.reload_airport_codes()
                elif path == aircraft_names.NAME_FILE:
                    aircraft_names.reload_names()
                else:
                    airlines.reload_override(path.name)
                self.stamps[path] = stamp
                changed = True
            except (OSError, ValueError, csv.Error) as exc:
                # A corrected save can share the last valid file's size and timestamp.
                self.stamps.pop(path, None)
                print(f"Could not reload {path.name}:", exc)

        try:
            logos = _logos()
        except OSError as exc:
            print("Could not check airline logos:", exc)
        else:
            if logos != self.logos:
                renderer._airline_logo.cache_clear()
                self.logos = logos
                changed = True
        return changed
