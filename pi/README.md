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

- `http://<pi-ip>:8090/dashboard` — start/stop tracking and see the current display state
- `http://<pi-ip>:8090/` — ON/OFF, brightness, chime, alert radius, altitude cutoff, display mode, and display/chime schedule
- `http://<pi-ip>:8090/test` — color picker, 32x32 image uploader, and blank screen. This is to test the matrix specifically
- `http://<pi-ip>:8090/advanced` — scroll speed, display orientation, API lookups, Refresh interval
- `http://<pi-ip>:8090/log-page` — everything the tracker prints to its console, live in the browser

Edit `pi/web/index.html`, `pi/web/test.html`, `pi/web/advanced.html`, or `pi/web/style.css` and refresh the browser—no ESP32 reflash needed. All API calls are proxied to `boardUrl` from `keys.ini`.

Tracking starts stopped by default. The Dashboard's Start/Stop controls update the `trackingActive` setting in `settings.json`, and the tracker loop reads that setting each cycle. A restart resumes tracking only if it was left running; Stop also blanks the display and powers the matrix off.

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

## what should I put in the airline-logos folder

Fill out that folder with airline logos using their 3 digit code (AAL.png) so that the right airline logo appears. There are a few ways to do this. You can mass download a bunch of logos here: https://github.com/Jxck-S/airline-logo-scraper . If a logo can't be found a generic one will appear.

## Route airport-code overrides

Add a `routeOverride.csv` file in the `pi` directory with `code,override`
columns to replace airport codes in displayed routes. For example,
`JFK,NYC` displays `NYC` instead of `JFK`. Overrides apply to routes from both
the local route data and AeroAPI.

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
Republic and SkyWest operate flights for multiple airlines. Override and Logo Key are for when you get a bunch of planes that don't have IACO/IATA info. Blank fields are allowed when they are not needed.
