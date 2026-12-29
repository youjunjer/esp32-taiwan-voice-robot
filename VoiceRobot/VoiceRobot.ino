#include <Arduino.h>
#include <ESP_I2S.h>
#include <esp32-hal-rgb-led.h>

// U7 WS2812B on GPIO48. All updates run on the Arduino loop task.
constexpr int LED_PIN = 48;
char ledState = 0;
uint32_t ledStart, ledTick, lastAudio;
uint8_t ledRGB[3] = {255, 255, 255};
float envelope = 0;

void renderLed(bool force) {
  uint32_t now = millis();
  if (!force && now - ledTick < 20) return;
  ledTick = now;
  uint32_t t = now - ledStart;
  uint8_t r = 0, g = 0, b = 0;
  switch (ledState) {
    case 'G':
      g = lroundf(13 - 9 * cosf(TWO_PI * (t % 3200) / 3200));
      break;
    case 'B': g = 3; b = 28; break;
    case 'Y':
      r = lroundf(18 - 12 * cosf(TWO_PI * (t % 1000) / 1000));
      g = r / 2;
      break;
    case 'W':
      if (t % 800 < 400) { r = 18; b = 24; }
      break;
    case 'C':
      if (now - lastAudio > 100) envelope *= 0.8f;
      r = 5 + lroundf(43 * envelope);
      g = (r * 7 + 5) / 10;
      b = (r * 4 + 5) / 10;
      break;
    case 'R': if (t % 500 < 250) r = 24; break;
  }
  if (ledRGB[0] == r && ledRGB[1] == g && ledRGB[2] == b) return;
  ledRGB[0] = r; ledRGB[1] = g; ledRGB[2] = b;
  rgbLedWrite(LED_PIN, r, g, b);
}

void indicate(char state) {
  if (state == ledState) return;
  ledState = state;
  ledStart = millis();
  envelope = 0;
  renderLed(true);
}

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
  return measureOutput(hz, 3);
}

// bit 0 = left I2S slot, bit 1 = right I2S slot
bool measureOutput(int hz, int mask) {
  double power[2] = {}, low[2] = {}, high[2] = {};
  for (int block = 0; block < 40; ++block) {
    for (int i = 0; i < N; ++i) {
      float gain = block == 0 ? float(i)/N : block == 39 ? float(N-1-i)/N : 1;
      int16_t tone = 2100 * gain * sinf(TWO_PI * hz * i / RATE);
      outputFrame[2*i] = (mask & 1) ? tone : 0;
      outputFrame[2*i+1] = (mask & 2) ? tone : 0;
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
  indicate('O');
  Serial.setRxBufferSize(8192);
  Serial.begin(115200);
  delay(500);
  Serial.printf("Flash=%u PSRAM=%u\n", ESP.getFlashChipSize(), ESP.getPsramSize());
  recording = (int16_t*)ps_malloc(3*RATE*sizeof(int16_t));
  mic.setPins(MIC_BCLK, MIC_WS, -1, MIC_DATA);
  amp.setPins(AMP_BCLK, AMP_WS, AMP_DATA);
  ready = mic.begin(I2S_MODE_STD, RATE, I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_STEREO)
       && amp.begin(I2S_MODE_STD, RATE, I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_STEREO);
  if (!ready) indicate('R');
  Serial.println(ready ? "READY c=channels t=tones m=meter l/r=record and play" : "I2S INIT ERROR");
}

void loop() {
  renderLed(false);
  if (!ready || !Serial.available()) { delay(10); return; }
  int cmd = Serial.read();
  if (cmd == 'v') {
    Serial.println("USB-VOICE-1");
    indicate('Y');
    voiceBridge();
    if (ledState != 'O') indicate('R');
    Serial.flush();
    Serial.updateBaudRate(115200);
    Serial.setTimeout(1000);
    return;
  }
  bool ok;
  if (cmd == 't') ok = measure(0) && measure(750) && measure(1250) && measure(0);
  else if (cmd == 'c') {
    ok = measure(0);
    for (int mask = 1; ok && mask <= 3; ++mask) {
      Serial.printf("output=%s\n", mask == 1 ? "L" : mask == 2 ? "R" : "L+R");
      ok = measureOutput(1250, mask) && measure(0);
    }
  }
  else if (cmd == 'm') ok = measure(0);
  else if (cmd == 'l' || cmd == 'r') ok = playbackTest(cmd == 'r');
  else return;
  memset(outputFrame, 0, sizeof(outputFrame));
  for (int i = 0; i < 12; ++i) if (!sendFrame()) ok = false;
  Serial.println(ok ? "DONE" : "AUDIO ERROR");
}

// USB bridge. One packet is 20 ms mono PCM16LE at 16 kHz.
// A host poll is required before BOOT can start a recording.
void voiceBridge() {
  Serial.flush();
  Serial.updateBaudRate(460800);
  Serial.setTimeout(500);
  pinMode(0, INPUT_PULLUP);
  bool armed = true;
  int playbackGain = 2;  // levels 1..4 give 1/8, 1/4, 1/2, unity
  uint32_t last = millis();
  int16_t mono[N];
  while (millis() - last < 90000) {
    renderLed(false);
    if (!Serial.available()) { delay(1); continue; }
    int op = Serial.read();
    last = millis();
    if (op == 'Q') { indicate('O'); break; }
    if (op == 'J') { Serial.write(ledRGB, 3); continue; }
    if (op == 'I') { Serial.write(ledState); continue; }
    if (op == 'W' || op == 'Y' || op == 'R') { indicate(op); continue; }
    if (op >= '1' && op <= '4') {
      playbackGain = 1 << (op - '1');
      Serial.write('K');
    } else if (op == '?') {
      indicate('G');
      bool down = digitalRead(0) == LOW;
      if (!down) armed = true;
      Serial.write(down && armed ? 'B' : '.');
    } else if (op == 'S') {
      indicate('G');
      // Stream only while the local client renews its two-second lease.
      for (int i = 0; i < 6; ++i) if (!receiveFrame()) return;
      bool stop = false;
      while (!stop && millis() - last < 2000) {
        while (Serial.available()) {
          int control = Serial.read();
          if (control == 'H') last = millis();
          else if (control == 'V') indicate('B');
          else { stop = true; break; }
        }
        renderLed(false);
        if (stop) break;
        if (!receiveFrame()) return;
        for (int i = 0; i < N; ++i) mono[i] = samples[2*i] >> 16;
        Serial.write('A');
        Serial.write((uint8_t*)mono, sizeof(mono));
      }
      indicate('Y');
      Serial.write('E');
    } else if (op == 'M' || op == 'F') {
      indicate('B');
      armed = false;
      // Discard stale DMA frames before taking new samples.
      for (int i = 0; i < 6; ++i) if (!receiveFrame()) return;
      for (int block = 0; block < (op == 'F' ? 150 : 600); ++block) {
        if (op == 'M' && block >= 10 && digitalRead(0) == HIGH) break;
        if (!receiveFrame()) return;
        for (int i = 0; i < N; ++i) mono[i] = samples[2*i] >> 16;
        Serial.write('A');
        Serial.write((uint8_t*)mono, sizeof(mono));
      }
      indicate('Y');
      Serial.write('E');
    } else if (op == 'P') {
      if (Serial.readBytes((char*)mono, sizeof(mono)) != sizeof(mono)) return;
      indicate('C');
      uint32_t total = 0;
      for (int i = 0; i < N; ++i) {
        int sample = mono[i] * playbackGain / 8;
        outputFrame[i*2] = outputFrame[i*2+1] = sample;
        total += abs(sample);
      }
      // Mean absolute PCM amplitude, fast attack and slower decay.
      float level = fminf(1.0f, total / (N * 5200.0f));
      envelope += (level - envelope) * (level > envelope ? 0.7f : 0.18f);
      lastAudio = millis();
      renderLed(false);
      if (!sendFrame()) return;
      Serial.write('K');
    } else if (op == 'D') {
      memset(outputFrame, 0, sizeof(outputFrame));
      for (int i = 0; i < 6; ++i) if (!sendFrame()) return;
      indicate('G');
      Serial.write('K');
    } else return;
  }
}
