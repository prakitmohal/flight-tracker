#pragma once
#include <Wire.h>
#include <ESP_I2S.h>
#include "chime.h"
#include "plastic_click.h"

// Pins (Waveshare WLED page + community wiki)
#define I2S_MCLK   12
#define I2S_BCLK   43
#define I2S_WS     38
#define I2S_DOUT   21
#define PA_PIN     11
#define CODEC_ADDR 0x18
#define SAMPLE_RATE 16000

// The display builds a time-ordered list from its own wheel timings.
// Negative times mark final landings, which get a little extra emphasis.
constexpr int FLAP_SETTLE_MS = 3500;
constexpr int MIN_CLICK_MS = 21;
struct ClickPlan {
  int16_t hits[FLAP_SETTLE_MS / MIN_CLICK_MS + 1];
  int count;
};

class ClickPlayer {
  struct Voice { float pos, rate, gain; };
  Voice voices[5] = {};
  int next = 0, cursor = 0, sample = 0;
  ClickPlan plan = {};

public:
  bool active = false;

  void receive(QueueHandle_t queue) {
    if (!xQueueReceive(queue, &plan, 0)) return;
    memset(voices, 0, sizeof(voices));
    next = cursor = sample = 0;
    active = plan.count > 0;
  }

  float read() {
    if (!active) return 0;
    if (cursor < plan.count) {
      int hit = plan.hits[cursor];
      if (sample + CLICK_ONSET >= abs(hit) * (SAMPLE_RATE / 1000)) {
        float rate = random(940,1061)/1000.0f;
        float gain = random(740,1051)/1000.0f;
        voices[next] = {0,rate,gain*(hit < 0 ? 1.23f : 1.0f)};
        next = (next+1)%5;
        cursor++;
      }
    }
    sample++;
    active = cursor < plan.count;
    float mixed = 0;
    for (auto &v : voices) {
      if (!v.gain) continue;
      int k = int(v.pos);
      if (k >= int(sizeof(plasticClick)/sizeof(plasticClick[0]))-1) {
        v.gain = 0;
        continue;
      }
      active = true;
      mixed += v.gain*(plasticClick[k]+(v.pos-k)*(plasticClick[k+1]-plasticClick[k]));
      if (k >= CLICK_ONSET) v.gain *= 0.996303f;
      v.pos += v.rate;
    }
    return 29818*tanhf(mixed/24576.0f);
  }
};

bool flapSound = false;
bool flapQuiet = true;
volatile uint8_t flapVolume = 25;
static QueueHandle_t clickQueue = nullptr;
constexpr uint32_t CHIME_EVENT = 1, FLAP_EVENT = 2;

I2SClass i2s;
bool audioReady = false;
volatile uint8_t chimeVolume = 25;   // 0-100, loaded from flash in setup()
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

// Only this task writes I2S. A newer transition replaces pending clicks,
// and the notification chime can start independently in any audio block.
static void submitClicks(const ClickPlan &plan) {
  if (!audioReady) return;
  xQueueOverwrite(clickQueue, &plan);
  xTaskNotify(audioTask, FLAP_EVENT, eSetBits);
}

static void stopClicks() {
  submitClicks(ClickPlan{});
}

static void audioTaskFn(void*) {
  static ClickPlayer clicks;
  static int16_t frames[128*2];
  constexpr size_t total = chime_raw_len / 2;
  size_t pos = total;
  int drain = 0;
  bool powered = false;
  for (;;) {
    uint32_t flags = 0;
    xTaskNotifyWait(0, UINT32_MAX, &flags, powered ? 0 : portMAX_DELAY);
    if (flags & CHIME_EVENT) pos = 0;
    if (flags & FLAP_EVENT) clicks.receive(clickQueue);
    if (pos < total || clicks.active) {
      if (!powered) {
        digitalWrite(PA_PIN, HIGH);
        powered = true;
        if (pos < total) delay(20);
      }
      drain = 8;
    } else if (!powered) {
      continue;
    } else if (!drain--) {
      digitalWrite(PA_PIN, LOW);
      powered = false;
      continue;
    }
    float volume = flapVolume / 100.0f;
    float chime = chimeVolume / 100.0f;
    for (int i=0; i<128; ++i) {
      float value = clicks.read() * volume * volume;
      if (pos < total) {
        int16_t tone;
        memcpy(&tone, chime_raw + pos*2, 2);
        if (chime > 0) value = 0.25f*value + tone*chime*chime;
        if (++pos == total) chimeBusy = false;
      }
      frames[2*i] = frames[2*i+1] = int16_t(constrain(value,-32768.0f,32767.0f));
    }
    if (i2s.write((uint8_t*)frames,sizeof(frames)) != sizeof(frames)) {
      Serial.println("Audio write failed");
      delay(8);
    }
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

  clickQueue = xQueueCreate(1, sizeof(ClickPlan));
  if (!clickQueue) return false;
  if (xTaskCreatePinnedToCore(audioTaskFn, "audio", 6144, nullptr, 1, &audioTask, 0) != pdPASS) {
    vQueueDelete(clickQueue);
    return false;
  }
  audioReady = true;
  return true;
}

// Returns immediately. Ignored if a chime is already playing.
bool requestChime() {
  if (!audioReady || chimeBusy) return false;
  chimeBusy = true;
  xTaskNotify(audioTask, CHIME_EVENT, eSetBits);
  return true;
}