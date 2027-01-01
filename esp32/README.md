# ESP32 matrix driver

I use a [Waveshare ESP32-S3-RGB-Matrix](https://docs.waveshare.com/ESP32-S3-RGB-Matrix) with a single 128x64 HUB75 panel. The Pi sends formatted flight details and a 34×34 airline logo. The ESP32 draws the panel with the U8g2 7×13 font, animates flight changes, scrolls long text, draws the alert border and plays the chime.

## What to install

Open `esp32.ino` in the Arduino IDE. In Boards Manager, install **esp32 by Espressif Systems**.

Install these through Library Manager:

- ESP32 HUB75 LED MATRIX PANEL DMA Display
- Adafruit GFX Library
- U8g2_for_Adafruit_GFX (tested with 1.8.0)

Update the Pi software before flashing this sketch. Each `/flight` request must include all eight positions from `BOARD_LAYOUT` in [renderer.py](../pi/renderer.py). The board rejects missing or invalid layouts. To change positions later, edit that table and restart the Pi tracker.

Select **Waveshare ESP32-S3-RGB-Matrix** in the Arduino IDE and keep the default board settings.

When upgrading from v1.0.0, stop tracking, flash the main `esp32.ino` sketch, then start the updated Pi application. Both sides require the JSON flight protocol.

The Pi posts JSON to `/flight`. The first request includes the logo as RGB565 hex. Later requests use its checksum. If the board needs the image again, it returns HTTP 409 and the Pi retries with the image. The clear command and diagnostic images clear the cached logo. The animation runs locally, so changes to speed and altitude can arrive while the characters are flipping.

## Wi-Fi and uploads

### Windows shortcut after the first USB flash

Double-click **Upload Firmware.cmd** with the matrix on the same network.
Confirm the board address and enter the current OTA password when prompted.
If automatic discovery fails, enter the matrix IP. The shortcut uses the saved
application binary and offers to compile if it's missing or older than the sketch
or headers. Force a rebuild after changing Arduino libraries or board settings.

For a build without uploading, run `powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File esp32\firmware.ps1 -Build`
from the repository root. Use `-Check` instead to check the saved build without
contacting the board. The helper targets the per-user Arduino IDE installation
and ESP32 core 4.0.0. Keep `%LOCALAPPDATA%\FlightTracker\firmware` private.
The firmware contains Wi-Fi and OTA credentials.

### Arduino IDE setup

The display uses DMA double buffering automatically with standard whole-pixel
scrolling. If startup fails, the board uses one buffer for a recovery boot
and retries double buffering on the next restart.

1. Copy `secrets.example.h` to `secrets.h` in this folder. Git ignores the local copy.
2. Set `WIFI_SSID` and `WIFI_PASS` for your 2.4 GHz Wi-Fi network. Set `OTA_PASS` to a password of your own for over-the-air firmware uploads.
3. For the first upload, connect the board with a USB data cable, select its USB port in the Arduino IDE and click Upload.
4. Open Serial Monitor at 115200 baud and reset the board to see its IP address. From the same network, open [matrix-driver.local/status](http://matrix-driver.local/status). If the name doesn't resolve, use `http://<board-ip>/status`.
5. For later uploads, select the `matrix-driver` network port in the Arduino IDE and enter your OTA password when prompted. USB still works if the network port doesn't show up.

**If the panel goes dark after a minute**, check that the [Pi tracker](../pi/README.md) is running and can reach the board. The ESP32 blanks the panel after 60 seconds without a heartbeat from the Pi. When heartbeats resume, the Pi's display schedule determines whether the panel lights up.

## What survives a reboot?

| Board setting | Factory default |
| --- | --- |
| Brightness | 60 out of 255 |
| Chime volume | 25% |
| Scroll speed | 20 pixels per second |
| Orientation | Normal |
| Split-flap animation | Off |
| Mechanical sound | Off |
| Mechanical volume | 25% |
| Chime quiet hours for mechanical sound | Respect |

The ESP32 saves these settings in flash. Use Dashboard for chime volume and Display for the other settings.

The plastic click in `plastic_click.h` was generated with OpenAI Sound for this project. The ESP32 mixes the 83 ms sample with the chime on one audio task. The clicks get quieter while the notification chime plays. The Pi sends `chimeAllowed` with each flight. If that field is missing, the board stays silent in Respect mode.

Upload the sketch again after changing credentials, the chime, wiring definitions or firmware. Pi code and web page changes don't require a reflash. If you're upgrading from an earlier firmware, flash this version for brightness readback, persistence and automatic wake during color and image tests.

## Changing the chime (optional)

I've included `chime.h`, so you can skip this step if you're happy with the existing sound. I store the chime in the firmware since I don't plan on rotating sounds. Pick your favorite airport chime!

`audio.h` expects raw 16 kHz mono audio with signed 16-bit little-endian samples. To use your own clip, put it in this folder as `chime.mp3` and run these commands in Bash (including WSL) with FFmpeg, xxd and sed installed. This replaces `chime.h`.

```bash
ffmpeg -i chime.mp3 -ac 1 -ar 16000 -c:a pcm_s16le -f s16le chime.raw
xxd -i chime.raw | sed 's/^unsigned /const unsigned /' > chime.h
```
