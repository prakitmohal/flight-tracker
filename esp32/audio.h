#pragma once
#include <Wire.h>
#include <ESP_I2S.h>
#include "chime.h"

// Pins (Waveshare WLED page + community wiki)
#define I2S_MCLK   12
#define I2S_BCLK   43
#define I2S_WS     38
#define I2S_DOUT   21
#define PA_PIN     11
#define CODEC_ADDR 0x18
#define SAMPLE_RATE 16000

I2SClass i2s;
bool audioReady = false;
volatile uint8_t chimeVolume = 55;   // 0-100, loaded from flash in setup()
volatile bool chimeBusy = false;
static TaskHandle_t audioTask = nullptr;

static bool codecWrite(uint8_t reg, uint8_t val) {
  Wire.beginTransmission(CODEC_ADDR);
  Wire.write(reg);
  Wire.write(val);
  return Wire.endTransmission() == 0;
}

static int codecRead(uint8_t reg) {
  Wire.beginTransmission(CODEC_ADDR);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0) return -1;
  if (Wire.requestFrom((uint8_t)CODEC_ADDR, (uint8_t)1) != 1) return -1;
  return Wire.read();
}

static bool findCodec() {
  const int pairs[2][2] = {{47, 48}, {48, 47}};
  for (auto &p : pairs) {
    Wire.end();
    Wire.begin(p[0], p[1]);
    Wire.beginTransmission(CODEC_ADDR);
    if (Wire.endTransmission() == 0) {
      Serial.printf("ES8311 found: SDA=%d SCL=%d\n", p[0], p[1]);
      return true;
    }
  }
  Serial.println("ES8311 NOT found on I2C");
  return false;
}

// Runs on its own task so playback never blocks the web server
static void playChimeNow() {
  digitalWrite(PA_PIN, HIGH);
  delay(20);

  static int16_t frames[512];   // 256 stereo frames
  const size_t total = chime_raw_len / 2;
  size_t pos = 0;
  while (pos < total) {
    // volume 0-100 -> gain 0-255, squared so the slider feels natural
    uint32_t gain = (uint32_t)chimeVolume * chimeVolume * 255 / 10000;
    size_t n = min((size_t)256, total - pos);
    for (size_t i = 0; i < n; i++) {
      int16_t s;
      memcpy(&s, chime_raw + (pos + i) * 2, 2);
      s = (int16_t)(((int32_t)s * (int32_t)gain) >> 8);
      frames[2 * i]     = s;
      frames[2 * i + 1] = s;
    }
    i2s.write((uint8_t*)frames, n * 4);
    pos += n;
  }

  memset(frames, 0, sizeof(frames));
  for (int i = 0; i < 4; i++) i2s.write((uint8_t*)frames, sizeof(frames));
  digitalWrite(PA_PIN, LOW);
}

static void audioTaskFn(void*) {
  for (;;) {
    ulTaskNotifyTake(pdTRUE, portMAX_DELAY);   // sleep until requested
    playChimeNow();
    chimeBusy = false;
  }
}

bool audioBegin() {
  pinMode(PA_PIN, OUTPUT);
  digitalWrite(PA_PIN, LOW);

  i2s.setPins(I2S_BCLK, I2S_WS, I2S_DOUT, -1, I2S_MCLK);
  if (!i2s.begin(I2S_MODE_STD, SAMPLE_RATE, I2S_DATA_BIT_WIDTH_16BIT,
                 I2S_SLOT_MODE_STEREO, I2S_STD_SLOT_BOTH)) {
    Serial.println("I2S begin failed");
    return false;
  }

  if (!findCodec()) return false;

  Serial.printf("Chip ID: %02X %02X (expect 83 11)\n",
                codecRead(0xFD), codecRead(0xFE));

  codecWrite(0x00, 0x1F); delay(20);
  codecWrite(0x00, 0x00);
  codecWrite(0x00, 0x80);
  codecWrite(0x01, 0x3F);
  codecWrite(0x02, 0x00);
  codecWrite(0x03, 0x10);
  codecWrite(0x04, 0x10);
  codecWrite(0x05, 0x00);
  codecWrite(0x06, 0x03);
  codecWrite(0x07, 0x00);
  codecWrite(0x08, 0xFF);
  codecWrite(0x09, 0x0C);
  codecWrite(0x0A, 0x0C);
  codecWrite(0x0D, 0x01);
  codecWrite(0x0E, 0x02);
  codecWrite(0x12, 0x00);
  codecWrite(0x13, 0x10);
  codecWrite(0x1C, 0x6A);
  codecWrite(0x37, 0x08);
  codecWrite(0x31, 0x00);
  codecWrite(0x32, 0xB0);

  audioReady = true;
  xTaskCreatePinnedToCore(audioTaskFn, "chime", 6144, nullptr, 1, &audioTask, 0);
  return true;
}

// Returns immediately. Ignored if a chime is already playing.
bool requestChime() {
  if (!audioReady || chimeBusy) return false;
  chimeBusy = true;
  xTaskNotifyGive(audioTask);
  return true;
}