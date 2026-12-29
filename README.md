# Flight Tracker

I live on a flight path. Every time I heard a plane overhead I wanted to know which airline it was, what I was looking at and where it was going. So I built a board that tells me.

![Dashboard showing a sample flight and the 128×64 matrix preview](docs/screenshots/dashboard.png)

*Sample data with the generic jet icon. You can add your own airline logos.*

My original plan was to do this the old school way, with a split-flap display. Then I saw the price of a Vestaboard and figured I'd try a MUCH cheaper proof of concept with an LED matrix first.

There are some very slick kits out there. Half the fun for me was being able to customize what shows up and when the airport chime goes off.

## How it works

My Raspberry Pi reads aircraft positions from my local ADS-B feeder, finds the closest aircraft and draws the display. It sends the image over Wi-Fi to an ESP32-S3, which drives the panel, scrolls long names and handles the border and chime. The Pi also serves the web interface.

- See the airline, flight number, aircraft, route, distance, altitude, heading and speed.
- Show the nearest aircraft all the time or light up only when a plane comes within your chosen radius.
- Get a red border and optional chime for nearby flights, or a silent yellow border for high-altitude traffic.
- Set display hours and quiet hours for each day, preview the board in a browser and update the ESP32 over Wi-Fi.

**You can run this without an API key.** The Pi downloads [Virtual Radar Server standing data](https://github.com/vradarserver/standing-data) for airline and route lookups. FlightAware AeroAPI is optional and off by default.

## Getting started

1. Set up an ADS-B feeder that serves `/data/aircraft.json` and `/data/receiver.json` with receiver coordinates.
2. [Flash the ESP32 and connect the matrix](esp32/README.md).
3. [Install and start the Pi application](pi/README.md).
4. Open `http://<pi-ip>:8090`, save and test the two devices in **Connections**, then click **Start tracking** on the dashboard.

## What did you end up buying?

### ADS-B feeder

I use [adsb.im](https://adsb.im/). I like that it also lets me feed Flightradar24 and FlightAware. The [FlightAware receiver build guide](https://www.flightaware.com/adsb/piaware/build/) gives you an idea of what to look for in a Raspberry Pi, ADS-B dongle and antenna.

### RGB matrix

My display is nowhere near my Pi, so I went with a separate Wi-Fi board. This software expects the ESP32's HTTP interface. A HUB75 bonnet wired directly to a Pi would need a different display driver.

- [Waveshare ESP32-S3-RGB-Matrix](https://www.waveshare.com/esp32-s3-rgb-matrix.htm) with a speaker for the airport chime.
- [128×64 HUB75 RGB LED matrix](https://www.aliexpress.us/item/3256806484698558.html). Double and triple check the driver chips before ordering. This is the one that worked for me.
- I use a Raspberry Pi 5 compatible power supply (5.1 V / 5 A, often labeled 27 W) and power my panel through the Waveshare board. Check the current requirements of your particular panel, especially at full brightness.

Pimoroni and Adafruit sell similar components, but everything was out of stock when I ordered.

## How much of this is vibe coded?

I actually wrote the original JSON-to-flight-info code by hand a few years ago. Then I got stuck trying to find an API that would pull route data. Turns out I could do most of that locally. The rest has had plenty of help along the way.

## License and credits

[MIT](LICENSE) for the original code and documentation. Have at it. If you make something cool out of my vibe-coded flight tracker, I'd love to see it.

The MIT grant doesn't cover the following assets or third-party data.

- The [7×13 bitmap font](pi/fonts/README.md) is public domain.
- I generated the [fallback jet image](pi/airline-logos/jet-emoji.jpeg) with ChatGPT.
- The [airport chime](esp32/chime.h) is a recording of four ascending notes. Its redistribution terms are unverified. [How to substitute your own sound](esp32/README.md#changing-the-chime-optional).
- Standing data, additional airline logos and API data are supplied separately by their respective sources.
