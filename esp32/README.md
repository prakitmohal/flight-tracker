## What to install

The Arduino software will whine if you try to install this off the bat without including dependencies

Boards: esp32

Libraries
- ESP32 HUB75 LED MATRIX PANEL DMA Display
- Adafruit GFX Library

## chime.h

The Waveshare board comes with a speaker, so, if desired, pick your favorite airport chime (https://www.youtube.com/watch?v=HaiT5OJEGlo), download it, and you can convert that into your own chime using the following command

`xxd -i chime.mp3 chime.h`

I opted to hardcode this into the board since I wasn't planning on rotating chime sounds
