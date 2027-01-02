## Introduction

<p align="center">
<img width="800" height="384" alt="IMG_2984" src="https://github.com/user-attachments/assets/60a9fb6b-3993-4b57-8db4-9c56cc71ac4a" />
</p>

I'm a giant avgeek and I am constantly hearing planes overhead, and wondered "what plane is it and where is it heading?" I already had an ADS-B feeder hooked up to a Raspberry Pi and figured I could look at pulling the data off of there. I hand wrote the code about 5 years ago to pull the JSON from the feeder but got stuck on the API calls to get the routing information, and punted on it until I figured "I bet AI could help with this." And it did!

I originally wanted to do this the old school way, with a split-flap display, and saw how much a Vestaboard was and thought "I need something cheaper to start" and decided to put this on an LED matrix. Still old school, but much more affordable. I was able to mimic a split flap display, which is pretty awesome and will tide me over until I can go buy a Vestaboard.

I am far from the first person to do this, and past the hand written code it's all been AI coded. The more every AI has built on top of this the more I'm convinced [TheFlightWall](https://www.theflightwall.com) is selling their version for a fair price, especially if you don't already have an ADS-B receiver and antenna. This code has a bunch of overrides (to try to save API credits) while they just call FlightAware and cache everything for all their users. That being said, there was something super cool though about me going back to my embedded developer days of building something and putting it on a board and seeing the changes happen.

Everything beyond this point is probably AI written with some minor tweaks, but the past few paragraphs are def not :) 

## How it works

My Raspberry Pi reads positions from my local ADS-B feeder, finds the closest aircraft and sends the flight details and airline logo over Wi-Fi. The ESP32-S3 draws the text and logo, scrolls long names and handles the alert border and chime. The Pi serves the web interface and draws its preview. When no airline or custom logo matches, the Pi combines one of six [aircraft icons](pi/aircraft-icons/) with a [Flagpedia](https://flagpedia.net/download/icons) flag for the aircraft address allocation.

Turn on **Display → Split-flap mode** to flip the flight number and airport codes when a new aircraft appears. Optional mechanical clicks have their own volume and can follow or ignore chime quiet hours. The animation and sound both default to off.

- See the airline, flight number, aircraft, route, distance, altitude, heading and speed.
- Show the nearest aircraft all the time or light up only when a plane comes within your chosen radius.
- Get a red border and optional chime for nearby flights, or a silent yellow border for high-altitude traffic.
- Set display hours and quiet hours for each day, preview the board in a browser and update the ESP32 over Wi-Fi.

**You can run this without an API key.** The Pi downloads [Virtual Radar Server standing data](https://github.com/vradarserver/standing-data) for airline, route, aircraft type and country lookups. FlightAware AeroAPI is optional and off by default.

VRS is accurate enough for this hobby project, which is why it only does the AeroAPI lookup if something is actually worth looking up (which in this case is anything that has a flight number and is below the altitude and radius selected)

## Getting started

1. Set up an ADS-B feeder that serves `/data/aircraft.json` and `/data/receiver.json` with receiver coordinates.
2. [Flash the ESP32 and connect the matrix](esp32/README.md).
3. [Install and start the Pi application](pi/README.md).
4. Open `http://<pi-ip>:8090`, save and test the two devices in **Connections**, then click **Start tracking** on the dashboard.

The dashboard port is hardcoded to `8090` in [pi/web_server.py](pi/web_server.py). If that port is taken, change `DEFAULT_PORT` to an unused port, restart the tracker, and use the new port in the URL.

## What did you end up buying?

### ADS-B feeder

You'll first need the feeding hardware, which is a Raspberry Pi, Power Supply, ADS-B dongle, and antenna. The [ADSB.im HW Section](https://adsb.im/supported) gives you an idea of what to look for. You don't need a lot of horsepower for this, I'm using a Pi3.

In terms of feeding ASD-B data, I use [adsb.im](https://adsb.im/) since it's by far the easiest ADS-B aggregator to set up. I like that it also lets me feed Flightradar24 and FlightAware. Feeding to Flightradar24 gives you extensive history data on flights as well. Note that feeding FlightAware also doubles your free allowance of lookups.

### RGB Matrix and Driver Board

My display is nowhere near either of my Pi's, so I went with a separate ESP32/HUB75 Wi-Fi board. If it was near the Pi I could buy a HUB75 bonnet instead (but this code would need to be altered to support it)

- [Waveshare ESP32-S3-RGB-Matrix](https://www.waveshare.com/esp32-s3-rgb-matrix.htm) The kit came with GPIO pinouts and a speaker. I'll figure out what to do with the pinouts eventually. As for the speaker, I didn't need it for the core purpose but I figured if I have it may as well use it (for the notification and split flap mimicking). Honestly this is overpowered for this project but it was easily available and well supported. Pimoroni and Adafruit sell similar components, but everything was out of stock when I ordered.

- [128×64 HUB75 RGB LED matrix](https://www.aliexpress.us/item/3256806484698558.html). Double and triple check the driver chips before ordering to make sure they're compatible. When I bought this the Matrix supported ICND2038S / ICN2012 . This seller was good about confirming what chips were on the board I was going to order.

- I use a Raspberry Pi 5 compatible power supply (5.1 V / 5 A, often labeled 27 W) and power my panel through the Waveshare board. I had no issues at full brightness, but you'll want to verify.

- I'm using a USB-C extension cord and a right angle connector with no issues


### Mounting

I do not have a 3D printer, which is what every other hobby project like this uses to frame and mount it, so I had to get creative. The back of the matrix has some M4 screwholes though (it's either M3 or M4 depending on the matrix). I took a 1x2 pine wood strip and screwed it into the horizontal back rails, and then stuffed everything in the middle, along with a picture frame hook. It doesn't look amazing from the back but it gets the job done (and no one is looking at the back anyway), and all I really need to do is spray paint the wood black so it matches the matrix. If you don't want to do that get a custom sized shadow box deep enough to hide all the components.

<p align="center">
<img width="400" height="233" alt="back" src="https://github.com/user-attachments/assets/14eb4199-c6e3-4324-a57b-82633da5df6f" />
</p>

## License and credits

[MIT](LICENSE) for the original code and documentation. Have at it. If you make something cool out of my vibe-coded flight tracker, I'd love to see it.

The MIT grant doesn't cover the following assets or third-party data.

- The [7×13 bitmap font](pi/fonts/README.md) is public domain.
- I adapted the [airport chime](esp32/chime.h) from [Airport Call](https://pixabay.com/sound-effects/film-special-effects-airport-call-157168/) by gustavorezende, licensed under the [Pixabay Content License](https://pixabay.com/service/license-summary/). [How to substitute your own sound](esp32/README.md#changing-the-chime-optional). You can find other chimes here as well: https://pixabay.com/sound-effects/search/flughafen/
- Standing data, additional airline logos and API data are supplied separately by their respective sources.
