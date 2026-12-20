#!/usr/bin/env python3
# Bybit USDT-perp bot: DOGEUSDT, 4/12-week MA crossover, x50 leverage, all balance as margin.
import argparse, hashlib, hmac, json, os, sys, time, urllib.parse, urllib.request, urllib.error
from datetime import datetime, timezone

BASE = "https://api.bytick.com"
SYMBOL = "DOGEUSDT"
LEVERAGE = 50
MARGIN_USDT = 0.0      # 0 = use all available balance
FAST, SLOW = 4, 12
CG = "https://api.coingecko.com/api/v3/coins/dogecoin/market_chart?vs_currency=usd&days=120&interval=daily"


def creds():
    k, s = os.environ.get("BYBIT_API_KEY"), os.environ.get("BYBIT_API_SECRET")
    if k and s:
        return k, s
    sys.exit("missing BYBIT_API_KEY / BYBIT_API_SECRET")


def bybit(path, params, key, secret):
    qs = urllib.parse.urlencode(params)
    ts = str(int(time.time() * 1000))
    sign = hmac.new(secret.encode(), (ts + key + "5000" + qs).encode(), hashlib.sha256).hexdigest()
    req = urllib.request.Request(BASE + path + "?" + qs, headers={
        "X-BAPI-API-KEY": key, "X-BAPI-TIMESTAMP": ts, "X-BAPI-RECV-WINDOW": "5000",
        "X-BAPI-SIGN": sign, "X-BAPI-SIGN-TYPE": "2"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        print(f"[bybit] {path} -> HTTP {e.code}: {body[:300]}")
        return {"retCode": -1, "retMsg": f"HTTP {e.code}", "result": {}}
    except Exception as e:
        print(f"[bybit] {path} -> {e}")
        return {"retCode": -1, "retMsg": str(e), "result": {}}


def get_prices():
    req = urllib.request.Request(CG, headers={"User-Agent": "bot/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        pts = json.loads(r.read().decode())["prices"]
    daily = []
    for ts_ms, p in pts:
        d = datetime.fromtimestamp(ts_ms / 1000, timezone.utc).date()
        if daily and daily[-1][0] == d:
            daily[-1] = (d, p)
        else:
            daily.append((d, p))
    wk = [p for i, (_, p) in enumerate(daily) if i % 7 == 6 or i == len(daily) - 1]
    return wk, daily[-1][1]


def sma(v, n):
    return sum(v[-n:]) / n if len(v) >= n else None


def position(key, secret):
    r = bybit("/v5/position/list", {"category": "linear", "symbol": SYMBOL}, key, secret)
    for p in (r.get("result") or {}).get("list") or []:
        if float(p.get("size") or 0) != 0:
            return p
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    key, secret = creds()

    wk, price = get_prices()
    f, s = sma(wk, FAST), sma(wk, SLOW)
    print(f"DOGE ${price:.4f} | MA{FAST} {f:.4f} | MA{SLOW} {s:.4f}")
    pos = position(key, secret)
    side = pos["side"] if pos else "Flat"
    print("position:", side, pos.get("size") if pos else "")

    lv = bybit("/v5/position/set-leverage", {"category": "linear", "symbol": SYMBOL,
                                             "buyLeverage": str(LEVERAGE), "sellLeverage": str(LEVERAGE)},
               key, secret)
    if lv.get("retCode") not in (0, None):
        print("leverage not changed:", lv.get("retMsg"))

    def qty_for_margin():
        r = bybit("/v5/market/instruments-info", {"category": "linear", "symbol": SYMBOL}, key, secret)
        info = (r.get("result") or {}).get("list")[0]
        lot = float(info["lotSizeFilter"]["qtyStep"])
        margin = MARGIN_USDT
        if margin <= 0:
            w = bybit("/v5/account/wallet-balance", {"accountType": "UNIFIED"}, key, secret)
            try:
                margin = float(w["result"]["list"][0]["totalAvailableBalance"])
            except Exception:
                margin = 0.0
            print(f"available balance: ${margin:.2f}")
        q = int((margin * LEVERAGE) / price / lot) * lot
        return round(q, 6)

    order = None
    if f > s and side in ("Flat", "Sell"):
        order = ("Buy", qty_for_margin(), "LONG")
    elif f < s and side in ("Flat", "Buy"):
        order = ("Sell", qty_for_margin(), "SHORT")

    if not order:
        print("signal: HOLD")
        return
    side_o, qty, kind = order
    print(f"signal {kind}: {side_o} {qty} {SYMBOL} (x{LEVERAGE})")
    if qty <= 0:
        print("qty is 0 - balance too small for the minimum order")
        return
    if a.dry:
        print("(dry-run)")
        return
    body = {"category": "linear", "symbol": SYMBOL, "side": side_o, "orderType": "Market",
            "qty": str(qty), "timeInForce": "IOC", "reduceOnly": False}
    ts = str(int(time.time() * 1000)); bs = json.dumps(body)
    sign = hmac.new(secret.encode(), (ts + key + "5000" + bs).encode(), hashlib.sha256).hexdigest()
    req = urllib.request.Request(BASE + "/v5/order/create", data=bs.encode(), headers={
        "Content-Type": "application/json", "X-BAPI-API-KEY": key, "X-BAPI-TIMESTAMP": ts,
        "X-BAPI-RECV-WINDOW": "5000", "X-BAPI-SIGN": sign, "X-BAPI-SIGN-TYPE": "2"})
    with urllib.request.urlopen(req, timeout=30) as r:
        print(r.read().decode())


if __name__ == "__main__":
    main()
