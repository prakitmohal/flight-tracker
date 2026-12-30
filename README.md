# Flight Tracker

![Dashboard showing a sample flight and the 128×64 matrix preview](docs/screenshots/dashboard.png)

## Introduction

I'm a giant avgeek and I am constantly hearing planes overhead, and wondered "what plane is it and where is it heading?" I already had an ADS-B feeder hooked up to a Raspberry Pi and figured I could look at pulling the data off of there. I hand wrote the code about 5 years ago to pull the JSON from the feeder but got stuck on the API calls, and punted on it until I figured "I bet AI could help with this." And it did!

I originally wanted to do this the old school way, with a split-flap display, and saw how much a Vestaboard was and thought "I need something cheaper to start" and decided to put this on an LED matrix. Still old school, but much more affordable. I was able to mimic a split flap display, which is pretty awesome and will tide me over until I can go buy a Vestaboard.

I am far from the first person to do this, and past the hand written code it's all been AI coded. The more every AI has built on top of this the more I'm convinced www.theflightwall.com is selling their version for a fair price. This code has a bunch of overrides (to try to save API credits) while they just call FlightAware and cache everything for all their users. That being said, there was something super cool though about me going back to my embedded developer days of building something and putting it on a board and seeing the changes happen.

Everything beyond this point is probably AI written with some minor tweaks, but the past few paragraphs are def not :) 

## How it works

My Raspberry Pi reads positions from my local ADS-B feeder, finds the closest aircraft and sends the flight details and airline logo over Wi-Fi. The ESP32-S3 draws the text and logo, scrolls long names and handles the alert border and chime. The Pi serves the web interface and draws its preview. When no airline or custom logo matches, the Pi combines one of six [aircraft icons](pi/aircraft-icons/) with a [flag](pi/flags/) for the US or Canada.

Turn on **Display → Split-flap mode** to flip the flight number and airport codes when a new aircraft appears. Optional mechanical clicks have their own volume and can follow or ignore chime quiet hours. The animation and sound both default to off.

- See the airline, flight number, aircraft, route, distance, altitude, heading and speed.
- Show the nearest aircraft all the time or light up only when a plane comes within your chosen radius.
- Get a red border and optional chime for nearby flights, or a silent yellow border for high-altitude traffic.
- Set display hours and quiet hours for each day, preview the board in a browser and update the ESP32 over Wi-Fi.

**You can run this without an API key.** The Pi downloads [Virtual Radar Server standing data](https://github.com/vradarserver/standing-data) for airline, route, aircraft type and country lookups. FlightAware AeroAPI is optional and off by default.

VRS is accurate enough for this hobby project, which is why it only does the AeroAPI lookup if something is actually worth looking up.

## Getting started

1. Set up an ADS-B feeder that serves `/data/aircraft.json` and `/data/receiver.json` with receiver coordinates.
2. [Flash the ESP32 and connect the matrix](esp32/README.md).
3. [Install and start the Pi application](pi/README.md).
4. Open `http://<pi-ip>:8090`, save and test the two devices in **Connections**, then click **Start tracking** on the dashboard.

## What did you end up buying?

### ADS-B feeder

I use [adsb.im](https://adsb.im/). I like that it also lets me feed Flightradar24 and FlightAware. The [FlightAware receiver build guide](https://www.flightaware.com/adsb/piaware/build/) gives you an idea of what to look for in a Raspberry Pi, ADS-B dongle and antenna. Note that feeding FlightAware doubles your free allowance of lookups.

### RGB matrix

My display is nowhere near my Pi, so I went with a separate Wi-Fi board. This software expects the ESP32's HTTP interface. A HUB75 bonnet wired directly to a Pi would need a different display driver.

- [Waveshare ESP32-S3-RGB-Matrix](https://www.waveshare.com/esp32-s3-rgb-matrix.htm) with a speaker for the airport chime. I didn't need the speaker but what was I NOT supposed to incorporate it?
- [128×64 HUB75 RGB LED matrix](https://www.aliexpress.us/item/3256806484698558.html). Double and triple check the driver chips before ordering to make sure they're compatible. When I bought this the Matrix supported ICND2038S / ICN2012 . This seller was good about confirming what chips were on the board I was going to order.
- I use a Raspberry Pi 5 compatible power supply (5.1 V / 5 A, often labeled 27 W) and power my panel through the Waveshare board. I had no issues at full brightness, but you'll want to verify.

Pimoroni and Adafruit sell similar components, but everything was out of stock when I ordered.

## License and credits

[MIT](LICENSE) for the original code and documentation. Have at it. If you make something cool out of my vibe-coded flight tracker, I'd love to see it.

The MIT grant doesn't cover the following assets or third-party data.

- The [7×13 bitmap font](pi/fonts/README.md) is public domain.
- I adapted the [airport chime](esp32/chime.h) from [Airport Call](https://pixabay.com/sound-effects/film-special-effects-airport-call-157168/) by gustavorezende, licensed under the [Pixabay Content License](https://pixabay.com/service/license-summary/). [How to substitute your own sound](esp32/README.md#changing-the-chime-optional). You can find other chimes here as well: https://pixabay.com/sound-effects/search/flughafen/
- Standing data, additional airline logos and API data are supplied separately by their respective sources.
