# ESP32 matrix driver

I use a [Waveshare ESP32-S3-RGB-Matrix](https://docs.waveshare.com/ESP32-S3-RGB-Matrix) with a single 128x64 HUB75 panel. The Pi renders the flight information and sends it over Wi-Fi. The ESP32 drives the panel, scrolls long text, draws the alert border and plays the chime.

## What to install

Open `esp32.ino` in the Arduino IDE. In Boards Manager, install **esp32 by Espressif Systems**. I verified that the sketch compiles with core 4.0.0 and the ESP32S3 Dev Module target (`esp32:esp32:esp32s3`) using placeholder credentials. That was a compile check only.

Install these through Library Manager:

- ESP32 HUB75 LED MATRIX PANEL DMA Display
- Adafruit GFX Library

## Board settings

These are suggested starting settings for the Waveshare N32R16 board. The exact Arduino core version and Tools menu settings used for the original build aren't recorded here.

| Arduino IDE setting | Suggested value |
| --- | --- |
| Board | ESP32S3 Dev Module |
| Flash Size | 32 MB |
| PSRAM | OPI PSRAM (16 MB onboard) |
| Partition Scheme | Choose a layout with two OTA app slots, each large enough for the compiled sketch. Avoid "No OTA" layouts. |

## Wi-Fi and uploads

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

The ESP32 saves these four settings in flash. Existing saved values take precedence over new defaults. Use Dashboard for volume and Display for the other three.

Upload the sketch again after changing credentials, the chime, wiring definitions or firmware. Pi code and web page changes don't require a reflash. If you're upgrading from an earlier firmware, flash this version for brightness readback, persistence and automatic wake during color and image tests.

## Changing the chime (optional)

I've included `chime.h`, so you can skip this step if you're happy with the existing sound. I store the chime in the firmware since I don't plan on rotating sounds. If you plan to share your build, choose a recording you have permission to redistribute.

`audio.h` expects raw 16 kHz mono audio with signed 16-bit little-endian samples. To use your own clip, put it in this folder as `chime.mp3` and run these commands in Bash (including WSL) with FFmpeg, xxd and sed installed. This replaces `chime.h`.

```bash
ffmpeg -i chime.mp3 -ac 1 -ar 16000 -c:a pcm_s16le -f s16le chime.raw
xxd -i chime.raw | sed 's/^unsigned /const unsigned /' > chime.h
```

Keep the filename `chime.raw` so xxd generates the names `chime_raw` and `chime_raw_len` that the player uses. The sed step makes both declarations constant so the samples can stay in flash. Upload the sketch again to hear the new chime.
