"""
PantryScale — Dashboard backend
---------------------------------
Receives live weight readings from the ESP32 scale node, tracks inventory,
fires low-stock alerts, and offers LLM-powered recipe suggestions based on
how much of a pantry item remains.

Endpoints
---------
  POST /api/ingest          — ESP32 posts {"item": "Oats", "weight_g": 312.4}
  GET  /api/latest          — Full reading history (includes percent_full)
  POST /api/calibrate       — Set the "full" weight baseline for an item
                              Body: {"item": "Oats", "weight_g": 500}
  GET  /api/percentage      — Current weight as a % of full weight, per item
  GET  /api/suggest         — LLM recipe ideas based on what's left
                              Query: ?item=Oats  (defaults to most recent item)
"""

import os
import time
from collections import deque

import requests
from flask import Flask, request, jsonify, render_template
from flask_cors import CORS
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)
CORS(app)

# ---------------------------------------------------------------------------
# In-memory state
# ---------------------------------------------------------------------------

# Rolling window of the last 200 sensor readings.
HISTORY: deque = deque(maxlen=200)

# "Full" weight per item, set via POST /api/calibrate.
# {"Oats": 500.0, "Rice": 1000.0}
FULL_WEIGHTS: dict[str, float] = {}

# ---------------------------------------------------------------------------
# Alert rules — extend with more keys as needed.
# ---------------------------------------------------------------------------
ALERT_RULES = {
    "weight_g": {
        "below": 50,
        "message": "Running low — consider restocking soon.",
    },
}

# ---------------------------------------------------------------------------
# Optional servo URL (not used by PantryScale, kept for template parity).
# ---------------------------------------------------------------------------
ESP32_SERVO_URL = os.environ.get("ESP32_SERVO_URL")


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def _percent_full(item: str, weight_g: float) -> float | None:
    """Return 0–100 (%) if a full-weight baseline exists, else None."""
    full = FULL_WEIGHTS.get(item)
    if full and full > 0:
        return round(min(100.0, max(0.0, weight_g / full * 100)), 1)
    return None


def _latest_for_item(item: str) -> dict | None:
    """Return the most recent history entry for *item*, or None."""
    for entry in reversed(HISTORY):
        if entry.get("item") == item:
            return entry
    return None


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/ingest", methods=["POST"])
def ingest():
    """ESP32 scale node POSTs here every ~3 seconds.

    Expected body: {"item": "Oats", "weight_g": 312.4}
    """
    data = request.get_json(force=True)
    data["timestamp"] = time.time()

    item = data.get("item", "unknown")
    weight_g = float(data.get("weight_g", 0))

    # Attach computed percent_full so /api/latest includes it automatically.
    pct = _percent_full(item, weight_g)
    data["percent_full"] = pct  # None when not yet calibrated

    # Evaluate alert rules.
    alerts = []
    for key, rule in ALERT_RULES.items():
        if key in data and data[key] is not None:
            val = data[key]
            if "below" in rule and val < rule["below"]:
                alerts.append(rule["message"])
            if "above" in rule and val > rule["above"]:
                alerts.append(rule["message"])
    data["alerts"] = alerts

    HISTORY.append(data)
    return jsonify({"status": "ok", "alerts": alerts, "percent_full": pct})


@app.route("/api/latest")
def latest():
    """Return the full reading history, newest-last.

    Each entry includes a computed `percent_full` field (0–100 or null).
    """
    return jsonify(list(HISTORY))


@app.route("/api/calibrate", methods=["POST"])
def calibrate():
    """Set the "full" weight baseline for an item.

    Body: {"item": "Oats", "weight_g": 500}

    Call this once with a full container to establish 100 % for that item.
    Subsequent /api/ingest readings will then include a percent_full value.
    """
    body = request.get_json(force=True)
    item = body.get("item")
    weight_g = body.get("weight_g")

    if not item:
        return jsonify({"error": "Missing required field: item"}), 400
    if weight_g is None or float(weight_g) <= 0:
        return jsonify({"error": "weight_g must be a positive number"}), 400

    FULL_WEIGHTS[item] = float(weight_g)
    return jsonify({
        "status": "calibrated",
        "item": item,
        "full_weight_g": FULL_WEIGHTS[item],
    })


@app.route("/api/percentage")
def percentage():
    """Return the current weight as a percentage of full weight for each item.

    Derives the current weight from the most recent history entry per item.
    Items that haven't been calibrated (no full-weight baseline) are excluded.

    Response: {"Oats": 62.4, "Rice": 88.0}
    """
    result = {}
    seen_items: set[str] = set()

    for entry in reversed(HISTORY):
        item = entry.get("item")
        if not item or item in seen_items:
            continue
        seen_items.add(item)
        pct = _percent_full(item, float(entry.get("weight_g", 0)))
        if pct is not None:
            result[item] = pct

    return jsonify(result)


@app.route("/api/suggest")
def suggest():
    """Generate LLM recipe ideas based on remaining pantry weight.

    Query params:
      ?item=Oats   — which pantry item to base suggestions on
                     (defaults to the most recently seen item)

    Requires OPENAI_API_KEY in the environment (.env).
    """
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        return jsonify({
            "error": "OPENAI_API_KEY not set. Add it to dashboard/.env."
        }), 503

    # Determine which item to base suggestions on.
    item = request.args.get("item")
    if not item:
        # Fall back to the most recently ingested item.
        if HISTORY:
            item = HISTORY[-1].get("item", "unknown")
        else:
            return jsonify({"error": "No data yet — send a reading first"}), 400

    entry = _latest_for_item(item)
    if not entry:
        return jsonify({"error": f"No data found for item: {item}"}), 404

    weight_g = float(entry.get("weight_g", 0))
    pct = _percent_full(item, weight_g)
    pct_str = f"{pct:.0f}%" if pct is not None else "unknown amount"

    prompt = (
        f"The pantry item '{item}' has {weight_g:.0f} g remaining "
        f"(about {pct_str} full). "
        f"Suggest 2–3 recipes that use this ingredient, scaled to roughly "
        f"the amount available. Keep each suggestion to one sentence."
    )

    try:
        from openai import OpenAI  # lazy import — only needed here
        client = OpenAI(api_key=api_key)
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a helpful kitchen assistant. "
                        "Give practical, concise recipe suggestions."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            max_tokens=300,
            temperature=0.7,
        )
        suggestion = response.choices[0].message.content.strip()
    except Exception as exc:
        return jsonify({"error": f"LLM call failed: {exc}"}), 502

    return jsonify({
        "item": item,
        "weight_g": weight_g,
        "percent_full": pct,
        "suggestion": suggestion,
    })


if __name__ == "__main__":
    # host="0.0.0.0" so the ESP32 (on the same network) can reach /api/ingest.
    app.run(host="0.0.0.0", debug=True, port=5000)
