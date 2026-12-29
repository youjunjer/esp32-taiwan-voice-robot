#include <Arduino.h>
#include <ESP_I2S.h>

// xiaozhi v1.5.6 bread-compact-wifi-lcd, separate I2S buses
constexpr int MIC_WS = 4, MIC_BCLK = 5, MIC_DATA = 6;
constexpr int AMP_DATA = 7, AMP_BCLK = 15, AMP_WS = 16;
constexpr int RATE = 16000, N = 320;
I2SClass mic, amp;
int32_t samples[N * 2];
int16_t outputFrame[N * 2];
int16_t *recording;
bool ready = false;

bool sendFrame() {
  return amp.write((uint8_t*)outputFrame, sizeof(outputFrame)) == sizeof(outputFrame);
}

bool receiveFrame() {
  return mic.readBytes((char*)samples, sizeof(samples)) == sizeof(samples);
}

// Magnitude at a single DFT bin, in signed 16-bit PCM units.
float magnitude(int channel, int hz) {
  float c = 2 * cosf(TWO_PI * hz / RATE), a = 0, b = 0;
  for (int i = 0; i < N; ++i) {
    float v = (samples[2*i+channel] >> 16) + c*a - b;
    b = a;
    a = v;
  }
  return 2 * sqrtf(fmaxf(0, a*a + b*b - c*a*b)) / N;
}

bool measure(int hz) {
  double power[2] = {}, low[2] = {}, high[2] = {};
  for (int block = 0; block < 40; ++block) {
    for (int i = 0; i < N; ++i) {
      float gain = block == 0 ? float(i)/N : block == 39 ? float(N-1-i)/N : 1;
      outputFrame[2*i] = outputFrame[2*i+1] = 2100 * gain * sinf(TWO_PI * hz * i / RATE);
    }
    if (!sendFrame() || !receiveFrame()) return false;
    if (block < 20) continue; // allow both DMA queues to settle
    for (int ch = 0; ch < 2; ++ch) {
      for (int i = ch; i < 2*N; i += 2) {
        float x = samples[i] >> 16;
        power[ch] += x*x;
      }
      low[ch] += magnitude(ch, 750);
      high[ch] += magnitude(ch, 1250);
    }
  }
  for (int ch = 0; ch < 2; ++ch)
    Serial.printf("tone=%d channel=%c RMS=%.2f A750=%.2f A1250=%.2f\n",
      hz, ch ? 'R' : 'L', sqrt(power[ch]/(20*N)), low[ch]/20, high[ch]/20);
  return true;
}

bool playbackTest(int ch) {
  if (!recording) return false;
  for (int n = 0; n < 15; ++n) if (!receiveFrame()) return false;
  Serial.println("Speak now (3 seconds)");
  int peak = 0;
  for (int block = 0; block < 150; ++block) {
    if (!receiveFrame()) return false;
    for (int i = 0; i < N; ++i) {
      int x = samples[2*i+ch] >> 16;
      recording[block*N+i] = x;
      peak = max(peak, abs(x));
    }
  }
  Serial.printf("Playback peak=%d\n", peak);
  float gain = fminf(12, 2400.0f / max(1, peak));
  for (int block = 0; block < 150; ++block) {
    for (int i = 0; i < N; ++i)
      outputFrame[2*i] = outputFrame[2*i+1] = recording[block*N+i] * gain;
    if (!sendFrame()) return false;
  }
  memset(recording, 0, 3*RATE*sizeof(int16_t));
  return true;
}

void setup() {
  Serial.begin(115200);
  delay(500);
  Serial.printf("Flash=%u PSRAM=%u\n", ESP.getFlashChipSize(), ESP.getPsramSize());
  recording = (int16_t*)ps_malloc(3*RATE*sizeof(int16_t));
  mic.setPins(MIC_BCLK, MIC_WS, -1, MIC_DATA);
  amp.setPins(AMP_BCLK, AMP_WS, AMP_DATA);
  ready = mic.begin(I2S_MODE_STD, RATE, I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_STEREO)
       && amp.begin(I2S_MODE_STD, RATE, I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_STEREO);
  Serial.println(ready ? "READY t=tones m=meter l/r=record and play" : "I2S INIT ERROR");
}

void loop() {
  if (!ready || !Serial.available()) { delay(10); return; }
  int cmd = Serial.read();
  bool ok;
  if (cmd == 't') ok = measure(0) && measure(750) && measure(1250) && measure(0);
  else if (cmd == 'm') ok = measure(0);
  else if (cmd == 'l' || cmd == 'r') ok = playbackTest(cmd == 'r');
  else return;
  memset(outputFrame, 0, sizeof(outputFrame));
  for (int i = 0; i < 12; ++i) if (!sendFrame()) ok = false;
  Serial.println(ok ? "DONE" : "AUDIO ERROR");
}
