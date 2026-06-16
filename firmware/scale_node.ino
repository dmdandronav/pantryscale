/*
  PantryScale — Scale Node
  ========================
  Uses a load cell + HX711 amplifier to weigh pantry items and report
  live readings to the Flask dashboard every 3 seconds over WiFi.

  WIRING (HX711 → ESP32):
    HX711 VCC  → ESP32 3.3V
    HX711 GND  → ESP32 GND
    HX711 DT   → ESP32 GPIO 16  (DOUT)
    HX711 SCK  → ESP32 GPIO 4

  LOAD CELL: standard bar-type (5 kg or 10 kg), wired per HX711 datasheet.
    Red   → E+   (excitation positive)
    Black → E-   (excitation negative)
    White → A-   (signal negative)
    Green → A+   (signal positive)
  Some cells use different colour conventions — check your datasheet.

  LIBRARY: Install "HX711" by bogde via Arduino IDE > Tools > Manage Libraries.

  CALIBRATION PROCEDURE:
    1. Upload this sketch with an empty scale.
    2. Open Serial Monitor at 115200 baud.
    3. Note the "Raw (tared)" value printed — this is your ZERO_OFFSET baseline.
       (After tare() it should be near 0; leave ZERO_OFFSET at 0 unless you
        are pre-setting the offset without taring at boot.)
    4. Place a known reference weight (e.g. 200 g) on the scale.
    5. Note the new "Weight" reading in grams.
    6. If the reading is wrong, adjust CALIBRATION_FACTOR:
         CALIBRATION_FACTOR = raw_units_per_gram
       A good starting point for most 5 kg bar cells is 420.0 – 450.0.
       Increase the factor if the displayed weight is too low; decrease if too high.
    7. Re-upload with the corrected factor, verify with your reference weight.
*/

#include <WiFi.h>
#include <HTTPClient.h>
#include <HX711.h>

// ---- CONFIGURE THESE ------------------------------------------------
const char* WIFI_SSID     = "YOUR_WIFI_NAME";
const char* WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";

// Your laptop's local IP + dashboard port.
// Find your IP: `ifconfig` (Mac/Linux) or `ipconfig` (Windows).
// Both the ESP32 and your laptop must be on the same WiFi network.
const char* SERVER_URL = "http://192.168.1.100:5000/api/ingest";

// Label sent to the dashboard — change to whatever is sitting on the scale.
const char* ITEM_NAME = "Oats";
// ---------------------------------------------------------------------

// HX711 pin assignments
#define DOUT_PIN 16
#define SCK_PIN  4

// Calibration — tune these after the procedure described above.
#define CALIBRATION_FACTOR 420.0  // raw units per gram — adjust after calibration
#define ZERO_OFFSET        0      // raw value when the scale is empty and unloaded

// How many HX711 readings to average per measurement (more = smoother, slower).
#define SAMPLES 5

// Interval between POST requests to the dashboard (milliseconds).
#define REPORT_INTERVAL_MS 3000

HX711 scale;

// ---------------------------------------------------------------------------
void setup() {
  Serial.begin(115200);
  Serial.println("\n=== PantryScale — Scale Node ===");

  // Initialise the HX711.
  scale.begin(DOUT_PIN, SCK_PIN);

  // Wait until the chip is ready (it can take a moment after power-on).
  Serial.print("Waiting for HX711");
  while (!scale.is_ready()) {
    Serial.print(".");
    delay(200);
  }
  Serial.println(" ready.");

  scale.set_scale(CALIBRATION_FACTOR);
  scale.set_offset(ZERO_OFFSET);

  // Tare (zero) the scale with whatever is currently on it.
  // Remove all items before the board boots if you want a true empty-pan zero.
  Serial.println("Taring (zeroing) the scale — make sure the pan is empty...");
  scale.tare();
  Serial.println("Tare complete. Place your pantry item on the scale.");

  // Connect to WiFi.
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.print("Connecting to WiFi");
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }
  Serial.println();
  Serial.print("Connected. IP address: ");
  Serial.println(WiFi.localIP());
  Serial.printf("Posting to: %s\n", SERVER_URL);
  Serial.println("================================\n");
}

// ---------------------------------------------------------------------------
void loop() {
  if (!scale.is_ready()) {
    Serial.println("[WARN] HX711 not ready — check wiring.");
    delay(1000);
    return;
  }

  // Average SAMPLES readings for a stable measurement.
  float weight_g = scale.get_units(SAMPLES);

  // Clamp small negative noise (vibration / EMI) to zero.
  weight_g = max(0.0f, weight_g);

  Serial.printf("[SCALE] %.1f g  (%s)\n", weight_g, ITEM_NAME);

  // POST to the Flask dashboard.
  if (WiFi.status() == WL_CONNECTED) {
    HTTPClient http;
    http.begin(SERVER_URL);
    http.addHeader("Content-Type", "application/json");

    // Build payload manually — avoids pulling in a JSON library.
    String payload = "{";
    payload += "\"item\":\"" + String(ITEM_NAME) + "\",";
    payload += "\"weight_g\":" + String(weight_g, 1);
    payload += "}";

    int code = http.POST(payload);
    if (code > 0) {
      Serial.printf("[HTTP]  POST %d\n", code);
    } else {
      Serial.printf("[HTTP]  Error: %s\n", http.errorToString(code).c_str());
    }
    http.end();
  } else {
    Serial.println("[WiFi]  Disconnected — attempting reconnect...");
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  }

  delay(REPORT_INTERVAL_MS);
}
