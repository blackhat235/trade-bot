# Gann Options Bot

Live options strike suggestion engine powered by:
- Zerodha Kite API (live OHLC)
- Gann Square of 9 (price levels)
- Gann Cosmogram Wheel (visual angle mapping)
- Gann Fan 1x1 (bias direction)
- Gann Time Bands (5-min reversal windows)
- Gann Pivot levels

---

## Setup (one time)

### 1. Install dependencies
```bash
pip install flask flask-cors kiteconnect
```

### 2. Add credentials in server.py
```python
API_KEY    = "your_api_key"
API_SECRET = "your_api_secret"
```
Get both from: https://developers.kite.trade/apps

### 3. Set redirect URL in Zerodha developer console
```
http://localhost:5000/callback
```

---

## Every morning

```bash
cd gann_options_bot
python server.py
```

Open http://localhost:5000 in Chrome.
Click "Login with Zerodha" if prompted (once per day).

---

## How the bot works

### Step 1 — Live data
Fetches real-time OHLC from Zerodha every 30 seconds.

### Step 2 — Gann bias
- Calculates Gann Fan 1x1 from today's open
- If CMP > open + 50% of range → Strong Bull
- If CMP > open → Mild Bull
- If CMP < open - 50% of range → Strong Bear
- If CMP < open → Mild Bear

### Step 3 — Square of 9 levels
Rotates the open price by 45° increments using Gann's wheel.
Finds the nearest resistance and support bracketing the CMP.

### Step 4 — Strike selection
Based on bias:

**Bullish → CE suggestions:**
- ATM Call: safest, high confidence
- OTM Call (+1 strike): momentum play
- ITM Call (-1 strike): high delta, conservative

**Bearish → PE suggestions:**
- ATM Put: safest, high confidence
- OTM Put (-1 strike): momentum play
- ITM Put (+1 strike): high delta, conservative

**Near a Gann time band → Straddle:**
- If a major time band (60/120/180/240 min) is within 10 minutes,
  a straddle suggestion is added at the top.

### Step 5 — Cosmogram
Plots all S9 levels on the Gann wheel. CMP position shown in gold.

---

## Files
```
gann_options_bot/
├── server.py           ← Backend (edit API_KEY, API_SECRET here)
├── requirements.txt
├── access_token.json   ← Auto-created after login (do not share)
├── static/
│   └── index.html      ← Full dashboard
└── README.md
```

---

## Important notes

- This bot gives SUGGESTIONS based on Gann analysis — not guaranteed signals
- Always confirm with candle close on 5-min chart before entering
- Use appropriate position sizing and stop losses
- Token expires at midnight — re-login each morning
- Works for: Nifty 50, Bank Nifty, Fin Nifty, Midcap Nifty, Sensex
