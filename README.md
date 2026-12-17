# What is this?

I wanted to create a board that would show me flights overhead and show me information about the flights. I live on a flight path and I hear planes overhead constantly, and I wanted to see a visual alert of the airline, aircraft, origin, and destination.

My original plan was to do this the old school way, with a split-flap display, but I saw the price of a Vestaboard and thought: let me do a proof of concept first with an LED Matrix, which is MUCH cheaper and helps me see how well this code works.

I know there are quite a few projects where people have built something similar, and some kits where everything is built including the software (which is far slicker than this), but there's something about being able to customize this the way I want it to look.

## What did you end up buying/downloading

There are two parts to this, the ADSB Feeder (which knows what's overhead) and the RGB Matrix. My RGB Matrix is nowhere near my Raspberry Pi so I bought a separate board, but if your feeder is near your matrix you can hook it up using a HUB75 Bonnet.

### ADSB Feeder

ADSB is the protocol which all commercial flights use to broadcast their location, which is how I know there's a plane overhead (it's happening locally; no need for me to call an external API to get that info.) I'm a huge fan of https://adsb.im/ , because it has everything set up to feed Flightradar24 and FlightAware, amongst other services. I like those because feeding it gives you access to more of their data (specifically flight history, so you can see how delayed an upcoming flight could be based on trends). You'll need a supported Raspberry Pi or equivalent along with the ADSB dongle and antenna, this gives some decent info on what to look for: https://www.flightaware.com/adsb/piaware/build/ . ASDB.im also also provides a nice JSON file to use to determine the location of all airplanes it can see, which is the basis of the code to scan for aircraft overhead.

### RGB Matrix

Board: https://www.waveshare.com/esp32-s3-rgb-matrix.htm
This has the benefit of coming with a speaker as well, which means I can play an airport chime when a plane arrives 

128x64 RGB LED Matrix: https://www.aliexpress.us/item/3256806484698558.html
It's tricky using AliExpress, you have to double and triple check the chips on the matrix itself to make sure it's compatible, fortunately at the time this one was working.

Power Supply: You need a Raspberry Pi 5 compatible power supply (5.1V / 5A, often labeled as 27W). The power coming out of the Waveshare is plenty to power the entire matrix if it's all lit up.

I know that Pimoroni and Adafruit sell similar components, but everything was out of stock when I ordered, hence me going this route. They're more expensive but you don't have to play the "will this combo work" guessing game nor wait for overseas shipping.

## Test a specific flight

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

## Scan a wider area

From the `pi` directory, expand the detection range from 1.5 to 1000 nautical miles:

```bash
python3 flight-tracker.py --all
```

The script still displays the nearest aircraft; this option lets you test with aircraft farther away.

# FAQs

## How much of this is vibe coded?

A decent amount of it. I actually had the original JSON to flight info code hand written a few years ago but got stuck finding an API that would pull the flight data. The free API's are not perfect (I'd say 90% accurate) but are better than what existed a few years ago. That being said, I'm not having an AI just go write code without my involvement, I'm pretty heavy handed in what it's doing and I want to make sure I understand what's being generated.
