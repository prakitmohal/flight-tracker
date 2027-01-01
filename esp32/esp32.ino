#include <ESP32-HUB75-MatrixPanel-I2S-DMA.h>
#include <Adafruit_GFX.h>
#include <WiFi.h>
#include <WebServer.h>
#include <ESPmDNS.h>
#include <ArduinoOTA.h>
#include <Preferences.h>
#include "secrets.h"
#include "audio.h"
#include "flight_display.h"

// ---- EDIT THESE ----

const char* HOSTNAME = "matrix-driver";
#define PYTHON_HEARTBEAT_TIMEOUT_MS 60000UL // Have the Pi send a heartbeat every 60 seconds. If it stops, turn off the display to save power and avoid burn-in.

// --------------------

#define PANEL_W     128
#define PANEL_H     64
#define PANEL_CHAIN 1
#define TOTAL_W     (PANEL_W * PANEL_CHAIN)
#define MARQUEE_STALL_LOG_THRESHOLD_MS 150
#define IMG_W       32
#define IMG_H       32

MatrixPanel_I2S_DMA *display = nullptr;
GFXcanvas16 canvas(TOTAL_W, PANEL_H);   // off-screen drawing buffer
WebServer server(80);
Preferences prefs;

bool isOn = true;
unsigned long lastPythonHeartbeat = 0;
bool pythonHeartbeatTimedOut = false;
uint8_t level = 60;
Mode mode = MODE_COLOR;
uint16_t fillColor = 0x07E0;            // green (RGB565)
uint16_t imgBuf[IMG_W * IMG_H];
bool hasImage = false;
bool alertBorderActive = false;
bool alertBorderYellow = false;
bool flip180 = false;
uint8_t marqueeSpeed = 20;   // pixels/second (1-60)

MarqueeMask airlineMarquee = {nullptr, 0, 0, 0, 0};
MarqueeMask aircraftMarquee = {nullptr, 0, 0, 0, 0};
bool marqueeActive = false;
unsigned long lastMarqueeFrame = 0;
bool doubleBuffer = false;
bool pendingSwap = false;

// ---- Display ----

void applyPower() {
  if (!isOn) stopClicks();
  display->setBrightness8(isOn ? level : 0);
}

void drawAlertBorder() {
  if (!alertBorderActive) return;

  uint16_t borderColor = alertBorderYellow
    ? display->color565(255, 255, 0)
    : display->color565(255, 0, 0);
  for (int x = 0; x < TOTAL_W; x++) {
    display->drawPixel(x, 0, borderColor);
    display->drawPixel(x, PANEL_H - 1, borderColor);
  }
  for (int y = 1; y < PANEL_H - 1; y++) {
    display->drawPixel(0, y, borderColor);
    display->drawPixel(TOTAL_W - 1, y, borderColor);
  }
}

// Copy a canvas region to the panel, rotated 180 if needed
void copyRegion(int x0, int y0, int w, int h) {
  uint16_t *buf = canvas.getBuffer();
  for (int y = y0; y < y0 + h; y++) {
    for (int x = x0; x < x0 + w; x++) {
      if (alertBorderActive &&
          (x == 0 || x == TOTAL_W - 1 || y == 0 || y == PANEL_H - 1)) {
        continue;
      }
      uint16_t c = buf[y * TOTAL_W + x];
      if (flip180) display->drawPixel(TOTAL_W - 1 - x, PANEL_H - 1 - y, c);
      else         display->drawPixel(x, y, c);
    }
  }
  drawAlertBorder();
}

// Combine partial updates from the same loop into one DMA swap. Replay
// the changed area onto the old front buffer so both retain static content.
int dirtyLeft, dirtyTop, dirtyRight, dirtyBottom;
void presentRegion(int x, int y, int w, int h) {
  copyRegion(x, y, w, h);
  if (!doubleBuffer) return;
  dirtyLeft = pendingSwap ? min(dirtyLeft, x) : x;
  dirtyTop = pendingSwap ? min(dirtyTop, y) : y;
  dirtyRight = pendingSwap ? max(dirtyRight, x+w) : x+w;
  dirtyBottom = pendingSwap ? max(dirtyBottom, y+h) : y+h;
  pendingSwap = true;
}

void finishFrame() {
  if (!pendingSwap) return;
  display->flipDMABuffer();
  copyRegion(dirtyLeft, dirtyTop, dirtyRight-dirtyLeft, dirtyBottom-dirtyTop);
  pendingSwap = false;
}

void present() {
  presentRegion(0, 0, TOTAL_W, PANEL_H);
}

// ---- Marquees ----

void clearMarquees() {
  free(airlineMarquee.bitmap);
  free(aircraftMarquee.bitmap);
  airlineMarquee.bitmap = nullptr;
  airlineMarquee.width = 0;
  airlineMarquee.top = 0;
  airlineMarquee.height = 0;
  airlineMarquee.offset = 0;
  aircraftMarquee.bitmap = nullptr;
  aircraftMarquee.width = 0;
  aircraftMarquee.top = 0;
  aircraftMarquee.height = 0;
  aircraftMarquee.offset = 0;
  marqueeActive = false;
}

void drawMarqueeMask(const MarqueeMask &mask) {
  if (!mask.bitmap || !mask.width || !mask.height) return;

  uint16_t *buf = canvas.getBuffer();
  int rowBytes = (mask.width + 7) / 8;
  for (int y = 0; y < mask.height; y++) {
    for (int x = 0; x < TOTAL_W; x++) {
      int sourceX = (mask.offset + x - 2) % mask.width;
      if (sourceX < 0) sourceX += mask.width;
      bool lit = mask.bitmap[y * rowBytes + sourceX / 8] & (0x80 >> (sourceX % 8));
      buf[(mask.top + y) * TOTAL_W + x] = lit ? 0xFFFF : 0;
    }
  }
}

void renderMarquees() {
  drawMarqueeMask(airlineMarquee);
  drawMarqueeMask(aircraftMarquee);

  int top = PANEL_H;
  int bottom = 0;
  if (airlineMarquee.bitmap && airlineMarquee.height) {
    top = airlineMarquee.top;
    bottom = airlineMarquee.top + airlineMarquee.height;
  }
  if (aircraftMarquee.bitmap && aircraftMarquee.height) {
    if (aircraftMarquee.top < top) top = aircraftMarquee.top;
    int aircraftBottom = aircraftMarquee.top + aircraftMarquee.height;
    if (aircraftBottom > bottom) bottom = aircraftBottom;
  }
  if (top < bottom) presentRegion(0, top, TOTAL_W, bottom - top);
}

void updateMarquees() {
  if (!marqueeActive) return;
  unsigned long now = millis();
  unsigned long frameGap = now - lastMarqueeFrame;
  unsigned long intervalMs = 1000UL / marqueeSpeed;
  if (frameGap < intervalMs) return;
  lastMarqueeFrame = now;
  if (airlineMarquee.bitmap) {
    airlineMarquee.offset = (airlineMarquee.offset + 1) % airlineMarquee.width;
  }
  if (aircraftMarquee.bitmap) {
    aircraftMarquee.offset = (aircraftMarquee.offset + 1) % aircraftMarquee.width;
  }
  renderMarquees();
  if (frameGap > MARQUEE_STALL_LOG_THRESHOLD_MS) {
    Serial.printf("marquee frame gap=%lums\n", frameGap);
  }
}

void drawScreen() {
  if (mode == MODE_FLIGHT) { present(); return; }
  canvas.fillScreen(0);   // start from black

  if (mode == MODE_COLOR) {
    canvas.fillScreen(fillColor);
  } else if (mode == MODE_IMAGE && hasImage) {
    int ix = (TOTAL_W - IMG_W) / 2;
    int iy = (PANEL_H - IMG_H) / 2;
    // 1px white border just outside the image
    canvas.drawRect(ix - 1, iy - 1, IMG_W + 2, IMG_H + 2, 0xFFFF);
    canvas.drawRGBBitmap(ix, iy, imgBuf, IMG_W, IMG_H);
  }

  present();
}

// ---- Persistent Storage ----

void saveState() {
  prefs.begin("matrix", false);
  prefs.putUChar("mode", (uint8_t)mode);
  prefs.putUShort("color", fillColor);
  prefs.putBool("has", hasImage);
  prefs.end();
}

void saveImage() {
  prefs.begin("matrix", false);
  prefs.putBytes("img", imgBuf, sizeof(imgBuf));
  prefs.end();
}

void loadState() {
  prefs.begin("matrix", false);
  mode = (Mode)prefs.getUChar("mode", MODE_COLOR);
  fillColor = prefs.getUShort("color", 0x07E0);
  hasImage = prefs.getBool("has", false);
  if (hasImage) prefs.getBytes("img", imgBuf, sizeof(imgBuf));
  FlightDisplay::splitFlap = prefs.getBool("splitFlap", false);
  flapSound = prefs.getBool("flapSound", false);
  flapQuiet = prefs.getBool("flapQuiet", true);
  flapVolume = prefs.getUChar("flapVolume", 25);
  flip180 = prefs.getBool("flip180", false);
  level = prefs.getUChar("brightness", 60);
  marqueeSpeed = constrain(prefs.getUChar("mspeed", 20), 1, 60);
  prefs.end();
  if (mode == MODE_IMAGE && !hasImage) mode = MODE_BLANK;
}

// ---- HTTP Handlers ----

void showDiagnostic() {
  // Give tests a fresh timeout even when tracking is stopped.
  lastPythonHeartbeat = millis();
  pythonHeartbeatTimedOut = false;
  isOn = true;
  alertBorderActive = false;
  drawScreen();
  applyPower();
}

void handleImage() {
  String hex = server.arg("plain");
  if (hex.length() != IMG_W * IMG_H * 4) {
    server.send(400, "text/plain", "Bad image size");
    return;
  }
  FlightDisplay::reset();
  clearMarquees();
  for (int i = 0; i < IMG_W * IMG_H; i++) {
    imgBuf[i] = (uint16_t) strtol(hex.substring(i * 4, i * 4 + 4).c_str(), NULL, 16);
  }
  hasImage = true;
  mode = MODE_IMAGE;
  saveImage();
  saveState();
  showDiagnostic();
  server.send(200, "text/plain", "Image uploaded");
}

void handleColor() {
  String hex = server.arg("hex");
  if (hex.length() != 6) {
    server.send(400, "text/plain", "Bad color");
    return;
  }
  FlightDisplay::reset();
  clearMarquees();
  long rgb = strtol(hex.c_str(), NULL, 16);
  uint8_t r = (rgb >> 16) & 0xFF;
  uint8_t g = (rgb >> 8) & 0xFF;
  uint8_t b = rgb & 0xFF;
  fillColor = display->color565(r, g, b);
  mode = MODE_COLOR;
  showDiagnostic();
  server.send(200, "text/plain", "ok");
}

void handleCommand() {
  String c = server.arg("c");

  if      (c == "on")    { isOn = true;  applyPower(); }
  else if (c == "off")   { isOn = false; applyPower(); }
  else if (c == "clear") {
    FlightDisplay::reset();
    clearMarquees();
    mode = MODE_BLANK;
    drawScreen();
  }
  else if (c == "chime") { requestChime(); }
  else if (c == "flapTest") {
    if (!audioReady) return server.send(503, "text/plain", "Audio unavailable");
    if (!FlightDisplay::splitFlap || !flapSound || !flapVolume)
      return server.send(409, "text/plain", "Enable mechanical sound and raise the volume");
    if (FlightDisplay::testPlaying())
      return server.send(409, "text/plain", "Test already playing");
    FlightDisplay::testClicks();
  }

  server.send(200, "text/plain", "ok");
}

void handleAlertBorder() {
  bool active = server.arg("active") == "1";
  bool wasActive = alertBorderActive;
  bool yellow = active && server.arg("color") == "yellow";
  bool colorChanged = active && yellow != alertBorderYellow;
  if (active != alertBorderActive || colorChanged) {
    alertBorderActive = active;
    alertBorderYellow = yellow;
    if (active) {
      if (doubleBuffer) present();
      else drawAlertBorder();
      if (!wasActive && server.arg("chime") == "1") requestChime();
    } else {
      present();
    }
  }
  server.send(200, "text/plain", "ok");
}


void handleVolume() {
  if (server.hasArg("v")) {
    chimeVolume = constrain(server.arg("v").toInt(), 0, 100);
    prefs.begin("matrix", false);
    prefs.putUChar("vol", chimeVolume);
    prefs.end();
  }
  server.send(200, "text/plain", String(chimeVolume));
}

void handleConfig() {
  bool changed = false;
  bool flipped = false;
  if (server.hasArg("splitFlap")) {
    String value = server.arg("splitFlap");
    bool enabled = value == "1" || value == "true";
    if (enabled != FlightDisplay::splitFlap) {
      FlightDisplay::splitFlap = enabled;
      changed = true;
      if (!enabled) FlightDisplay::update();
    }
  }
  if (server.hasArg("flapSound")) {
    bool enabled = server.arg("flapSound") == "1";
    changed |= enabled != flapSound;
    flapSound = enabled;
  }
  if (server.hasArg("flapQuiet")) {
    bool respect = server.arg("flapQuiet") == "1";
    if (respect && !flapQuiet) stopClicks();
    changed |= respect != flapQuiet;
    flapQuiet = respect;
  }
  if (server.hasArg("flapVolume")) {
    uint8_t volume = constrain(server.arg("flapVolume").toInt(), 0, 100);
    changed |= volume != flapVolume;
    flapVolume = volume;
  }
  if (server.hasArg("flip180")) {
    String val = server.arg("flip180");
    bool nextFlip = (val == "1" || val == "true");
    if (nextFlip != flip180) {
      flip180 = nextFlip;
      flipped = true;
      changed = true;
    }
  }
  if (server.hasArg("scrollSpeed")) {
    uint8_t nextSpeed = constrain(server.arg("scrollSpeed").toInt(), 1, 60);
    if (nextSpeed != marqueeSpeed) {
      marqueeSpeed = nextSpeed;
      changed = true;
    }
  }
  if (changed) {
    prefs.begin("matrix", false);
    if (!FlightDisplay::splitFlap || !flapSound || !flapVolume) stopClicks();
    prefs.putBool("splitFlap", FlightDisplay::splitFlap);
    prefs.putBool("flapSound", flapSound);
    prefs.putBool("flapQuiet", flapQuiet);
    prefs.putUChar("flapVolume", flapVolume);
    prefs.putBool("flip180", flip180);
    prefs.putUChar("mspeed", marqueeSpeed);
    prefs.end();
    if (flipped) present();
  }
  String s = "{\"flip180\":";
  s += flip180 ? "true" : "false";
  s += ",\"splitFlap\":";
  s += FlightDisplay::splitFlap ? "true" : "false";
  s += ",\"flapSound\":";
  s += flapSound ? "true" : "false";
  s += ",\"flapQuiet\":";
  s += flapQuiet ? "true" : "false";
  s += ",\"flapVolume\":";
  s += String(flapVolume);
  s += ",\"flapTest\":true";
  s += ",\"scrollSpeed\":";
  s += String(marqueeSpeed);
  s += ",\"doubleBuffer\":";
  s += doubleBuffer ? "true" : "false";
  s += ",\"panelHz\":";
  s += String(display->calculated_refresh_rate);
  s += ",\"brightness\":";
  s += String(level);
  s += "}";
  server.send(200, "application/json", s);
}

void handleHeartbeat() {
  lastPythonHeartbeat = millis();
  if (pythonHeartbeatTimedOut) {
    isOn = server.arg("on") == "1";
    applyPower();
    pythonHeartbeatTimedOut = false;
  }
  server.send(200, "text/plain", "ok");
}

void handleStatus() {
  const char* m = "blank";
  switch (mode) {
    case MODE_COLOR: m = "color"; break;
    case MODE_IMAGE: m = "image"; break;
    case MODE_FLIGHT: m = "flight"; break;
    default:         m = "blank"; break;
  }
  String s = "{\"on\":";
  s += isOn ? "true" : "false";
  s += ",\"mode\":\"";
  s += m;
  s += "\"}";
  server.send(200, "application/json", s);
}

// ---- Setup & Loop ----

void setup() {
  Serial.begin(115200);

  HUB75_I2S_CFG cfg(PANEL_W, PANEL_H, PANEL_CHAIN);
  cfg.gpio.r1 = 4;   cfg.gpio.g1 = 5;   cfg.gpio.b1 = 6;
  cfg.gpio.r2 = 7;   cfg.gpio.g2 = 15;  cfg.gpio.b2 = 16;
  cfg.gpio.a  = 18;  cfg.gpio.b  = 8;   cfg.gpio.c  = 3;
  cfg.gpio.d  = 42;  cfg.gpio.e  = 9;
  cfg.gpio.lat = 40; cfg.gpio.oe = 2;   cfg.gpio.clk = 41;
  cfg.driver = HUB75_I2S_CFG::SHIFTREG;
  cfg.clkphase = false;
  cfg.i2sspeed = HUB75_I2S_CFG::HZ_16M;

  loadState();
  // If startup failed, use a single buffer for one recovery boot.
  prefs.begin("matrix", false);
  doubleBuffer = !prefs.getBool("dmaStarting", false) && prefs.putBool("dmaStarting", true);
  prefs.end();
  cfg.double_buff = doubleBuffer;
  display = new MatrixPanel_I2S_DMA(cfg);
  if (!display->begin() && doubleBuffer) ESP.restart();
  drawScreen();
  finishFrame();
  applyPower();

  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.setHostname(HOSTNAME);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  unsigned long t = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t < 15000) delay(250);
  if (doubleBuffer && WiFi.status() != WL_CONNECTED) ESP.restart();
  Serial.print("IP: "); Serial.println(WiFi.localIP());
  Serial.printf("WiFi RSSI: %d dBm\n", WiFi.RSSI());

  MDNS.begin(HOSTNAME);

  server.on("/status", handleStatus);
  server.on("/alert", handleAlertBorder);
  server.on("/vol", handleVolume);
  server.on("/config", handleConfig);
  FlightDisplay::begin();
  server.on("/flight", HTTP_POST, FlightDisplay::handle);
  server.on("/heartbeat", handleHeartbeat);
  server.on("/do", handleCommand);
  server.on("/color", handleColor);
  server.on("/img", HTTP_POST, handleImage);
  server.on("/b", []() {
    uint8_t nextLevel = constrain(server.arg("v").toInt(), 5, 255);
    if (level != nextLevel) {
      level = nextLevel;
      applyPower();
      prefs.begin("matrix", false);
      prefs.putUChar("brightness", level);
      prefs.end();
    }
    server.send(200, "text/plain", "ok");
  });
  server.begin();

  ArduinoOTA.setHostname(HOSTNAME);
  ArduinoOTA.setPassword(OTA_PASS);
  ArduinoOTA.begin();

  prefs.begin("matrix", false);
  chimeVolume = prefs.getUChar("vol", 25);
  prefs.end();
  audioBegin();
  prefs.begin("matrix", false);
  prefs.remove("dmaStarting");
  prefs.end();
  lastPythonHeartbeat = millis();
}

void loop() {
  server.handleClient();
  ArduinoOTA.handle();
  FlightDisplay::update();
  updateMarquees();
  finishFrame();
  if (!pythonHeartbeatTimedOut &&
      millis() - lastPythonHeartbeat >= PYTHON_HEARTBEAT_TIMEOUT_MS) {
    isOn = false;
    applyPower();
    pythonHeartbeatTimedOut = true;
    Serial.println("Python heartbeat timed out; display powered off");
  }
}
