"""Research-only replay of two price-event hypotheses on historical XAUUSD M15.

This module is isolated from live trading code. It reads OHLCV candles only and
never connects to MT5, changes configuration, or sends orders.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import pandas as pd


DEFAULT_DATA = (
    Path("data")
    / "market_data"
    / "XAUUSD_all_timeframes_2004-2026"
    / "XAU_15m_data.csv"
)
DEFAULT_OUTPUT = Path("data") / "backtests" / "price_event_hypotheses.json"
HYPOTHESES = ("COMPRESSION_BREAKOUT", "FAILED_BREAKOUT_RECLAIM")
SPLITS = {
    "discovery_2004_2017": (2004, 2017),
    "validation_2018_2021": (2018, 2021),
    "holdout_2022_2025": (2022, 2025),
}
COST_STRESS_PRICE_UNITS = (0.0, 0.3, 0.6, 1.0)
CSV_COLUMNS = ("Date", "Open", "High", "Low", "Close", "Volume")


@dataclass(frozen=True)
class Candidate:
    hypothesis: str
    signal_index: int
    entry_index: int
    direction: int
    signal_time: pd.Timestamp
    entry_time: pd.Timestamp
    entry_price: float
    stop_price: float
    risk_distance: float
    target_price: float
    atr_at_signal: float


@dataclass(frozen=True)
class Trade:
    hypothesis: str
    signal_time: str
    entry_time: str
    exit_time: str
    direction: int
    entry_price: float
    stop_price: float
    target_price: float
    exit_price: float
    exit_reason: str
    risk_distance: float
    gross_r: float
    cost_r: float
    net_r_by_cost: dict[str, float]
    signal_year: int
    source_hour: int
    source_weekday: str


def load_candles(path: Path) -> pd.DataFrame:
    frame = pd.read_csv(
        path,
        sep=";",
        usecols=list(CSV_COLUMNS),
        dtype={
            "Open": "float64",
            "High": "float64",
            "Low": "float64",
            "Close": "float64",
            "Volume": "float64",
        },
    )
    frame["Date"] = pd.to_datetime(
        frame["Date"], format="%Y.%m.%d %H:%M", errors="raise"
    )
    if frame.empty:
        raise ValueError(f"No candles found in {path}")
    if frame["Date"].duplicated().any() or not frame["Date"].is_monotonic_increasing:
        raise ValueError("Candle timestamps must be unique and increasing")
    invalid = (
        (frame["High"] < frame[["Open", "Close", "Low"]].max(axis=1))
        | (frame["Low"] > frame[["Open", "Close", "High"]].min(axis=1))
        | (frame[["Open", "High", "Low", "Close"]].isna().any(axis=1))
        | (frame["Volume"] < 0)
    )
    if invalid.any():
        raise ValueError(f"Invalid OHLCV rows found: {int(invalid.sum())}")
    return frame.reset_index(drop=True)


def generate_candidates(frame: pd.DataFrame) -> tuple[list[Candidate], dict[str, int]]:
    """Generate closed-bar signals; every feature uses only data available then."""
    high = frame["High"]
    low = frame["Low"]
    close = frame["Close"]
    open_price = frame["Open"]
    previous_close = close.shift(1)
    true_range = pd.concat(
        [
            high - low,
            (high - previous_close).abs(),
            (low - previous_close).abs(),
        ],
        axis=1,
    ).max(axis=1)

    channel_high = high.rolling(20, min_periods=20).max().shift(1)
    channel_low = low.rolling(20, min_periods=20).min().shift(1)
    atr8_before = true_range.rolling(8, min_periods=8).mean().shift(1)
    atr40_before = true_range.rolling(40, min_periods=40).mean().shift(1)
    atr20_signal = true_range.rolling(20, min_periods=20).mean()
    compressed = (atr8_before / atr40_before) <= 0.75

    breakout_up = compressed & (close > channel_high)
    breakout_down = compressed & (close < channel_low)
    failed_up = (high > channel_high) & (close <= channel_high)
    failed_down = (low < channel_low) & (close >= channel_low)
    both_failed = failed_up & failed_down
    counts = {
        "compression_breakout_candidates": int(
            breakout_up.fillna(False).sum() + breakout_down.fillna(False).sum()
        ),
        "failed_breakout_candidates_before_ambiguous_filter": int(
            failed_up.fillna(False).sum() + failed_down.fillna(False).sum()
        ),
        "dual_sided_failed_breakouts_excluded": int(both_failed.fillna(False).sum()),
    }

    candidates: list[Candidate] = []
    for hypothesis, long_mask, short_mask in (
        ("COMPRESSION_BREAKOUT", breakout_up, breakout_down),
        ("FAILED_BREAKOUT_RECLAIM", failed_down & ~both_failed, failed_up & ~both_failed),
    ):
        for signal_index in range(len(frame) - 1):
            is_long = bool(long_mask.iloc[signal_index])
            is_short = bool(short_mask.iloc[signal_index])
            if is_long == is_short:
                continue
            entry_index = signal_index + 1
            direction = 1 if is_long else -1
            atr = float(atr20_signal.iloc[signal_index])
            if pd.isna(atr) or atr <= 0:
                continue
            buffer = 0.1 * atr
            entry = float(open_price.iloc[entry_index])
            stop = (
                float(low.iloc[signal_index] - buffer)
                if direction > 0
                else float(high.iloc[signal_index] + buffer)
            )
            risk = direction * (entry - stop)
            if risk <= 0:
                continue
            target = entry + direction * 1.5 * risk
            candidates.append(
                Candidate(
                    hypothesis=hypothesis,
                    signal_index=signal_index,
                    entry_index=entry_index,
                    direction=direction,
                    signal_time=frame["Date"].iloc[signal_index],
                    entry_time=frame["Date"].iloc[entry_index],
                    entry_price=entry,
                    stop_price=stop,
                    risk_distance=risk,
                    target_price=target,
                    atr_at_signal=atr,
                )
            )
    candidates.sort(key=lambda item: (item.hypothesis, item.entry_index))
    return candidates, counts


def _simulate_candidate(
    candidate: Candidate,
    frame: pd.DataFrame,
    max_hold_bars: int,
) -> tuple[int, float, str]:
    last_index = min(len(frame) - 1, candidate.entry_index + max_hold_bars - 1)
    for index in range(candidate.entry_index, last_index + 1):
        candle = frame.iloc[index]
        open_value = float(candle["Open"])
        if candidate.direction > 0:
            if open_value <= candidate.stop_price:
                return index, open_value, "STOP_GAP"
            stop_hit = float(candle["Low"]) <= candidate.stop_price
            target_hit = float(candle["High"]) >= candidate.target_price
        else:
            if open_value >= candidate.stop_price:
                return index, open_value, "STOP_GAP"
            stop_hit = float(candle["High"]) >= candidate.stop_price
            target_hit = float(candle["Low"]) <= candidate.target_price
        if stop_hit:
            return index, candidate.stop_price, "STOP" if not target_hit else "AMBIGUOUS_STOP_FIRST"
        if target_hit:
            return index, candidate.target_price, "TARGET"
    return last_index, float(frame["Close"].iloc[last_index]), "TIME_EXIT"


def replay(
    frame: pd.DataFrame,
    candidates: Iterable[Candidate],
    max_hold_bars: int = 32,
) -> tuple[dict[str, list[Trade]], dict[str, int]]:
    if max_hold_bars < 1:
        raise ValueError("max_hold_bars must be positive")
    ledgers: dict[str, list[Trade]] = {name: [] for name in HYPOTHESES}
    rejected_overlap = {name: 0 for name in HYPOTHESES}
    ordered = sorted(candidates, key=lambda item: (item.hypothesis, item.entry_index))
    next_available_index = {name: -1 for name in HYPOTHESES}

    for candidate in ordered:
        name = candidate.hypothesis
        if candidate.entry_index <= next_available_index[name]:
            rejected_overlap[name] += 1
            continue
        exit_index, exit_price, exit_reason = _simulate_candidate(
            candidate, frame, max_hold_bars
        )
        gross_r = (
            candidate.direction * (exit_price - candidate.entry_price)
            / candidate.risk_distance
        )
        cost_map = {
            f"{cost:.2f}": cost / candidate.risk_distance
            for cost in COST_STRESS_PRICE_UNITS
        }
        net_r = {
            key: gross_r - value for key, value in cost_map.items()
        }
        entry_time = candidate.entry_time
        ledgers[name].append(
            Trade(
                hypothesis=name,
                signal_time=candidate.signal_time.isoformat(),
                entry_time=entry_time.isoformat(),
                exit_time=frame["Date"].iloc[exit_index].isoformat(),
                direction=candidate.direction,
                entry_price=candidate.entry_price,
                stop_price=candidate.stop_price,
                target_price=candidate.target_price,
                exit_price=exit_price,
                exit_reason=exit_reason,
                risk_distance=candidate.risk_distance,
                gross_r=gross_r,
                cost_r=cost_map["0.60"],
                net_r_by_cost=net_r,
                signal_year=entry_time.year,
                source_hour=entry_time.hour,
                source_weekday=entry_time.day_name(),
            )
        )
        next_available_index[name] = exit_index
    return ledgers, rejected_overlap


def _metrics(values: list[float]) -> dict[str, Any]:
    if not values:
        return {
            "trades": 0,
            "wins": 0,
            "losses": 0,
            "win_rate": None,
            "total_r": 0.0,
            "expectancy_r": None,
            "profit_factor": None,
            "max_drawdown_at_0_25pct_risk": 0.0,
            "account_ruined_at_0_25pct_risk": False,
            "ruined_trade_index": None,
            "max_consecutive_losses": 0,
        }
    wins = [value for value in values if value > 0]
    losses = [value for value in values if value < 0]
    positive = sum(wins)
    negative = abs(sum(losses))
    equity = peak = 1.0
    max_drawdown = 0.0
    loss_streak = max_loss_streak = 0
    account_ruined = False
    ruined_trade_index = None
    for index, value in enumerate(values, start=1):
        if not account_ruined:
            equity = max(0.0, equity * (1 + 0.0025 * value))
            if equity == 0:
                account_ruined = True
                ruined_trade_index = index
        peak = max(peak, equity)
        max_drawdown = max(max_drawdown, (peak - equity) / peak if peak else 0.0)
        if value < 0:
            loss_streak += 1
            max_loss_streak = max(max_loss_streak, loss_streak)
        elif value > 0:
            loss_streak = 0
    return {
        "trades": len(values),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": len(wins) / len(values),
        "total_r": sum(values),
        "expectancy_r": sum(values) / len(values),
        "profit_factor": positive / negative if negative else None,
        "max_drawdown_at_0_25pct_risk": max_drawdown,
        "account_ruined_at_0_25pct_risk": account_ruined,
        "ruined_trade_index": ruined_trade_index,
        "max_consecutive_losses": max_loss_streak,
    }


def _time_group_metrics(
    trades: list[Trade], cost_key: str = "0.60", min_trades: int = 30
) -> dict[str, list[dict[str, Any]]]:
    output: dict[str, list[dict[str, Any]]] = {}
    for key in ("source_hour", "source_weekday"):
        groups: dict[Any, list[Trade]] = {}
        for trade in trades:
            groups.setdefault(getattr(trade, key), []).append(trade)
        rows = []
        for group, items in groups.items():
            net = [item.net_r_by_cost[cost_key] for item in items]
            row = {"group": group, **_metrics(net)}
            row["meets_min_sample"] = len(items) >= min_trades
            rows.append(row)
        rows.sort(key=lambda row: row["expectancy_r"] or float("-inf"), reverse=True)
        output[key] = rows
    return output


def build_report(
    path: Path,
    frame: pd.DataFrame,
    candidates: list[Candidate],
    ledgers: dict[str, list[Trade]],
    candidate_counts: dict[str, int],
    overlap_rejections: dict[str, int],
    max_hold_bars: int,
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "schema": "fer3on.price_event_hypothesis_replay.v1",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_file": path.name,
        "source_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "source_rows": len(frame),
        "source_first_timestamp": frame["Date"].iloc[0].isoformat(),
        "source_last_timestamp": frame["Date"].iloc[-1].isoformat(),
        "source_timezone": "UNVERIFIED; timestamps kept as provided",
        "splits": {
            "discovery_2004_2017": "entries dated 2004 through 2017",
            "validation_2018_2021": "entries dated 2018 through 2021",
            "holdout_2022_2025": "entries dated 2022 through 2025",
            "partial_2026": "reported separately; only through source end date",
        },
        "rules": {
            "timeframe": "M15",
            "channel_length_bars": 20,
            "compression_rule": "mean_true_range_8 / mean_true_range_40 <= 0.75 using prior bars",
            "breakout_rule": "closed candle beyond prior 20-bar high/low after compression",
            "failed_breakout_rule": "wick beyond prior 20-bar channel and close back inside",
            "entry": "next candle open",
            "stop": "signal candle extreme plus/minus 0.1 * signal ATR20",
            "target": "fixed 1.5R",
            "time_exit": f"close after at most {max_hold_bars} entry-and-forward bars",
            "ambiguous_stop_and_target": "stop first",
            "position_policy": "one position per hypothesis; overlapping entries skipped until exit bar completes",
            "sizing_for_drawdown_only": "fixed 0.25% of current equity per 1R",
            "cost_stress_price_units_round_trip": list(COST_STRESS_PRICE_UNITS),
        },
        "assumptions_and_limitations": [
            "The original timestamp timezone is undocumented; hour and weekday labels are source-time labels, not confirmed UTC or session labels.",
            "Round-trip cost values are hypothetical price-unit stress tests, not measured broker spreads, commissions, swaps, or slippage.",
            "No news, bid/ask path, partial fills, margin, or account-level portfolio interactions are modeled.",
            "Candlestick paths within a bar are unknown; if stop and target both touch, stop is assumed first.",
            "Rules were frozen before calculating results, but this research exercise is not a preregistered study and the dataset may have informed hypothesis choice.",
            "Historical results do not guarantee future returns and do not authorize deployment.",
        ],
        "candidate_counts": candidate_counts,
        "results": {},
    }
    for hypothesis in HYPOTHESES:
        trades = ledgers[hypothesis]
        by_year: dict[str, list[Trade]] = {}
        for trade in trades:
            by_year.setdefault(str(trade.signal_year), []).append(trade)
        costs: dict[str, Any] = {}
        for cost_key in (f"{value:.2f}" for value in COST_STRESS_PRICE_UNITS):
            values = [trade.net_r_by_cost[cost_key] for trade in trades]
            split_metrics = {}
            for split_name, (start, end) in SPLITS.items():
                split_values = [
                    trade.net_r_by_cost[cost_key]
                    for trade in trades
                    if start <= trade.signal_year <= end
                ]
                split_metrics[split_name] = _metrics(split_values)
            partial_2026 = [
                trade.net_r_by_cost[cost_key]
                for trade in trades
                if trade.signal_year == 2026
            ]
            annual = {
                year: _metrics([t.net_r_by_cost[cost_key] for t in items])
                for year, items in sorted(by_year.items())
            }
            costs[cost_key] = {
                "all_available": _metrics(values),
                "splits": split_metrics,
                "partial_2026": _metrics(partial_2026),
                "by_year": annual,
            }
        holdout = [
            trade for trade in trades if 2022 <= trade.signal_year <= 2025
        ]
        holdout_time_by_year = {
            str(year): _time_group_metrics(
                [trade for trade in holdout if trade.signal_year == year]
            )
            for year in range(2022, 2026)
        }
        gross_values = [trade.gross_r for trade in trades]
        report["results"][hypothesis] = {
            "generated_candidates": candidate_counts.get(
                "compression_breakout_candidates"
                if hypothesis == "COMPRESSION_BREAKOUT"
                else "failed_breakout_candidates_before_ambiguous_filter",
                0,
            ),
            "trades_executed": len(trades),
            "overlap_candidates_skipped": overlap_rejections[hypothesis],
            "gross_all_available": _metrics(gross_values),
            "cost_scenarios": costs,
            "holdout_2022_2025_source_time_breakdown_at_0_60_cost": _time_group_metrics(
                holdout
            ),
            "holdout_source_time_breakdown_by_year_at_0_60_cost": holdout_time_by_year,
        }
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--max-hold-bars", type=int, default=32)
    args = parser.parse_args()

    frame = load_candles(args.data)
    candidates, candidate_counts = generate_candidates(frame)
    ledgers, overlap_rejections = replay(
        frame, candidates, max_hold_bars=args.max_hold_bars
    )
    report = build_report(
        args.data,
        frame,
        candidates,
        ledgers,
        candidate_counts,
        overlap_rejections,
        args.max_hold_bars,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(f"Saved research-only report: {args.output}")
    print(f"Rows: {len(frame)} | candidates: {candidate_counts}")
    for name in HYPOTHESES:
        results = report["results"][name]["cost_scenarios"]
        print(f"\n{name}")
        for cost, values in results.items():
            holdout = values["splits"]["holdout_2022_2025"]
            print(
                f"  round-trip cost {cost}: trades={holdout['trades']} "
                f"total_R={holdout['total_r']:.3f} "
                f"expectancy_R={holdout['expectancy_r']} "
                f"PF={holdout['profit_factor']}"
            )


if __name__ == "__main__":
    main()
