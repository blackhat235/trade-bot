"""
Gann Options Bot — Server
Zerodha Kite API + Gann Cosmogram + Options Chain Analysis

Usage:
  1. pip install flask flask-cors kiteconnect pandas numpy
  2. Edit API_KEY and API_SECRET below
  3. python server.py
  4. Open http://localhost:5000
"""

from flask import Flask, jsonify, request, redirect, send_from_directory
from flask_cors import CORS
from kiteconnect import KiteConnect
import os, json, math, datetime, traceback

app = Flask(__name__, static_folder="static")
CORS(app)

# ── YOUR CREDENTIALS ────────────────────────────────────────────────────────
API_KEY    = "da5kq3aja77imq71"
API_SECRET = "si3qagz4t1l5dccncaldojbewdztd2t6"
# ────────────────────────────────────────────────────────────────────────────

TOKEN_FILE = "access_token.json"
kite = KiteConnect(api_key=API_KEY)


# ── Auth helpers ─────────────────────────────────────────────────────────────

def load_token():
    if not os.path.exists(TOKEN_FILE):
        return None
    with open(TOKEN_FILE) as f:
        data = json.load(f)
    if datetime.date.fromisoformat(data.get("date","2000-01-01")) != datetime.date.today():
        return None
    return data.get("token")

def save_token(token):
    with open(TOKEN_FILE,"w") as f:
        json.dump({"token": token, "date": str(datetime.date.today())}, f)

def get_kite():
    token = load_token()
    if not token:
        return None
    kite.set_access_token(token)
    return kite


# ── Gann Engine ──────────────────────────────────────────────────────────────

def sq9(price, steps):
    """Square of 9: rotate price by N x 45° steps."""
    return round((math.sqrt(price) + steps * 0.125) ** 2, 2)

def gann_levels(price):
    """Return full S9 levels above and below a price."""
    return {
        "45":  {"above": sq9(price, 1),  "below": sq9(price, -1)},
        "90":  {"above": sq9(price, 2),  "below": sq9(price, -2)},
        "135": {"above": sq9(price, 3),  "below": sq9(price, -3)},
        "180": {"above": sq9(price, 4),  "below": sq9(price, -4)},
        "270": {"above": sq9(price, 6),  "below": sq9(price, -6)},
        "360": {"above": sq9(price, 8),  "below": sq9(price, -8)},
    }

def nearest_gann_levels(cmp, open_price):
    """Find the nearest S9 levels bracketing the CMP."""
    levels_open = gann_levels(open_price)
    all_above = [v["above"] for v in levels_open.values() if v["above"] > cmp]
    all_below = [v["below"] for v in levels_open.values() if v["below"] < cmp]
    nearest_res = min(all_above) if all_above else sq9(cmp, 2)
    nearest_sup = max(all_below) if all_below else sq9(cmp, -2)
    return nearest_res, nearest_sup

def gann_fan_bias(cmp, open_price, day_range):
    """1x1 fan: above = bullish, below = bearish."""
    fan_1x1_up   = open_price + day_range
    fan_1x1_down = open_price - day_range
    if cmp > open_price + day_range * 0.5:
        return "STRONG_BULL", fan_1x1_up
    elif cmp > open_price:
        return "MILD_BULL", fan_1x1_up
    elif cmp < open_price - day_range * 0.5:
        return "STRONG_BEAR", fan_1x1_down
    else:
        return "MILD_BEAR", fan_1x1_down

def gann_time_band():
    """Return current and next Gann time band."""
    now = datetime.datetime.now()
    session_start = now.replace(hour=9, minute=15, second=0, microsecond=0)
    minutes_elapsed = (now - session_start).seconds // 60
    bands = [15, 30, 45, 60, 90, 120, 144, 180, 195, 210, 225, 240, 255]
    labels = {
        15:"Opening thrust", 30:"First reversal", 45:"Minor pivot",
        60:"1-hr cycle", 90:"Primary swing", 120:"2-hr midpoint",
        144:"Gann time square", 180:"3-hr major", 195:"Post-lunch",
        210:"Afternoon drift", 225:"Minor turn", 240:"4-hr cycle",
        255:"Pre-close"
    }
    hot = {60, 120, 180, 240}
    current_band = None
    next_band = None
    for b in bands:
        if minutes_elapsed >= b - 5 and minutes_elapsed <= b + 5:
            current_band = {"minutes": b, "label": labels[b], "is_hot": b in hot}
        if minutes_elapsed < b and next_band is None:
            t = session_start + datetime.timedelta(minutes=b)
            next_band = {
                "minutes": b,
                "label": labels[b],
                "time": t.strftime("%H:%M"),
                "is_hot": b in hot,
                "minutes_away": b - minutes_elapsed
            }
    return current_band, next_band

def gann_pivot(high, low, open_price):
    pc = (high + low + open_price) / 3
    return {
        "PP": round(pc, 2),
        "R1": round(2*pc - low, 2),
        "R2": round(pc + (high - low), 2),
        "R3": round(sq9(open_price, 8), 2),
        "S1": round(2*pc - high, 2),
        "S2": round(pc - (high - low), 2),
        "S3": round(sq9(open_price, -8), 2),
    }

def cosmogram_angle(price, reference):
    """Compute angle of price on the Gann wheel relative to reference."""
    sqrt_ref = math.sqrt(reference)
    sqrt_price = math.sqrt(price)
    steps = (sqrt_price - sqrt_ref) / 0.125
    angle = (steps * 45) % 360
    return round(angle, 1)


# ── Options Analysis ─────────────────────────────────────────────────────────

def round_to_strike(price, lot_size=50):
    """Round to nearest valid Nifty/BN strike."""
    return round(price / lot_size) * lot_size

def pick_option_strikes(cmp, open_price, high, low, bias, nearest_res, nearest_sup, instrument="NIFTY"):
    """
    Core logic: pick the best CE/PE strikes based on Gann + market conditions.
    Returns ranked suggestions with reasoning.
    """
    day_range  = high - low or cmp * 0.005
    lot        = 50 if instrument in ["NIFTY","FIN NIFTY","MIDCAP NIFTY"] else 100
    atm        = round_to_strike(cmp, lot)
    distance_to_res = nearest_res - cmp
    distance_to_sup = cmp - nearest_sup
    range_pct   = day_range / cmp * 100
    bias_score  = (cmp - open_price) / (day_range * 0.5 + 1)  # -1 to +1 rough

    suggestions = []

    if "BULL" in bias:
        # ── CALL suggestions ────────────────────────────────────────────────
        # ATM call
        suggestions.append({
            "type": "CE",
            "strike": atm,
            "rationale": f"ATM call at {atm}. CMP {round(cmp,2)} is above open {round(open_price,2)} — {bias.lower().replace('_',' ')} bias. "
                         f"Target: Gann 180° resistance at {nearest_res}. "
                         f"SL: break below {round(sq9(open_price,-1),2)} (45° below open).",
            "target": nearest_res,
            "sl": round(sq9(open_price, -1), 2),
            "rr": round(distance_to_res / max(cmp - sq9(open_price,-1), 1), 2),
            "confidence": "HIGH" if "STRONG" in bias else "MEDIUM",
            "gann_angle": cosmogram_angle(atm, open_price),
        })
        # OTM call (one strike above ATM)
        otm_ce = atm + lot
        suggestions.append({
            "type": "CE",
            "strike": otm_ce,
            "rationale": f"OTM call at {otm_ce}. Cheaper premium, higher reward if momentum continues. "
                         f"Valid if CMP breaks above {round(nearest_res,2)} (Gann 90° resistance) with volume.",
            "target": round(sq9(open_price, 4), 2),
            "sl": round(sq9(open_price, -1), 2),
            "rr": round((sq9(open_price,4) - cmp) / max(cmp - sq9(open_price,-1), 1), 2),
            "confidence": "MEDIUM" if "STRONG" in bias else "LOW",
            "gann_angle": cosmogram_angle(otm_ce, open_price),
        })
        # ITM call (hedge / safer)
        itm_ce = atm - lot
        suggestions.append({
            "type": "CE",
            "strike": itm_ce,
            "rationale": f"ITM call at {itm_ce}. Higher delta — safer entry with lower time decay risk. "
                         f"Good when Gann fan 1x1 confirms uptrend but volatility is low.",
            "target": nearest_res,
            "sl": round(sq9(open_price, -2), 2),
            "rr": round(distance_to_res / max(cmp - sq9(open_price,-2), 1), 2),
            "confidence": "HIGH",
            "gann_angle": cosmogram_angle(itm_ce, open_price),
        })

    if "BEAR" in bias:
        # ── PUT suggestions ──────────────────────────────────────────────────
        suggestions.append({
            "type": "PE",
            "strike": atm,
            "rationale": f"ATM put at {atm}. CMP {round(cmp,2)} is below open {round(open_price,2)} — {bias.lower().replace('_',' ')} bias. "
                         f"Target: Gann 180° support at {nearest_sup}. "
                         f"SL: break above {round(sq9(open_price,1),2)} (45° above open).",
            "target": nearest_sup,
            "sl": round(sq9(open_price, 1), 2),
            "rr": round(distance_to_sup / max(sq9(open_price,1) - cmp, 1), 2),
            "confidence": "HIGH" if "STRONG" in bias else "MEDIUM",
            "gann_angle": cosmogram_angle(atm, open_price),
        })
        otm_pe = atm - lot
        suggestions.append({
            "type": "PE",
            "strike": otm_pe,
            "rationale": f"OTM put at {otm_pe}. Momentum put — profitable if bearish breakdown accelerates below {round(nearest_sup,2)}.",
            "target": round(sq9(open_price, -4), 2),
            "sl": round(sq9(open_price, 1), 2),
            "rr": round((cmp - sq9(open_price,-4)) / max(sq9(open_price,1) - cmp, 1), 2),
            "confidence": "MEDIUM" if "STRONG" in bias else "LOW",
            "gann_angle": cosmogram_angle(otm_pe, open_price),
        })
        itm_pe = atm + lot
        suggestions.append({
            "type": "PE",
            "strike": itm_pe,
            "rationale": f"ITM put at {itm_pe}. High delta, safer — best when you are confident in sustained selling.",
            "target": nearest_sup,
            "sl": round(sq9(open_price, 2), 2),
            "rr": round(distance_to_sup / max(sq9(open_price,2) - cmp, 1), 2),
            "confidence": "HIGH",
            "gann_angle": cosmogram_angle(itm_pe, open_price),
        })

    # If near a time band, add straddle note
    current_band, next_band = gann_time_band()
    if next_band and next_band["is_hot"] and next_band["minutes_away"] <= 10:
        atm_straddle = {
            "type": "STRADDLE",
            "strike": atm,
            "rationale": f"Gann key time band in {next_band['minutes_away']} min ({next_band['time']} — {next_band['label']}). "
                         f"Consider ATM straddle at {atm} for breakout in either direction.",
            "target": f"CE: {nearest_res} / PE: {nearest_sup}",
            "sl": f"Exit if {atm} ATM straddle loses 30% combined premium",
            "rr": "Variable",
            "confidence": "MEDIUM",
            "gann_angle": cosmogram_angle(atm, open_price),
        }
        suggestions.insert(0, atm_straddle)

    return suggestions

def market_summary(cmp, open_price, high, low, bias, nearest_res, nearest_sup, pivots, current_band, next_band):
    day_range = high - low
    pct_from_open = round((cmp - open_price) / open_price * 100, 2)
    gann_lev = gann_levels(open_price)

    return {
        "cmp": round(cmp, 2),
        "open": round(open_price, 2),
        "high": round(high, 2),
        "low": round(low, 2),
        "range": round(day_range, 2),
        "pct_from_open": pct_from_open,
        "bias": bias,
        "nearest_resistance": nearest_res,
        "nearest_support": nearest_sup,
        "distance_to_res": round(nearest_res - cmp, 2),
        "distance_to_sup": round(cmp - nearest_sup, 2),
        "gann_levels": gann_lev,
        "pivots": pivots,
        "current_band": current_band,
        "next_band": next_band,
        "cosmogram_angle": cosmogram_angle(cmp, open_price),
    }


# ── Flask Routes ─────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return send_from_directory("static", "index.html")

@app.route("/login")
def login():
    return redirect(kite.login_url())

@app.route("/callback")
def callback():
    rt = request.args.get("request_token")
    if not rt:
        return "Login failed.", 400
    try:
        session = kite.generate_session(rt, api_secret=API_SECRET)
        save_token(session["access_token"])
        kite.set_access_token(session["access_token"])
        return redirect("/?logged_in=1")
    except Exception as e:
        return f"Error: {e}", 500

@app.route("/status")
def status():
    token = load_token()
    if not token:
        return jsonify({"logged_in": False, "login_url": "/login"})
    kite.set_access_token(token)
    return jsonify({"logged_in": True})

@app.route("/analyse")
def analyse():
    """
    Main endpoint: fetch live data + run full Gann + options analysis.
    Query: /analyse?instrument=NIFTY
    """
    k = get_kite()
    if not k:
        return jsonify({"error": "not_logged_in", "login_url": "/login"}), 401

    instrument = request.args.get("instrument", "NIFTY 50")
    symbol_map = {
        "NIFTY 50":     "NSE:NIFTY 50",
        "BANK NIFTY":   "NSE:NIFTY BANK",
        "FIN NIFTY":    "NSE:NIFTY FIN SERVICE",
        "MIDCAP NIFTY": "NSE:NIFTY MIDCAP SELECT",
        "SENSEX":       "BSE:SENSEX",
    }
    kite_sym = symbol_map.get(instrument, "NSE:NIFTY 50")

    try:
        ohlc_data = k.ohlc([kite_sym])
        d = ohlc_data[kite_sym]
        open_price = d["ohlc"]["open"]
        high       = d["ohlc"]["high"]
        low        = d["ohlc"]["low"]
        cmp        = d["last_price"]

        day_range = high - low or cmp * 0.005
        bias, fan_target = gann_fan_bias(cmp, open_price, day_range)
        nearest_res, nearest_sup = nearest_gann_levels(cmp, open_price)
        pivots = gann_pivot(high, low, open_price)
        current_band, next_band = gann_time_band()

        suggestions = pick_option_strikes(
            cmp, open_price, high, low, bias,
            nearest_res, nearest_sup, instrument
        )
        summary = market_summary(
            cmp, open_price, high, low, bias,
            nearest_res, nearest_sup, pivots,
            current_band, next_band
        )

        return jsonify({
            "status": "ok",
            "instrument": instrument,
            "timestamp": datetime.datetime.now().strftime("%H:%M:%S"),
            "summary": summary,
            "suggestions": suggestions,
            "fan_target": round(fan_target, 2),
            "gann_levels": gann_levels(open_price),
        })

    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    token = load_token()
    if token:
        kite.set_access_token(token)
        print("✓ Token loaded.")
    else:
        print("⚠  No token — visit http://localhost:5000/login")
    print("─" * 52)
    print("  Gann Options Bot  →  http://localhost:5000")
    print("─" * 52)
    app.run(port=5000, debug=False)
