#include <ESP32-HUB75-MatrixPanel-I2S-DMA.h>
#include <Adafruit_GFX.h>
#include <WiFi.h>
#include <WebServer.h>
#include <ESPmDNS.h>
#include <ArduinoOTA.h>
#include <Preferences.h>
#include "page.h"
#include "secrets.h"
#include "audio.h"

// ---- EDIT THESE ----
const char* HOSTNAME = "flight-tracker";
const bool  FLIP_180 = true;   // the way my cables are, it's easier to mount this upside down and fix it in code
// --------------------

#define PANEL_W     128
#define PANEL_H     64
#define PANEL_CHAIN 1
#define TOTAL_W     (PANEL_W * PANEL_CHAIN)
#define IMG_W       32
#define IMG_H       32

enum Mode : uint8_t { MODE_BLANK = 0, MODE_COLOR = 1, MODE_IMAGE = 2, MODE_FRAME = 3 };

MatrixPanel_I2S_DMA *display = nullptr;
GFXcanvas16 canvas(TOTAL_W, PANEL_H);   // off-screen drawing buffer
WebServer server(80);
Preferences prefs;

bool isOn = true;
uint8_t level = 60;
Mode mode = MODE_COLOR;
uint16_t fillColor = 0x07E0;            // green (RGB565)
uint16_t imgBuf[IMG_W * IMG_H];
bool hasImage = false;
bool frameBlank = false;   // true when the last Pi frame was all black

void applyPower() {
  display->setBrightness8(isOn ? level : 0);
}

// Copy the canvas to the panel, rotated 180 if needed
void present() {
  uint16_t *buf = canvas.getBuffer();
  for (int y = 0; y < PANEL_H; y++) {
    for (int x = 0; x < TOTAL_W; x++) {
      uint16_t c = buf[y * TOTAL_W + x];
      if (FLIP_180) display->drawPixel(TOTAL_W - 1 - x, PANEL_H - 1 - y, c);
      else          display->drawPixel(x, y, c);
    }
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
  prefs.end();
  if (mode == MODE_IMAGE && !hasImage) mode = MODE_BLANK;
}

void handleImage() {
  String hex = server.arg("plain");
  if (hex.length() != IMG_W * IMG_H * 4) {
    server.send(400, "text/plain", "Bad image size");
    return;
  }
  for (int i = 0; i < IMG_W * IMG_H; i++) {
    imgBuf[i] = (uint16_t) strtol(hex.substring(i * 4, i * 4 + 4).c_str(), NULL, 16);
  }
  hasImage = true;
  mode = MODE_IMAGE;
  saveImage();
  saveState();
  drawScreen();
  server.send(200, "text/plain", "Image uploaded");
}

void handleColor() {
  String hex = server.arg("hex");
  if (hex.length() != 6) {
    server.send(400, "text/plain", "Bad color");
    return;
  }
  long rgb = strtol(hex.c_str(), NULL, 16);
  uint8_t r = (rgb >> 16) & 0xFF;
  uint8_t g = (rgb >> 8) & 0xFF;
  uint8_t b = rgb & 0xFF;
  fillColor = display->color565(r, g, b);
  mode = MODE_COLOR;
  drawScreen();
  server.send(200, "text/plain", "ok");
}

void handleCommand() {
  String c = server.arg("c");

  if      (c == "on")    { isOn = true;  applyPower(); }
  else if (c == "off")   { isOn = false; applyPower(); }
  else if (c == "clear") { mode = MODE_BLANK; saveState(); drawScreen(); }
  else if (c == "chime") { requestChime(); }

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

void handleVolume() {
  if (server.hasArg("v")) {
    chimeVolume = constrain(server.arg("v").toInt(), 0, 100);
    prefs.begin("matrix", false);
    prefs.putUChar("vol", chimeVolume);
    prefs.end();
  }
  server.send(200, "text/plain", String(chimeVolume));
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
  WiFi.setHostname(HOSTNAME);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  unsigned long t = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t < 15000) delay(250);
  Serial.print("IP: "); Serial.println(WiFi.localIP());

  MDNS.begin(HOSTNAME);

  server.on("/status", handleStatus);
  server.on("/vol", handleVolume);
  server.on("/frame", HTTP_POST, handleFrame);
  server.on("/", []() { server.send_P(200, "text/html", PAGE); });
  server.on("/do", handleCommand);
  server.on("/color", handleColor);
  server.on("/img", HTTP_POST, handleImage);
  server.on("/b", []() {
    level = constrain(server.arg("v").toInt(), 5, 255);
    applyPower();
    server.send(200, "text/plain", "ok");
  });
  server.begin();

  ArduinoOTA.setHostname(HOSTNAME);
  ArduinoOTA.setPassword(OTA_PASS);
  ArduinoOTA.begin();

  prefs.begin("matrix", false);
  chimeVolume = prefs.getUChar("vol", 55);
  prefs.end();
  audioBegin();}

void loop() {
  server.handleClient();
  ArduinoOTA.handle();
}