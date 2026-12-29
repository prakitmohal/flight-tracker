#include <ESP32-HUB75-MatrixPanel-I2S-DMA.h>
#include <Adafruit_GFX.h>
#include <WiFi.h>
#include <WebServer.h>
#include <ESPmDNS.h>
#include <ArduinoOTA.h>
#include <Preferences.h>
#include "secrets.h"
#include "audio.h"

// ---- EDIT THESE ----

const char* HOSTNAME = "matrix-driver";
#define PYTHON_HEARTBEAT_TIMEOUT_MS 60000UL // Have the Pi send a heartbeat every 60 seconds. If it stops, turn off the display to save power and avoid burn-in.

// --------------------

#define PANEL_W     128
#define PANEL_H     64
#define PANEL_CHAIN 1
#define TOTAL_W     (PANEL_W * PANEL_CHAIN)
#define MAX_MARQUEE_WIDTH 4096
#define MARQUEE_STALL_LOG_THRESHOLD_MS 150
#define IMG_W       32
#define IMG_H       32

enum Mode : uint8_t { MODE_BLANK = 0, MODE_COLOR = 1, MODE_IMAGE = 2, MODE_FRAME = 3 };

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
bool frameBlank = false;   // true when the last Pi frame was all black
bool alertBorderActive = false;
bool alertBorderYellow = false;
bool flip180 = false;
uint8_t marqueeSpeed = 20;   // pixels/second (1-60)

struct MarqueeMask {
  uint8_t *bitmap;
  uint16_t width;
  uint8_t top;
  uint8_t height;
  uint16_t offset;
};

MarqueeMask airlineMarquee = {nullptr, 0, 0, 0, 0};
MarqueeMask aircraftMarquee = {nullptr, 0, 0, 0, 0};
bool marqueeActive = false;
unsigned long lastMarqueeFrame = 0;

// ---- Display ----

void applyPower() {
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
void presentRegion(int x0, int y0, int w, int h) {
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
  if (mode == MODE_FRAME) { present(); return; }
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
  else if (c == "clear") { clearMarquees(); mode = MODE_BLANK; saveState(); drawScreen(); }
  else if (c == "chime") { requestChime(); }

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
      frameBlank = false;
      drawAlertBorder();
      if (!wasActive && server.arg("chime") == "1") requestChime();
    } else {
      present();
    }
  }
  server.send(200, "text/plain", "ok");
}

static inline uint8_t hexVal(char c) {
  return (c <= '9') ? (c - '0') : ((c | 0x20) - 'a' + 10);
}

void handleFrame() {
  const String &hex = server.arg("plain");
  if (hex.length() != TOTAL_W * PANEL_H * 4) {
    server.send(400, "text/plain", "Bad frame size");
    return;
  }

  if (server.arg("preserveMarquee") != "1") clearMarquees();
  uint16_t *buf = canvas.getBuffer();
  const char *h = hex.c_str();
  uint16_t any = 0;
  for (int i = 0; i < TOTAL_W * PANEL_H; i++) {
    buf[i] = (hexVal(h[0]) << 12) | (hexVal(h[1]) << 8) |
             (hexVal(h[2]) << 4)  |  hexVal(h[3]);
    any |= buf[i];
    h += 4;
  }
  frameBlank = (any == 0);

  mode = MODE_FRAME;   // deliberately not saved to flash
  present();
  server.send(200, "text/plain", "ok");
}

void handleRegion() {
  unsigned long handlerStarted = micros();
  long regionX = server.arg("x").toInt();
  long regionY = server.arg("y").toInt();
  long regionW = server.arg("w").toInt();
  long regionH = server.arg("h").toInt();
  if (regionX < 0 || regionY < 0 || regionW <= 0 || regionH <= 0 ||
      regionX >= TOTAL_W || regionY >= PANEL_H ||
      regionW > TOTAL_W - regionX || regionH > PANEL_H - regionY) {
    server.send(400, "text/plain", "Bad region dimensions");
    return;
  }

  const String &hex = server.arg("plain");
  size_t expectedLength = (size_t)regionW * (size_t)regionH * 4;
  if (hex.length() != expectedLength) {
    server.send(400, "text/plain", "Bad region size");
    return;
  }

  uint16_t *buf = canvas.getBuffer();
  const char *hexPtr = hex.c_str();
  unsigned long decodeStarted = micros();
  for (long y = 0; y < regionH; y++) {
    for (long x = 0; x < regionW; x++) {
      buf[(regionY + y) * TOTAL_W + regionX + x] =
          (hexVal(hexPtr[0]) << 12) | (hexVal(hexPtr[1]) << 8) |
          (hexVal(hexPtr[2]) << 4) | hexVal(hexPtr[3]);
      hexPtr += 4;
    }
  }
  unsigned long decodedAt = micros();

  frameBlank = false;
  mode = MODE_FRAME;
  presentRegion(regionX, regionY, regionW, regionH);
  unsigned long presentedAt = micros();
  server.send(200, "text/plain", "ok");
  unsigned long handlerFinished = micros();
  Serial.printf(
      "region %ldx%ld bytes=%u decode=%luus present=%luus handler=%luus\n",
      regionW, regionH, (unsigned int)hex.length(),
      decodedAt - decodeStarted, presentedAt - decodedAt,
      handlerFinished - handlerStarted);
}

void handleDynamicRegion() {
  unsigned long handlerStarted = micros();
  long regionX = server.arg("x").toInt();
  long regionY = server.arg("y").toInt();
  long regionW = server.arg("w").toInt();
  long regionH = server.arg("h").toInt();
  if (regionX < 0 || regionY < 0 || regionW <= 0 || regionH <= 0 ||
      regionX >= TOTAL_W || regionY >= PANEL_H ||
      regionW > TOTAL_W - regionX || regionH > PANEL_H - regionY) {
    server.send(400, "text/plain", "Bad dynamic dimensions");
    return;
  }

  const String &hex = server.arg("plain");
  size_t rowBytes = ((size_t)regionW + 7) / 8;
  size_t expectedLength = rowBytes * (size_t)regionH * 2;
  if (hex.length() != expectedLength) {
    server.send(400, "text/plain", "Bad dynamic mask size");
    return;
  }

  uint16_t *buf = canvas.getBuffer();
  const char *hexPtr = hex.c_str();
  unsigned long decodeStarted = micros();
  for (long y = 0; y < regionH; y++) {
    for (size_t byteX = 0; byteX < rowBytes; byteX++) {
      uint8_t mask = (hexVal(hexPtr[0]) << 4) | hexVal(hexPtr[1]);
      hexPtr += 2;
      for (int bit = 0; bit < 8; bit++) {
        long x = (long)(byteX * 8 + bit);
        if (x >= regionW) break;
        buf[(regionY + y) * TOTAL_W + regionX + x] =
            (mask & (0x80 >> bit)) ? 0xFFFF : 0;
      }
    }
  }
  unsigned long decodedAt = micros();

  frameBlank = false;
  mode = MODE_FRAME;
  presentRegion(regionX, regionY, regionW, regionH);
  unsigned long presentedAt = micros();
  server.send(200, "text/plain", "ok");
  unsigned long handlerFinished = micros();
  Serial.printf(
      "dynamic %ldx%ld chars=%u decode=%luus present=%luus handler=%luus\n",
      regionW, regionH, (unsigned int)hex.length(),
      decodedAt - decodeStarted, presentedAt - decodedAt,
      handlerFinished - handlerStarted);
}

static size_t marqueeBytes(uint16_t width, uint8_t height) {
  return ((width + 7) / 8) * height;
}

static bool validMarquee(long width, long top, long height) {
  return width == 0 ? top == 0 && height == 0 :
      width > 0 && width <= MAX_MARQUEE_WIDTH &&
      top >= 0 && top < PANEL_H && height > 0 &&
      height <= PANEL_H - top;
}

static void decodeHexBytes(const char *&hex, uint8_t *output, size_t count) {
  for (size_t i = 0; i < count; i++) {
    output[i] = (hexVal(hex[0]) << 4) | hexVal(hex[1]);
    hex += 2;
  }
}

void handleMarquee() {
  long aw = server.arg("aw").toInt();
  long at = server.arg("at").toInt();
  long ah = server.arg("ah").toInt();
  long cw = server.arg("cw").toInt();
  long ct = server.arg("ct").toInt();
  long ch = server.arg("ch").toInt();

  bool airlineValid = validMarquee(aw, at, ah);
  bool aircraftValid = validMarquee(cw, ct, ch);
  if (!airlineValid || !aircraftValid || (aw == 0 && cw == 0)) {
    server.send(400, "text/plain", "Bad marquee dimensions");
    return;
  }

  size_t airlineSize = marqueeBytes((uint16_t)aw, (uint8_t)ah);
  size_t aircraftSize = marqueeBytes((uint16_t)cw, (uint8_t)ch);
  const String &hex = server.arg("plain");
  if (hex.length() != (airlineSize + aircraftSize) * 2) {
    server.send(400, "text/plain", "Bad marquee size");
    return;
  }

  uint8_t *airlineBitmap = airlineSize ? (uint8_t *)malloc(airlineSize) : nullptr;
  uint8_t *aircraftBitmap = aircraftSize ? (uint8_t *)malloc(aircraftSize) : nullptr;
  if ((airlineSize && !airlineBitmap) || (aircraftSize && !aircraftBitmap)) {
    free(airlineBitmap);
    free(aircraftBitmap);
    server.send(500, "text/plain", "Not enough memory for marquee");
    return;
  }

  const char *h = hex.c_str();
  if (airlineBitmap) decodeHexBytes(h, airlineBitmap, airlineSize);
  if (aircraftBitmap) decodeHexBytes(h, aircraftBitmap, aircraftSize);

  clearMarquees();
  airlineMarquee.bitmap = airlineBitmap;
  airlineMarquee.width = (uint16_t)aw;
  airlineMarquee.top = (uint8_t)at;
  airlineMarquee.height = (uint8_t)ah;
  airlineMarquee.offset = 0;
  aircraftMarquee.bitmap = aircraftBitmap;
  aircraftMarquee.width = (uint16_t)cw;
  aircraftMarquee.top = (uint8_t)ct;
  aircraftMarquee.height = (uint8_t)ch;
  aircraftMarquee.offset = 0;
  marqueeActive = true;
  mode = MODE_FRAME;
  frameBlank = false;
  lastMarqueeFrame = millis();
  renderMarquees();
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
    prefs.putBool("flip180", flip180);
    prefs.putUChar("mspeed", marqueeSpeed);
    prefs.end();
    if (flipped) present();
  }
  String s = "{\"flip180\":";
  s += flip180 ? "true" : "false";
  s += ",\"scrollSpeed\":";
  s += String(marqueeSpeed);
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
    case MODE_FRAME: m = frameBlank ? "blank" : "flight"; break;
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

  display = new MatrixPanel_I2S_DMA(cfg);
  display->begin();
  loadState();
  drawScreen();
  applyPower();

  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.setHostname(HOSTNAME);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  unsigned long t = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t < 15000) delay(250);
  Serial.print("IP: "); Serial.println(WiFi.localIP());
  Serial.printf("WiFi RSSI: %d dBm\n", WiFi.RSSI());

  MDNS.begin(HOSTNAME);

  server.on("/status", handleStatus);
  server.on("/alert", handleAlertBorder);
  server.on("/vol", handleVolume);
  server.on("/config", handleConfig);
  server.on("/frame", HTTP_POST, handleFrame);
  server.on("/region", HTTP_POST, handleRegion);
  server.on("/dynamic", HTTP_POST, handleDynamicRegion);
  server.on("/marquee", HTTP_POST, handleMarquee);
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
  lastPythonHeartbeat = millis();
}

void loop() {
  server.handleClient();
  ArduinoOTA.handle();
  updateMarquees();
  if (!pythonHeartbeatTimedOut &&
      millis() - lastPythonHeartbeat >= PYTHON_HEARTBEAT_TIMEOUT_MS) {
    isOn = false;
    applyPower();
    pythonHeartbeatTimedOut = true;
    Serial.println("Python heartbeat timed out; display powered off");
  }
}
