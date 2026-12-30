#pragma once
#include <cJSON.h>
#include <U8g2_for_Adafruit_GFX.h>

enum Mode : uint8_t { MODE_BLANK = 0, MODE_COLOR = 1, MODE_IMAGE = 2, MODE_FLIGHT = 3 };

struct MarqueeMask {
  uint8_t *bitmap;
  uint16_t width;
  uint8_t top;
  uint8_t height;
  uint16_t offset;
};

// Panel state and operations provided by esp32.ino.
extern MatrixPanel_I2S_DMA *display;
extern GFXcanvas16 canvas;
extern WebServer server;
extern Mode mode;
extern bool isOn;
extern MarqueeMask airlineMarquee, aircraftMarquee;
extern bool marqueeActive;
extern unsigned long lastMarqueeFrame;

void present();
void presentRegion(int x0, int y0, int w, int h);
void clearMarquees();
void drawMarqueeMask(const MarqueeMask &mask);

namespace FlightDisplay {
static inline uint8_t hexVal(char c) {
  return (c <= '9') ? (c - '0') : ((c | 0x20) - 'a' + 10);
}

static size_t marqueeBytes(uint16_t width, uint8_t height) {
  return ((width + 7) / 8) * height;
}

constexpr int WHITE = 0xffff;
constexpr char ORDER[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890- ";
constexpr int POSITIONS = sizeof(ORDER)-1;
constexpr int SETTLE_MS = FLAP_SETTLE_MS;
constexpr int LOGO = 34;
constexpr int CELLS = 7;
bool splitFlap = false, animating = false, active = false;
uint32_t started, lastFrame;
String logoKey, airline, aircraft;
struct Text {
  String code, route;
};
Text previous, target;
U8G2_FOR_ADAFRUIT_GFX font;
GFXcanvas1 stationary(7,12), incoming(7,12);

void reset() {
  stopClicks();
  animating = active = false;
  logoKey = "";
  target = {};
}

void begin() {
  font.setFont(u8g2_font_7x13_te);
  font.setFontMode(1);
}

// The extended Latin font omits arrows. These eight icons use the same
// 7x13 public-domain BDF as the Pi preview, packed one byte per row.
const uint8_t arrows[][12] = {
  {0, 0, 0, 0, 32, 64, 252, 64, 32, 0, 0, 0},
  {0, 0, 16, 56, 84, 16, 16, 16, 16, 16, 16, 0},
  {0, 0, 0, 0, 16, 8, 252, 8, 16, 0, 0, 0},
  {0, 0, 16, 16, 16, 16, 16, 16, 84, 56, 16, 0},
  {0, 0, 0, 0, 0, 224, 192, 160, 16, 8, 4, 0},
  {0, 0, 0, 0, 0, 28, 12, 20, 32, 64, 128, 0},
  {0, 0, 0, 0, 0, 128, 64, 32, 20, 12, 28, 0},
  {0, 0, 0, 0, 0, 4, 8, 16, 160, 192, 224, 0},
};

void text(Adafruit_GFX &out, int x, int y, const String &value) {
  font.begin(out);
  font.setForegroundColor(WHITE);
  int offset = 0;
  for (unsigned i = 0; i < value.length(); i++) {
    if (uint8_t(value[i]) == 0xe2 && uint8_t(value[i+1]) == 0x86) {
      int index = uint8_t(value[i+2]) - 0x90;
      if (index < 0 || index > 9 || index == 4 || index == 5) continue;
      String prefix = value.substring(offset,i);
      font.drawUTF8(x,y+10,prefix.c_str());
      x += 7 * prefix.length();
      const auto &icon = arrows[index > 5 ? index-2 : index];
      for (int r=0; r<12; r++)
        for (int c=0; c<7; c++)
          if (icon[r] & (128 >> c)) out.drawPixel(x+c,y+r-1,WHITE);
      x += 7;
      i += 2;
      offset = i+1;
    }
  }
  font.drawUTF8(x,y+10,value.c_str()+offset);
}

void drawGlyph(GFXcanvas1 &cell, char c) {
  cell.fillScreen(0);
  font.begin(cell);
  font.setForegroundColor(1);
  font.drawGlyph(0,10,c);
}

void rowPixels(int x, int y, uint8_t bits, uint16_t color) {
  for (int col=0; col<7; col++)
    canvas.drawPixel(x+col,y,(bits & (128 >> col)) ? color : 0);
}

void letter(int x, int y, char c) {
  drawGlyph(stationary,c);
  for (int r=0; r<12; r++) rowPixels(x,y+r,stationary.getBuffer()[r],WHITE);
}

int stepMs(int k, int left) {
  constexpr int finish[] = {205,155,120,97};
  return left < 4 ? finish[left] : (k ? 82 : 125);
}

void scheduleClicks(const Text &from, const Text &to) {
  static uint8_t events[SETTLE_MS+1];
  memset(events,0,sizeof(events));
  auto mark = [](char a, char b, int ms) {
    const char *first = strchr(ORDER,a), *last = strchr(ORDER,b);
    if (!first || !last || !a || !b) return;
    int count = (last-first+POSITIONS)%POSITIONS;
    for (int k=0; k<count; ++k) {
      int left = count-k-1;
      ms += stepMs(k,left);
      if (ms <= SETTLE_MS && (!left || !events[ms])) events[ms] = left ? 1 : 2;
    }
  };
  for (int i=0; i<CELLS; ++i) {
    mark(from.code[i],to.code[i],i*9);
    if (i != 3) mark(from.route[i],to.route[i],(7+i)*9);
  }
  ClickPlan plan = {};
  int last = -100;
  for (int ms=0; ms<=SETTLE_MS; ++ms) {
    if (!events[ms] || ms-last < MIN_CLICK_MS) continue;
    bool finalStep = events[ms] == 2;
    if (!finalStep && ms-last < random(47,86)) continue;
    plan.hits[plan.count++] = finalStep ? -ms : ms;
    last = ms;
  }
  submitClicks(plan);
}

// Manual playback uses the demo transition without changing the live wheels.
uint32_t testStarted = 0;
bool testing = false;
bool testPlaying() {
  if (testing && millis()-testStarted >= SETTLE_MS) testing = false;
  return testing;
}

void testClicks() {
  scheduleClicks({"DL582  ", "ATL BOS"}, {"UA1234 ", "ORD ZRH"});
  testStarted = millis();
  testing = true;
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
      uint16_t shade = display->color565(light,light,light);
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



void drawWheels(int elapsed) {
  for (int i=0; i<CELLS; i++) {
    wheel(37+7*i,1,previous.code[i],target.code[i],elapsed-i*9);
    if (i != 3)
      wheel(37+7*i,13,previous.route[i],target.route[i],elapsed-(7+i)*9);
  }
}

void update() {
  if (!animating) return;
  uint32_t now = micros();
  if (splitFlap && now-lastFrame < 16667) return;
  lastFrame = now;
  uint32_t elapsed = millis()-started;
  animating = splitFlap && elapsed < SETTLE_MS;
  drawWheels(animating ? elapsed : SETTLE_MS);
  presentRegion(37,1,49,24);
}

void drawName(const String &name, int top, MarqueeMask &mask) {
  font.begin(canvas);
  int width = font.getUTF8Width(name.c_str());
  if (width <= 124) {
    text(canvas,(128-width)/2,top,name);
    return;
  }
  int cycle = width+24;
  GFXcanvas1 strip(cycle,12);
  size_t bytes = marqueeBytes(cycle,12);
  if (strip.getBuffer()) mask.bitmap = (uint8_t*)malloc(bytes);
  if (!mask.bitmap) {
    text(canvas,2,top,name);
    return;
  }
  text(strip,0,0,name);
  memcpy(mask.bitmap,strip.getBuffer(),bytes);
  mask.width = cycle;
  mask.top = top;
  mask.height = 12;
  drawMarqueeMask(mask);
  marqueeActive = true;
}

void render(cJSON *doc) {
  auto field = [doc](const char *key) {
    return cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(doc,key));
  };
  for (const char *key : {"flight","origin","destination","speed","distance",
                          "altitude","heading","airline","aircraft","logo"}) {
    const char *s = field(key);
    if (!s || strlen(s)>512) {
      server.send(400,"text/plain","Invalid flight field");
      return;
    }
  }
  String key = field("logo");
  const char *hex = field("logoData");
  if (hex && (strlen(hex)!=LOGO*LOGO*4 || strspn(hex,"0123456789abcdefABCDEF")!=LOGO*LOGO*4)) {
    server.send(400,"text/plain","Invalid logo");
    return;
  }
  if (!hex && key.length() && (!active || key != logoKey)) {
    server.send(409,"text/plain","Resend logo");
    return;
  }
  if (hex || !active || key != logoKey) {
    canvas.fillRect(0,0,36,36,0);
    if (hex) {
      canvas.drawRect(0,0,36,36,display->color565(80,80,80));
      for (int y=1;y<=LOGO;y++) for (int x=1;x<=LOGO;x++) {
        uint16_t pixel = 0;
        for (int j=0;j<4;j++) pixel = (pixel<<4) | hexVal(*hex++);
        canvas.drawPixel(x,y,pixel);
      }
    }
    logoKey = key;
  }

  bool change = !active || cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(doc,"newFlight"));
  if (change || airline != field("airline") || aircraft != field("aircraft")) {
    clearMarquees();
    canvas.fillRect(0,37,128,27,0);
    airline = field("airline");
    aircraft = field("aircraft");
    drawName(aircraft,37,aircraftMarquee);
    drawName(airline,49,airlineMarquee);
    lastMarqueeFrame = millis();
  }
  canvas.fillRect(36,0,92,37,0);
  text(canvas,92,1,field("distance"));
  text(canvas,92,13,field("speed"));
  text(canvas,37,25,field("altitude"));
  text(canvas,106,25,field("heading"));

  String origin = field("origin"), dest = field("destination");
  String code = field("flight");
  bool standard = !origin.length() || (origin.length()==3 && dest.length()==3);
  Text next = {(code+"       ").substring(0,CELLS),
               origin.length() ? origin+" "+dest : String("       ")};
  if (change) {
    previous = active ? target : Text{"       ","       "};
    started = millis();
    lastFrame = micros();
    animating = splitFlap && standard && previous.route.length()==CELLS;
  }
  if (!standard) animating = false;
  target = next;
  bool allowed = !flapQuiet || cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(doc,"chimeAllowed"));
  if (!testPlaying()) {
    if (!animating || !isOn || !flapSound || !flapVolume || !allowed) {
      if (change || animating || !standard) stopClicks();
    } else if (change) {
      scheduleClicks(previous, target);
    }
  }
  if (origin.length()) text(canvas,37,13,origin+"→"+dest);
  text(canvas,37,1,code);
  if (animating) drawWheels(millis()-started);
  active = true;
  mode = MODE_FLIGHT;
  present();
  server.send(200,"text/plain","ok");
}

void handle() {
  const String &body = server.arg("plain");
  if (body.length()>10000) {
    server.send(413,"text/plain","Flight too large");
    return;
  }
  cJSON *doc = cJSON_Parse(body.c_str());
  if (cJSON_IsObject(doc)) render(doc);
  else server.send(400,"text/plain","Invalid JSON");
  cJSON_Delete(doc);
}
} // namespace FlightDisplay
