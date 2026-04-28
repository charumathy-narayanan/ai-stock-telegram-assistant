import pandas as pd
import yfinance as yf
import requests
import schedule
import time
import os
from datetime import datetime
from openai import OpenAI
from dotenv import load_dotenv

# =========================
# ENV
# =========================
load_dotenv()

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
CHAT_ID = os.getenv("CHAT_ID")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")

client = OpenAI(api_key=OPENAI_API_KEY)

# =========================
# TELEGRAM
# =========================
def send_message(text):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    max_length = 4000
    for i in range(0, len(text), max_length):
        chunk = text[i:i+max_length]
        requests.post(url, data={"chat_id": CHAT_ID, "text": chunk})

# =========================
# LOAD DATA
# =========================
data = pd.read_excel("portfolio.xlsx")
data = data.dropna(subset=["yahoo_symbol"])
data = data.drop_duplicates(subset=["yahoo_symbol"])

def clean_symbol(symbol):
    return symbol.replace("&", "%26").replace(" ", "")

# =========================
# RSI
# =========================
def calculate_rsi(series, period=14):
    delta = series.diff()
    gain = (delta.where(delta > 0, 0)).rolling(period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(period).mean()
    rs = gain / loss
    return 100 - (100 / (1 + rs))

# =========================
# FETCH DATA
# =========================
def get_stock_data(symbol):
    try:
        stock = yf.Ticker(symbol)
        hist = stock.history(period="30d")

        if hist.empty or len(hist) < 20:
            return None

        latest = hist.iloc[-1]
        prev = hist.iloc[-2]

        price = round(latest["Close"], 2)
        change = round(((price - prev["Close"]) / prev["Close"]) * 100, 2)

        avg_vol = hist["Volume"].iloc[-14:-1].mean()
        vol = round(latest["Volume"] / avg_vol, 2)

        rsi = round(calculate_rsi(hist["Close"]).iloc[-1], 1)

        # trend (last 3 days)
        trend = hist["Close"].iloc[-3:].pct_change().sum()

        return {
            "price": price,
            "change": change,
            "vol": vol,
            "rsi": rsi,
            "trend": trend,
            "open": round(latest["Open"], 2),
            "high": round(latest["High"], 2),
            "low": round(latest["Low"], 2)
        }

    except:
        return None

# =========================
# AI
# =========================
def get_ai_explanation(name, change, vol, rsi):
    prompt = f"""
    Stock: {name}
    Change: {change}%
    Volume: {vol}x
    RSI: {rsi}

    Explain simply in 1-2 lines:
    - what is happening
    - what trader should do
    """

    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[{"role": "user", "content": prompt}]
    )

    return response.choices[0].message.content.strip()

# =========================
# PRE-MARKET (9:00)
# =========================
def run_premarket():
    print("Running pre-market:", datetime.now())

    weak = []
    bounce = []
    strong = []

    for _, row in data.iterrows():
        name = row["stock_name"]
        symbol = clean_symbol(row["yahoo_symbol"])

        s = get_stock_data(symbol)
        if s is None:
            continue

        change = s["change"]
        rsi = s["rsi"]
        trend = s["trend"]

        if change < -2 and trend < 0:
            weak.append(f"{name}\n👉 Weak trend, likely continuation")

        elif rsi < 30:
            bounce.append(f"{name}\n👉 Oversold, possible bounce")

        elif change > 2 and trend > 0:
            strong.append(f"{name}\n👉 Strong trend, continuation possible")

    msg = "📊 Pre-Market Setup (9:00)\n\n"

    if weak:
        msg += "🔴 Weak (likely fall):\n" + "\n\n".join(weak[:3]) + "\n\n"

    if bounce:
        msg += "🟡 Bounce Candidates:\n" + "\n\n".join(bounce[:3]) + "\n\n"

    if strong:
        msg += "🟢 Strong Stocks:\n" + "\n\n".join(strong[:3]) + "\n\n"

    msg += "👉 Prepare trades before market opens"

    send_message(msg)

# =========================
# MAIN (9:15)
# =========================
def run():
    print("Running main:", datetime.now())

    buy, sell, bounce = [], [], []
    ai_buy, ai_sell, ai_bounce = [], [], []
    ignore = 0

    detailed = "📊 Full Portfolio\n\n"

    for _, row in data.iterrows():
        name = row["stock_name"]
        symbol = clean_symbol(row["yahoo_symbol"])

        s = get_stock_data(symbol)
        if s is None:
            continue

        change, vol, rsi = s["change"], s["vol"], s["rsi"]

        if change < -2 and vol > 1.5 and rsi > 30:
            sell.append(f"{name} ({change}%, Vol {vol}x)\n👉 Strong selling")
            ai_sell.append(f"{name}\n{get_ai_explanation(name, change, vol, rsi)}")

        elif rsi < 30:
            bounce.append(f"{name} ({change}%, RSI {rsi})\n👉 Bounce watch")
            ai_bounce.append(f"{name}\n{get_ai_explanation(name, change, vol, rsi)}")

        elif change > 2 and vol > 1.5:
            buy.append(f"{name} ({change}%, Vol {vol}x)\n👉 Momentum")
            ai_buy.append(f"{name}\n{get_ai_explanation(name, change, vol, rsi)}")

        else:
            ignore += 1

        detailed += (
            f"{name}\n₹{s['price']} ({change}%)\n"
            f"O:{s['open']} H:{s['high']} L:{s['low']}\n"
            f"Vol: {vol}x | RSI: {rsi}\n\n"
        )

    msg1 = "📊 Today’s Trade Setup\n\n"

    if sell:
        msg1 += "🔴 Sell:\n" + "\n\n".join(sell[:3]) + "\n\n"
    if bounce:
        msg1 += "🟡 Bounce:\n" + "\n\n".join(bounce[:3]) + "\n\n"
    if buy:
        msg1 += "🟢 Buy:\n" + "\n\n".join(buy[:3]) + "\n\n"

    msg1 += f"⚪ Ignore: {ignore} stocks\n"

    msg3 = "📊 AI Insights\n\n"

    if ai_sell:
        msg3 += "🔴 Sell:\n\n" + "\n\n".join(ai_sell[:3]) + "\n\n"
    if ai_bounce:
        msg3 += "🟡 Bounce:\n\n" + "\n\n".join(ai_bounce[:3]) + "\n\n"
    if ai_buy:
        msg3 += "🟢 Buy:\n\n" + "\n\n".join(ai_buy[:3]) + "\n\n"

    send_message(msg1)
    send_message(detailed)
    send_message(msg3)

# =========================
# SCHEDULE
# =========================
schedule.every().monday.at("09:00").do(run_premarket)
schedule.every().tuesday.at("09:00").do(run_premarket)
schedule.every().wednesday.at("09:00").do(run_premarket)
schedule.every().thursday.at("09:00").do(run_premarket)
schedule.every().friday.at("09:00").do(run_premarket)

schedule.every().monday.at("09:15").do(run)
schedule.every().tuesday.at("09:15").do(run)
schedule.every().wednesday.at("09:15").do(run)
schedule.every().thursday.at("09:15").do(run)
schedule.every().friday.at("09:15").do(run)

print("Bot running...")

while True:
    schedule.run_pending()
    time.sleep(30)