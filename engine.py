#!/usr/bin/env python3
"""Momentum-Depot Engine v2 (nur Kursdaten, Ausführung wie live).
Signale entstehen am Schlusskurs, ausgeführt wird zur Eröffnung des nächsten Handelstags.
Befehle:
  python3 engine.py init [--start YYYY-MM-DD]   neues Depot (10.000 USD Cash)
  python3 engine.py run                          alle Handelstage seit letztem Lauf abarbeiten
  python3 engine.py fill TICKER PREIS [STUECK]   tatsächlichen Ausführungskurs des letzten Kaufs nachtragen
"""
import json, sys, os, math, time, urllib.request, datetime as dt
import pandas as pd, numpy as np

CFG = dict(
    start_capital=10000.0, max_pos=10, watch_n=30, buy_from_top=15,
    cost=0.002,                 # Gebühren + Spread je Seite
    ini_atr=3.0, max_ini_loss=0.15,
    trail_on=3.5, trail_off=2.5, trail_win=3.0, win_level=0.25,
    sma_long=238,               # Trendlinie für Marktfilter, Aufnahmefilter, Trendbruch
    trend_exit=0.97, gold_step=1000.0, review_weekdays=[1, 4],  # Di + Fr
    whole_shares=True,
    rank_vol_adj=True,          # Momentum durch Volatilität teilen
    max_per_sector=None,        # z. B. 2
    stop_mode="close_daily",    # intraday | close_daily | close_review  (close_*: Schluss < Stopp -> Verkauf zur nächsten Eröffnung)
    disaster_atr=None,          # nur close_*: zusätzliche Broker-Stopp-Order X*ATR unter dem Stopp
    dip=dict(enabled=True, vix=35.0, alloc=0.5, stop=0.12, max_days=252, rearm=25.0, vehicle="SPY", only_red=True,
             mode="level", turn_drop=0.25, confirm_green=1),   # Dip-Buy: Filter ROT + VIX >= 35 am Review -> 50 % ins Index-ETF
)
UNIVERSE = """AAPL MSFT NVDA AMZN GOOGL META AVGO TSLA BRK-B JPM V MA UNH XOM LLY JNJ PG HD COST ABBV MRK CVX PEP KO WMT BAC ORCL CRM ADBE AMD NFLX TMO ABT ACN MCD CSCO LIN DHR TXN WFC PM NEE INTU QCOM AMGN IBM CAT GE HON UNP LOW SPGI GS MS AMAT BKNG ISRG RTX BLK ELV DE PLD SYK MDT TJX ADP VRTX GILD LRCX MU KLAC PANW SNPS CDNS ANET CB REGN ETN PGR CI SCHW BSX ZTS MO CME ICE SHW DUK SO EOG COP SLB MCK CTAS ORLY AZO ROP CMG TT PH APH NOC LMT GD HCA FICO MPWR AXP C T VZ CMCSA TMUS NOW UBER PLTR CEG VST GEV DECK KMB CL HSY TGT NUE STLD FCX NEM WM RSG ODFL CPRT FAST PAYX MSI KEYS FTNT CRWD DELL HPQ MCO URI PWR EME HWM AFL MET PRU TRV ALL PNC USB COF SYF LULU NKE SBUX DPZ YUM CHTR TTWO MNST STZ ADM CF MOS DVN OXY MPC VLO PSX""".split()
SECTOR = {}
for _g, _l in {
    "Halbleiter": "NVDA AVGO AMD TXN QCOM AMAT LRCX MU KLAC MPWR",
    "Software": "MSFT ORCL CRM ADBE INTU NOW PLTR PANW SNPS CDNS FTNT CRWD FICO ROP ACN",
    "Hardware": "AAPL CSCO ANET IBM APH KEYS DELL HPQ MSI",
    "Kommunikation": "GOOGL META NFLX T VZ CMCSA TMUS CHTR TTWO",
    "Zykl. Konsum": "AMZN TSLA HD MCD LOW BKNG TJX ORLY AZO CMG DECK LULU NKE SBUX DPZ YUM",
    "Basiskonsum": "PG COST WMT KO PEP PM MO KMB CL HSY TGT MNST STZ ADM",
    "Gesundheit": "UNH LLY JNJ ABBV MRK TMO ABT DHR AMGN ISRG ELV SYK MDT VRTX GILD REGN CI BSX ZTS MCK HCA",
    "Banken": "JPM BAC WFC GS MS C PNC USB COF SYF SCHW AXP",
    "Finanzdienste": "V MA SPGI BLK CME ICE MCO BRK-B",
    "Versicherung": "CB PGR AFL MET PRU TRV ALL",
    "Energie": "XOM CVX EOG COP SLB DVN OXY MPC VLO PSX",
    "Luftfahrt/Rüstung": "GE RTX NOC LMT GD HWM",
    "Maschinen/Elektro": "CAT DE ETN TT PH GEV PWR EME URI",
    "Ind. Dienste/Transport": "HON UNP CTAS WM RSG ODFL CPRT FAST PAYX ADP UBER",
    "Versorger": "NEE DUK SO CEG VST",
    "Rohstoffe": "LIN SHW NUE STLD FCX NEM CF MOS PLD",
}.items():
    for _t in _l.split(): SECTOR[_t] = _g
BENCH, GOLD, FX, VIX = "SPY", "GC=F", "EURUSD=X", "^VIX"
HERE = os.path.dirname(os.path.abspath(__file__))
STATE, OUT, CACHE = [os.path.join(HERE, p) for p in ("state.json", "live.json", "cache")]

# ---------- Daten ----------
def fetch(sym, years=int(os.environ.get("ENGINE_YEARS", "3"))):
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, sym.replace("=", "_").replace("^", "_") + ".json")
    if os.path.exists(p) and time.time() - os.path.getmtime(p) < float(os.environ.get("ENGINE_CACHE_H", "3")) * 3600:
        raw = open(p, "rb").read()
    else:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.request.quote(sym)}?range={years}y&interval=1d"
        raw = None
        for i in range(4):
            try:
                raw = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=30).read(); break
            except Exception as e:
                err = e; time.sleep(2 * (i + 1))
        if raw is None:
            print("WARN: keine Daten für", sym, err); return None
        open(p, "wb").write(raw)
    r = json.loads(raw)["chart"]["result"][0]
    if "timestamp" not in r: return None
    q, m = r["indicators"]["quote"][0], r["meta"]
    tz = m.get("exchangeTimezoneName", "America/New_York")
    idx = pd.to_datetime(r["timestamp"], unit="s").tz_localize("UTC").tz_convert(tz).tz_localize(None).normalize()
    df = pd.DataFrame({k: q[k] for k in ("open", "high", "low", "close")}, index=idx, dtype=float)
    adj = pd.Series(r["indicators"].get("adjclose", [{}])[0].get("adjclose") or [np.nan] * len(idx), idx, dtype=float)
    # 1) Laufender Handelstag: unvollständigen Balken verwerfen (Engine nur nach Börsenschluss nutzen)
    reg = (m.get("currentTradingPeriod") or {}).get("regular") or {}
    now = time.time()
    if reg and reg.get("start", 0) <= now < reg.get("end", 0) and r["timestamp"][-1] >= reg["start"]:
        df, adj = df.iloc[:-1], adj.iloc[:-1]
    # 2) Yahoo liefert den letzten Schlusskurs teils leer -> aus meta ergänzen (Open/High/Low bleiben)
    elif len(df) and pd.isna(df.close.iloc[-1]) and m.get("regularMarketPrice") and m.get("regularMarketTime", 0) >= r["timestamp"][-1]:
        pxm = float(m["regularMarketPrice"]); i = df.index[-1]
        df.loc[i, "close"] = pxm
        df.loc[i, "high"] = np.nanmax([df.at[i, "high"], pxm]); df.loc[i, "low"] = np.nanmin([df.at[i, "low"], pxm])
        adj.iloc[-1] = np.nan
    # 3) Bereinigung (Dividenden/Abspaltungen) über adjclose. Fehlerhafte Yahoo-Faktoren erkennen:
    #    bereinigter Kurs springt > 15 %, Rohkurs aber < 5 % -> Faktor-Sprung verwerfen (z. B. DHR 05.07.2016)
    k = (adj / df.close)
    if k.notna().any():
        k = k.ffill().bfill()
        d = np.log(k).diff().fillna(0.0)
        raw_r = df.close.pct_change(fill_method=None).abs(); adj_r = (df.close * k).pct_change(fill_method=None).abs()
        d[(adj_r > 0.15) & (raw_r < 0.05)] = 0.0
        k = k.iloc[-1] * np.exp(-d[::-1].cumsum()[::-1].shift(-1, fill_value=0.0))
        df = df.mul(k, axis=0)
    df = df[~df.index.duplicated(keep="last")].dropna(subset=["close"])
    return df

def load_market():
    from concurrent.futures import ThreadPoolExecutor
    syms = UNIVERSE + [BENCH, GOLD, FX, VIX]
    with ThreadPoolExecutor(8) as ex: res = dict(zip(syms, ex.map(fetch, syms)))
    res = {s: d for s, d in res.items() if d is not None and len(d)}
    cal = res[BENCH].index
    def panel(f): return pd.DataFrame({s: d[f] for s, d in res.items()}).reindex(cal)
    O, H, L, C = (panel(f) for f in ("open", "high", "low", "close"))
    for s in (GOLD, FX, VIX):
        if s in C: C[s] = C[s].ffill()
    last = cal[-1]
    stale = [s for s in UNIVERSE if s not in C or pd.isna(C.at[last, s])]
    return O, H, L, C, stale

# ---------- Indikatoren ----------
def indicators(O, H, L, C):
    pc = C.shift(1)
    tr = np.maximum(H - L, np.maximum((H - pc).abs(), (L - pc).abs()))
    I = dict(atr=tr.rolling(20).mean(), smaL=C.rolling(CFG["sma_long"]).mean(), sma50=C.rolling(50).mean())
    mom = 0.5 * (C.shift(21) / C.shift(252) - 1) + 0.5 * (C.shift(21) / C.shift(126) - 1)
    vol = C.pct_change(fill_method=None).rolling(126).std() * np.sqrt(252)
    I.update(mom=mom, mom12=C.shift(21) / C.shift(252) - 1, mom6=C.shift(21) / C.shift(126) - 1, vol=vol, score=mom / vol)
    return I

def ranking(t, C, I, stale):
    st = [s for s in UNIVERSE if s in C.columns and s not in stale]
    el = [s for s in st if C.at[t, s] > I["smaL"].at[t, s] and I["sma50"].at[t, s] > I["smaL"].at[t, s]
          and not np.isnan(I["score"].at[t, s])]
    key = "score" if CFG["rank_vol_adj"] else "mom"
    return sorted(el, key=lambda s: -I[key].at[t, s])

# ---------- Zustand ----------
def new_state(start):
    return dict(config=CFG, start_date=start, last_run=start, cash=CFG["start_capital"], bucket=0.0,
                positions={}, dip=None, dip_armed=True, pending=[], gold=dict(oz=0.0, invested=0.0, lots=[]),
                trades=[], history=[], actions=[])

def _px(a, t, s):
    v = a.at[t, s] if s in a.columns else np.nan
    return float(v)

def sell_pos(S, d, s, px, reason):
    p = S["positions"].pop(s)
    proceeds = p["n"] * px * (1 - CFG["cost"]); pnl = proceeds - p["cost"]
    S["cash"] += proceeds; S["bucket"] += pnl
    S["trades"].append(dict(date=d, ticker=s, side="VERKAUF", n=p["n"], price=round(px, 2), amount=round(proceeds, 2),
                            pnl=round(pnl, 2), pnl_pct=round(pnl / p["cost"], 4), reason=reason, entry_date=p["entry_date"], entry=p["entry"]))

def sell_dip(S, d, px, reason):
    p = S["dip"]; S["dip"] = None
    proceeds = p["n"] * px * (1 - CFG["cost"]); pnl = proceeds - p["cost"]
    S["cash"] += proceeds; S["bucket"] += pnl
    S["trades"].append(dict(date=d, ticker=p["ticker"], side="DIP-VERKAUF", n=p["n"], price=round(px, 2), amount=round(proceeds, 2),
                            pnl=round(pnl, 2), pnl_pct=round(pnl / p["cost"], 4), reason=reason, entry_date=p["entry_date"], entry=p["entry"]))

def stop_levels(px, atr):
    return round(max(px - CFG["ini_atr"] * atr, px * (1 - CFG["max_ini_loss"])), 2)

def step(S, t, O, H, L, C, I, stale):
    d = t.strftime("%Y-%m-%d"); acts = []; review = t.weekday() in CFG["review_weekdays"]
    close_mode = CFG["stop_mode"] != "intraday"
    # 1) Offene Orders zur Eröffnung ausführen: erst Verkäufe, dann Käufe
    pend, S["pending"] = S["pending"], []
    for o in [o for o in pend if o["side"] in ("SELL", "DIP_SELL")]:
        if o["side"] == "SELL" and o["ticker"] in S["positions"]:
            px = _px(O, t, o["ticker"]); px = px if px == px else _px(C, t, o["ticker"])
            if px == px: sell_pos(S, d, o["ticker"], px, o["reason"])
            else: S["pending"].append(o)
        elif o["side"] == "DIP_SELL" and S["dip"]:
            px = _px(O, t, S["dip"]["ticker"]); px = px if px == px else _px(C, t, S["dip"]["ticker"])
            sell_dip(S, d, px, o["reason"])
    for o in [o for o in pend if o["side"] in ("BUY", "DIP_BUY")]:
        s = o["ticker"]; px = _px(O, t, s); px = px if px == px else _px(C, t, s)
        if px != px: continue
        if o["side"] == "BUY":
            if s in S["positions"] or len(S["positions"]) >= CFG["max_pos"]: continue
            n = o["n"]
            if n * px * (1 + CFG["cost"]) > S["cash"]:
                n = math.floor(S["cash"] / (px * (1 + CFG["cost"]))) if CFG["whole_shares"] else round(S["cash"] / (px * (1 + CFG["cost"])), 4)
            if n <= 0: continue
            cost = n * px * (1 + CFG["cost"]); S["cash"] -= cost
            stop = stop_levels(px, o["atr"])
            S["positions"][s] = dict(n=n, entry=round(px, 2), entry_date=d, cost=round(cost, 2), hi=px, stop=stop, atr=o["atr"])
            S["trades"].append(dict(date=d, ticker=s, side="KAUF", n=n, price=round(px, 2), amount=round(cost, 2), reason=o["reason"], stop=stop))
        else:
            if S["dip"]: continue
            amt = min(o["amount"], S["cash"]); n = math.floor(amt / (px * (1 + CFG["cost"])))
            if n <= 0: continue
            cost = n * px * (1 + CFG["cost"]); S["cash"] -= cost
            stop = round(px * (1 - CFG["dip"]["stop"]), 2)
            S["dip"] = dict(ticker=s, n=n, entry=round(px, 2), entry_date=d, cost=round(cost, 2), stop=stop)
            S["trades"].append(dict(date=d, ticker=s, side="DIP-KAUF", n=n, price=round(px, 2), amount=round(cost, 2), reason=o["reason"], stop=stop))
    # 2) Broker-Stopp-Orders während des Tages
    for s in list(S["positions"]):
        p = S["positions"][s]; lo, op = _px(L, t, s), _px(O, t, s)
        lvl = p["stop"] if not close_mode else (p["stop"] - CFG["disaster_atr"] * p.get("atr", 0) if CFG["disaster_atr"] else None)
        if lvl is not None and lo == lo and lo <= lvl:
            sell_pos(S, d, s, min(op, lvl) if op == op else lvl, "Stopp ausgelöst" if not close_mode else "Notfall-Stopp (Broker)")
            S["pending"] = [o for o in S["pending"] if o.get("ticker") != s or o["side"] != "SELL"]
    if S["dip"] and not close_mode:
        p = S["dip"]; lo, op = _px(L, t, p["ticker"]), _px(O, t, p["ticker"])
        if lo == lo and lo <= p["stop"]: sell_dip(S, d, min(op, p["stop"]) if op == op else p["stop"], "Dip-Stopp ausgelöst")
    # 3) Schlusskurs-Stopps -> Verkauf zur nächsten Eröffnung
    if close_mode and (CFG["stop_mode"] == "close_daily" or review):
        for s, p in S["positions"].items():
            c = _px(C, t, s)
            if c == c and c <= p["stop"] and not any(o["side"] == "SELL" and o["ticker"] == s for o in S["pending"]):
                S["pending"].append(dict(side="SELL", ticker=s, reason=f"Stopp: Schluss {c:.2f} ≤ {p['stop']:.2f}", signal=d))
                acts.append(f"VERKAUFEN {s} zur Eröffnung (Schluss unter Stopp)")
        if S["dip"]:
            c = _px(C, t, S["dip"]["ticker"])
            if c <= S["dip"]["stop"] and not any(o["side"] == "DIP_SELL" for o in S["pending"]):
                S["pending"].append(dict(side="DIP_SELL", ticker=S["dip"]["ticker"], reason="Dip-Stopp: Schluss unter Stopp", signal=d))
                acts.append(f"VERKAUFEN Dip-Position {S['dip']['ticker']} zur Eröffnung (Stopp)")
    # 4) Gold-Regel
    g = _px(C, t, GOLD)
    if S["bucket"] >= CFG["gold_step"] and g == g:
        amt = round(S["bucket"], 2); oz = amt / g
        S["cash"] -= amt; S["bucket"] = 0.0
        S["gold"]["oz"] += oz; S["gold"]["invested"] += amt
        S["gold"]["lots"].append(dict(date=d, usd=amt, price=round(g, 2), oz=round(oz, 5)))
        S["trades"].append(dict(date=d, ticker="GOLD", side="GOLDKAUF", n=round(oz, 5), price=round(g, 2), amount=amt, reason="Realisierter Gewinn ≥ 1.000"))
        acts.append(f"GOLD kaufen für {amt:,.0f} USD")
    # 5) Review (Di + Fr): Stopps nachziehen, Trendbruch, Dip, Käufe -> Orders zur nächsten Eröffnung
    if review:
        spy, sL = _px(C, t, BENCH), float(I["smaL"].at[t, BENCH])
        risk_on = bool(spy > sL)
        selling = {o["ticker"] for o in S["pending"] if o["side"] == "SELL"}
        for s, p in S["positions"].items():
            c = _px(C, t, s)
            if c != c: continue
            p["hi"] = max(p["hi"], c); p["atr"] = float(I["atr"].at[t, s])
            m = CFG["trail_on"] if risk_on else CFG["trail_off"]
            if p["hi"] >= p["entry"] * (1 + CFG["win_level"]): m = min(m, CFG["trail_win"])
            ns = round(p["hi"] - m * p["atr"], 2)
            if ns > p["stop"] and s not in selling:
                acts.append(f"Stopp {s} anheben: {p['stop']:.2f} → {ns:.2f}"); p["stop"] = ns
            if c < I["smaL"].at[t, s] * CFG["trend_exit"] and s not in selling:
                S["pending"].append(dict(side="SELL", ticker=s, reason=f"Trendbruch (< {CFG['sma_long']}-Tage-Linie −3 %)", signal=d)); selling.add(s)
                acts.append(f"VERKAUFEN {s} zur Eröffnung (Trendbruch)")
        # Dip-Modul
        D = CFG["dip"]; vix = _px(C, t, VIX) if VIX in C.columns else np.nan
        dip_sell_pending = any(o["side"] == "DIP_SELL" for o in S["pending"])
        if S["dip"] and not dip_sell_pending:
            held = (t - pd.Timestamp(S["dip"]["entry_date"])).days
            if (risk_on and S.get("green_n", 0) + 1 >= D.get("confirm_green", 1)) or held > D["max_days"] * 365 / 252:
                S["pending"].append(dict(side="DIP_SELL", ticker=S["dip"]["ticker"], reason="Marktfilter grün: Übergabe an Momentum" if risk_on else "Dip: maximale Haltedauer", signal=d))
                acts.append(f"VERKAUFEN Dip-Position {S['dip']['ticker']} zur Eröffnung")
                dip_sell_pending = True
        if D["enabled"] and not S["dip"] and vix == vix and vix < D["rearm"]: S["dip_armed"] = True
        # verfügbares Geld = Cash + erwartete Verkaufserlöse
        est = sum(S["positions"][o["ticker"]]["n"] * _px(C, t, o["ticker"]) * (1 - CFG["cost"]) for o in S["pending"] if o["side"] == "SELL" and o["ticker"] in S["positions"])
        if S["dip"] and dip_sell_pending: est += S["dip"]["n"] * _px(C, t, S["dip"]["ticker"]) * (1 - CFG["cost"])
        avail = S["cash"] + est
        keep = [s for s in S["positions"] if s not in selling]
        val = S["cash"] + sum(p["n"] * _px(C, t, s) for s, p in S["positions"].items()) + (S["dip"]["n"] * _px(C, t, S["dip"]["ticker"]) if S["dip"] else 0)
        rk = ranking(t, C, I, stale)
        if risk_on and len(keep) < CFG["max_pos"]:
            planned = list(keep)
            for s in [x for x in rk[:CFG["buy_from_top"]] if x not in planned]:
                free = CFG["max_pos"] - len(planned)
                if free <= 0: break
                if CFG["max_per_sector"] and sum(SECTOR.get(x) == SECTOR.get(s) for x in planned) >= CFG["max_per_sector"]: continue
                slot = min(val / CFG["max_pos"], avail / free)
                px = _px(C, t, s)
                n = math.floor(slot * (1 - CFG["cost"]) / px) if CFG["whole_shares"] else round(slot * (1 - CFG["cost"]) / px, 4)
                if n <= 0 or slot < val / CFG["max_pos"] * 0.5: continue
                avail -= n * px * (1 + CFG["cost"]); planned.append(s)
                atr = float(I["atr"].at[t, s])
                S["pending"].append(dict(side="BUY", ticker=s, n=n, atr=atr, reason=f"Rang {rk.index(s)+1}", signal=d, ref=round(px, 2)))
                acts.append(f"KAUFEN {n} × {s} zur Eröffnung (Schluss {px:.2f}), Stopp danach ~{stop_levels(px, atr):.2f}")
        S["green_n"] = S.get("green_n", 0) + 1 if risk_on else 0
        vpk = float(C[VIX].loc[:t].tail(10).max()) if VIX in C.columns else np.nan
        dip_sig = vix >= D["vix"] if D.get("mode") == "level" else (vpk >= D["vix"] and vix <= vpk * (1 - D.get("turn_drop", 0.25)))
        if D["enabled"] and S["dip_armed"] and not S["dip"] and vix == vix and dip_sig and not (D.get("only_red", True) and risk_on):
            amt = min(D["alloc"] * val, avail)
            if amt > 0.05 * val:
                S["pending"].append(dict(side="DIP_BUY", ticker=D["vehicle"], amount=round(amt, 2), reason=(f"Dip-Buy: VIX {vix:.1f} ≥ {D['vix']:.0f}" if D.get("mode") == "level" else f"Dip-Buy: VIX-Spitze {vpk:.1f} → {vix:.1f} (−{1 - vix / vpk:.0%})"), signal=d))
                S["dip_armed"] = False
                acts.append(f"DIP-KAUF {D['vehicle']} für ~{amt:,.0f} USD zur Eröffnung (VIX {vix:.1f})")
        S["regime"] = dict(date=d, risk_on=risk_on, spy=round(spy, 2), sma=round(sL, 2), vix=round(vix, 2) if vix == vix else None)
        S["watchlist"] = rk[:CFG["watch_n"]]
        S["actions"] = [dict(date=d, text=a) for a in acts] or [dict(date=d, text="Keine Aktion nötig" + ("" if risk_on else " – Marktfilter ROT: keine Neukäufe"))]
        S["last_review"] = d
    elif acts:
        S["actions"] = [dict(date=d, text=a) for a in acts] + S.get("actions", [])
    stock_val = sum(p["n"] * _px(C, t, s) for s, p in S["positions"].items() if _px(C, t, s) == _px(C, t, s))
    dip_val = S["dip"]["n"] * _px(C, t, S["dip"]["ticker"]) if S["dip"] else 0.0
    S["history"].append(dict(date=d, stocks=round(stock_val + dip_val, 2), cash=round(S["cash"], 2), gold=round(S["gold"]["oz"] * g, 2) if g == g else 0.0))
    S["last_run"] = d

def run(S, O, H, L, C, stale, until=None):
    I = indicators(O, H, L, C)
    if S.pop("_fresh", False):
        days = [t for t in C.index if t >= pd.Timestamp(S["start_date"])]
    else:
        days = [t for t in C.index if t > pd.Timestamp(S["last_run"])]
    if until is not None: days = [t for t in days if t <= pd.Timestamp(until)]
    for t in days: step(S, t, O, H, L, C, I, stale)
    return I

# ---------- Ausgabe für die Website ----------
def export(S, O, H, L, C, I, stale, path=OUT, hist_every=1):
    t = C.index[-1]; fx = float(C.at[t, FX]); g = float(C.at[t, GOLD])
    def prev(s): x = C[s].dropna(); return float(x.iloc[-2]) if len(x) > 1 else np.nan
    pos = []
    for s, p in sorted(S["positions"].items()):
        px = _px(C, t, s); v = p["n"] * px
        pos.append(dict(ticker=s, n=p["n"], entry=p["entry"], entry_date=p["entry_date"], price=round(px, 2), value=round(v, 2),
                        pnl=round(v - p["cost"], 2), pnl_pct=round(v / p["cost"] - 1, 4), stop=p["stop"], stop_dist=round(p["stop"] / px - 1, 4),
                        day=round(px / prev(s) - 1, 4), sector=SECTOR.get(s, "")))
    dip = None
    if S["dip"]:
        p = S["dip"]; px = _px(C, t, p["ticker"]); v = p["n"] * px
        dip = dict(ticker=p["ticker"], n=p["n"], entry=p["entry"], entry_date=p["entry_date"], price=round(px, 2), value=round(v, 2),
                   pnl=round(v - p["cost"], 2), pnl_pct=round(v / p["cost"] - 1, 4), stop=p["stop"], stop_dist=round(p["stop"] / px - 1, 4))
    stock_val = sum(x["value"] for x in pos) + (dip["value"] if dip else 0)
    gold_val = S["gold"]["oz"] * g
    rk = ranking(t, C, I, stale)
    wl = [dict(rank=i + 1, ticker=s, price=round(_px(C, t, s), 2), mom12=round(float(I["mom12"].at[t, s]), 4),
               mom6=round(float(I["mom6"].at[t, s]), 4), vol=round(float(I["vol"].at[t, s]), 4), sector=SECTOR.get(s, ""),
               score=round(float(I["score"].at[t, s]), 3), held=s in S["positions"]) for i, s in enumerate(rk[:CFG["watch_n"]])]
    spy = _px(C, t, BENCH); sL = float(I["smaL"].at[t, BENCH]); vix = _px(C, t, VIX) if VIX in C.columns else None
    nxt = pd.bdate_range(t + pd.Timedelta(days=1), periods=1)[0].strftime("%Y-%m-%d")
    pend = [dict(o, exec_date=nxt) for o in S["pending"]]
    D = dict(asof=t.strftime("%Y-%m-%d"), generated=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
             start_date=S["start_date"], start_capital=CFG["start_capital"], eurusd=round(fx, 4),
             regime=dict(risk_on=spy > sL, spy=round(spy, 2), sma=round(sL, 2), sma_len=CFG["sma_long"], dist=round(spy / sL - 1, 4),
                         spy_ath_dist=round(spy / float(C[BENCH].max()) - 1, 4), vix=round(vix, 2) if vix == vix else None),
             stocks=dict(positions=pos, dip=dip, value=round(stock_val, 2), cash=round(S["cash"], 2), total=round(stock_val + S["cash"], 2),
                         bucket=round(S["bucket"], 2), gold_step=CFG["gold_step"], slots_free=CFG["max_pos"] - len(pos)),
             gold=dict(oz=round(S["gold"]["oz"], 5), grams=round(S["gold"]["oz"] * 31.1035, 2), price=round(g, 2), value=round(gold_val, 2),
                       invested=round(S["gold"]["invested"], 2), lots=S["gold"]["lots"][::-1]),
             pending=pend, trades=S["trades"][::-1][:80], actions=S.get("actions", []), last_review=S.get("last_review"),
             watchlist=wl, history=S["history"][::hist_every] + ([S["history"][-1]] if hist_every > 1 else []),
             config=CFG, stale=stale, simulation=False, dip_armed=S.get("dip_armed", True))
    D["total"] = round(D["stocks"]["total"] + gold_val, 2)
    json.dump(D, open(path, "w"), indent=1, default=float)
    return D

def main():
    a = sys.argv[1:] or ["run"]
    if a[0] == "init":
        start = a[a.index("--start") + 1] if "--start" in a else None
        O, H, L, C, stale = load_market()
        S = new_state(start or C.index[-1].strftime("%Y-%m-%d")); S["_fresh"] = True
    else:
        S = json.load(open(STATE)); O, H, L, C, stale = load_market()
    # Datenprüfung: lieber abbrechen (Workflow schlägt fehl -> Fehler-Mail) als mit lückenhaften Kursen handeln
    if BENCH not in C.columns or GOLD not in C.columns or len(stale) > 0.1 * len(UNIVERSE) \
            or any(s_ in stale for s_ in S.get("positions", {})):
        raise SystemExit(f"DATENFEHLER: {len(stale)} Werte ohne aktuellen Kurs {stale[:15]} – Lauf abgebrochen, nichts geändert.")
    prev_run = S.get("last_run")
    if a[0] == "fill":
        s, px = a[1], float(a[2]); p = S["positions"][s]
        n = float(a[3]) if len(a) > 3 else p["n"]
        S["cash"] += p["cost"]; p["n"] = n; p["entry"] = px; p["hi"] = max(px, p["hi"]); p["cost"] = round(n * px * (1 + CFG["cost"]), 2); S["cash"] -= p["cost"]
        p["stop"] = stop_levels(px, p.get("atr", 0))
        for tr in reversed(S["trades"]):
            if tr["ticker"] == s and tr["side"] == "KAUF": tr.update(price=px, n=n, amount=p["cost"], stop=p["stop"]); break
        I = indicators(O, H, L, C)
    else:
        I = run(S, O, H, L, C, stale)
    json.dump(S, open(STATE, "w"), indent=1, default=float)
    D = export(S, O, H, L, C, I, stale)
    D["new_day"] = a[0] == "init" or S.get("last_run") != prev_run
    D["today_trades"] = [t for t in S["trades"] if t["date"] == D["asof"]]
    json.dump(D, open(OUT, "w"), indent=1, default=float)
    r = D["regime"]
    print(f"Stand {D['asof']} | Marktfilter {'GRÜN' if r['risk_on'] else 'ROT'} (SPY {r['spy']} vs SMA{CFG['sma_long']} {r['sma']}) | VIX {r['vix']}")
    print(f"Aktien {D['stocks']['value']:,.0f} + Cash {D['stocks']['cash']:,.0f} | Gold {D['gold']['oz']} oz = {D['gold']['value']:,.0f} | Gesamt {D['total']:,.0f} USD")
    for x in D["actions"]: print(" →", x["date"], x["text"])
    for o in D["pending"]: print(" ⏵ Order zur Eröffnung", o["exec_date"], o["side"], o["ticker"], o.get("n", o.get("amount")))
    if stale: print("Ohne aktuelle Kurse (ignoriert):", stale)

if __name__ == "__main__":
    main()
