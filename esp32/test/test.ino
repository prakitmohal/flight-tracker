// Standalone split-flap test. Use the existing esp32/secrets.h on the
// compiler include path, or copy it beside this sketch for Arduino IDE.
// All graphics and timing are local. Wi-Fi is only for OTA recovery.
#include <ESP32-HUB75-MatrixPanel-I2S-DMA.h>
#include <Adafruit_GFX.h>
#include <U8g2_for_Adafruit_GFX.h>
#include <Preferences.h>
#include <WiFi.h>
#include <ArduinoOTA.h>
#include "secrets.h"
#include "test_audio.h"

constexpr uint32_t SWITCH_MS = 10000, FRAME_US = 16667;
constexpr uint16_t WHITE = 0xffff;
MatrixPanel_I2S_DMA *panel;
bool rotated, otaReady, secondFlight;
uint32_t lastSwitch, lastFrame;
bool animating;

constexpr char ORDER[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890- ";
constexpr int POSITIONS = sizeof(ORDER)-1;
// 37 steps, including the slow start, final four flips and cell staggering.
constexpr int SETTLE_MS = 3500;

// The 7x13 font's nine-pixel capitals fit the original 12-row pitch.
// A 7-pixel canvas uses one packed byte per scanline.
GFXcanvas1 stationary(7,12), incoming(7,12);
U8G2_FOR_ADAFRUIT_GFX flapFont;

void drawGlyph(GFXcanvas1 &cell, uint8_t c) {
  cell.fillScreen(0);
  if (c == 127) {
    cell.drawFastHLine(0,5,6,1);
    cell.drawLine(3,3,5,5,1);
    cell.drawLine(3,7,5,5,1);
  } else if (c == 128 || c == 129) {
    // The reduced ASCII font omits arrows.
    int x = c == 128 ? 5 : 1;
    int y = c == 128 ? 3 : 7;
    cell.drawLine(1,7,5,3,1);
    cell.drawLine(x,y,3,y,1);
    cell.drawLine(x,y,x,5,1);
  } else {
    flapFont.begin(cell);
    flapFont.drawGlyph(0,10,c);
  }
}

struct Flight {
  const char *code, *route, *distance, *speed, *altitude, *heading, *aircraft, *airline;
};
const Flight flights[] = {
  {"DL582 ", "ATL\177BOS", "1.8nm", "322kt", "4500ft", "NE\200", "A321", "Delta Air Lines"},
  {"UA1234", "ORD\177ZRH", "4.8nm", "420kt", "24000ft", "SW\201", "B789", "United Airlines"}
};

void rowPixels(int x, int y, uint8_t bits, uint16_t color) {
  for (int col = 0; col < 7; col++) {
    panel->drawPixel(rotated ? 127-x-col : x+col, rotated ? 63-y : y,
                     (bits & (128 >> col)) ? color : 0);
  }
}

void letter(int x, int y, uint8_t c) {
  drawGlyph(stationary,c);
  for (int r = 0; r < 12; r++) rowPixels(x, y+r, stationary.getBuffer()[r], WHITE);
}

void lineText(int x, int y, const char *s) {
  while (*s) {
    letter(x,y,*s++);
    x += 7;
  }
}

// Use the same landing times for sound and graphics, independent of frame rate.
int stepMs(int k, int left) {
  constexpr int finish[] = {205,155,120,97};
  return left < 4 ? finish[left] : (k ? 82 : 125);
}

constexpr int CLICK_VOLUME = 25;  // 0..100, independent of the saved chime volume
TaskHandle_t soundTask = nullptr;

void markLandings(uint8_t *events, char a, char b, int ms) {
  const char *start = strchr(ORDER,a), *end = strchr(ORDER,b);
  if (!start || !end) return;
  int count = (end-start+POSITIONS)%POSITIONS;
  for (int k=0; k<count; ++k) {
    int left = count-k-1;
    ms += stepMs(k,left);
    if (ms <= SETTLE_MS && (left == 0 || !events[ms]))
      events[ms] = left == 0 ? 2 : 1;
  }
}

void playTransition(bool toSecond) {
  const Flight &to = flights[toSecond], &from = flights[!toSecond];
  static uint8_t events[SETTLE_MS+1];
  memset(events,0,sizeof(events));
  for (int i=0; i<6; i++) {
    int j = i < 3 ? i : i+1;
    markLandings(events,from.code[i],to.code[i],i*9);
    markLandings(events,from.route[j],to.route[j],(7+j)*9);
  }

  // Group crowded landings so the mechanism still sounds like separate clicks.
  // Five voices cover the 83 ms tail at the slowest rate and 21 ms spacing.
  struct Voice { float pos, rate, gain; };
  Voice voices[5] = {};
  constexpr int samples = sizeof(plasticClick)/sizeof(plasticClick[0]);
  constexpr int perMs = SAMPLE_RATE/1000;
  static int16_t pcm[128*2];
  int last = -100, next = 0, clicks = 0;
  const float volume = CLICK_VOLUME/100.0f;
  digitalWrite(PA_PIN,HIGH);
  // The first landing is at least 125 ms in, allowing the amplifier to wake.
  for (int base=0; base<(SETTLE_MS+220)*perMs; base+=128) {
    for (int n=0; n<128; ++n) {
      int sample = base+n+CLICK_ONSET;
      int ms = sample/perMs;
      if (sample%perMs == 0 && ms<=SETTLE_MS && events[ms]) {
        bool finalStep = events[ms] == 2;
        if (ms-last >= 21 && (finalStep || ms-last >= random(47,86))) {
          float rate = random(940,1061)/1000.0f;
          float gain = random(740,1051)/1000.0f;
          voices[next] = {0,rate,gain*(finalStep ? 1.23f : 1.0f)};
          next = (next+1)%5;
          last = ms;
          clicks++;
        }
      }
      float mixed = 0;
      for (auto &v : voices) {
        if (!v.gain) continue;
        int k = int(v.pos);
        if (k >= samples-1) { v.gain = 0; continue; }
        mixed += v.gain*(plasticClick[k]+(v.pos-k)*(plasticClick[k+1]-plasticClick[k]));
        if (k >= CLICK_ONSET) v.gain *= 0.996303f; // 270-sample decay
        v.pos += v.rate;
      }
      int16_t out = int16_t(29818*volume*volume*tanhf(mixed/24576.0f));
      pcm[2*n] = pcm[2*n+1] = out;
    }
    if (i2s.write((uint8_t*)pcm,sizeof(pcm)) != sizeof(pcm)) {
      Serial.println("Audio write failed");
      break;
    }
  }
  digitalWrite(PA_PIN,LOW);
  Serial.printf("Plastic flap clicks: %d\n",clicks);
}

void soundLoop(void*) {
  for (;;) {
    uint32_t direction = 0;
    xTaskNotifyWait(0,UINT32_MAX,&direction,portMAX_DELAY);
    playTransition(direction == 2);
  }
}

// Forward-only wheel. Letters, numbers and blanks all use the same ring.
void wheel(int x, int y, char a, char b, int elapsed) {
  if (elapsed <= 0 || a == b) return letter(x,y,a);
  const char *start = strchr(ORDER,a);
  const char *end = strchr(ORDER,b);
  if (!start || !end || !a || !b) return letter(x,y,b);
  const int count = (end-start+POSITIONS)%POSITIONS;
  for (int k = 0; k < count; k++) {
    int left = count-k-1;
    int duration = stepMs(k,left);
    char next = ORDER[(start-ORDER+k+1)%POSITIONS];
    if (elapsed < duration) {
      float p = (float(elapsed)/duration - .22f)/.78f;
      if (p <= 0) return letter(x,y,a);
      drawGlyph(stationary,a);
      drawGlyph(incoming,next);
      const uint8_t *oldRows = stationary.getBuffer();
      const uint8_t *newRows = incoming.getBuffer();
      float tilt = cosf(PI*p);
      int h = roundf(6*fabsf(tilt));
      uint8_t light = 85 + 26*h;
      uint16_t shade = panel->color565(light,light,light);
      for (int r = 0; r < 12; r++) {
        uint8_t bits = (r < 6 ? newRows : oldRows)[r];
        uint16_t color = WHITE;
        if (tilt > 0 && r >= 6-h && r < 6) {
          bits = oldRows[(r-6+h)*6/h];
          color = shade;
        } else if (tilt < 0 && r >= 6 && r < 6+h) {
          bits = newRows[6+(r-6)*6/h];
          color = shade;
        }
        if (r == 5 && p > .12f && p < .88f) bits = 0;
        rowPixels(x,y+r,bits,color);
      }
      return;
    }
    elapsed -= duration;
    a = next;
  }
  letter(x,y,b);
}

void drawBoard(int elapsed, bool full) {
  const Flight &to = flights[secondFlight], &from = flights[!secondFlight];
  if (full) {
    panel->clearScreen();
    lineText(92,1,to.distance);
    lineText(92,13,to.speed);
    lineText(37,25,to.altitude);
    lineText(106,25,to.heading);
    lineText((128-7*int(strlen(to.aircraft)))/2,37,to.aircraft);
    lineText((128-7*int(strlen(to.airline)))/2,49,to.airline);
    letter(58,13,127);
  }
  for (int i=0; i<6; i++) {
    wheel(37+i*7,1,from.code[i],to.code[i],elapsed-i*9);
    int j = i < 3 ? i : i+1;
    wheel(37+j*7,13,from.route[j],to.route[j],elapsed-(7+j)*9);
  }
}

void setup() {
  Serial.begin(115200);
  flapFont.setFont(u8g2_font_7x13_mr);
  flapFont.setFontMode(1);
  flapFont.setForegroundColor(1);
  HUB75_I2S_CFG cfg(128,64,1);
  cfg.gpio.r1 = 4;   cfg.gpio.g1 = 5;   cfg.gpio.b1 = 6;
  cfg.gpio.r2 = 7;   cfg.gpio.g2 = 15;  cfg.gpio.b2 = 16;
  cfg.gpio.a  = 18;  cfg.gpio.b  = 8;   cfg.gpio.c  = 3;
  cfg.gpio.d  = 42;  cfg.gpio.e  = 9;
  cfg.gpio.lat = 40; cfg.gpio.oe = 2;   cfg.gpio.clk = 41;
  cfg.driver = HUB75_I2S_CFG::SHIFTREG;
  cfg.clkphase = false;
  cfg.i2sspeed = HUB75_I2S_CFG::HZ_16M;
  panel = new MatrixPanel_I2S_DMA(cfg);
  if (!panel->begin()) {
    Serial.println("Matrix init failed");
    panel = nullptr;
  }
  Preferences prefs;
  prefs.begin("matrix",true);
  rotated = prefs.getBool("flip180",false);
  uint8_t level = prefs.getUChar("brightness",60);
  prefs.end();
  if (panel) {
    panel->setBrightness8(level);
    drawBoard(SETTLE_MS,true);
  }
  if (panel && CLICK_VOLUME > 0 && audioBegin()) {
    if (xTaskCreatePinnedToCore(soundLoop,"plastic",6144,nullptr,1,&soundTask,0) != pdPASS) {
      soundTask = nullptr;
      Serial.println("Sound task unavailable");
    }
  }
  lastSwitch = millis();
  WiFi.mode(WIFI_STA);
  WiFi.setHostname("matrix-driver");
  WiFi.begin(WIFI_SSID,WIFI_PASS);
}

void loop() {
  if (!otaReady && WiFi.status() == WL_CONNECTED) {
    ArduinoOTA.setHostname("matrix-driver");
    ArduinoOTA.setPassword(OTA_PASS);
    ArduinoOTA.begin();
    otaReady = true;
    Serial.println(WiFi.localIP());
  }
  if (otaReady) ArduinoOTA.handle();
  if (!panel) { delay(10); return; }
  uint32_t now = millis();
  bool change = now-lastSwitch >= SWITCH_MS;
  if (change) {
    secondFlight = !secondFlight;
    lastSwitch = now;
    animating = true;
    if (soundTask) xTaskNotify(soundTask,secondFlight ? 2 : 1,eSetValueWithOverwrite);
  }
  uint32_t us = micros();
  if (animating && (change || us-lastFrame >= FRAME_US)) {
    lastFrame = us;
    drawBoard(now-lastSwitch,change);
    animating = now-lastSwitch < SETTLE_MS;
  }
  delay(1);
}
