# What do I need to run this?

You'll need a bunch of stuff
- python3
- python3-geopy
- python3-pil
- git

On first run, the tracker downloads the airline and route data, so the Pi also
needs network access. If the download is unavailable, the tracker can still run
but airline names and route information may be limited.

The board is normally reached at `http://matrix-driver.local`. If that name
does not resolve (common when running from WSL), set `boardUrl` in `keys.ini`
to the board's IP address, including `/frame`, for example:
`http://192.168.1.50/frame`.

Run it by going
- python3 flight-tracker.py

## Web UI

When `flight-tracker.py` runs, it also serves the control page on port `8090`:

- `http://<pi-ip>:8090/` — ON/OFF, brightness, chime, and volume
- `http://<pi-ip>:8090/test` — color picker, 32x32 image uploader, and blank screen
- `http://<pi-ip>:8090/advanced` — scroll speed and 180-degree display orientation (saved on the board)

Edit `pi/web/index.html`, `pi/web/test.html`, `pi/web/advanced.html`, or `pi/web/style.css` and refresh the browser—no ESP32 reflash needed. All API calls are proxied to `boardUrl` from `keys.ini`.

To run the web UI by itself (without the tracker loop):

```bash
python3 web_server.py
```

# Parameters

From the `pi` directory, run:

```bash
python3 flight-tracker.py --flight UAL123
```

Replace `UAL123` with the callsign shown in your ADS-B feed. The program looks for that callsign in the current local feed and displays its available details on the matrix once. The aircraft must be visible to your receiver at the time you run the command; this does not search for flights outside your receiver's coverage.

## Blank the display

From the `pi` directory, send a blank frame to the matrix and exit:

```bash
python3 flight-tracker.py --blank
```

## Display the nearest aircraft

By default, the board displays aircraft only when one is within 1.5 nautical miles.
The red border and chime activate at the same distance.

Use `--all` to always display the closest aircraft, regardless of distance. The
red border and chime still activate only when an aircraft is within 1.5 nautical
miles:

```bash
python3 flight-tracker.py --all
```

When the feeder provides groundspeed, it is shown in knots after the route.
Adjust the six `*_X` column settings near the top of `flight-tracker.py` to
reposition the flight number, distance, altitude, heading, route, and speed;
`SPEED_X` is the speed field's left-alignment position.

## Display and chime hours

The tracker uses the Raspberry Pi's local time. By default, the matrix is on
daily from 9:00 AM to 9:00 PM. On weekdays, the proximity border still displays,
but the chime is muted from 9:00 AM to 5:00 PM. A plane that enters the alert
range during quiet hours will not chime later just because quiet hours end.

Adjust `DISPLAY_START_TIME`, `DISPLAY_END_TIME`, `WEEKDAY_CHIME_QUIET_START`,
and `WEEKDAY_CHIME_QUIET_END` near the top of `flight-tracker.py` to change the
schedule. Configure the Raspberry Pi's timezone for the desired local hours.
Set `PRODUCTION_MODE = False` near the top to ignore both schedules during
testing; this keeps the display and proximity chime enabled at all times. The
one-off `--flight` display also observes the daily display window in production.

Set `AEROAPI_ENABLED = False` near the top of `flight-tracker.py` to disable all
AeroAPI lookups. Local standing-data route lookup remains available.

## Route airport-code overrides

Add a `routeOverride.csv` file in the `pi` directory with `code,override`
columns to replace airport codes in displayed routes. For example,
`JFK,NYC` displays `NYC` instead of `JFK`. Overrides apply to routes from both
the local route data and AeroAPI.

# what should I put in the airline-logos folder

Fill out that folder with airline logos using their 3 digit code (AAL.png) so that the right airline logo appears. There are a few ways to do this. You can mass download a bunch of logos here: https://github.com/Jxck-S/airline-logo-scraper . If a logo can't be found a generic one will appear.

## Registration list

`reglist.example.csv` documents the format for registration-specific airline
mappings. It is a template, not loaded by the program; runtime lookups read
`reglist.csv`. Add custom mappings to `reglist.csv` using these columns:

- `reg`: aircraft registration.
- `operator`: operator callsign prefix, such as `RPA` or `SKW`.
- `brand`: carrier code for the flight's brand, such as `AAL`, `DAL`, `UAL`, or `ASA`.
- `override`: optional custom airline name to display.
- `logo_key`: optional logo filename stem, without the `.png` extension.

The operator and brand fields resolve regional flights where carriers such as
Republic and SkyWest operate flights for multiple airlines. Override and Logo Key are for when you get a bunch of planes that don't have IACO/IATA info. Blank fields are
allowed when they are not needed.
