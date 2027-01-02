# Running the tracker on a Raspberry Pi

The goal is to get from a fresh clone to planes on the board without editing a single configuration file. You can run this on your feeder if it supports installing software, or on a separate Pi on the same network.

## 1. Check the hardware

- [Flash the ESP32](../esp32/README.md) and connect your matrix. The board should answer at `http://matrix-driver.local/status` or its IP address.
- Check that the Pi can reach your feeder over HTTP. For example, for a feeder at `192.168.1.10` on port `8080`, check both URLs below.

| Example URL | What the tracker needs |
| --- | --- |
| `http://192.168.1.10:8080/data/receiver.json` | Receiver coordinates in `lat` and `lon` |
| `http://192.168.1.10:8080/data/aircraft.json` | A recent Unix timestamp in `now` and an `aircraft` list |

When loading receiver coordinates, the tracker also tries ADSB.im's optional `/api/base_info` on port 80 for antenna altitude in meters. The closest-aircraft log estimates elevation above the local horizontal from barometric altitude and horizontal distance. It shows `elevation=n/a` when unavailable. This estimate has no effect on flight selection or alerts.

The log includes `seen_pos` (seconds since the last position, or `None` if unavailable) and `bearing` (degrees clockwise from true north at the receiver). Read `switch_reason` alongside the previous line. `stale_message` means the previous flight reached the 59-second message timeout, `missing_from_feed` means its identifier was no longer found, and `closer_aircraft` means another aircraft was closer while the previous one was still eligible. These are selection diagnostics, not proof of signal loss.

The list can be empty. If your feeder hides the receiver coordinates, enable them on the local feed. There's no need to enter your home coordinates in the tracker.

## 2. Install and run

On Raspberry Pi OS, open a terminal on the Pi and run these commands. If you already cloned the project, skip the clone step.

```bash
sudo apt update
sudo apt install git python3 python3-requests python3-geopy python3-pil
cd ~
git clone https://github.com/prakitmohal/flight-tracker.git
cd ~/flight-tracker/pi
python3 flight-tracker.py
```

Leave the terminal open for now. If you prefer a virtual environment, install Git and Python 3 with venv support, then run the following from the `pi` directory instead of using the system Python packages.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python flight-tracker.py
```

## 3. Connect the feeder and matrix

Open **`http://<pi-ip>:8090`** on your phone or computer. Replace `<pi-ip>` with the Pi's address (the one that's running the script). Run `hostname -I` on the Pi if you're unsure.

**Need a different port?** The dashboard port is hardcoded in [web_server.py](web_server.py). If `8090` is taken, change `DEFAULT_PORT = 8090` to an unused port (for example, `DEFAULT_PORT = 8091`), restart the tracker, and open `http://<pi-ip>:8091` if you chose that port.

Keep this on a trusted local network. The HTTP interface has no login, and anyone who can reach it can change settings or shut down the tracker. Don't forward the dashboard port to the internet.

On a fresh installation you'll land on **Connections**.

1. Enter the feeder hostname or IPv4 address and port separately. The JSON from Dump1090 is usually 8080.
2. Try `matrix-driver.local` for the ESP32. If that doesn't resolve, enter the board's IP address.
3. Leave AeroAPI off for now. Click **Save connections**.
4. Click **Test feeder** and **Test matrix**. The feeder test checks both endpoints without displaying your coordinates.
5. Go to **Dashboard** and click **Start tracking**. The first standing data download can take a little while. If it's after 9 PM, check the schedule before wondering why the board is dark.

![Connections page with sample device addresses](../docs/screenshots/connections.png)

The application creates `settings.json` in this directory. Saving the devices doesn't start a fresh installation. Once you've started tracking, **Tracking Autostart** determines what happens on the next launch, even if you previously clicked Stop. A temporarily unavailable device is retried automatically.

## Using the web interface

| Page | What you'll find |
| --- | --- |
| [Dashboard](../docs/screenshots/dashboard.png) · `/dashboard` | Matrix preview, Start and Stop, autostart, chime volume and weekly schedule |
| [Display](../docs/screenshots/display.png) · `/display` | Brightness, scroll speed, refresh interval, flight selection, alert radius, altitude cutoff and orientation |
| [Connections](../docs/screenshots/connections.png) · `/connections` | Device addresses, connection tests and optional AeroAPI settings |
| [Diagnostics](../docs/screenshots/diagnostics.png) · `/diagnostics` | Solid color, image upload, blank screen, console logs and End program |

The links above open screenshots with sample data. The Pi renders the dashboard preview with the latest flight and alert border. The ESP32 renders the physical display independently. The browser shows the settled text during a split-flap transition, and scroll positions can differ.

### Board layout

Edit `BOARD_LAYOUT` at the top of [renderer.py](renderer.py) and restart the Pi tracker. For distance, speed and heading, X marks the last pixel of the field. Use 127 for flush right or 126 for a one-pixel margin. The Pi calculates each starting position for both the ESP32 and the dashboard preview. Older layout entries in settings.json are ignored.

### Display controls

Use **Display → Split-flap mode** to animate the flight number and route. Turn on **Mechanical sound** to reveal its volume and sound schedule controls. Sound defaults to off, with volume at 25%. **Respect** mutes the clicks outside sound hours. **Ignore** allows clicks whenever the display is active. Neither option changes the alert chime or display schedule.

Select **Test mechanical sound** beside the volume slider to hear a sample transition on the board. The test plays even outside sound hours and leaves the displayed flight unchanged.

The ESP32 remembers these settings. Update both the Pi and board for sound support. This version requires ESP32 firmware with the `/flight` endpoint, even when the effect is off.

**Stop tracking** blanks the panel and keeps the web interface running. **End program** closes the application too. To get the website back, restart the script or service. Diagnostic tests pause flight updates. Click **Resume tracking** when you're done.

### Defaults

| Setting | Initial value |
| --- | --- |
| First launch | Tracking stopped |
| Autostart after first Start | On |
| Refresh interval | 2 seconds, adjustable from 1 to 30 |
| Display mode | Show the closest flight even outside the alert radius |
| Alert radius | 1.5 nautical miles |
| High-altitude cutoff | 20,000 ft |
| Display hours | 9 AM to 9 PM daily |
| Sound hours | 5 PM to 9 AM on weekdays, all day on weekends (subject to display hours) |
| AeroAPI | Off |

**Ignore schedule** on the Dashboard lets tracking run outside display hours until you switch it off, even across restarts. It leaves the weekly schedule intact. Sound hours and **Stop tracking** still apply.

Schedules use the Pi's local time. **Sound start** is inclusive and **Sound end** is exclusive. For example, 17:00 to 21:00 enables automatic sound from 5 PM until 9 PM. Clear either sound time to mute the day. Matching times allow sound whenever the display is active. Each row applies to that calendar day only. For example, 17:00 to 09:00 allows sound before 9 AM and from 5 PM onward on that day. Existing quiet hours convert automatically by swapping start and end. Previously unrestricted days become 00:00 to 00:00.

Clearing either display time or setting both display times equal disables that day's display.

## Which plane wins?

Live tracking selects the nearest ADS-B aircraft by spherical distance from the receiver, matching tar1090's default distance sort. Mode S, MLAT, ADS-R and TIS-B rows are excluded. Personal browser filters and sorting do not affect the board. If an aircraft vanishes from a feed snapshot, it stays eligible until 59 seconds after its last message. An explicit non-ADS-B or stale report removes it immediately. Like the local tar1090 display, the tracker checks roughly once a minute for records inactive for more than 15 minutes. Until removal, a returning aircraft can reuse its last position and altitude. Missing callsigns expire 10 minutes after the last supplied callsign. An explicit blank or `@@@@@@@@` clears the callsign immediately. A missing altitude stays blank if no value is available. A new broadcast callsign takes effect immediately. The registration or hex address stands in only when no callsign is available for that aircraft. Climb and descent arrows use the first available vertical rate in this order: barometric, geometric, then legacy. Speed rounds half knots up. Turn off **Show All Flights** to leave the board blank until something enters the alert radius.

| Closest aircraft | Border | Chime |
| --- | --- | --- |
| Outside the radius | None | Silent |
| Inside, below the cutoff | Red | On entry if the schedule permits |
| Inside, at or above the cutoff | Yellow | Silent |

The chime plays when the border first activates. A second flight taking over while the border stays lit won't trigger another chime.

## Where do the routes come from?

The Pi downloads [Virtual Radar Server standing data](https://github.com/vradarserver/standing-data) when tracking first runs during display hours. It checks for updates on the first route lookup after 24 hours. The first download and subsequent refreshes reload airline names and flight prefixes without restarting Python. If the airline table is missing, empty or malformed, the last usable dictionary stays in memory. If an update fails it can use the existing copy. Without a first download, airline names and routes may be missing.

The tracker matches the callsign to possible legs, checks the aircraft's position against each leg and uses heading to break close ties. If nothing fits, it leaves the route blank. Callsigns get reused and routes change, so treat these as estimates.

### Optional FlightAware AeroAPI

I wanted better route information for the planes I can actually hear without paying to look up everything my receiver sees.

In **Connections**, enter your API key and a spending threshold in USD. Save to see the reported usage and its timestamp. Enable lookups when ready. Leave the key field blank to keep a saved key. To remove it, turn off lookups and select the removal checkbox before saving.

- With a saved key, the Pi checks account usage at startup and when the key changes, even if route lookups are off. It updates the cached amount during the existing pre-flight usage checks. Viewing Connections only reads the Pi's cache. The amount may lag the latest flight charge.
- Automatic flight lookups are limited to the start of a nearby, below-cutoff alert. Empty identifiers and callsigns matching the registration are skipped.
- The tracker checks reported account usage before requesting a flight. At or above the threshold, or if usage can't be verified, it skips the flight request. **This isn't a guaranteed billing cap.** A request can take spending past the threshold.
- The board shows the local VRS route immediately while the usage check and flight lookup run in the background. On the next refresh after a complete en-route result arrives, the tracker updates the route for that flight. Successful routes are cached while the aircraft remains in the feed. If a request fails or returns no usable route, the tracker falls back to local data.

## Optional customizations

You can skip all of these. Restart the tracker after changing local files to reload cached data.

- **Logos.** Add an image such as `AAL.png` to [airline-logos](airline-logos/) using the three-letter ICAO prefix. The [airline logo scraper](https://github.com/Jxck-S/airline-logo-scraper) is one way to find images. Check usage rights before sharing logos.
- **Fallback icons.** When no logo matches, the Pi uses the feeder’s ICAO type (`t`) and VRS model data to select a jet, propeller plane or helicopter. The displayed name still uses `desc` when available. Helicopters, gyrocopters and powered lift aircraft share the helicopter icon. Piston, turboprop and electric planes share the propeller icon. Unknown types use the jet.
- **Country and military status.** The smallest VRS address block matching `hex` supplies the country and military designation. These describe the address allocation and may differ from the operator. Unknown addresses use civilian artwork. The Pi centers the icon when no flag matches.
- **Artwork.** Each [aircraft icon](aircraft-icons/) is 34×22 pixels. A one-pixel gap separates it from a centered 20×11 flag. During standing data initialization, the Pi downloads the [Flagpedia archive](https://flagcdn.com/w160.zip) and resizes every two-letter country flag into `flags/`. It reuses the cache for 24 hours and keeps existing flags if the download fails.
- **Registration flights.** If the callsign matches the registration after ignoring case, spaces and hyphens, or the callsign is missing, the board shows the feeder registration and operator. These flights skip route and AeroAPI lookups. Custom names and logos still take priority.
- **Local overrides.** On startup the tracker moves existing override files into [overrides](overrides/) and creates missing CSVs with just their headers except for aircraft names and branding, which start with the supplied defaults. If both versions exist, the file in `overrides/` takes priority and the old file stays in place. Git ignores personal CSVs. While tracking, the Pi checks these CSVs and the airline logo folder every 30 seconds. Add, replace or remove files without restarting. The current flight updates on the next check. If a CSV is malformed, the tracker keeps the previous data and retries on the next check.
- **Airline branding.** Edit `branding.csv` ([example](overrides/branding.example.csv)) to set the display name, flight prefix and logo for each operator and brand. A blank brand sets the operator default. For example, `JZA,,Jazz DBA Air Canada Express,AC,ACA,8000` shows JZA836 as AC8836 and JZA7951 as AC7951 with the ACA logo. Each operator and brand pair must be unique. A blank flight prefix keeps the callsign and a blank logo uses the operator code.
- **Flight number offset.** The optional `flightOffset` column adds a whole number from 0 to 9000 to numeric flight numbers 1 through 999 when a flight prefix is set. Four-digit numbers, alphanumeric suffixes and explicit flight number overrides keep their existing behavior. Tracking and route lookups use the original callsign. Existing five-column files still work. To enable this on an existing installation, append `flightOffset` to the header, add `,8000` to the Jazz default row and a trailing comma to the other rows.
- **Brand selection.** A matching assignment in `regional.csv` takes priority over the operator default. Without either rule, the tracker uses the usual airline lookup. Individual registration and flight number overrides still take priority for their respective fields. Branding uses local files and leaves route lookups unchanged.
- **Regional airlines.** In `regional.csv` ([example](overrides/regional.example.csv)), use the registration, operating callsign prefix and brand code. For example, `N11002,SKW,UAL` maps a SkyWest aircraft to United Express. Leave the brand blank until known. The tracker uses the regional mapping only when the operator matches the callsign.
- **Individual aircraft.** In `registration.csv` ([example](overrides/registration.example.csv)), enter the registration, display name and logo filename without the PNG extension. Each nonempty field takes priority over the regional mapping regardless of callsign. No airline code is required.
- **Flight numbers.** In `flightNumber.csv` ([example](overrides/flightNumber.example.csv)), a row like `VIR46K,VS46` changes the displayed flight number. Explicit display overrides take priority. Otherwise the display drops leading zeros from flight numbers (for example, `KAL094` becomes `KE94`). Local routes try the broadcast callsign first, then its unpadded form if no exact entry exists. Use the broadcast callsign in Diagnostics.
- **Airport codes.** In `airportCode.csv` ([example](overrides/airportCode.example.csv)), a row like `JFK,NYC` changes the displayed airport code for both local and AeroAPI routes.
- **Aircraft descriptions.** The tracker copies [aircraftName.example.csv](overrides/aircraftName.example.csv) to `aircraftName.csv` if missing. Edit the local copy. Each row runs once in file order and matches text at either end of the name, ignoring case. Put longer phrases first. `BOEING,` removes the manufacturer and `CESSNA AIRCRAFT COMPANY,CESSNA` shortens it. Keep just the `match,replacement` header to disable cleanup.

## Optional startup at boot

Tracking Autostart only takes effect once Python is running. To start Python when the Pi boots, use the included [systemd user service](flight-tracker.service). It assumes the system Python installation above and a checkout at `~/flight-tracker`. For a virtual environment, change the installed unit's interpreter to `%h/flight-tracker/pi/.venv/bin/python` before enabling it.

Stop any manually launched tracker with Ctrl+C first. Run these as the user who owns the checkout.

```bash
cd ~/flight-tracker/pi
mkdir -p ~/.config/systemd/user
cp flight-tracker.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now flight-tracker.service
sudo loginctl enable-linger "$USER"
systemctl --user status flight-tracker.service
```

Lingering lets your user services run without an interactive login. The tracker restarts automatically after a failure. An intentional stop leaves it stopped until you start it again or it starts at boot.

### Common service commands

Run these as the same user who installed the service.

| Action | Command |
| --- | --- |
| Start now | `systemctl --user start flight-tracker.service` |
| Stop now | `systemctl --user stop flight-tracker.service` |
| Restart after an update | `systemctl --user restart flight-tracker.service` |
| Check status | `systemctl --user status flight-tracker.service` |
| Disable startup at boot and leave the running tracker alone | `systemctl --user disable flight-tracker.service` |
| Stop now and disable startup at boot | `systemctl --user disable --now flight-tracker.service` |
| Start now and enable startup at boot | `systemctl --user enable --now flight-tracker.service` |
| Follow live logs | `journalctl --user -u flight-tracker.service -f` |

Press `Ctrl+C` to exit the live log view. The tracker keeps running.

## Flight lookup

In **Diagnostics**, enter the broadcast callsign (for example, `UAL123`) above the log and choose **Show flight**. The tracker reads the local feed once, uses only local routes and holds the snapshot for up to 30 seconds or until display hours end. You can request another flight at any time. A match starts a new 30-second timer. A miss leaves the current snapshot and timer unchanged. Live tracking then resumes if it was active. If tracking was stopped, the panel turns off again. Resume tracking first if a color or image test has paused it.

## Command-line options

Run from the `pi` directory with the regular tracker stopped to avoid competing for the display or port 8090.

| Command | Purpose |
| --- | --- |
| `python3 flight-tracker.py --blank` | Clear the display and exit. Only the matrix address is needed. |
| `python3 web_server.py` | Serve the web interface without the tracking loop. |

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Website unavailable | Check the Pi address, port 8090 and whether Python is running. |
| Start disabled | Save the feeder address, port and matrix address. Use the full tracker script. |
| Feeder offline | Check both JSON URLs, the receiver coordinates and the clocks on both devices. A prolonged outage clears stale flight information. |
| Matrix offline | Try the board's IP address in Connections and check its Wi-Fi connection. |
| Panel goes dark after a minute | The ESP32 blanks the display after 60 seconds without a Pi heartbeat. Check tracking, the schedule and connectivity. |
| No chime | Check volume, sound hours, altitude and whether an alert was already active. Try Play chime on Dashboard. |
| Unexpected aircraft icon, missing flag or route | Check the logo filename and standing data download. Some callsigns have no matching route. |
| Wrong regional airline | Check the assignment in `overrides/regional.csv` and its matching rule in `overrides/branding.csv`. |
| Upside-down display | Change orientation on Display. |
| Brightness doesn't survive a reboot | Upload the current [ESP32 firmware](../esp32/README.md). |

## Updating and testing

From the checkout, run `git pull --ff-only`. Review any local source changes first. Restart the script or run `systemctl --user restart flight-tracker.service`, then refresh the browser. Reflash the ESP32 for firmware changes. Your local settings and optional CSV files are ignored by Git.

To run the automated tests from `pi`, use `python3 -B -m unittest discover`. Tests use temporary settings and simulated devices. They don't need a real feeder, ESP32 or AeroAPI key.
