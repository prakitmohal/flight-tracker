#pragma once
#include "plastic_click.h"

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
