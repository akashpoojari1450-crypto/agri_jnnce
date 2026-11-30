// ESP32 + analog pH probe module -> AgriConnect AI.  Edit the 5 values marked CHANGE.
#include <WiFi.h>
#include <HTTPClient.h>

const char* WIFI_SSID = "YOUR_WIFI";                              // CHANGE
const char* WIFI_PASS = "YOUR_PASSWORD";                          // CHANGE
const char* SERVER    = "http://192.168.1.50:5000";               // CHANGE: this PC's LAN IP (run ipconfig), port 5000
const char* DEVICE_KEY = "dev_xxxxxxxxxxxxxxxxxxxxxxxx";           // CHANGE: shown on the Soil advisor page
const int   PH_PIN = 34;                                          // ADC1 pin wired to the pH module's analog output

// Two-point calibration: dip the probe in pH 7.0 and pH 4.0 buffer, note the averaged ADC voltage of each, enter them here.  CHANGE
const float V_AT_PH7 = 1.65, V_AT_PH4 = 2.15;

float readVoltage() {
  long sum = 0;
  for (int i = 0; i < 30; i++) { sum += analogRead(PH_PIN); delay(10); }
  return (sum / 30.0) * 3.3 / 4095.0;
}

void setup() {
  Serial.begin(115200);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  while (WiFi.status() != WL_CONNECTED) { delay(500); Serial.print("."); }
  Serial.println("\nWiFi ok");
}

void loop() {
  float v = readVoltage();
  float slope = (7.0 - 4.0) / (V_AT_PH7 - V_AT_PH4);
  float ph = 7.0 + (v - V_AT_PH7) * slope;
  if (ph < 0) ph = 0; if (ph > 14) ph = 14;
  Serial.printf("V=%.3f pH=%.2f\n", v, ph);

  if (WiFi.status() == WL_CONNECTED) {
    HTTPClient http;
    http.begin(String(SERVER) + "/api/sensor/ingest");
    http.addHeader("Content-Type", "application/json");
    http.addHeader("X-Device-Key", DEVICE_KEY);
    int code = http.POST("{\"ph\":" + String(ph, 2) + "}");
    Serial.printf("POST -> %d\n", code);
    http.end();
  }
  delay(10000);   // one reading every 10 s
}
