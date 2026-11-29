"""Blocked-signal log with hypothetical outcomes.

No rule in this module blocks or limits a trade. When a filter that still exists (for example the
Donchian D1 ADX-rising gate) blocks a signal, log_filter_block() records entry/SL/TP, and
resolve_blocks() later adds what would have happened (first touch of SL or TP on M1 bars; SL wins a
same-bar tie), so each filter can be judged with numbers. Pure functions plus small file logs.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

CONTRACT_OZ_PER_LOT = 100.0
DIR = "data/analytics/unified_risk"
BLOCK_LOG = f"{DIR}/blocks.jsonl"
RESOLVED_LOG = f"{DIR}/blocks_resolved.jsonl"


def _day(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%d")

def _read(path: str) -> List[Dict[str, Any]]:
    try:
        with open(path, encoding="utf-8") as fh:
            return [json.loads(x) for x in fh if x.strip()]
    except Exception:
        return []


def _append(path: str, rec: Dict[str, Any]) -> None:
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, default=str) + "\n")
    except Exception:
        pass


def log_filter_block(*, filter_name: str, strategy: str, direction: str, entry: float, sl: float,
                     tp: float, now: Optional[float] = None, symbol: str = "XAUUSD",
                     block_log: Optional[str] = None, **extra) -> None:
    """Record a signal blocked by any other filter so its hypothetical result can be resolved later."""
    now = float(now if now is not None else datetime.now(timezone.utc).timestamp())
    _append(block_log or BLOCK_LOG, {"ts": now, "day": _day(now), "strategy": str(strategy).upper(),
            "direction": str(direction).upper(), "symbol": symbol, "entry": entry, "sl": sl, "tp": tp,
            "volume": 0.01, "reason": filter_name, **extra})


def hypothetical_outcome(block: Dict[str, Any], m1_bars: List[Dict[str, float]]) -> Optional[Dict[str, Any]]:
    """First touch of SL or TP after the block time. SL wins a same-bar tie (conservative)."""
    entry, sl, tp = float(block["entry"]), float(block["sl"]), float(block["tp"])
    buy = block["direction"] == "BUY"
    for b in m1_bars:
        if float(b["time"]) < float(block["ts"]):
            continue
        hit_sl = b["low"] <= sl if buy else b["high"] >= sl
        hit_tp = b["high"] >= tp if buy else b["low"] <= tp
        if hit_sl or hit_tp:
            px = sl if hit_sl else tp
            pnl = ((px - entry) if buy else (entry - px)) * float(block.get("volume", 0.01)) * CONTRACT_OZ_PER_LOT
            risk = abs(entry - sl) * float(block.get("volume", 0.01)) * CONTRACT_OZ_PER_LOT
            return {"outcome": "SL" if hit_sl else "TP", "pnl_usd": round(pnl, 2),
                    "r": round(pnl / risk, 2) if risk > 0 else None, "resolved_at": b["time"]}
    return None


def resolve_blocks(get_m1: Callable[[float], List[Dict[str, float]]], now: Optional[float] = None,
                   block_log: Optional[str] = None, resolved_log: Optional[str] = None,
                   max_age_s: float = 7 * 86400) -> int:
    """Resolve pending blocks. get_m1(start_epoch) returns M1 bars (dicts) from that time on."""
    now = float(now if now is not None else datetime.now(timezone.utc).timestamp())
    blocks = _read(block_log or BLOCK_LOG)
    done = {(r.get("ts"), r.get("reason"), r.get("strategy")) for r in _read(resolved_log or RESOLVED_LOG)}
    n = 0
    for b in blocks:
        key = (b.get("ts"), b.get("reason"), b.get("strategy"))
        if key in done or now - float(b["ts"]) > max_age_s:
            continue
        try:
            res = hypothetical_outcome(b, get_m1(float(b["ts"])))
        except Exception:
            res = None
        if res:
            _append(resolved_log or RESOLVED_LOG, {**b, **res})
            n += 1
    return n
