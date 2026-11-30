"""Read-only dry-run for trade timestamp repairs.

The script deliberately has no apply mode. Data changes require a separate,
reviewed implementation after the dry-run output is approved.
"""
from __future__ import annotations

import argparse
import csv
import json
import subprocess
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from core.mt5_time import UNRESOLVED, server_epoch_to_utc

from core.mt5_compat import MT5_AVAILABLE, mt5
from core.mt5_time import infer_mt5_utc_offset_seconds


ROOT = Path(__file__).resolve().parents[1]
TRADE_FILE = Path("data/history/trades.csv")
MT5_HISTORY_FILE = Path("data/history/mt5_trade_history.csv")
EXECUTION_QUALITY_FILE = Path("data/analytics/execution_quality.csv")
PROTECTED_FIELDS = ("ticket", "profit", "result", "strategy", "lot", "signal")
FINAL_RESULTS = {"WIN", "LOSS", "BREAKEVEN"}
CLOSE_ENTRY_TYPES = {1, 3}


def _read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with (ROOT / path).open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        return list(reader.fieldnames or []), list(reader)


def _parse_csv_text(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(text.lstrip("\ufeff").splitlines()))


def _read_git_csv(ref: str, path: Path) -> list[dict[str, str]]:
    result = subprocess.run(
        ["git", "show", f"{ref}:{path.as_posix()}"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return _parse_csv_text(result.stdout)


def _parse_utc(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _iso_utc(value: datetime | None) -> str:
    return value.isoformat() if value is not None else ""


def _as_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _direct_deal_positions(deals: list[Any]) -> dict[str, dict[str, Any]]:
    grouped: dict[int, dict[str, Any]] = {}
    deal_events = []
    for deal in deals:
        position_id = int(getattr(deal, "position_id", 0) or 0)
        if not position_id:
            continue
        position = grouped.setdefault(position_id, {
            "open_time": None,
            "close_time": None,
            "open_volume": 0.0,
            "close_volume": 0.0,
            "net_profit": 0.0,
            "opening_orders": set(),
        })
        position["net_profit"] += sum(
            float(getattr(deal, field, 0.0) or 0.0)
            for field in ("profit", "commission", "swap", "fee")
        )
        entry = getattr(deal, "entry", None)
        converted_time = server_epoch_to_utc(getattr(deal, "time", None))
        deal_time = None if converted_time == UNRESOLVED else converted_time
        deal_ticket = str(int(getattr(deal, "ticket", 0) or 0))
        deal_events.append({
            "ticket": deal_ticket,
            "position_id": position_id,
            "entry": entry,
            "event_time": deal_time,
        })
        volume = float(getattr(deal, "volume", 0.0) or 0.0)
        if entry == 0:
            position["open_volume"] += volume
            position["opening_orders"].add(
                str(int(getattr(deal, "order", 0) or 0))
            )
            if deal_time is not None and (
                position["open_time"] is None or deal_time < position["open_time"]
            ):
                position["open_time"] = deal_time
        elif entry in CLOSE_ENTRY_TYPES:
            position["close_volume"] += volume
            if deal_time is not None and (
                position["close_time"] is None or deal_time > position["close_time"]
            ):
                position["close_time"] = deal_time

    indexed: dict[str, dict[str, Any]] = {}
    for position_id, position in grouped.items():
        position["is_fully_closed"] = (
            position["open_volume"] > 0
            and position["close_volume"] >= position["open_volume"] - 1e-9
        )
        indexed[str(position_id)] = position
        for order in position["opening_orders"]:
            if order and order != "0":
                indexed.setdefault(order, position)
    for event in deal_events:
        position = grouped.get(event["position_id"])
        if position is None or not event["ticket"] or event["ticket"] == "0":
            continue
        is_final_close = (
            event["entry"] in CLOSE_ENTRY_TYPES
            and position["is_fully_closed"]
            and event["event_time"] is not None
            and event["event_time"] == position["close_time"]
        )
        indexed[f"deal:{event['ticket']}"] = {
            **event,
            "position": position,
            "is_final_close": is_final_close,
        }
    return indexed


def _protected_fields_match(
    current: dict[str, Any],
    baseline: dict[str, Any],
) -> bool:
    return all(
        str(current.get(field, "") or "").strip()
        == str(baseline.get(field, "") or "").strip()
        for field in PROTECTED_FIELDS
    )


def _matches_trade(
    row: dict[str, Any],
    *,
    source_strategy: Any = "",
    source_volume: Any = None,
    source_profit: Any = None,
) -> bool:
    strategy = str(row.get("strategy") or "").strip().upper()
    other_strategy = str(source_strategy or "").strip().upper()
    if other_strategy and strategy and strategy != other_strategy:
        return False

    volume = _as_float(row.get("lot"))
    other_volume = _as_float(source_volume)
    if volume is not None and other_volume is not None:
        if abs(volume - other_volume) > 0.000001:
            return False

    profit = _as_float(row.get("profit"))
    other_profit = _as_float(source_profit)
    if profit is not None and other_profit is not None:
        if abs(profit - other_profit) > 0.05:
            return False
    return True


def _select_timestamp_source(
    row: dict[str, Any],
    *,
    execution_quality: dict[str, dict[str, Any]],
    direct_positions: dict[str, dict[str, Any]],
    baseline: dict[str, Any] | None,
) -> dict[str, Any]:
    ticket = str(row.get("ticket") or "").strip()
    result = str(row.get("result") or "").strip().upper()
    is_final = result in FINAL_RESULTS

    direct_deal = direct_positions.get(f"deal:{ticket}")
    if direct_deal and direct_deal.get("entry") in CLOSE_ENTRY_TYPES:
        position = direct_deal["position"]
        if _matches_trade(
            row,
            source_volume=position.get("open_volume"),
            source_profit=position.get("net_profit"),
        ):
            opened = position.get("open_time")
            closed = (
                direct_deal["event_time"]
                if direct_deal.get("is_final_close")
                else None
            )
            if opened and (not is_final or closed):
                return {
                    "source": "MT5_DEALS",
                    "open_time_utc": _iso_utc(opened),
                    "close_time_utc": _iso_utc(closed),
                    "date": _iso_utc(closed if is_final else opened),
                    "date_source": "MT5_DEALS",
                    "time_offset_seconds": 0,
                    "resolved": True,
                }

    direct = direct_positions.get(ticket)
    if direct and _matches_trade(
        row,
        source_volume=direct.get("open_volume"),
        source_profit=direct.get("net_profit"),
    ):
        opened = direct.get("open_time")
        closed = direct.get("close_time") if direct.get("is_fully_closed") else None
        if opened and (not is_final or closed):
            return {
                "source": "MT5_DEALS",
                "open_time_utc": _iso_utc(opened),
                "close_time_utc": _iso_utc(closed),
                "date": _iso_utc(closed if is_final else opened),
                "date_source": "MT5_DEALS",
                "time_offset_seconds": 0,
                "resolved": True,
            }

    fill = execution_quality.get(ticket)
    fill_time = _parse_utc(fill.get("filled_time")) if fill else None
    if not is_final and fill_time:
        return {
            "source": "EXEC_QUALITY_FILL",
            "open_time_utc": _iso_utc(fill_time),
            "close_time_utc": "",
            "date": _iso_utc(fill_time),
            "date_source": "EXEC_QUALITY_FILL",
            "time_offset_seconds": 0,
            "resolved": True,
        }

    if baseline and _protected_fields_match(row, baseline):
        baseline_time = _parse_utc(baseline.get("date"))
        if (
            is_final
            and baseline_time
            and str(baseline.get("exec_grade") or "").upper() == "SYNC"
        ):
            return {
                "source": "GIT_BASELINE_CANDIDATE",
                "open_time_utc": "",
                "close_time_utc": "",
                "candidate_date_utc": _iso_utc(baseline_time),
                "date": str(row.get("date") or ""),
                "date_source": "UNRESOLVED",
                "time_offset_seconds": "",
                "resolved": False,
            }

    return {
        "source": "UNRESOLVED",
        "open_time_utc": "",
        "close_time_utc": "",
        "date": str(row.get("date") or ""),
        "date_source": "UNRESOLVED",
        "time_offset_seconds": "",
        "resolved": False,
    }


def build_repair_plan(
    rows: list[dict[str, Any]],
    *,
    mt5_history_rows: list[dict[str, Any]],
    execution_rows: list[dict[str, Any]],
    direct_positions: dict[str, dict[str, Any]],
    baseline_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    history_by_ticket = {
        str(row.get("ticket") or "").strip(): row for row in mt5_history_rows
    }
    execution_by_ticket = {
        str(row.get("ticket") or "").strip(): row for row in execution_rows
    }
    baseline_by_ticket = {
        str(row.get("ticket") or "").strip(): row for row in baseline_rows
    }
    plans = []
    for row in rows:
        ticket = str(row.get("ticket") or "").strip()
        candidate = _select_timestamp_source(
            row,
            execution_quality=execution_by_ticket,
            direct_positions=direct_positions,
            baseline=baseline_by_ticket.get(ticket),
        )
        plan = {"ticket": ticket, **candidate}
        history_candidate = history_by_ticket.get(ticket)
        plan["matching_mt5_history_candidate"] = bool(
            history_candidate
            and _matches_trade(
                row,
                source_strategy=history_candidate.get("strategy"),
                source_volume=history_candidate.get("volume"),
                source_profit=(
                    history_candidate.get("position_net_profit")
                    or history_candidate.get("net_profit")
                ),
            )
        )
        plan["would_change"] = any(
            str(row.get(field) or "") != str(candidate.get(field) or "")
            for field in (
                "date",
                "open_time_utc",
                "close_time_utc",
                "date_source",
                "time_offset_seconds",
            )
        )
        plan["would_change_date_value"] = (
            str(row.get("date") or "") != str(candidate.get("date") or "")
        )
        plan["protected_fields_match"] = (
            _protected_fields_match(row, baseline_by_ticket[ticket])
            if ticket in baseline_by_ticket else False
        )
        plans.append(plan)
    return plans


def _scope_plans_to_account(
    rows: list[dict[str, Any]],
    plans: list[dict[str, Any]],
    *,
    current_account_id: str,
    baseline_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    baseline_by_ticket = {
        str(row.get("ticket") or "").strip(): row for row in baseline_rows
    }
    verified_sources = {"MT5_DEALS", "EXEC_QUALITY_FILL"}
    for row, plan in zip(rows, plans):
        row_account = str(row.get("account_id") or "").strip()
        if not row_account:
            status = "UNKNOWN"
        elif row_account == current_account_id:
            status = "MATCH"
        else:
            status = "MISMATCH"
        plan["account_status"] = status

        if status == "UNKNOWN" and plan["source"] in verified_sources:
            source = plan["source"] + "_ACCOUNT_UNKNOWN"
            plan["candidate_open_time_utc"] = plan.get("open_time_utc", "")
            plan["candidate_close_time_utc"] = plan.get("close_time_utc", "")
            plan.update({
                "source": source,
                "open_time_utc": "",
                "close_time_utc": "",
                "date": str(row.get("date") or ""),
                "date_source": "UNRESOLVED",
                "time_offset_seconds": "",
                "resolved": False,
            })
        elif status == "MISMATCH" and plan["source"] in verified_sources:
            fallback = _select_timestamp_source(
                row,
                execution_quality={},
                direct_positions={},
                baseline=baseline_by_ticket.get(plan["ticket"]),
            )
            plan.update(fallback)
            if fallback["source"] == "UNRESOLVED":
                plan["source"] = "UNRESOLVED_ACCOUNT_MISMATCH"

        plan["would_change"] = any(
            str(row.get(field) or "") != str(plan.get(field) or "")
            for field in (
                "date",
                "open_time_utc",
                "close_time_utc",
                "date_source",
                "time_offset_seconds",
            )
        )
        plan["would_change_date_value"] = (
            str(row.get("date") or "") != str(plan.get("date") or "")
        )
    return plans


def _fetch_mt5_history() -> tuple[list[Any], dict[str, Any], str]:
    if not MT5_AVAILABLE or mt5 is None or getattr(mt5, "is_stub", False):
        raise RuntimeError("MT5_UNAVAILABLE: refusing to substitute an empty history")

    started = bool(mt5.initialize())
    if not started:
        raise RuntimeError("MT5_INITIALIZE_FAILED")
    try:
        account = mt5.account_info()
        if account is None or not getattr(account, "login", None):
            raise RuntimeError("MT5_ACCOUNT_ID_UNAVAILABLE")
        current_account_id = str(account.login)
        end = datetime.now(timezone.utc) + timedelta(minutes=5)
        start = end - timedelta(days=3650)
        deals = mt5.history_deals_get(start, end)
        if deals is None:
            raise RuntimeError("MT5_HISTORY_QUERY_FAILED")
        tick = mt5.symbol_info_tick("XAUUSD")
        tick_offset = infer_mt5_utc_offset_seconds(
            tick,
            utc_now=datetime.now(timezone.utc),
        )
        return list(deals), {
            "start_utc": start.isoformat(),
            "end_utc": end.isoformat(),
            "tick_offset_seconds": tick_offset,
            "tick_time_epoch": getattr(tick, "time", None) if tick else None,
            "source": "MT5.history_deals_get",
            "read_only": True,
        }, current_account_id
    finally:
        mt5.shutdown()


def _compare_history_with_deals(
    deals: list[Any],
    history_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    direct_closes = {
        str(int(getattr(deal, "ticket", 0) or 0)): deal
        for deal in deals
        if getattr(deal, "entry", None) in CLOSE_ENTRY_TYPES
        and int(getattr(deal, "ticket", 0) or 0)
    }
    difference_counts: Counter[int] = Counter()
    samples: dict[str, dict[str, Any]] = {}
    matched_direct_times = []
    matched = 0
    for row in history_rows:
        ticket = str(row.get("ticket") or "").strip()
        deal = direct_closes.get(ticket)
        stored_time = _parse_utc(row.get("close_time"))
        if deal is None or stored_time is None:
            continue
        direct_time = datetime.fromtimestamp(
            float(getattr(deal, "time", 0) or 0),
            timezone.utc,
        )
        difference = int((stored_time - direct_time).total_seconds())
        difference_counts[difference] += 1
        matched += 1
        matched_direct_times.append(direct_time)
        key = str(difference)
        samples.setdefault(key, {
            "ticket": ticket,
            "stored_close_time": str(row.get("close_time") or ""),
            "direct_deal_time_utc": direct_time.isoformat(),
            "stored_minus_direct_seconds": difference,
        })
    return {
        "matched_close_deals": matched,
        "direct_time_range_utc": (
            {
                "first": min(matched_direct_times).isoformat(),
                "last": max(matched_direct_times).isoformat(),
            }
            if matched_direct_times else None
        ),
        "matched_before_comparison_cutoff": sum(
            direct_time < datetime(2026, 10, 29, tzinfo=timezone.utc)
            for direct_time in matched_direct_times
        ),
        "stored_minus_direct_seconds_counts": {
            str(seconds): count
            for seconds, count in sorted(difference_counts.items())
        },
        "examples_by_difference_seconds": samples,
    }


def _example_rows(
    rows: list[dict[str, Any]],
    plans: list[dict[str, Any]],
    history_rows: list[dict[str, Any]],
    baseline_rows: list[dict[str, Any]],
    history_comparison: dict[str, Any],
) -> dict[str, Any]:
    by_ticket = {str(row.get("ticket") or ""): row for row in rows}
    by_plan = {plan["ticket"]: plan for plan in plans}
    cutoff = datetime(2026, 10, 29, tzinfo=timezone.utc)
    before = []
    after = []
    for row in baseline_rows:
        stamp = _parse_utc(row.get("date"))
        ticket = str(row.get("ticket") or "")
        current = by_ticket.get(ticket, {})
        plan = by_plan.get(ticket, {})
        if (
            stamp
            and stamp < cutoff
            and plan.get("source") == "GIT_BASELINE_CANDIDATE"
        ):
            before.append({
                "ticket": ticket,
                "git_baseline_candidate_date": str(row.get("date") or ""),
                "current_date": str(current.get("date") or ""),
                "candidate_source": plan.get("source"),
                "direct_mt5_validation": "unavailable",
            })
            if len(before) == 1:
                break
    comparison_samples = history_comparison.get(
        "examples_by_difference_seconds", {}
    )
    post_transition = comparison_samples.get("-7200")
    if not post_transition:
        post_transition = next(
            (
                sample
                for sample in comparison_samples.values()
                if (
                    _parse_utc(sample.get("direct_deal_time_utc"))
                    and _parse_utc(sample.get("direct_deal_time_utc")) >= cutoff
                )
            ),
            None,
        )
    if post_transition:
        after.append(post_transition)
    elif history_rows:
        row = next(
            (
                item for item in history_rows
                if (_parse_utc(item.get("close_time")) or datetime.min.replace(
                    tzinfo=timezone.utc
                )) >= cutoff
            ),
            None,
        )
        if row:
            after.append({
                "ticket": str(row.get("ticket") or ""),
                "stored_close_time": str(row.get("close_time") or ""),
                "direct_mt5_validation": "unavailable",
            })
    return {
        "comparison_cutoff_utc": cutoff.isoformat(),
        "cutoff_is_used_to_infer_offset": False,
        "cutoff_is_verified_broker_dst_boundary": False,
        "before_reference": before[0] if before else None,
        "after_reference": after[0] if after else None,
        "warning": (
            "The direct MT5 history has no sample before the daylight-saving "
            "comparison cutoff. The before example is legacy Git evidence only; "
            "the broker transition boundary is not independently verified, and "
            "neither example is used to infer a historical offset."
        ),
    }


def _format_report(
    rows: list[dict[str, Any]],
    plans: list[dict[str, Any]],
    history_rows: list[dict[str, Any]],
    baseline_rows: list[dict[str, Any]],
    history_comparison: dict[str, Any],
    prior_git_baseline_days: dict[str, int],
    mt5_info: dict[str, Any],
    git_ref: str,
) -> dict[str, Any]:
    source_counts = Counter(plan["source"] for plan in plans)
    protected = Counter(
        "match" if plan["protected_fields_match"] else "not_verified"
        for plan in plans
    )
    unresolved = [plan["ticket"] for plan in plans if not plan["resolved"]]
    stale = 0
    now = datetime.now(timezone.utc)
    for plan in plans:
        stamp = _parse_utc(
            plan.get("close_time_utc")
            or plan.get("open_time_utc")
            or plan.get("candidate_date_utc")
            or plan.get("candidate_close_time_utc")
            or plan.get("candidate_open_time_utc")
        )
        if stamp and (now - stamp) > timedelta(days=30):
            stale += 1

    current_dates = Counter(
        str(row.get("date") or "")[:10] for row in rows if row.get("date")
    )
    git_baseline_days = Counter(
        str(plan.get("candidate_date_utc") or "")[:10]
        for plan in plans
        if (
            plan["source"] == "GIT_BASELINE_CANDIDATE"
            and plan.get("candidate_date_utc")
        )
    )
    verified_sources = {"MT5_DEALS", "EXEC_QUALITY_FILL"}
    return {
        "mode": "DRY_RUN_READ_ONLY",
        "git_baseline": git_ref,
        "files_written": [],
        "weekly_report_source_rule": (
            "Any weekly performance report must be derived from "
            "data/history/mt5_trade_history.csv; this dry-run is not a weekly "
            "performance report."
        ),
        "mt5": mt5_info,
        "counts": {
            "trade_rows": len(rows),
            "timestamp_verified": sum(
                plan["source"] in verified_sources for plan in plans
            ),
            "git_baseline_candidates_not_applied": source_counts.get(
                "GIT_BASELINE_CANDIDATE", 0
            ),
            "unresolved_rows_without_any_timestamp_guess": source_counts.get(
                "UNRESOLVED", 0
            ) + source_counts.get(
                "UNRESOLVED_ACCOUNT_MISMATCH", 0
            ),
            "rows_with_metadata_changes": sum(
                plan["would_change"] for plan in plans
            ),
            "verified_date_values_to_replace": sum(
                plan["source"] in verified_sources
                and plan["would_change_date_value"]
                for plan in plans
            ),
            "baseline_date_values_waiting_for_review": sum(
                plan["source"] == "GIT_BASELINE_CANDIDATE"
                for plan in plans
            ),
            "date_values_that_would_be_replaced": sum(
                plan["would_change_date_value"] for plan in plans
            ),
            "rows_to_mark_unresolved_without_guessing": source_counts.get(
                "UNRESOLVED", 0
            ),
            "source_counts": dict(sorted(source_counts.items())),
            "git_baseline_candidates_after_account_filter_by_day": dict(
                sorted(git_baseline_days.items())
            ),
            "previous_83_git_baseline_candidates_by_day": dict(
                sorted(prior_git_baseline_days.items())
            ),
            "account_alignment_counts": dict(sorted(Counter(
                plan["account_status"] for plan in plans
            ).items())),
            "matching_mt5_history_candidates": sum(
                plan["matching_mt5_history_candidate"] for plan in plans
            ),
            "protected_fields": dict(sorted(protected.items())),
            "older_than_30_days_review_warning": stale,
        },
        "unresolved_tickets": unresolved,
        "current_date_buckets": dict(sorted(current_dates.items())),
        "offset_policy": {
            "historical_deals": (
                "MT5 deal.time is interpreted as Unix epoch seconds and converted "
                "with datetime.fromtimestamp(..., UTC); applied offset is 0."
            ),
            "legacy_writer_behavior": (
                "Committed sync_mt5_history inferred a live-tick offset and passed "
                "it to mt5_timestamp_to_utc, which subtracts that offset from the "
                "deal epoch. A +7200-second inferred value therefore explains a "
                "-7200-second stored-time difference."
            ),
            "mixed_offset_interpretation": (
                "The direct matched deals are also reported with their time range "
                "and count before the comparison cutoff; do not attribute mixed "
                "values to DST unless that time range brackets a verified broker "
                "transition."
            ),
            "stored_mt5_history": (
                "open_time/close_time must contain an explicit UTC offset; parsed "
                "from the timestamp string, never inferred from one live offset."
            ),
            "live_tick": {
                "source": "XAUUSD symbol_info_tick.time compared to current UTC epoch",
                "inferred_offset_seconds": mt5_info.get("tick_offset_seconds"),
                "use_for_historical_rows": False,
            },
            "thirty_day_rule": (
                "Age is a review warning only; it does not choose a timestamp source."
            ),
        },
        "mt5_history_comparison": history_comparison,
        "dst_examples": _example_rows(
            rows, plans, history_rows, baseline_rows, history_comparison
        ),
        "protected_fields": list(PROTECTED_FIELDS),
    }


def run_dry_run(git_ref: str) -> dict[str, Any]:
    _, rows = _read_csv(TRADE_FILE)
    _, history_rows = _read_csv(MT5_HISTORY_FILE)
    _, execution_rows = _read_csv(EXECUTION_QUALITY_FILE)
    baseline_rows = _read_git_csv(git_ref, TRADE_FILE)
    deals, mt5_info, current_account_id = _fetch_mt5_history()
    direct_positions = _direct_deal_positions(deals)
    mt5_info["deals_returned"] = len(deals)
    mt5_info["positions_returned"] = len({
        int(getattr(deal, "position_id", 0) or 0)
        for deal in deals
        if int(getattr(deal, "position_id", 0) or 0)
    })
    plans = build_repair_plan(
        rows,
        mt5_history_rows=history_rows,
        execution_rows=execution_rows,
        direct_positions=direct_positions,
        baseline_rows=baseline_rows,
    )
    prior_git_baseline_days = Counter(
        str(plan.get("candidate_date_utc") or "")[:10]
        for plan in plans
        if (
            plan["source"] == "GIT_BASELINE_CANDIDATE"
            and plan.get("candidate_date_utc")
        )
    )
    plans = _scope_plans_to_account(
        rows,
        plans,
        current_account_id=current_account_id,
        baseline_rows=baseline_rows,
    )
    mt5_info["trade_rows_matching_current_account"] = sum(
        str(row.get("account_id") or "").strip() == current_account_id
        for row in rows
    )
    mt5_info["trade_rows_with_unknown_account"] = sum(
        not str(row.get("account_id") or "").strip() for row in rows
    )
    mt5_info["trade_rows_tagged_to_other_accounts"] = sum(
        bool(str(row.get("account_id") or "").strip())
        and str(row.get("account_id") or "").strip() != current_account_id
        for row in rows
    )
    mt5_info["local_mt5_history_has_account_id_column"] = any(
        "account_id" in row for row in history_rows
    )
    history_comparison = _compare_history_with_deals(deals, history_rows)
    return _format_report(
        rows,
        plans,
        history_rows,
        baseline_rows,
        history_comparison,
        prior_git_baseline_days,
        mt5_info,
        git_ref,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--git-ref",
        default="HEAD",
        help="Committed snapshot used only as a read-only timestamp candidate.",
    )
    args = parser.parse_args()
    report = run_dry_run(args.git_ref)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
