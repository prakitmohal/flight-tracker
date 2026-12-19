# What do I need to run this?

You'll need python and geopy
- geopy: sudo apt install python3-geopy

run it by going
- python3 flight-tracker.py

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


# what should I put in the airline-logos folder

Fill out that folder with airline logos using their 3 digit code (AAL.png) so that the right airline logo appears. There are a few ways to do this. You can mass download a bunch of logos here: https://learn.adafruit.com/matrixportal-s3-flight-proximity-tracker/preparing-airline-logos (also an inspiration for this project), but this takes forever and keeps crashing 1/4 of the way through. If a logo can't be found one of the generic ones appear.

# What's with the republic.example.csv

Right, so Republic and SkyWest operate on behalf of MULTIPLE US Carriers, so if you want to get them properly you need a list that maps their registration to their airline. I am serious.
