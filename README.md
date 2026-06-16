# PantryScale

**A shelf that knows how much is left in the bin.**

PantryScale uses a load cell + HX711 amplifier on an ESP32 to weigh pantry
items in real time, stream readings to a local Flask dashboard, fire low-stock
alerts when a bin drops below 50 g, and suggest recipes based on whatever is
left — powered by the OpenAI API.

```
[Load Cell] ──► [HX711] ──► [ESP32] ──WiFi──► [Flask Dashboard]
                                                      │
                                              ┌───────┼───────┐
                                           Chart   Alerts   LLM Recipes
```

---

## Hardware

| Part | Notes |
|------|-------|
| ESP32 dev board | Any common 38-pin or 30-pin variant works |
| Load cell (bar type) | 5 kg or 10 kg; standard 4-wire red/black/white/green |
| HX711 amplifier module | Widely available; 3.3 V compatible |
| Pantry bin / shelf | Whatever you want to monitor |

---

## Wiring

### HX711 → ESP32

```
HX711 VCC  ──► ESP32 3.3V
HX711 GND  ──► ESP32 GND
HX711 DT   ──► ESP32 GPIO 16   (DOUT / data)
HX711 SCK  ──► ESP32 GPIO 4    (clock)
```

### Load Cell → HX711

Standard bar-type load cells have four wires:

```
Load cell RED   ──► HX711 E+   (excitation +)
Load cell BLACK ──► HX711 E-   (excitation -)
Load cell WHITE ──► HX711 A-   (signal -)
Load cell GREEN ──► HX711 A+   (signal +)
```

> Colour conventions vary by manufacturer — always cross-check your datasheet.
> If the reading goes negative when you add weight, swap A+ and A-.

### ASCII wiring diagram

```
           ┌─────────────┐
           │   ESP32     │
           │             │
  3.3V ◄───┤ 3V3         │
  GND  ◄───┤ GND         │
           │  GPIO 16 ───┼──► DT  ┐
           │  GPIO 4  ───┼──► SCK ┤  HX711 module
           └─────────────┘        │
                               VCC ◄── 3.3V
                               GND ◄── GND
                               E+  ◄── Load cell RED
                               E-  ◄── Load cell BLACK
                               A-  ◄── Load cell WHITE
                               A+  ◄── Load cell GREEN
```

---

## Calibration

Good calibration is the difference between a useful scale and a random number
generator. Do this once per hardware setup, or whenever you move the load cell.

### Step 1 — Upload the firmware

Open `firmware/scale_node.ino` in the Arduino IDE.

Install the **HX711** library by bogde:
`Arduino IDE > Tools > Manage Libraries > search "HX711" > install by bogde`

Edit the constants at the top of the sketch:

```cpp
const char* WIFI_SSID     = "YOUR_WIFI_NAME";
const char* WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
const char* SERVER_URL    = "http://<your-laptop-ip>:5000/api/ingest";
const char* ITEM_NAME     = "Oats";   // label for this bin
```

Upload to the ESP32 and open the Serial Monitor at **115 200 baud**.

### Step 2 — Determine CALIBRATION_FACTOR

1. Leave the scale **empty** and let it boot. It will tare (zero) itself.
2. Note the "Weight" line in the Serial output — it should read near `0.0 g`.
3. Place a **known reference weight** on the scale (e.g. a 200 g calibration
   weight, or a kitchen item you've weighed on a trusted scale).
4. The Serial output will show the current reading in grams.
5. If the displayed value is wrong, adjust `CALIBRATION_FACTOR` in the sketch:

   ```
   New factor = current factor × (known weight / displayed weight)
   ```

   Example: factor is 420.0, known weight is 200 g, display shows 175 g:
   ```
   New factor = 420.0 × (200 / 175) ≈ 480.0
   ```

6. Re-upload with the corrected factor and verify.

### Step 3 — Set the "full" baseline in the dashboard

Once the scale reads accurately:

1. Fill your pantry bin completely and place it on the scale.
2. In the dashboard, find the **Calibrate Full Weight** panel.
3. Enter the item name (must match `ITEM_NAME` in the firmware) and the
   current weight shown by the scale.
4. Click **Set baseline** — the inventory progress bar will now show a
   percentage.

---

## Running the dashboard

```bash
# 1. Navigate to the dashboard directory
cd dashboard

# 2. Create and activate a virtual environment
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Configure environment variables
cp .env.example .env
# Edit .env and set your OPENAI_API_KEY

# 5. Start the server
python app.py
```

Open **http://localhost:5000** in your browser. Readings appear within a few
seconds of the ESP32 booting.

> **Tip:** Find your laptop's local IP with `ifconfig` (Mac/Linux) or
> `ipconfig` (Windows), then paste it into `SERVER_URL` in the firmware before
> uploading. Both devices must be on the same WiFi network.

---

## API reference

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/ingest` | ESP32 posts `{"item": "Oats", "weight_g": 312.4}` |
| `GET`  | `/api/latest` | Full reading history (includes `percent_full`) |
| `POST` | `/api/calibrate` | Set full-weight baseline `{"item": "Oats", "weight_g": 500}` |
| `GET`  | `/api/percentage` | Current `% full` per item, e.g. `{"Oats": 62.4}` |
| `GET`  | `/api/suggest?item=Oats` | LLM recipe suggestions for remaining quantity |

---

## LLM recipe suggestions

The `/api/suggest` endpoint calls **GPT-4o mini** with a prompt like:

> "The pantry item 'Oats' has 180 g remaining (about 36% full). Suggest 2–3
> recipes that use this ingredient, scaled to roughly the amount available."

**Setup:**

1. Get an API key at <https://platform.openai.com/api-keys>
2. Add it to `dashboard/.env`:
   ```
   OPENAI_API_KEY=sk-...
   ```
3. In the dashboard, click **Get recipe ideas** — suggestions appear in the
   panel below the button.

The feature degrades gracefully: if `OPENAI_API_KEY` is missing, the endpoint
returns a clear error message instead of crashing.

---

## Project structure

```
pantryscale/
├── firmware/
│   └── scale_node.ino       # ESP32 sketch — HX711 + WiFi + HTTP POST
├── dashboard/
│   ├── app.py               # Flask backend — ingest, calibrate, suggest
│   ├── requirements.txt
│   ├── .env.example
│   └── templates/
│       └── index.html       # PantryScale dashboard UI
└── README.md
```

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---------|-------------|-----|
| Scale always reads 0 | HX711 not wired to correct pins | Check DT→GPIO 16, SCK→GPIO 4 |
| Reading goes negative | A+ / A- swapped | Swap the white and green load cell wires at HX711 |
| Noisy / jittery readings | EMI or inadequate averaging | Increase `SAMPLES` constant in firmware |
| ESP32 can't reach dashboard | Different subnets / blocked WiFi | Use a phone hotspot — venue WiFi often blocks device-to-device traffic |
| `percent_full` is null | Full-weight baseline not set | Use the Calibrate panel in the dashboard |
| "OPENAI_API_KEY not set" | Missing env var | Add key to `dashboard/.env` and restart |
