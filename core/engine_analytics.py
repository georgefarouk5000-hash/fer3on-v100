from core.ai_memory import load_memory_records


def analyze_engines():
    rows = load_memory_records()
    if not rows:
        return {}

    engines = {
        "DAILY": {"wins": 0, "losses": 0, "profit": 0.0},
        "SMC":   {"wins": 0, "losses": 0, "profit": 0.0},
    }

    for row in rows:
        strat = str(row.get("strategy", "") or "").upper()
        if strat not in engines:
            continue
        result = str(row.get("result", "")).upper()
        try:
            profit = float(row.get("profit", 0) or 0)
        except Exception:
            profit = 0.0

        engines[strat]["profit"] += profit

        if result == "WIN":
            engines[strat]["wins"] += 1
        elif result == "LOSS":
            engines[strat]["losses"] += 1

    result = {}
    for name, data in engines.items():
        trades = data["wins"] + data["losses"]
        if not trades:
            continue
        result[name] = {
            "trades": trades,
            "wins": data["wins"],
            "winrate": round(data["wins"] / trades * 100, 1),
            "profit": round(data["profit"], 2),
        }
    return result
