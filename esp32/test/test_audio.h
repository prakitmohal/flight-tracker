#pragma once
#include <Wire.h>
#include <ESP_I2S.h>
#include "plastic_click.h"

// Pins (Waveshare WLED page + community wiki)
#define I2S_MCLK   12
#define I2S_BCLK   43
#define I2S_WS     38
#define I2S_DOUT   21
#define PA_PIN     11
#define CODEC_ADDR 0x18
#define SAMPLE_RATE 16000

I2SClass i2s;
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

  return true;
}
