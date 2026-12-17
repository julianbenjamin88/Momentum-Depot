#!/usr/bin/env python3
"""Tägliche Depot-Mail aus live.json.

Erzeugt report.html (Mail-Body) und report.md (Fallback als GitHub-Issue-Kommentar).
Versand per SMTP, wenn die Umgebungsvariablen MAIL_SERVER, MAIL_USERNAME, MAIL_PASSWORD, MAIL_TO gesetzt sind
(in GitHub: Settings → Secrets and variables → Actions). Ohne diese Variablen wird nur geschrieben, nicht versendet.
"""
import json, os, sys, smtplib, ssl, html
from email.message import EmailMessage

HERE = os.path.dirname(os.path.abspath(__file__))
D = json.load(open(os.path.join(HERE, "live.json")))
PAGE = os.environ.get("PAGE_URL", "")

def usd(x): return f"{x:,.0f} $".replace(",", ".")
def usd2(x): return f"{x:,.2f} $".replace(",", "X").replace(".", ",").replace("X", ".")
def pct(x): return f"{x * 100:+.1f} %".replace(".", ",")
def de(d): y, m, t = d.split("-"); return f"{t}.{m}.{y}"
E = html.escape

if not D.get("new_day", True) and "--force" not in sys.argv:
    print("Kein neuer Handelstag (Feiertag/Wochenende) – keine Mail.")
    open(os.path.join(HERE, "report_subject.txt"), "w").write("")
    sys.exit(0)

r, st, g = D["regime"], D["stocks"], D["gold"]
pend = D.get("pending", [])
today = D.get("today_trades", [])
held = {p["ticker"]: p["n"] for p in st["positions"]}
if st.get("dip"): held[st["dip"]["ticker"]] = st["dip"]["n"]
for o in pend:
    if "SELL" in o["side"] and not o.get("n"): o["n"] = held.get(o["ticker"])
side_de = {"SELL": "VERKAUFEN", "BUY": "KAUFEN", "DIP_BUY": "DIP-KAUF (SPY)", "DIP_SELL": "DIP-VERKAUF (SPY)"}

def order_txt(o):
    q = f"{o['n']} Stk" if o.get("n") else (usd(o["amount"]) if o.get("amount") else "alle")
    return f"{side_de.get(o['side'], o['side'])} {o['ticker']} – {q} – Market-Order zur US-Eröffnung {de(o['exec_date'])} (15:30 MEZ) · {o.get('reason', '')}"

# ---------- Betreff ----------
if pend:
    subj = f"▶ Depot {de(D['asof'])}: {len(pend)} Order(s) zur Eröffnung – " + ", ".join(f"{o['side']} {o['ticker']}" for o in pend)
else:
    subj = f"Depot {de(D['asof'])}: keine Aktion · Gesamt {usd(D['total'])}"

# ---------- Text/Markdown ----------
md = [f"## {subj}", "",
      f"**Gesamt {usd(D['total'])}** (≈ {D['total'] / D['eurusd']:,.0f} €) · Aktiendepot {usd(st['total'])} · Gold {g['oz']} oz = {usd(g['value'])}".replace(",", "."),
      f"Marktfilter **{'GRÜN' if r['risk_on'] else 'ROT'}** – SPY {r['spy']} vs SMA{r['sma_len']} {r['sma']} ({pct(r['dist'])}) · VIX {r['vix']}", ""]
md += ["### Orders zur nächsten Eröffnung"] + ([f"- {order_txt(o)}" for o in pend] or ["- keine"]) + [""]
if today:
    md += ["### Heute ausgeführt"] + [f"- {t['side']} {t['ticker']} {t['n']} Stk @ {t['price']}" + (f" · {pct(t['pnl_pct'])}" if t.get('pnl_pct') is not None else "") for t in today] + [""]
md += ["### Positionen"]
md += [f"- {p['ticker']}: {p['n']} Stk · {p['price']} · {pct(p['pnl_pct'])} · Stopp {p['stop']} ({pct(p['stop_dist'])})" for p in st["positions"]] or ["- keine"]
if st.get("dip"):
    p = st["dip"]; md.append(f"- DIP {p['ticker']}: {p['n']} Stk · {pct(p['pnl_pct'])} · Stopp {p['stop']}")
md += ["", f"Cash {usd(st['cash'])} · Gold-Topf {usd(st['bucket'])} / {usd(st['gold_step'])} · freie Plätze {st['slots_free']}"]
md += ["", "### Hinweise"] + [f"- {de(a['date'])}: {a['text']}" for a in D.get("actions", [])[:5]]
if D.get("stale"): md.append(f"- ohne aktuellen Kurs (ignoriert): {', '.join(D['stale'])}")
if PAGE: md += ["", f"Website: {PAGE}"]
md_txt = "\n".join(md)

# ---------- HTML ----------
C = dict(bg="#1a0f1f", card="#261729", ink="#f3e9f1", mute="#b9a6bf", rose="#ff8fa3", up="#7fe0b0", gold="#e8c26a", line="#3a2840")
def row(cells, head=False):
    tag = "th" if head else "td"
    return "<tr>" + "".join(f'<{tag} style="padding:6px 10px;border-bottom:1px solid {C["line"]};text-align:{"left" if i == 0 else "right"};'
                            f'{"color:" + C["mute"] + ";font-weight:500;font-size:12px" if head else "color:" + C["ink"]}">{c}</{tag}>' for i, c in enumerate(cells)) + "</tr>"
def col(x): return C["up"] if x >= 0 else C["rose"]

h = [f'<div style="background:{C["bg"]};color:{C["ink"]};font-family:Inter,Segoe UI,Arial,sans-serif;padding:24px;max-width:680px;margin:auto">',
     f'<div style="color:{C["mute"]};font-size:12px;letter-spacing:.08em;text-transform:uppercase">Momentum-Depot · Stand {de(D["asof"])}</div>',
     f'<div style="font-size:34px;font-weight:700;margin:6px 0">{usd(D["total"])}</div>',
     f'<div style="color:{C["mute"]}">≈ {D["total"] / D["eurusd"]:,.0f} € · Aktiendepot {usd(st["total"])} · Gold {g["oz"]} oz = {usd(g["value"])}</div>'.replace(",", "."),
     f'<div style="margin:16px 0;padding:12px 14px;border-radius:10px;background:{C["card"]}">Marktfilter '
     f'<b style="color:{C["up"] if r["risk_on"] else C["rose"]}">{"GRÜN – Käufe erlaubt" if r["risk_on"] else "ROT – keine Neukäufe"}</b><br>'
     f'<span style="color:{C["mute"]};font-size:13px">SPY {r["spy"]} vs SMA{r["sma_len"]} {r["sma"]} ({pct(r["dist"])}) · VIX {r["vix"]}</span></div>']
h.append(f'<h3 style="margin:20px 0 8px">Orders zur nächsten Eröffnung</h3>')
if pend:
    for o in pend:
        h.append(f'<div style="padding:10px 14px;margin:6px 0;border-left:4px solid {C["rose"] if "SELL" in o["side"] else C["up"]};background:{C["card"]};border-radius:6px">'
                 f'<b>{E(side_de.get(o["side"], o["side"]))} {E(o["ticker"])}</b> – {E(str(o["n"]) + " Stk" if o.get("n") else (usd(o["amount"]) if o.get("amount") else "alle"))}<br>'
                 f'<span style="color:{C["mute"]};font-size:13px">Market-Order zur US-Eröffnung {de(o["exec_date"])} (15:30 MEZ) · {E(o.get("reason", ""))}</span></div>')
else:
    h.append(f'<div style="color:{C["mute"]}">Keine – heute ist nichts zu tun.</div>')
if today:
    h.append('<h3 style="margin:20px 0 8px">Heute ausgeführt (Eröffnung)</h3><table style="width:100%;border-collapse:collapse;font-size:14px">')
    h.append(row(["Titel", "Seite", "Stk", "Kurs", "Ergebnis"], True))
    for t in today:
        h.append(row([E(t["ticker"]), E(t["side"]), t["n"], usd2(t["price"]),
                      f'<span style="color:{col(t["pnl_pct"])}">{pct(t["pnl_pct"])}</span>' if t.get("pnl_pct") is not None else "–"]))
    h.append("</table>")
h.append(f'<h3 style="margin:20px 0 8px">Aktiendepot ({len(st["positions"])}/10)</h3><table style="width:100%;border-collapse:collapse;font-size:14px">')
h.append(row(["Titel", "Stk", "Kurs", "Ergebnis", "Stopp", "Abstand"], True))
for p in st["positions"]:
    h.append(row([f'<b>{E(p["ticker"])}</b>', p["n"], usd2(p["price"]), f'<span style="color:{col(p["pnl_pct"])}">{pct(p["pnl_pct"])}</span>',
                  usd2(p["stop"]), pct(p["stop_dist"])]))
if st.get("dip"):
    p = st["dip"]
    h.append(row([f'<b>DIP {E(p["ticker"])}</b>', p["n"], usd2(p["price"]), f'<span style="color:{col(p["pnl_pct"])}">{pct(p["pnl_pct"])}</span>',
                  usd2(p["stop"]), pct(p["stop_dist"])]))
if not st["positions"] and not st.get("dip"):
    h.append(f'<tr><td colspan="6" style="padding:8px 10px;color:{C["mute"]}">keine Positionen</td></tr>')
h.append("</table>")
h.append(f'<div style="color:{C["mute"]};font-size:13px;margin-top:8px">Cash {usd(st["cash"])} · freie Plätze {st["slots_free"]} · '
         f'Gold-Topf {usd(st["bucket"])} von {usd(st["gold_step"])}</div>')
h.append('<h3 style="margin:20px 0 8px">Hinweise</h3><ul style="margin:0;padding-left:18px;font-size:14px">')
h += [f'<li>{de(a["date"])}: {E(a["text"])}</li>' for a in D.get("actions", [])[:5]]
if D.get("stale"): h.append(f'<li>ohne aktuellen Kurs (ignoriert): {E(", ".join(D["stale"]))}</li>')
h.append("</ul>")
if PAGE: h.append(f'<p style="margin-top:20px"><a style="color:{C["rose"]}" href="{E(PAGE)}">Zur Depot-Website</a></p>')
h.append(f'<p style="color:{C["mute"]};font-size:11px;margin-top:24px">Automatisch erzeugt {E(D["generated"])}. Regelbasierte Signale, keine Anlageberatung.</p></div>')
html_txt = "\n".join(h)

open(os.path.join(HERE, "report.html"), "w").write(html_txt)
open(os.path.join(HERE, "report.md"), "w").write(md_txt)
open(os.path.join(HERE, "report_subject.txt"), "w").write(subj)
print(subj)

# ---------- Versand ----------
need = ["MAIL_SERVER", "MAIL_USERNAME", "MAIL_PASSWORD", "MAIL_TO"]
if all(os.environ.get(k) for k in need) and "--no-send" not in sys.argv:
    m = EmailMessage()
    m["Subject"] = subj
    m["From"] = os.environ.get("MAIL_FROM") or os.environ["MAIL_USERNAME"]
    m["To"] = os.environ["MAIL_TO"]
    m.set_content(md_txt)
    m.add_alternative(f"<html><body style='margin:0;background:{C['bg']}'>{html_txt}</body></html>", subtype="html")
    port = int(os.environ.get("MAIL_PORT", "465"))
    ctx = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(os.environ["MAIL_SERVER"], port, context=ctx, timeout=60) as s:
            s.login(os.environ["MAIL_USERNAME"], os.environ["MAIL_PASSWORD"]); s.send_message(m)
    else:
        with smtplib.SMTP(os.environ["MAIL_SERVER"], port, timeout=60) as s:
            s.starttls(context=ctx); s.login(os.environ["MAIL_USERNAME"], os.environ["MAIL_PASSWORD"]); s.send_message(m)
    print("Mail versendet.")
else:
    print("SMTP nicht konfiguriert – nur report.html/report.md geschrieben.")
