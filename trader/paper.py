"""Trading fictif (paper) : shortlist de 10 titres et simulation de la journée.

    python trader/paper.py shortlist            # shortlist de la prochaine séance : trader/shortlists/AAAA-MM-JJ.json
    python trader/paper.py simulate             # bilan de toutes les séances finies qui n'en ont pas encore
    python trader/paper.py simulate --date 2026-12-08 --symbols CSCO,V
    python trader/paper.py journal              # bilan cumulé

Lancer depuis C:\\Users\\soufi\\Downloads\\claude. Aucun ordre n'est envoyé nulle part :
tout est calculé à partir des barres 5 minutes de Yahoo (gratuites, non officielles).

Règle de shortlist (mécanique, pas une prédiction) : parmi les titres du scan quotidien,
garder ceux avec une figure haussière (breakout_20d, bull_flag, reclaim_ma20) et un prix
qui permet d'acheter au moins une action avec le budget, puis les 10 plus échangés.

Règle de trade : cassure du range d'ouverture (15 premières minutes), entrée à la clôture
de la première barre 5 min au-dessus du plus haut du range, stop au milieu du range,
objectif à 2R, sortie forcée à 15:55 (heure de New York). Si le stop et l'objectif sont
touchés dans la même barre, on compte le stop (hypothèse prudente). Frais non comptés.
"""
import argparse
import datetime as dt
import json
import math
import os
import subprocess
import sys
import urllib.request

# Les skills : le dossier skills/ à côté de trader/ (dépôt GitHub, cloud), sinon ~/.claude/skills (PC)
_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS = os.path.join(_REPO, "skills") if os.path.isdir(os.path.join(_REPO, "skills")) else \
    os.path.join(os.path.expanduser("~"), ".claude", "skills")
ENTRY = os.path.join(SKILLS, "trader-entry", "entry.py")
EXIT = os.path.join(SKILLS, "trader-exit", "exit.py")
BULLISH = {"breakout_20d", "bull_flag", "reclaim_ma20"}
JOURNAL = "trader/state/paper_journal.json"
SHORTLIST = "trader/shortlist.json"
SHORTLISTS = "trader/shortlists"  # une shortlist par séance : AAAA-MM-JJ.json
# Jours fériés NYSE de la période de test (nyse.com)
HOLIDAYS = {"2026-12-25", "2027-01-01", "2027-01-18", "2027-02-15"}


def load(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save(path, data):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)


def ny_now():
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo("America/New_York")).replace(tzinfo=None)
    except Exception:  # pas de base tzdata : UTC-5 suffit de novembre à mars
        return dt.datetime.utcnow() - dt.timedelta(hours=5)


def ny_today():
    return ny_now().date().isoformat()


def is_session(d):
    return d.weekday() < 5 and d.isoformat() not in HOLIDAYS


def next_session():
    """La prochaine séance pas encore ouverte : aujourd'hui avant 9:30 New York, sinon la suivante."""
    now = ny_now()
    d = now.date()
    if is_session(d) and now.time() < dt.time(9, 30):
        return d.isoformat()
    d += dt.timedelta(days=1)
    while not is_session(d):
        d += dt.timedelta(days=1)
    return d.isoformat()


def session_over(date):
    now = ny_now()
    return date < now.date().isoformat() or (date == now.date().isoformat() and now.time() >= dt.time(16, 5))


def config():
    c = load("trader/config.json")
    if not c:
        sys.exit("trader/config.json introuvable : lancer depuis C:\\Users\\soufi\\Downloads\\claude")
    return c


def cmd_shortlist(a):
    c = config()
    w = load("trader/watchlist.json")
    if not w or w.get("mode") != "daily":
        sys.exit("Pas de scan quotidien dans trader/watchlist.json : lancer d'abord scan.py daily.")
    cash = c["budget"] * (1 - c.get("cash_buffer_pct", 10) / 100)
    picks = []
    for h in w["hits"]:  # déjà triés du plus échangé au moins échangé
        s = set(h.get("setups", []))
        if not s & BULLISH or h["price"] > cash:
            continue
        picks.append({"symbol": h["symbol"], "setups": sorted(s), "price": h["price"], "rsi": h.get("rsi")})
        if len(picks) == a.n:
            break
    out = {"date": next_session(), "made_at_ny": ny_now().strftime("%Y-%m-%d %H:%M"), "as_of": w.get("as_of"), "rule": "figure haussière, prix <= %.0f $, les plus échangés" % cash,
           "symbols": picks}
    save(SHORTLIST, out)
    save(os.path.join(SHORTLISTS, out["date"] + ".json"), out)
    print("Shortlist pour la séance du %s (cours %s), règle : %s" % (out["date"], out["as_of"], out["rule"]))
    for i, p in enumerate(picks, 1):
        print("  %2d. %-6s %9.2f $  RSI %5s  %s" % (i, p["symbol"], p["price"], p["rsi"], ", ".join(p["setups"])))
    print("Écrit %s et %s/%s.json (%d titres)." % (SHORTLIST, SHORTLISTS, out["date"], len(picks)))


def run_json(args):
    r = subprocess.run([sys.executable] + args, capture_output=True, text=True, encoding="utf-8")
    try:
        return json.loads(r.stdout)
    except json.JSONDecodeError:
        return {"error": (r.stdout + r.stderr).strip().splitlines()[-1:] or ["sans sortie"]}


def bars_5m(symbol):
    url = "https://query2.finance.yahoo.com/v8/finance/chart/%s?range=1mo&interval=5m" % symbol  # 1 mois : un jour manqué se rattrape
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        j = json.load(resp)
    res = j["chart"]["result"][0]
    off = res["meta"].get("gmtoffset", -18000)
    q = res["indicators"]["quote"][0]
    out = []
    for i, t in enumerate(res.get("timestamp") or []):
        o, h, l, cl = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
        if None in (o, h, l, cl):
            continue
        local = dt.datetime.utcfromtimestamp(t + off)
        if local.minute % 5 or local.second:
            continue
        out.append({"date": local.date().isoformat(), "start": local.strftime("%H:%M"), "o": o, "h": h, "l": l, "c": cl})
    return out


def simulate_one(sym, date, c):
    e = run_json([ENTRY, "check", sym, "--now", date + " 15:30", "--json"])
    if e.get("status") != "triggered":
        return {"symbol": sym, "date": date, "result": "pas de signal",
                "detail": e.get("reason") or " ".join(e.get("error", [])) or e.get("status")}
    t, rng = e["trigger"], e["opening_range"]
    p = run_json([EXIT, "plan", "--symbol", sym, "--entry", str(t["price"]), "--or-high", str(rng["high"]),
                  "--or-low", str(rng["low"]), "--date", date, "--time", t["time"], "--entry-bar", str(t["bar_index"]),
                  "--now", "%s %s" % (date, t["close_time"]), "--json"])
    if "stop" not in p:
        return {"symbol": sym, "date": date, "result": "plan refusé", "detail": p.get("error") or p}
    entry, stop, target, risk = p["entry"], p["stop"], p["target"], p["risk_per_share"]
    if p.get("reward_risk", 0) < c.get("min_reward_risk", 1):
        return {"symbol": sym, "date": date, "result": "plan refusé", "detail": "gain/risque trop faible"}
    budget = c["budget"]
    shares = min(math.floor(c["max_loss_per_trade_usd"] / risk) if risk > 0 else 0,
                 math.floor(budget * (1 - c.get("cash_buffer_pct", 10) / 100) / entry),
                 math.floor(budget * c.get("max_position_pct", 75) / 100 / entry),
                 math.floor(c.get("max_order_usd", budget) / entry))
    base = {"symbol": sym, "date": date, "entry_time": t["time"], "entry": entry, "stop": stop, "target": target,
            "risk_per_share": risk, "shares": shares}
    if shares < 1:
        return dict(base, result="non jouable", detail="même 1 action dépasse la perte max ou le budget")
    bars = [b for b in bars_5m(sym) if b["date"] == date]
    if not bars:
        return dict(base, result="données manquantes", detail="pas de barres 5 min pour %s" % date)
    after = [b for b in bars if b["start"] > t["bar_start"] and b["start"] <= "15:50"]
    exit_px, why, when = None, None, None
    for b in after:
        if b["l"] <= stop:
            exit_px, why, when = min(b["o"], stop), "stop", b["start"]
            break
        if b["h"] >= target:
            exit_px, why, when = max(b["o"], target), "objectif", b["start"]
            break
    if exit_px is None:
        if not after:
            return dict(base, result="données manquantes", detail="pas de barres après l'entrée")
        last = after[-1]
        exit_px, why, when = last["c"], "sortie 15:55" if last["start"] == "15:50" else "dernière barre dispo", last["start"]
    exit_px = round(exit_px, 2)
    pnl = round(shares * (exit_px - entry), 2)
    return dict(base, result=why, exit=exit_px, exit_bar=when, pnl_usd=pnl, r=round((exit_px - entry) / risk, 2))


FINAL = {"pas de signal", "plan refusé", "non jouable", "objectif", "stop", "sortie 15:55"}


def pending_sessions():
    """Les séances terminées dont la shortlist n'a pas encore de bilan complet."""
    done = {}
    for r in load(JOURNAL, []):
        done.setdefault(r["date"], []).append(r["result"] in FINAL)
    out = []
    for f in sorted(os.listdir(SHORTLISTS)) if os.path.isdir(SHORTLISTS) else []:
        d = f[:-5]
        if f.endswith(".json") and session_over(d) and not (done.get(d) and all(done[d])):
            out.append(d)
    return out


def cmd_simulate(a):
    if a.symbols or a.date:
        return simulate_day(a.date or ny_today(), a.symbols)
    todo = pending_sessions()
    if not todo:
        print("Aucune séance terminée en attente de bilan.")
        return
    for d in todo:
        simulate_day(d, None)
        print()


def simulate_day(date, symbols):
    c = config()
    if symbols:
        syms = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    else:
        sl = load(os.path.join(SHORTLISTS, date + ".json"))
        if not sl:
            sys.exit("Pas de shortlist pour la séance du %s dans %s." % (date, SHORTLISTS))
        syms = [p["symbol"] for p in sl["symbols"]]
    if not session_over(date):
        print("La séance du %s n'est pas finie : bilan après 16:05 heure de New York (22:05 à Paris)." % date)
        return
    journal = load(JOURNAL, [])
    journal = [j for j in journal if not (j["date"] == date and j["symbol"] in syms)]
    rows = []
    for s in syms:
        try:
            rows.append(simulate_one(s, date, c))
        except Exception as ex:  # une erreur réseau ne doit pas bloquer les autres titres
            rows.append({"symbol": s, "date": date, "result": "erreur", "detail": str(ex)})
    journal += rows
    save(JOURNAL, journal)
    print("Simulation du %s (cassure du range d'ouverture, stop milieu du range, objectif 2R, sortie 15:55) :" % date)
    for r in rows:
        if "pnl_usd" in r:
            print("  %-6s entrée %s à %.2f, stop %.2f, objectif %.2f, %d action(s) -> %s à %.2f (%s) : %+.2f $ (%+.2f R)" % (
                r["symbol"], r["entry_time"], r["entry"], r["stop"], r["target"], r["shares"], r["result"],
                r["exit"], r["exit_bar"], r["pnl_usd"], r["r"]))
        else:
            print("  %-6s %s : %s" % (r["symbol"], r["result"], r.get("detail", "")))
    done = [r for r in rows if "pnl_usd" in r]
    if done:
        print("Jour : %d trade(s) simulé(s), total %+.2f $, moyenne %+.2f R." % (
            len(done), sum(r["pnl_usd"] for r in done), sum(r["r"] for r in done) / len(done)))
    print("Écrit %s." % JOURNAL)


def cmd_journal(a):
    j = [r for r in load(JOURNAL, []) if "pnl_usd" in r]
    if not j:
        print("Aucun trade fictif simulé pour l'instant.")
        return
    days = sorted({r["date"] for r in j})
    for d in days:
        day = [r for r in j if r["date"] == d]
        print("  %s : %2d trade(s), %+8.2f $, moyenne %+.2f R" % (
            d, len(day), sum(r["pnl_usd"] for r in day), sum(r["r"] for r in day) / len(day)))
    wins = sum(1 for r in j if r["pnl_usd"] > 0)
    print("Total : %d trades, %d gagnants (%.0f %%), %+.2f $ cumulés, moyenne %+.2f R par trade (frais non comptés)." % (
        len(j), wins, 100.0 * wins / len(j), sum(r["pnl_usd"] for r in j), sum(r["r"] for r in j) / len(j)))
    print("Chaque trade est simulé seul avec le budget entier : les 10 du même jour ne tiendraient pas ensemble dans 575 $.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("shortlist")
    p.add_argument("-n", type=int, default=10)
    p = sub.add_parser("simulate")
    p.add_argument("--date", help="AAAA-MM-JJ : une seule séance (défaut : toutes les séances finies sans bilan)")
    p.add_argument("--symbols", help="liste séparée par des virgules (défaut : la shortlist du jour)")
    sub.add_parser("journal")
    a = ap.parse_args()
    {"shortlist": cmd_shortlist, "simulate": cmd_simulate, "journal": cmd_journal}[a.cmd](a)


if __name__ == "__main__":
    main()
