import os
import sys
import time
import threading
import math
import traceback
from dataclasses import replace
from datetime import datetime, timezone
from typing import Optional

from core.env_utils import load_project_env

load_project_env(__file__)

from core.main_helpers import (
    build_market_snapshot_hash as _build_market_snapshot_hash,
    derive_signal as _derive_signal_helper,
    get_rate_close as _get_rate_close_helper,
    rates_to_candles as _rates_to_candles_helper,
    smc_strength_from_details as _smc_strength_from_details_helper,
)

sys.path.insert(0, os.path.dirname(os.path.abspath(os.getcwd())))

from certification.framework import update_certification_progress
from core.analytics import analyze_trades, write_daily_performance_report
from core.atr_manager import calculate_atr
from core.candle_trigger import check_candle_trigger
from core.confidence_engine import get_confidence_v2
from core.execution_intelligence import execute_intelligence_check
from core.fer3on_decision_authority import (
    build_decision_context,
    decide_trade,
    decision_to_runtime_format,
    format_authority_log,
)

# =============================================================================
# PHASE 2 — Unified Decision Authority for the primary entry path
# =============================================================================
try:
    from core.phase2_unified_authority import get_unified_authority
    _PHASE2_AUTHORITY_AVAILABLE = True
except Exception as _phase2_import_err:
    _PHASE2_AUTHORITY_AVAILABLE = False
    print(f"[PHASE2] Authority import warning: {_phase2_import_err}")

# =============================================================================
# PHASE 5 — Opportunity Allocator (Gradual Sizing)
# Ranks opportunities EXCELLENT→GOOD→FAIR→WEAK for selective sizing
# =============================================================================
try:
    from core.opportunity_allocator import (
        rank_opportunity,
        apply_sizing,
        effective_risk_adjustment,
    )
    _PHASE5_ALLOCATOR_AVAILABLE = True
except Exception as _phase5_import_err:
    _PHASE5_ALLOCATOR_AVAILABLE = False
    print(f"[PHASE5] Opportunity allocator import warning: {_phase5_import_err}")
from core.market_regime import detect_market_regime
from core.market_structure import get_market_structure
from core.closed_rate_snapshot import closed_rates_asof
from core.mt5_time import (
    classify_market_status,
    describe_mt5_tick,
    infer_mt5_utc_offset_seconds,
    mt5_timestamp_to_utc,
)
from core.decision_ledger import log_decision
from core.professional_swing_structure import (
    analyze_swing_structure,
    build_swing_structure_report,
    evaluate_entry_readiness,
    select_structural_targets,
)
from core.mt5_compat import (
    MT5_AVAILABLE, connect_mt5, mt5, mt5_connection_alive, reconnect_mt5,
)
from core.mt5_history_sync import sync_mt5_history
from analytics.csv_truth_bridge import sync_csv_to_truth_layer
from analytics.execution_quality import calculate_execution_quality_score, calculate_regime_fit_score
from core.quality_score import evaluate_quality_gate
from core.risk_manager import calculate_smart_lot, evaluate_position_limits, get_loss_limits_status, compute_realized_risk_percent
from core.news_filter import is_news_active
from core.session_intelligence import (
    compute_session_intelligence_score,
    detect_session_phase,
    get_session,
    get_session_confidence,
)
from core.settings import (
    BROKER_STOP_LEVEL_FALLBACK, CHECK_INTERVAL, DAILY_MAGIC, DAILY_RUNTIME_ENABLED, IMPULSE_RETEST_MAGIC,
    IMPULSE_RETEST_RUNTIME_ENABLED, FER3ON_PLUS2_MAGIC, FER3ON_PLUS2_RUNTIME_ENABLED, SMC_MAGIC, SYMBOL, TESTING_MODE_LOT_CAPS, MAX_DAILY_TRADES,
    TSM_MAGIC, TSM_RUNTIME_ENABLED,
    SMC_RUNTIME_ENABLED,
    BASE_ACCOUNT_BALANCE, MAX_LOT, TRADE_COOLDOWN, ASIA_TRADING_ENABLED,
    OFF_HOURS_MAX_TRADES,
    MAX_SAME_DIRECTION_POSITIONS,
    FER3ON_PLUS4_RUNTIME_ENABLED,
    PHASE5_OPPORTUNITY_ALLOCATOR_LIVE_ENABLED,
    RISK_PER_TRADE_PERCENT, MIN_EFFECTIVE_RISK_PERCENT, MAX_RISK_TOTAL,
    MIN_RR_RATIO,
    BREAKEVEN_BUFFER_ATR, MULTI_TP_PROFILE,
    SHADOW_ONLY_RUNTIME, SHADOW_RUN_MAX_CYCLES,
    HISTORY_DIR,
    BUILD_ID,
    PROACTIVE_OPPORTUNITY_SCAN_ENABLED,
    PROACTIVE_OPPORTUNITY_SCAN_INTERVAL,
    TP_ATR_CAP_MULT, TP_SL_MULT,
    get_tp_cap_multiplier, get_tp_sl_multiplier,
    SMC_LIMIT_ORDER_EXPIRY_SECONDS,
)
from core.portfolio_risk_authority import (
    evaluate_risk,
    record_trade_open,
    record_trade_close,
    reconcile_with_live_positions,
    sync_portfolio_equity,
)
from core.startup_check import run_startup_check
from core.test_mode_manager import get_quota_state
from core.trade_executor import (
    cancel_invalidated_smc_pending_orders,
    execute_trade,
    get_filled_volume,
)
from core.pending_order_registry import register_filled_orders
from core.adaptive_sl_tp_engine import calculate_adaptive_sl_tp
from core.position_manager import manage_open_positions
from core.loss_pause_guard import (
    evaluate_loss_pause,
    is_weekly_market_close_blocked,
    register_trade_result as register_loss_pause_result,
    get_status as get_loss_pause_status,
)
from core.watchdog import run_watchdog_cycle
from core.telegram_bot import check_telegram_health, send_telegram_message
from core.trade_identity import magic_from_strategy, strategy_from_magic

# =============================================================================
# 🌑 SHADOW LEARNING ENGINE + 🎯 MULTI-REGIME ANALYZER
# Advanced Learning from Rejected Signals + Context-Aware Strategy Selection
# =============================================================================
try:
    from analytics.shadow_learning_engine import ShadowLearningEngine, should_apply_shadow_learning
    _SHADOW_LEARNING_AVAILABLE = True
except Exception as _shadow_learning_err:
    _SHADOW_LEARNING_AVAILABLE = False
    print(f"[SHADOW LEARNING] Import warning: {_shadow_learning_err}")

try:
    from core.multi_regime_analyzer import MultiDimensionalRegimeAnalyzer
    _MULTI_REGIME_AVAILABLE = True
except Exception as _multi_regime_err:
    _MULTI_REGIME_AVAILABLE = False
    print(f"[MULTI-REGIME] Import warning: {_multi_regime_err}")

try:
    from core.v7_integration import process_missed_opportunities
    _MISSED_OPPORTUNITY_AVAILABLE = True
except Exception as _missed_opp_err:
    _MISSED_OPPORTUNITY_AVAILABLE = False
    print(f"[MISSED-OPPORTUNITY] Import warning: {_missed_opp_err}")

from ml.feature_engine import extract_live_features
from ml.ml_orchestrator import ml_evaluate_trade
from brain.master_brain import get_master_score
from core.liquidity_intelligence import get_liquidity_bias
from core.smc_entry_engine import (
    check_smc_entry_sequence,
    get_smc_retest_limit_price,
    is_smc_limit_entry_passive,
)

# =============================================================================
# SMART COUNTER-TRADING ENGINE
# [FER3ON-FIX-2026-09-02]
# Opportunistic position taking when strong signal bias detected
# =============================================================================
try:
    from core.smart_counter_trading import (
        should_apply_smart_counter_trading,
        get_counter_position,
        log_counter_trade,
        get_counter_trading_summary,
    )
    _SMART_COUNTER_AVAILABLE = True
except Exception as _smart_counter_err:
    _SMART_COUNTER_AVAILABLE = False
    print(f"[SMART-COUNTER] Import warning (non-fatal): {_smart_counter_err}")

# =============================================================================
# PHASE 1B/1E — Signal Snapshot Bridge (Unified for ALL Strategies)
# Converts dict-based signals to SignalSnapshot contracts (non-breaking)
# Supports the active SMC and DAILY strategies.
# =============================================================================
try:
    from core.phase1b_main_bridge import UnifiedStrategyBridge
    _BRIDGE_AVAILABLE = True
except Exception as _bridge_import_err:
    _BRIDGE_AVAILABLE = False
    print(f"[PHASE1E] Bridge import warning: {_bridge_import_err}")

unified_bridge = None

# =============================================================================
# PHASE 3 — Institutional Shadow Architecture
# Sidecar import — safe lazy load. Never blocks runtime if Phase 3 missing.
# =============================================================================
try:
    from core.settings import PHASE3_ENABLED as _PHASE3_ENABLED
    if _PHASE3_ENABLED:
        from core.phase3.phase3_orchestrator import (
            Phase3Input,
            run_phase3_shadow,
            notify_trade_closed as _phase3_notify_trade_closed,
            get_phase3_status as _get_phase3_status,
        )
        _PHASE3_AVAILABLE = True
        print("[PHASE3] Shadow architecture loaded — ADVISORY MODE ONLY")
    else:
        _PHASE3_AVAILABLE = False
        print("[PHASE3] Disabled in settings")
except Exception as _phase3_import_err:
    _PHASE3_AVAILABLE = False
    print(f"[PHASE3] Import skipped (non-fatal): {_phase3_import_err}")

# Track last Phase 3 shadow decision for trade-close correlation
_last_phase3_shadow_decision: str = "UNKNOWN"
_last_phase3_ml_timestamp: float = 0.0

# =============================================================================
# FAIE — Phase-2 spec §5: Shadow-Logging Call Site
# (docs/FAIE/PHASE_2_SPECIFICATION.md §5 — distinct from the "PHASE 3"
# Institutional Shadow Architecture above, which is an unrelated sidecar.)
# Sidecar import — enabled by default, with a per-run environment override.
# Missing FAIE code or a disabled setting never blocks the runtime.
# =============================================================================
try:
    from core.settings import FAIE_SHADOW_LOGGING_ENABLED as _FAIE_SHADOW_LOGGING_ENABLED
    if _FAIE_SHADOW_LOGGING_ENABLED:
        from brain.faie import log_faie_shadow_decision as _log_faie_shadow_decision
        _FAIE_SHADOW_AVAILABLE = True
        print("[FAIE] Shadow logging enabled — ADVISORY/LOGGING ONLY, see docs/FAIE/PHASE_2_SPECIFICATION.md §5")
    else:
        _FAIE_SHADOW_AVAILABLE = False
except Exception as _faie_import_err:
    _FAIE_SHADOW_AVAILABLE = False
    print(f"[FAIE] Shadow logging import skipped (non-fatal): {_faie_import_err}")


def build_market_snapshot_hash(rates, atr, market_regime, session, confidence_pct):
    return _build_market_snapshot_hash(rates, atr, market_regime, session, confidence_pct)


_last_analysis_hash = None
_last_analysis_time = 0.0
_resolver_candles_cache = []

# =============================================================================
# V3.5 PHASE-1 FIX: real per-strategy cooldown tracking.
# Previously `cooldown_active=False` was hardcoded in build_decision_context(),
# meaning the COOLDOWN_ACTIVE hard-block in unified_decision.py could never
# fire and TRADE_COOLDOWN (settings.py) was never actually read anywhere.
# =============================================================================
_last_trade_time: dict = {}  # strategy -> unix timestamp of last opened trade
_logged_exit_actions: set[tuple[int, str, str]] = set()
_virtual_shadow_seen: set[str] = set()
_virtual_shadow_failed: set[str] = set()
_off_hours_lock = threading.RLock()


def _cooldown_active_for(strategy: str) -> bool:
    last = _last_trade_time.get(str(strategy or '').upper(), 0.0)
    return (time.time() - last) < TRADE_COOLDOWN


def _register_trade_opened(strategy: str) -> None:
    _last_trade_time[str(strategy or '').upper()] = time.time()


_last_strategy_status: dict[str, tuple[str, ...]] = {}
_last_strategy_status_at: dict[str, str] = {}
_mt5_utc_offset_seconds: int | None = None
_last_mt5_time_status = object()
_last_tick_signature: tuple | None = None
_last_tick_change_monotonic: float | None = None


def _observe_tick_freshness(tick, monotonic_now: float) -> int | None:
    global _last_tick_signature, _last_tick_change_monotonic

    if tick is not None:
        signature = tuple(
            getattr(tick, field, None)
            for field in ("time_msc", "time", "bid", "ask")
        )
        if signature != _last_tick_signature:
            _last_tick_signature = signature
            _last_tick_change_monotonic = monotonic_now

    if _last_tick_change_monotonic is None:
        return None
    return max(0, int(monotonic_now - _last_tick_change_monotonic))


def _refresh_mt5_utc_offset(tick, now: datetime | None = None) -> int:
    global _mt5_utc_offset_seconds, _last_mt5_time_status

    inferred_offset = infer_mt5_utc_offset_seconds(
        tick,
        utc_now=now,
    )
    if inferred_offset is not None:
        _mt5_utc_offset_seconds = inferred_offset
        status = ('VALID', inferred_offset)
    elif _mt5_utc_offset_seconds is not None:
        status = ('STALE', _mt5_utc_offset_seconds)
    else:
        status = ('UNKNOWN', None)

    if status != _last_mt5_time_status:
        if status[0] == 'UNKNOWN':
            print(
                "[MT5_TIME] UTC offset unavailable; using raw MT5 timestamps "
                "and leaving trading enabled"
            )
        elif status[0] == 'STALE':
            print(
                f"[MT5_TIME] live tick unavailable or stale; retaining last "
                f"inferred offset={status[1]:+d}s"
            )
        else:
            print(
                f"[MT5_TIME] inferred live server offset={status[1]:+d}s; "
                "bar times are displayed in UTC"
            )
        _last_mt5_time_status = status
    return _mt5_utc_offset_seconds or 0


def _log_strategy_status(
    strategy: str,
    status: str,
    reason: str,
    *,
    bar_time=None,
    signal=None,
    details='',
) -> None:
    strategy_name = str(strategy or 'UNKNOWN').upper()
    status_name = str(status or 'UNKNOWN').upper()
    reason_text = str(reason or 'UNSPECIFIED')
    bar_text = (
        mt5_timestamp_to_utc(bar_time, _mt5_utc_offset_seconds or 0)
        if bar_time not in (None, '')
        else ''
    )
    signal_text = str(signal or 'NONE').upper()
    detail_text = str(details or '')
    fingerprint = (status_name, reason_text, bar_text, signal_text, detail_text)
    if _last_strategy_status.get(strategy_name) == fingerprint:
        return
    _last_strategy_status[strategy_name] = fingerprint
    decision_time = datetime.now(timezone.utc)
    decision_time_text = decision_time.isoformat(timespec='seconds')
    _last_strategy_status_at[strategy_name] = decision_time_text
    suffix = f" bar={bar_text}" if bar_text else ""
    detail_suffix = f" details={detail_text}" if detail_text else ""
    print(
        f"[STRATEGY_STATUS] time_utc={decision_time_text} "
        f"strategy={strategy_name} "
        f"status={status_name} reason={reason_text} "
        f"signal={signal_text}{suffix}{detail_suffix}"
    )
    if not log_decision({
        "event_type": "STRATEGY_STATUS",
        "event_time_utc": decision_time_text,
        "symbol": SYMBOL,
        "strategy": strategy_name,
        "stage": "STRATEGY",
        "decision": status_name,
        "reason": reason_text,
        "signal": signal_text,
        "bar_time_utc": bar_text or None,
        "details": detail_text or None,
    }):
        print(
            f"[DECISION_LEDGER_WRITE_FAILED] time_utc={decision_time_text} "
            f"strategy={strategy_name} status={status_name}"
        )


def _print_minute_report(
    counter: int,
    now: datetime,
    tick,
    tick_error,
    symbol_info,
    weekly_market_close_blocked: bool,
    observed_tick_age_seconds: int | None,
) -> None:
    quote_status = describe_mt5_tick(
        tick,
        utc_now=now,
        offset_seconds=_mt5_utc_offset_seconds,
    )
    strategy_names = (
        "SMC",
        "DAILY",
        "IMPULSE_RETEST",
        "TSM",
        "FER3ON_PLUS4",
        "FER3ON_PLUS2",
    )
    strategies = {}
    for name in strategy_names:
        fingerprint = _last_strategy_status.get(name)
        if fingerprint is None:
            strategies[name] = {
                "status": "NOT_REPORTED",
                "reason": "NO_STATUS_YET",
                "signal": "NONE",
                "last_decision_utc": None,
            }
        else:
            strategies[name] = {
                "status": fingerprint[0],
                "reason": fingerprint[1],
                "signal": fingerprint[3],
                "last_decision_utc": _last_strategy_status_at.get(name),
            }

    mt5_status = "online" if MT5_AVAILABLE else "offline"
    market_status = classify_market_status(
        quote_status,
        observed_tick_age_seconds=observed_tick_age_seconds,
        trade_mode=getattr(symbol_info, "trade_mode", None),
        disabled_trade_mode=getattr(mt5, "SYMBOL_TRADE_MODE_DISABLED", None),
        close_only_trade_mode=getattr(mt5, "SYMBOL_TRADE_MODE_CLOSEONLY", None),
        full_trade_mode=getattr(mt5, "SYMBOL_TRADE_MODE_FULL", None),
        weekly_market_close=weekly_market_close_blocked,
    )
    quote_line = (
        f"[MINUTE_REPORT] cycle={counter} "
        f"time_utc={now.isoformat(timespec='seconds')} "
        f"symbol={SYMBOL} MT5={mt5_status} market_status={market_status} "
        f"bid={quote_status['bid']} ask={quote_status['ask']} "
        f"tick_time_utc={quote_status['tick_time_utc']} "
        f"tick_age_seconds={quote_status['tick_age_seconds']} "
        f"observed_tick_age_seconds="
        f"{observed_tick_age_seconds if observed_tick_age_seconds is not None else 'unknown'}"
    )
    if tick is None:
        quote_line += f" mt5_last_error={tick_error}"
    print(quote_line)
    print(
        "[MINUTE_REPORT] strategies | "
        + " | ".join(
            f"{name}={item['status']}:{item['reason']}"
            f":{item['signal']}@{item['last_decision_utc'] or 'N/A'}"
            for name, item in strategies.items()
        )
    )
    if not log_decision({
        "event_type": "MINUTE_REPORT",
        "event_time_utc": now.isoformat(timespec='seconds'),
        "symbol": SYMBOL,
        "stage": "RUNTIME",
        "decision": "STATUS",
        "quote": quote_status,
        "market_status": market_status,
        "strategies": strategies,
    }):
        print(
            f"[DECISION_LEDGER_WRITE_FAILED] time_utc="
            f"{now.isoformat(timespec='seconds')} event=MINUTE_REPORT"
        )


# V3.5 PHASE-1: OFF_HOURS daily trade cap — separate from cooldown, counts
# trades opened during the OFF_HOURS session and resets at UTC day rollover.
_off_hours_trade_count = 0
_off_hours_count_day: Optional[str] = None


def _off_hours_cap_hit() -> bool:
    """Check if off-hours cap is hit. Thread-safe."""
    global _off_hours_trade_count, _off_hours_count_day
    with _off_hours_lock:  # HIGH FIX #7: Lock before accessing shared state
        today = datetime.now(timezone.utc).strftime('%Y-%m-%d')
        if _off_hours_count_day != today:
            _off_hours_count_day = today
            _off_hours_trade_count = 0
        return _off_hours_trade_count >= OFF_HOURS_MAX_TRADES


def _register_off_hours_trade() -> None:
    """Register an off-hours trade. Thread-safe."""
    global _off_hours_trade_count
    with _off_hours_lock:  # HIGH FIX #7: Lock before modifying shared state
        _off_hours_trade_count += 1


def _register_confirmed_close_events(history_sync: dict) -> None:
    """Feed each newly confirmed economic close to the loss guard once."""
    close_events = (history_sync or {}).get('close_events', []) or []
    for event in sorted(close_events, key=lambda item: str(item.get('timestamp') or '')):
        outcome = str(event.get('result', '') or '').upper()
        if outcome not in {'WIN', 'LOSS'}:
            continue
        register_loss_pause_result(
            trade_result=outcome,
            ticket=event.get('ticket'),
            profit=float(event.get('profit', 0.0) or 0.0),
        )

def maybe_skip_analysis(now, rates, atr, market_regime, session, confidence_pct):
    global _last_analysis_hash, _last_analysis_time
    current_hash = build_market_snapshot_hash(rates, atr, market_regime, session, confidence_pct)
    if current_hash is None:
        return False
    if _last_analysis_hash == current_hash and (now - _last_analysis_time) < 20:
        print('ANALYSIS_SKIPPED | NO_MEANINGFUL_CHANGE')
        return True
    _last_analysis_hash = current_hash
    _last_analysis_time = now
    return False


def _safe_mid_price(tick) -> float:
    if tick is None:
        return 0.0
    try:
        return round((float(tick.ask) + float(tick.bid)) / 2.0, 5)
    except Exception:
        return 0.0


def _get_rate_close(rate) -> float:
    return _get_rate_close_helper(rate)


def _derive_signal(structure_bias: str, liquidity_bias: str) -> str:
    return _derive_signal_helper(structure_bias, liquidity_bias)


def _smc_strength_from_details(details: dict) -> float:
    return _smc_strength_from_details_helper(details)


def _run_resolvers_cycle(snapshot: dict) -> None:
    """
    FER3ON PHASE 0.5 (2026-09-01): Resolver integration.
    Resolve PENDING records in shadow ledgers against real candles.
    Runs every heartbeat to populate rejected_win_rate and entry_plan outcomes.
    NEVER raises — all exceptions swallowed.
    """
    global _resolver_candles_cache
    try:
        from core.resolver_telemetry import record_cycle
        _telemetry = {
            'resolver_cycles_run': 1,
            'snapshot_ready': bool(snapshot.get('ready')),
            'rates_is_none': snapshot.get('rates') is None,
            'candles_len': 0,
            'skipped_not_ready': False,
            'skipped_short_rates': False,
            'converted_candles': 0,
            'rejected_resolved': 0,
            'entry_plans_resolved': 0,
            'exit_actions_logged': 0,
            'exit_outcomes_resolved': 0,
            'rates_source': 'snapshot',
            'error': None,
        }
        if not snapshot.get('ready') or snapshot.get('rates') is None:
            _telemetry['skipped_not_ready'] = True
            record_cycle(_telemetry)
            return
        
        rates = snapshot.get('rates', [])
        # Resolver history is independent from the short decision window.
        # This lets old PENDING records reach their signal timestamp without
        # changing the data volume used by the live decision path.
        try:
            from core.settings import RESOLVER_HISTORY_BARS
            if mt5 is not None and RESOLVER_HISTORY_BARS > len(rates):
                historical_rates = mt5.copy_rates_from_pos(
                    SYMBOL, mt5.TIMEFRAME_M5, 0, int(RESOLVER_HISTORY_BARS)
                )
                if historical_rates is not None and len(historical_rates) > len(rates):
                    rates = historical_rates
                    _telemetry['rates_source'] = 'historical_mt5'
        except Exception as exc:
            _telemetry['error'] = f'HISTORY_FETCH:{type(exc).__name__}'
        if len(rates) < 30:
            _telemetry['skipped_short_rates'] = True
            _telemetry['candles_len'] = len(rates)
            record_cycle(_telemetry)
            return
        
        # Convert MT5 rates to resolver format
        candles = _rates_to_candles_helper(rates)
        _resolver_candles_cache = candles
        
        if len(candles) < 10:
            _telemetry['candles_len'] = len(candles)
            _telemetry['skipped_short_rates'] = True
            record_cycle(_telemetry)
            return
        _telemetry['candles_len'] = len(candles)
        _telemetry['converted_candles'] = len(candles)
        
        # Resolve REJECTED_SHADOW outcomes
        try:
            from analytics.shadow_counterfactual import resolve_outcomes, summary
            _resolve_res = resolve_outcomes(candles)
            _telemetry['rejected_resolved'] = int(_resolve_res.get('resolved', 0) or 0)
            if _resolve_res.get('resolved', 0) > 0:
                _summary = summary()
                if _summary.get('ready'):
                    wr = _summary.get('win_rate_rejected')
                    print(f'[RESOLVER] REJECTED_SHADOW | resolved={_resolve_res.get("resolved")} | '
                          f'win_rate={wr:.1%} (n={_summary.get("total")}) | {"READY" if wr else "pending"}')
        except Exception as e:
            print(f'⚠️ RESOLVER_REJECTED_SHADOW_FAILED: {e}')
        
        # Resolve ENTRY_PLANS outcomes (when Phase 2 enabled)
        try:
            from core.entry_controller import resolve_entry_plans, get_entry_plans_summary
            _ep_resolve = resolve_entry_plans(candles)
            _telemetry['entry_plans_resolved'] = int(_ep_resolve.get('resolved', 0) or 0)
            if _ep_resolve.get('resolved', 0) > 0:
                _ep_summary = get_entry_plans_summary()
                if _ep_summary.get('ready'):
                    print(f'[RESOLVER] ENTRY_PLANS | resolved={_ep_resolve.get("resolved")} | '
                          f'completion={_ep_summary.get("completion_rate", 0):.1%}')
        except Exception as e:
            print(f'⚠️ RESOLVER_ENTRY_PLANS_FAILED: {e}')

        # Resolve/evaluate Phase 3 exit actions for currently open positions.
        # This is advisory only; no order is sent by core.exit_manager.
        try:
            from core.exit_manager import (
                evaluate_exit,
                log_exit_action,
                resolve_exit_outcomes,
            )
            _exit_outcomes = resolve_exit_outcomes(candles)
            _telemetry['exit_outcomes_resolved'] = int(
                _exit_outcomes.get('resolved', 0) or 0
            )
            positions = mt5.positions_get(symbol=SYMBOL) if mt5 is not None else None
            if positions is not None:
                current_tickets = set()
                for position in positions:
                    ticket = int(getattr(position, 'ticket', 0) or 0)
                    if ticket <= 0:
                        continue
                    current_tickets.add(ticket)
                    pos_type = getattr(position, 'type', None)
                    direction = (
                        'BUY' if pos_type == getattr(mt5, 'POSITION_TYPE_BUY', 0)
                        else 'SELL'
                    )
                    open_time = getattr(position, 'time', None)
                    try:
                        open_time = mt5_timestamp_to_utc(
                            float(open_time),
                            _mt5_utc_offset_seconds or 0,
                        )
                    except (TypeError, ValueError, OSError, OverflowError):
                        open_time = str(open_time or '')
                    result = evaluate_exit(
                        {
                            'ticket': ticket,
                            'direction': direction,
                            'entry_price': float(getattr(position, 'price_open', 0) or 0),
                            'sl_dist': abs(
                                float(getattr(position, 'price_open', 0) or 0)
                                - float(getattr(position, 'sl', 0) or 0)
                            ),
                            'open_time': open_time,
                            'strategy': strategy_from_magic(
                                getattr(position, 'magic', None),
                                default='SMC',
                            ),
                        },
                        candles,
                        atr=float(snapshot.get('atr', 0) or 0),
                    )
                    action = str(result.get('action', 'NONE'))
                    if action in {'NONE', 'INVALID', 'ERROR'}:
                        continue
                    dedupe_key = (ticket, action, str(result.get('tier', '')))
                    if dedupe_key not in _logged_exit_actions:
                        log_exit_action({
                            'ticket': ticket,
                            'symbol': SYMBOL,
                            'strategy': strategy_from_magic(
                                getattr(position, 'magic', None),
                                default='SMC',
                            ),
                            **result,
                        })
                        _logged_exit_actions.add(dedupe_key)
                        _telemetry['exit_actions_logged'] += 1
                _logged_exit_actions.intersection_update(
                    {key for key in _logged_exit_actions if key[0] in current_tickets}
                )
        except Exception as e:
            _telemetry['error'] = f'EXIT_MANAGER:{type(e).__name__}'
            print(f'⚠️ RESOLVER_EXIT_MANAGER_FAILED: {e}')
        record_cycle(_telemetry)
    except Exception:
        try:
            from core.resolver_telemetry import record_cycle
            record_cycle({
                'resolver_cycles_run': 1,
                'error': 'RESOLVER_OUTER_EXCEPTION',
            })
        except Exception:
            pass


def _account_balance() -> float:
    try:
        account = mt5.account_info() if mt5 is not None else None
        bal = float(getattr(account, 'balance', 0) or 0)
        # FIXED: إذا الحساب جديد أو balance=0 → استخدم BASE_ACCOUNT_BALANCE (1000$)
        if bal <= 0:
            bal = float(BASE_ACCOUNT_BALANCE)
        return bal
    except Exception:
        return float(BASE_ACCOUNT_BALANCE)


def _live_account_balance() -> float | None:
    """Return the broker balance, or None when MT5 cannot provide it."""
    try:
        if mt5 is None:
            return None
        account = mt5.account_info()
        balance = float(getattr(account, 'balance', 0) or 0)
        return balance if balance > 0 else None
    except Exception:
        return None


def _position_counts() -> tuple[int, int] | None:
    """
    Get current and total position counts for the symbol.
    FER3ON FINAL [SAFETY-2]: If MT5 position query fails, return None
    rather than silently returning (0, 0). Silent fallback could allow trades
    when position count is actually unknown, violating MAX_OPEN_TRADES cap.
    Caller must check for None and handle fail-closed (reject trade).
    """
    try:
        if mt5 is None:
            return None
        positions = mt5.positions_get(symbol=SYMBOL)
        if positions is None:
            print(f'🛑 POSITION_COUNT_UNAVAILABLE | MT5 returned None')
            return None
        positions = positions or []
        return len(positions), len(positions)
    except Exception as e:
        print(f'🛑 POSITION_COUNT_UNAVAILABLE | {e}')
        return None


def _get_symbol_point() -> float:
    try:
        if mt5 is not None:
            info = mt5.symbol_info(SYMBOL)
            if info:
                return float(getattr(info, 'point', 0.01) or 0.01)
    except Exception:
        pass
    return 0.01


def _get_broker_min_stop() -> float:
    try:
        if MT5_AVAILABLE and mt5 is not None:
            info = mt5.symbol_info(SYMBOL)
            if info:
                broker_min = int(getattr(info, 'trade_stops_level', 0) or 0)
                point = _get_symbol_point()
                return broker_min * point
    except Exception:
        pass
    return 0


def _pending_order_expiration(tick) -> int:
    """Pending-order expiration, expressed on the MT5 server clock.

    MT5 reads MqlTradeRequest.expiration as a server-time datetime - that is
    exactly why this project infers the server offset from the live tick at all
    (core/mt5_time.py:infer_mt5_utc_offset_seconds, main.py:_refresh_mt5_utc_offset).
    A UTC epoch from time.time() is therefore hours in the past whenever the
    server is not on UTC, and the server answers with retcode 10022
    "Invalid expiration". The tick already carries the server's own clock, so
    use it directly, and land on a whole minute.
    """
    server_now = int(getattr(tick, 'time', 0) or 0)
    if server_now <= 0:
        server_now = int(time.time()) + int(_mt5_utc_offset_seconds or 0)
    expiry = server_now + int(SMC_LIMIT_ORDER_EXPIRY_SECONDS)
    return int((expiry + 59) // 60 * 60)


def _build_order_request(
    signal: str,
    lot: float,
    sl_dist: float,
    tp_dist: float,
    atr: float = None,
    strategy: str = 'SMC',
    tick=None,
    structural_stop: bool = False,
    market_regime: str = None,
    confidence=1.0,
    limit_price: Optional[float] = None,
    structural_target: bool = False,
):
    if tick is None:
        tick = mt5.symbol_info_tick(SYMBOL) if mt5 is not None else None
    symbol_info = mt5.symbol_info(SYMBOL) if mt5 is not None else None
    point = _get_symbol_point()

    # =================================================================
    # [SLTP-4]: single, authoritative SL/TP finalization — see
    # core/sl_tp_finalizer.py. Replaces the previous separate
    # enforce-min-stop + redundant broker_min re-check (already covered
    # internally by _enforce_min_stop_distance) + TP rescale + ATR-cap
    # sequence, which is exactly what let execute_trade silently disagree
    # with what this function built (see [SLTP-3] history).
    # =================================================================
    from core.sl_tp_finalizer import finalize_sl_tp

    original_sl = sl_dist
    original_tp = float(tp_dist)
    final = finalize_sl_tp(
        symbol=SYMBOL,
        sl_dist_raw=sl_dist,
        tp_dist_raw=tp_dist,
        point=point,
        strategy=strategy,
        atr=atr,
        structural_stop=structural_stop,
        structural_target=structural_target,
        market_regime=market_regime,
        confidence=confidence,
        entry_price=float(limit_price) if limit_price is not None else 0.0,
        signal=signal if limit_price is not None else '',
    )
    if not final.get('valid', False):
        return {
            'valid': False,
            'reason': final.get('stop_reason') or 'INVALID_SL_TP_CONSTRAINTS',
        }
    # [SL-CAP-GUARD-1] A structural stop must never be clipped by a dollar cap,
    # and a conventional stop must never be clipped silently. finalize_sl_tp
    # returns sl_cap=None only when the structural path preserved the distance.
    if structural_stop and final.get('sl_cap') is not None:
        return {
            'valid': False,
            'reason': 'STRUCTURAL_STOP_WAS_CAPPED',
            'sl_dist_requested': original_sl,
            'sl_dist_final': final.get('sl_dist'),
            'sl_cap': final.get('sl_cap'),
        }
    if final.get('sl_cap') is not None and float(final['sl_dist']) < float(original_sl) - 1e-9:
        print(
            f'⚠️ SL_CAP_APPLIED | strategy={strategy} '
            f'requested={float(original_sl):.2f} -> capped={float(final["sl_dist"]):.2f} '
            f'cap={final.get("sl_cap")} structural=False'
        )
    sl_dist = final['sl_dist']
    tp_dist = final['tp_dist']

    if sl_dist != original_sl:
        print(f'🛡 SL_DIST_FIXED | was={original_sl} → now={sl_dist}')
    if tp_dist != original_tp:
        print(f'🛡 TP_ADJUSTED | was={original_tp:.2f} → now={tp_dist:.2f} | rr={final["rr"]}')
    if final['tp_was_atr_capped']:
        try:
            from analytics.tp_cap_monitor import record_tp_cap_event
            record_tp_cap_event(
                strategy=str(strategy or 'SMC').upper(), signal=signal, atr=atr,
                sl_dist=sl_dist, tp_dist_requested=original_tp,
                tp_dist_capped=tp_dist,
                cap_multiplier_atr=float(get_tp_cap_multiplier(strategy)),
                cap_multiplier_sl=float(get_tp_sl_multiplier(strategy)),
            )
        except Exception as _tp_log_err:
            print(f'⚠️ TP_CAP_MONITOR_LOG_FAILED (non-fatal): {_tp_log_err}')

    is_pending = limit_price is not None
    if is_pending:
        if str(strategy).upper() != 'SMC':
            return {'valid': False, 'reason': 'LIMIT_ENTRY_ONLY_SUPPORTED_FOR_SMC'}
        try:
            price = float(limit_price)
        except (TypeError, ValueError):
            return {'valid': False, 'reason': 'INVALID_LIMIT_ENTRY_PRICE'}
        if price <= 0:
            return {'valid': False, 'reason': 'INVALID_LIMIT_ENTRY_PRICE'}
        digits = getattr(symbol_info, 'digits', None) if symbol_info else None
        if digits is not None:
            price = round(price, int(digits))
        if str(signal).upper() == 'SELL':
            order_type = mt5.ORDER_TYPE_SELL_LIMIT
            current_price = float(getattr(tick, 'bid', 0.0) or 0.0)
            sl = round(price + sl_dist, 5)
            tp = round(price - tp_dist, 5)
        else:
            order_type = mt5.ORDER_TYPE_BUY_LIMIT
            current_price = float(getattr(tick, 'ask', 0.0) or 0.0)
            sl = round(price - sl_dist, 5)
            tp = round(price + tp_dist, 5)
        if not is_smc_limit_entry_passive(signal, price, current_price):
            return {'valid': False, 'reason': 'SMC_LIMIT_PRICE_NO_LONGER_PASSIVE'}
    elif str(signal).upper() == 'SELL':
        order_type = mt5.ORDER_TYPE_SELL
        price = float(getattr(tick, 'bid', 0.0) or 0.0)
        # FER3ON FINAL BUGFIX [SLTP-1]: sl_dist/tp_dist are RAW PRICE UNITS
        # from the adaptive engine (e.g. $29.35 for gold), not points — used
        # directly here, not multiplied by `point` again. See
        # FER3ON_FINAL_CHANGELOG.md [SLTP-1] and core/trailing_stop.py,
        # which already used this same convention correctly.
        sl = round(price + sl_dist, 5)
        tp = round(price - tp_dist, 5)
    else:
        order_type = mt5.ORDER_TYPE_BUY
        price = float(getattr(tick, 'ask', 0.0) or 0.0)
        sl = round(price - sl_dist, 5)
        tp = round(price + tp_dist, 5)

    # =================================================================
    # V3.0.1-SLTP-FIXED: معلومات SL/TP للمراجعة قبل الإرسال
    # =================================================================
    try:
        sl_dist_pts = abs(price - sl)
        tp_dist_pts = abs(price - tp)
        rr = round(tp_dist_pts / sl_dist_pts, 2) if sl_dist_pts > 0 else 0.0
        print(
            f'🛡 SL/TP BUILT | signal={signal} price={price} sl={sl} tp={tp} '
            f'sl_dist={sl_dist_pts:.2f}pts tp_dist={tp_dist_pts:.2f}pts RR={rr}'
        )
    except Exception as _exc:
        print(f'⚠️ SL/TP info log failed: {_exc}')

    # =================================================================
    # FIXED: نوع الـ filling — IOC بدل RETURN
    # =================================================================
    if is_pending:
        filling = mt5.ORDER_FILLING_RETURN
    else:
        filling = getattr(symbol_info, 'filling_mode', None) if symbol_info else None
        if filling is None or filling not in (0, 1, 2):
            filling = mt5.ORDER_FILLING_IOC

    return {
        'symbol': SYMBOL,
        'action': mt5.TRADE_ACTION_PENDING if is_pending else mt5.TRADE_ACTION_DEAL,
        'volume': float(lot),
        'type': order_type,
        'price': price,
        'sl': sl,
        'tp': tp,
        'deviation': 20,
        'magic': magic_from_strategy(
            strategy,
            fallback=DAILY_MAGIC if str(strategy).upper() == 'DAILY' else SMC_MAGIC,
        ),
        'comment': f'F3-{str(strategy).upper()}',
        'type_time': (
            mt5.ORDER_TIME_SPECIFIED if is_pending else mt5.ORDER_TIME_GTC
        ),
        'type_filling': filling,
        **(
            {'expiration': _pending_order_expiration(tick)}
            if is_pending else {}
        ),
    }


def _build_live_snapshot(symbol: str, strategy: str = 'SMC') -> dict:
    strategy = str(strategy or 'SMC').strip().upper()
    if strategy not in {'SMC', 'DAILY'}:
        return {'ready': False, 'reason': 'UNSUPPORTED_STRATEGY', 'strategy': strategy}
    if strategy == 'SMC' and not SMC_RUNTIME_ENABLED:
        return {
            'ready': False,
            'reason': 'SMC_DISABLED_PENDING_VALIDATION',
            'strategy': strategy,
        }

    now = datetime.now(timezone.utc)

    tick = mt5.symbol_info_tick(symbol) if mt5 is not None else None
    mt5_utc_offset = _refresh_mt5_utc_offset(tick, now)
    rates = mt5.copy_rates_from_pos(
        symbol,
        mt5.TIMEFRAME_M5,
        1,
        120,
    ) if mt5 is not None else None
    if rates is None or len(rates) < 30:
        return {
            'ready': False,
            'reason': 'NO_MARKET_RATES',
            'tick': tick,
            'session': get_session(now.hour),
            'phase': detect_session_phase(now.hour, now.minute),
        }

    m15_rates = None
    h1_rates = None
    h4_rates = None
    market_as_of = now
    if strategy == 'DAILY':
        m15_rates = mt5.copy_rates_from_pos(
            symbol, mt5.TIMEFRAME_M15, 1, 121
        ) if mt5 is not None else None
        if m15_rates is None or len(m15_rates) < 30:
            return {
                'ready': False,
                'reason': 'DAILY_M15_STOP_RATES_UNAVAILABLE',
                'strategy': strategy,
                'tick': tick,
                'rates': rates,
            }
    if strategy == 'SMC':
        last_m5 = rates[-1]
        try:
            decision_time = int(last_m5['time']) + 5 * 60
        except (KeyError, TypeError, IndexError, ValueError):
            decision_time = int(getattr(last_m5, 'time')) + 5 * 60
        rates = closed_rates_asof(
            rates,
            timeframe_seconds=5 * 60,
            decision_time=decision_time,
        )
        m15_source = mt5.copy_rates_from_pos(
            symbol, mt5.TIMEFRAME_M15, 0, 121
        )
        h1_source = mt5.copy_rates_from_pos(
            symbol, mt5.TIMEFRAME_H1, 0, 81
        )
        h4_source = mt5.copy_rates_from_pos(
            symbol, mt5.TIMEFRAME_H4, 0, 61
        )
        if m15_source is None or h1_source is None or h4_source is None:
            return {
                'ready': False,
                'reason': 'SMC_CLOSED_MTF_RATES_UNAVAILABLE',
                'strategy': strategy,
                'tick': tick,
                'rates': rates,
                'session': get_session(now.hour),
            }
        m15_rates = closed_rates_asof(
            m15_source,
            timeframe_seconds=15 * 60,
            decision_time=decision_time,
        )
        h1_rates = closed_rates_asof(
            h1_source,
            timeframe_seconds=60 * 60,
            decision_time=decision_time,
        )
        h4_rates = closed_rates_asof(
            h4_source,
            timeframe_seconds=4 * 60 * 60,
            decision_time=decision_time,
        )
        if len(rates) < 30 or len(m15_rates) < 30 or len(h1_rates) < 20 or len(h4_rates) < 10:
            return {
                'ready': False,
                'reason': 'SMC_CLOSED_MTF_RATES_INSUFFICIENT',
                'strategy': strategy,
                'tick': tick,
                'rates': rates,
                'm15_rates': m15_rates,
                'h1_rates': h1_rates,
                'h4_rates': h4_rates,
                'session': get_session(now.hour),
            }
        market_as_of = datetime.fromtimestamp(
            decision_time - mt5_utc_offset,
            timezone.utc,
        )

    session_name = get_session(market_as_of.hour)
    phase = detect_session_phase(market_as_of.hour, market_as_of.minute)
    if strategy == 'SMC':
        regime = detect_market_regime(
            symbol,
            rates_m15=m15_rates,
            rates_h1=h1_rates,
        )
        structure = get_market_structure(
            symbol,
            rates_h1=h1_rates,
            rates_h4=h4_rates,
        )
        current_price = _get_rate_close(rates[-1])
        liquidity = get_liquidity_bias(
            symbol,
            rates_m15=m15_rates,
            rates_m5=rates,
            rates_h1=h1_rates,
            current_price=current_price,
            as_of=market_as_of,
        )
    else:
        regime = detect_market_regime(symbol)
        structure = get_market_structure(symbol)
        liquidity = get_liquidity_bias(symbol)
    atr = float(calculate_atr(rates) or 0.0)
    current_price = _get_rate_close(rates[-1])
    structure_analysis = analyze_swing_structure(rates, current_price=current_price)
    stop_structure_analysis = structure_analysis
    stop_structure_atr = atr
    stop_timeframe = 'M5'
    structure_rates = rates
    strategy_atr = atr
    target_structure_analysis = None
    if strategy == 'SMC':
        stop_timeframe = 'H1'
        stop_structure_analysis = analyze_swing_structure(
            h1_rates,
            current_price=current_price,
        )
        stop_structure_atr = float(calculate_atr(h1_rates) or 0.0)
        target_structure_analysis = analyze_swing_structure(
            h1_rates,
            current_price=current_price,
        )
        if stop_structure_atr <= 0:
            return {
                'ready': False,
                'reason': 'SMC_H1_STOP_ATR_UNAVAILABLE',
                'strategy': strategy,
                'tick': tick,
                'rates': rates,
                'session': session_name,
            }
    elif strategy == 'DAILY':
        h4_rates = (
            mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_H4, 0, 120)
            if mt5 is not None else None
        )
        if h4_rates is None or len(h4_rates) < 31:
            return {
                'ready': False,
                'reason': 'DAILY_H4_STRUCTURE_UNAVAILABLE',
                'strategy': strategy,
                'tick': tick,
                'rates': rates,
                'session': session_name,
            }
        closed_h4_rates = h4_rates[:-1]
        structure_rates = closed_h4_rates
        strategy_atr = float(calculate_atr(closed_h4_rates) or 0.0)
        stop_structure_analysis = analyze_swing_structure(
            m15_rates,
            current_price=current_price,
        )
        stop_structure_atr = float(calculate_atr(m15_rates) or 0.0)
        stop_timeframe = 'M15'
        if strategy_atr <= 0:
            return {
                'ready': False,
                'reason': 'DAILY_H4_ATR_UNAVAILABLE',
                'strategy': strategy,
                'tick': tick,
                'rates': rates,
                'session': session_name,
            }
        if stop_structure_atr <= 0:
            return {
                'ready': False,
                'reason': 'DAILY_M15_STOP_ATR_UNAVAILABLE',
                'strategy': strategy,
                'tick': tick,
                'rates': rates,
            }
        structure_analysis = analyze_swing_structure(
            closed_h4_rates,
            current_price=current_price,
        )
    daily_bias = 'NEUTRAL'
    if strategy == 'DAILY':
        try:
            from core.daily.signal import get_daily_setup
            signal, daily_bias = get_daily_setup(symbol)
        except Exception as exc:
            return {
                'ready': False,
                'reason': f'DAILY_SIGNAL_ERROR:{type(exc).__name__}',
                'strategy': strategy,
                'tick': tick,
            }
    else:
        signal = _derive_signal(
            structure_analysis.get('structure_bias', structure.get('bias', 'NEUTRAL')),
            liquidity.get('bias'),
        )
        if signal == 'NONE':
            signal = _derive_signal(structure.get('bias'), liquidity.get('bias'))
    if signal == 'NONE':
        return {
            'ready': False,
            'reason': 'DAILY_SIGNAL_UNAVAILABLE' if strategy == 'DAILY' else 'NO_DIRECTIONAL_SIGNAL',
            'strategy': strategy,
            'tick': tick,
            'rates': rates,
            'atr': atr,
            'market_regime': regime,
            'session': session_name,
            'phase': phase,
        }

    try:
        live_entry_price = (
            float(tick.ask if signal == 'BUY' else tick.bid)
            if tick is not None else 0.0
        )
    except (AttributeError, TypeError, ValueError):
        live_entry_price = 0.0
    if live_entry_price <= 0:
        return {
            'ready': False,
            'reason': 'ENTRY_PRICE_UNAVAILABLE',
            'tick': tick,
            'signal': signal,
            'structure_analysis': structure_analysis,
        }

    entry_readiness = (
        evaluate_entry_readiness(structure_analysis, entry_price=current_price)
        if strategy == 'SMC'
        else {'ready': True, 'reason': 'DAILY_D1_H4_CLOSED_BAR_CONFIRMATION'}
    )
    if not entry_readiness.get('ready', False):
        return {
            'ready': False,
            'reason': 'STRUCTURE_NOT_READY',
            'tick': tick,
            'rates': rates,
            'atr': atr,
            'market_regime': regime,
            'session': session_name,
            'phase': phase,
            'signal': signal,
            'structure': structure,
            'structure_analysis': structure_analysis,
            'entry_readiness': entry_readiness,
        }

    candle = check_candle_trigger(
        symbol,
        signal,
        strategy,
        rates=rates,
        rates_m15=m15_rates,
    )
    if strategy == 'SMC':
        smc_confirmed, entry_grade, smc_details = check_smc_entry_sequence(
            symbol,
            signal,
            rates_h1=h1_rates,
            rates_m5=rates,
            rates_m15=m15_rates,
            higher_timeframe_bias=structure.get('bias'),
        )
        if not smc_confirmed:
            return {
                'ready': False,
                'reason': 'SMC_ENTRY_NOT_CONFIRMED',
                'strategy': strategy,
                'signal': signal,
                'tick': tick,
                'rates': rates,
                'atr': atr,
                'market_regime': regime,
                'session': session_name,
                'phase': phase,
                'structure': structure,
                'structure_analysis': structure_analysis,
                'smc_details': smc_details,
                'entry_grade': entry_grade,
            }
        current_quote = float(tick.ask if signal == 'BUY' else tick.bid)
        smc_limit_price = get_smc_retest_limit_price(signal, smc_details)
        if smc_limit_price is None:
            return {
                'ready': False,
                'reason': 'SMC_RETEST_ZONE_UNAVAILABLE',
                'strategy': strategy,
                'signal': signal,
                'tick': tick,
                'smc_details': smc_details,
            }
        if not is_smc_limit_entry_passive(signal, smc_limit_price, current_quote):
            return {
                'ready': False,
                'reason': 'SMC_LIMIT_PRICE_NOT_PASSIVE',
                'strategy': strategy,
                'signal': signal,
                'tick': tick,
                'smc_details': smc_details,
            }
        live_entry_price = smc_limit_price
    else:
        smc_confirmed = True
        entry_grade = 'DAILY_D1_H4_CONFIRMED'
        smc_details = {'grade_score': 75.0, 'conditions_met': 3}
        smc_limit_price = None
    smc_strength = _smc_strength_from_details(smc_details)
    session_history = get_session_confidence(market_as_of.hour)
    session_score = compute_session_intelligence_score(phase, session_history, signal)
    if strategy == 'SMC':
        daily_bias = structure.get('bias', 'NEUTRAL')
    mtf_direction = daily_bias if daily_bias in {'BUY', 'SELL'} else signal
    mtf_strength = 3 if structure.get('mtf_aligned') else 2 if daily_bias in {'BUY', 'SELL'} else 0

    news_state = is_news_active(symbol)
    if news_state['is_news'] and news_state['impact'] == 'HIGH':
        print(
            f"📰 NEWS_HIGH | event={news_state['event']} "
            f"Δ={news_state['minutes_to_event']:.0f}m → cycle paused"
        )
        return {
            'ready': False,
            'reason': 'NEWS_HIGH_IMPACT',
            'tick': tick,
            'session': session_name,
            'phase': phase,
            'news_state': news_state,
        }

    confidence = get_confidence_v2(
        strategy=strategy,
        signal=signal,
        market_regime=regime,
        mtf_direction=mtf_direction,
        mtf_strength=mtf_strength,
        smc_strength=smc_strength,
        entry_grade=entry_grade,
        session_name=session_name,
        session_score=session_score,
        liquidity_bias=liquidity.get('bias', 'NEUTRAL'),
        is_news=news_state['is_news'],
        news_impact=news_state['impact'],
        asian_data=liquidity,
    )

    quality_score = round(max(float(smc_details.get('grade_score', 0) or 0), float(candle.get('score', 0) or 0), 50.0), 2)

    # === Real sweep probability (was binary 0/100) ===
    # نستخدم core/sweep_predictor.py الحقيقي بدل التقدير الثنائي القديم.
    # لو الحساب فشل لأي سبب نسقط بأمان على المنطق القديم كـ fallback.
    try:
        from core.sweep_predictor import compute_sweep_probability as _compute_sweep_prob
        _current_price = float(tick.ask if signal == 'BUY' else tick.bid) if tick else 0.0
        _sweep_res = _compute_sweep_prob(
            signal=signal,
            equal_highs=liquidity.get('equal_highs') or [],
            equal_lows=liquidity.get('equal_lows') or [],
            liquidity_pools=liquidity.get('pools') or [],
            current_price=_current_price,
            session=session_name,
            distance_to_pool=liquidity.get('distance_next_pool'),
        )
        sweep_probability = float(_sweep_res.get('sweep_probability', 0.0) or 0.0)
        # لو المُتنبّئ معطّل أو النتيجة صفر لكن هناك سويب مؤكد فعليًا، نعوّض بمنطق قديم.
        if sweep_probability <= 0.0 and liquidity.get('sweep') not in {None, '', 'NONE'}:
            sweep_probability = 100.0
    except Exception as _sweep_err:
        # سقوط آمن على المنطق القديم
        sweep_probability = 100.0 if liquidity.get('sweep') not in {None, '', 'NONE'} else 0.0

    quality_gate = evaluate_quality_gate(
        quality_score=quality_score,
        confidence_pct=confidence.get('pct', 0),
        strategy=strategy,
        session=session_name,
        smc_entry_confirmed=bool(smc_confirmed),
        candle_trigger_confirmed=bool(candle.get('confirmed')),
        sweep_probability=sweep_probability,
        missed_opportunity_score=0,
        ml_score=50,
    )

    brain = get_master_score(strategy, regime, session_name)

    broker_min = _get_broker_min_stop()
    execution = {
        'grade': 'B',
        'spread_pts': 0.0,
        'rr_ratio': 1.5,
        'score': 50.0,
    }
    structure_strength = max(
        float(structure.get('confidence', 0.5) or 0.5),
        float(structure_analysis.get('structure_strength', 0.0) or 0.0) / 100.0,
    )
    adaptive = calculate_adaptive_sl_tp(
        atr=strategy_atr,
        strategy=strategy,
        lot=lot if 'lot' in locals() else 0.01,
        confidence=confidence.get('pct', 0) / 100.0,
        quality_score=quality_score,
        market_regime=regime,
        session=session_name,
        structure_strength=structure_strength,
        liquidity=liquidity.get('score', 0) / 100.0,
        volatility=0.5,
        spread=execution.get('spread_pts', 0),
        execution_grade=execution.get('grade', 'B'),
        broker_stop_level=broker_min,
        broker_stop_fallback=BROKER_STOP_LEVEL_FALLBACK * _get_symbol_point(),
        min_sl=0.0,
        entry_price=live_entry_price,
        signal=signal,
        structure_analysis=structure_analysis,
        stop_structure_analysis=stop_structure_analysis,
        target_structure_analysis=target_structure_analysis,
        structure_atr=stop_structure_atr,
        stop_timeframe=stop_timeframe,
        require_structural_stop=True,
    )
    if not adaptive.get('stop_valid', False):
        print(
            f"🛑 STRUCTURAL_STOP_REJECTED | reason={adaptive.get('stop_reason')}"
            f" source={adaptive.get('selected_stop_source')}"
            f" candidate={adaptive.get('sl_distance')}"
        )
        return {
            'ready': False,
            'reason': adaptive.get('stop_reason') or 'INVALID_STOP_DISTANCE',
            'tick': tick,
            'signal': signal,
            'atr': atr,
            'market_regime': regime,
            'session': session_name,
            'structure_analysis': structure_analysis,
            'adaptive_sltp': adaptive,
        }
    sl_dist = adaptive['sl_distance']
    tp_dist = adaptive['tp_distance']

    execution = execute_intelligence_check(
        symbol=symbol,
        signal=signal,
        sl_dist=sl_dist,
        tp_dist=tp_dist,
        atr=strategy_atr,
        liquidity_map={
            'liquidity_score': liquidity.get('score', 0),
            'direction': 'UP' if liquidity.get('bias') == 'BUY' else 'DOWN' if liquidity.get('bias') == 'SELL' else 'NEUTRAL',
            'distance_next': max(tp_dist * 3, 1.0),
        },
        session=session_name,
        quality_score=quality_score,
        strategy=strategy,
        market_regime=regime,
    )

    features_array, feature_record = extract_live_features(
        symbol=symbol,
        strategy=strategy,
        signal=signal,
        market_regime=regime,
        session=session_name,
        quality_score=quality_score,
        confidence_pct=confidence.get('pct', 0),
        choch_state=structure.get('structure', 'UNKNOWN'),
        liq_map_score=liquidity.get('score', 0),
        exec_grade=execution.get('grade', 'REJECT'),
        rr_ratio=execution.get('rr_ratio', 0),
        spread_pts=execution.get('spread_pts', 0),
        mtf_strength=mtf_strength,
        mtf_structural=1 if structure.get('mtf_aligned') else 0,
        atr=strategy_atr,
        key_levels={
            'PDH': liquidity.get('asian_high', 0),
            'PDL': liquidity.get('asian_low', 0),
        },
    )

    ml_result = ml_evaluate_trade(
        features_array=features_array,
        state_key=f'{signal}|{regime}|{session_name}|{entry_grade}',
        signal=signal,
        quality_score=quality_score,
        exec_grade=execution.get('grade', 'REJECT'),
        market_regime=regime,
        session=session_name,
        mtf_strength=mtf_strength,
        choch_active=structure.get('structure', 'UNKNOWN').startswith('TRANSITION'),
        liq_score=liquidity.get('score', 0),
    )

    quality_gate = evaluate_quality_gate(
        quality_score=quality_score,
        confidence_pct=confidence.get('pct', 0),
        strategy=strategy,
        session=session_name,
        smc_entry_confirmed=bool(smc_confirmed),
        candle_trigger_confirmed=bool(candle.get('confirmed')),
        sweep_probability=sweep_probability,
        missed_opportunity_score=0,
        ml_score=ml_result.get('ml_score', 50),
    )

    structural_targets = select_structural_targets(
        structure_analysis,
        entry_price=live_entry_price,
        signal=signal,
    )
    swing_report = build_swing_structure_report(
        structure_analysis,
        entry_price=live_entry_price,
        signal=signal,
        stop_distance=sl_dist,
        tp_distance=tp_dist,
        final_rr=adaptive.get('risk_reward', 0.0),
        stop_source=adaptive.get('selected_stop_source'),
        stop_anchor=adaptive.get('selected_stop_anchor'),
        stop_reason=adaptive.get('stop_selection_reason'),
        stop_buffer=adaptive.get('structure_buffer'),
        target_source=adaptive.get('target_source'),
        target_price=adaptive.get('target_price'),
    )
    print(swing_report)

    position_result = _position_counts()
    if position_result is None:
        # MT5 position query failed — fail-closed: skip this snapshot
        return {
            'ready': False,
            'reason': 'POSITION_COUNT_UNAVAILABLE',
            'tick': tick,
        }
    current_positions, total_positions = position_result
    live_balance = _live_account_balance()
    if live_balance is None:
        return {
            'ready': False,
            'reason': 'ACCOUNT_BALANCE_UNAVAILABLE',
            'tick': tick,
        }
    position_limits = evaluate_position_limits(strategy=strategy, current_positions=current_positions, total_positions=total_positions)
    balance = live_balance
    loss_limits = get_loss_limits_status(balance=balance)
    risk_limits_hit = not position_limits.get('allowed', True) or loss_limits.get('daily_used', 0) >= loss_limits.get('daily_limit', 0) or loss_limits.get('weekly_used', 0) >= loss_limits.get('weekly_limit', 0)

    ctx = build_decision_context(
        strategy=strategy,
        signal=signal,
        symbol=symbol,
        quality_score=quality_score,
        confidence_pct=confidence.get('pct', 0),
        brain_score=brain.get('master_score', 50),
        execution_score=execution.get('score', 0),
        execution_grade=execution.get('grade', 'UNKNOWN'),
        structure_quality=float(structure_analysis.get('structure_strength', 50.0) or 50.0),
        daily_bias=daily_bias if daily_bias in {'BUY', 'SELL'} else 'NONE',
        mtf_strength=mtf_strength,
        smc_strength=smc_strength,
        smc_entry_confirmed=bool(smc_confirmed),
        candle_trigger_confirmed=bool(candle.get('confirmed')),
        candle_weight=int(candle.get('weight', 0) or 0),
        candle_bonus=float(candle.get('candle_bonus', 0) or 0),
        candle_penalty=float(candle.get('candle_penalty', 0) or 0),
        liquidity_alignment=round(float(liquidity.get('score', 0) or 0) / 15.0 * 100.0, 2),
        sweep_probability=sweep_probability,
        session=session_name,
        market_regime=regime,
        session_score=session_score,
        risk_limits_hit=risk_limits_hit,
        cooldown_active=_cooldown_active_for(strategy),
        market_unsafe=regime == 'CRISIS',
        daily_loss_capped=loss_limits.get('daily_used', 0) >= loss_limits.get('daily_limit', 0),
        emergency_stop=False,
        spread_ratio=execution.get('spread_pct', 0),
        atr_sufficient=strategy_atr >= 1.0,
        rr_ratio=execution.get('rr_ratio', 0),
        ml_score=ml_result.get('ml_score', 50),
        ml_rl_action=ml_result.get('rl_action', 'PASS'),
        memory_score=brain.get('memory_score', brain.get('history_score', 50)),
        dna_score=brain.get('dna_score', 50),
        # Keep session context on the same closed-bar cutoff as the analysis.
        hour=market_as_of.hour,
        minute=market_as_of.minute,
    )

    last_structure_rate = structure_rates[-1]
    decision_bar_time = getattr(last_structure_rate, 'time', None)
    if decision_bar_time is None:
        try:
            decision_bar_time = last_structure_rate['time']
        except (KeyError, TypeError, IndexError, ValueError):
            decision_bar_time = ''

    return {
        'ready': True,
        'strategy': strategy,
        'tick': tick,
        'rates': rates,
        'decision_bar_time': decision_bar_time,
        'atr': strategy_atr,
        'management_atr': atr,
        'market_regime': regime,
        'session': session_name,
        'phase': phase,
        'signal': signal,
        'structure': structure,
        'structure_analysis': structure_analysis,
        'liquidity': liquidity,
        'mtf_strength': mtf_strength,
        'candle': candle,
        'smc_confirmed': smc_confirmed,
        'entry_grade': entry_grade,
        'smc_details': smc_details,
        'confidence': confidence,
        'quality_gate': quality_gate,
        'quality_score': quality_score,
        'brain': brain,
        'execution': execution,
        'ml': ml_result,
        'feature_record': feature_record,
        'decision_context': ctx,
        'news_state': news_state,
        'position_limits': position_limits,
        'loss_limits': loss_limits,
        'balance': balance,
        'entry_price': live_entry_price,
        'entry_order_type': 'LIMIT' if strategy == 'SMC' else 'MARKET',
        'sl_dist': sl_dist,
        'tp_dist': tp_dist,
        'tp_tiers': adaptive.get('tp_tiers'),
        'adaptive_sltp': adaptive,
        'tp_target_price': adaptive.get('target_price'),
        'tp_target_source': adaptive.get('target_source'),
        'entry_readiness': entry_readiness,
        'structural_targets': structural_targets,
        'swing_structure_report': swing_report,
    }


def _select_strategy_snapshot(
    symbol: str,
    snapshot: dict,
    *,
    recommended_strategy: str = 'SMC',
    recommendation_confidence: float = 0.0,
) -> dict:
    """Route a valid Daily candidate only through the explicitly enabled path."""
    if not DAILY_RUNTIME_ENABLED:
        _log_strategy_status('DAILY', 'DISABLED', 'DAILY_RUNTIME_DISABLED')
        return snapshot

    current_strategy = str(snapshot.get('strategy') or 'SMC').upper()
    try:
        recommendation_confidence = float(recommendation_confidence or 0.0)
    except (TypeError, ValueError):
        recommendation_confidence = 0.0

    should_try_daily = (
        not snapshot.get('ready')
        and snapshot.get('reason') in {
            'NO_DIRECTIONAL_SIGNAL',
            'STRUCTURE_NOT_READY',
            'SMC_DISABLED_PENDING_VALIDATION',
        }
    ) or (
        snapshot.get('ready')
        and current_strategy != 'DAILY'
        and str(recommended_strategy or '').upper() == 'DAILY'
        and recommendation_confidence >= 0.7
    )
    if not should_try_daily:
        _log_strategy_status('DAILY', 'NOT_SELECTED', 'ROUTER_CONDITIONS_NOT_MET')
        return snapshot

    try:
        daily_snapshot = _build_live_snapshot(symbol, strategy='DAILY')
    except Exception as error:
        _log_strategy_status(
            'DAILY',
            'ERROR',
            f'SNAPSHOT_ERROR:{type(error).__name__}',
        )
        print(f'⚠️ DAILY_SNAPSHOT_ERROR (non-fatal): {error}')
        return snapshot

    if daily_snapshot.get('ready') is True:
        _log_strategy_status(
            'DAILY',
            'READY',
            'DAILY_CANDIDATE_READY',
            bar_time=daily_snapshot.get('decision_bar_time'),
            signal=daily_snapshot.get('signal'),
        )
        return daily_snapshot
    _log_strategy_status(
        'DAILY',
        'WAIT',
        daily_snapshot.get('reason', 'NO_DAILY_CANDIDATE'),
        bar_time=daily_snapshot.get('decision_bar_time'),
        signal=daily_snapshot.get('signal'),
    )
    if snapshot.get('ready'):
        print(
            "[STRATEGY_ROUTER] DAILY recommendation ignored; "
            f"candidate unavailable: {daily_snapshot.get('reason', 'UNKNOWN')}"
        )
    return snapshot


def _finalized_reward_risk(entry_price, stop_price, target_price):
    try:
        entry = float(entry_price)
        stop = float(stop_price)
        target = float(target_price)
    except (TypeError, ValueError):
        return 0.0
    if not all(math.isfinite(value) for value in (entry, stop, target)):
        return 0.0
    risk = abs(entry - stop)
    reward = abs(target - entry)
    if risk <= 0 or reward <= 0:
        return 0.0
    return reward / risk


_last_impulse_retest_bar_time = None


def _run_impulse_retest(symbol: str) -> None:
    """Evaluate IMPULSE_RETEST independently on any connected MT5 account."""
    global _last_impulse_retest_bar_time

    if not IMPULSE_RETEST_RUNTIME_ENABLED:
        _log_strategy_status('IMPULSE_RETEST', 'DISABLED', 'RUNTIME_FLAG_FALSE')
        return
    from core.trading_execution import trading_execution_status

    trading_allowed, trading_reason = trading_execution_status()
    if not trading_allowed:
        _log_strategy_status('IMPULSE_RETEST', 'BLOCKED', trading_reason)
        print(f"IMPULSE_RETEST order path blocked: {trading_reason}")
        return
    if not MT5_AVAILABLE or mt5 is None:
        _log_strategy_status('IMPULSE_RETEST', 'BLOCKED', 'MT5_UNAVAILABLE')
        return

    m15_rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M15, 1, 120)
    if m15_rates is None or len(m15_rates) < 18:
        _log_strategy_status(
            'IMPULSE_RETEST',
            'WAIT',
            'CLOSED_M15_RATES_UNAVAILABLE',
        )
        print("IMPULSE_RETEST skipped: CLOSED_M15_RATES_UNAVAILABLE")
        return
    decision_bar_time = int(m15_rates[-1]["time"])
    if decision_bar_time == _last_impulse_retest_bar_time:
        _log_strategy_status(
            'IMPULSE_RETEST',
            'WAIT',
            'WAITING_FOR_NEW_M15_BAR',
            bar_time=decision_bar_time,
        )
        return
    _last_impulse_retest_bar_time = decision_bar_time

    tick = mt5.symbol_info_tick(symbol)
    if tick is None:
        _log_strategy_status(
            'IMPULSE_RETEST',
            'WAIT',
            'TICK_UNAVAILABLE',
            bar_time=decision_bar_time,
        )
        print("IMPULSE_RETEST skipped: TICK_UNAVAILABLE")
        return

    from core.impulse_retest_strategy import (
        STRATEGY_ID,
        STRATEGY_VERSION,
        build_impulse_retest_candidate,
    )
    from core.trade_event_ledger import (
        append_trade_event,
        claim_candidate_record,
        create_candidate_id,
        create_trade_correlation_id,
    )

    candidate, evaluation_reason = build_impulse_retest_candidate(
        m15_rates,
        buy_entry=float(getattr(tick, "ask", 0.0) or 0.0),
        sell_entry=float(getattr(tick, "bid", 0.0) or 0.0),
    )
    if candidate is not None:
        from core.structural_stop import latest_confirmed_m15_stop

        # H1 decision: the entry stays M15, the stop anchor moves to H1 pivots.
        h1_rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_H1, 1, 120)
        if h1_rates is None or len(h1_rates) < 18:
            candidate = None
            evaluation_reason = "CLOSED_H1_RATES_UNAVAILABLE"
        else:
            stop_plan = latest_confirmed_m15_stop(
                h1_rates,
                signal=candidate.signal,
                entry_price=candidate.entry_price,
                atr=float(calculate_atr(h1_rates) or 0.0),
            )
        if candidate is not None and stop_plan is None:
            candidate = None
            evaluation_reason = "NO_CONFIRMED_H1_STRUCTURAL_STOP"
        elif candidate is not None:
            risk_distance = abs(candidate.entry_price - stop_plan.stop_price)
            target_price = (
                candidate.entry_price + candidate.reward_risk * risk_distance
                if candidate.signal == "BUY"
                else candidate.entry_price - candidate.reward_risk * risk_distance
            )
            candidate = replace(
                candidate,
                stop_price=stop_plan.stop_price,
                target_price=target_price,
                risk_distance=risk_distance,
                reward_distance=abs(target_price - candidate.entry_price),
                stop_anchor_time=stop_plan.anchor_time or candidate.impulse_bar_time,
                stop_anchor_price=stop_plan.anchor_price,
            )
    bar_time_text = mt5_timestamp_to_utc(
        decision_bar_time,
        _mt5_utc_offset_seconds or 0,
    )
    signal = candidate.signal if candidate else "NONE"
    candidate_id = create_candidate_id(
        symbol=symbol,
        strategy=STRATEGY_ID,
        signal=signal,
        decision_bar_time=bar_time_text,
    )
    candidate_record = {
        "candidate_id": candidate_id or f"{STRATEGY_ID}:{bar_time_text}",
        "strategy": STRATEGY_ID,
        "strategy_version": STRATEGY_VERSION,
        "symbol": symbol,
        "timeframe": "M15",
        "decision_bar_time": bar_time_text,
        "signal": signal,
        "status": "SIGNAL" if candidate else "WAIT",
        "reason": evaluation_reason,
        "entry_reason": candidate.entry_reason if candidate else "",
        "entry_conditions": candidate.entry_conditions if candidate else [],
        "entry_evidence": candidate.evidence() if candidate else {},
        "logged_at": datetime.now(timezone.utc).isoformat(),
    }
    _log_strategy_status(
        'IMPULSE_RETEST',
        'SIGNAL' if candidate else 'WAIT',
        evaluation_reason,
        bar_time=bar_time_text,
        signal=signal,
    )
    candidate_claimed = claim_candidate_record(
        "data/analytics/impulse_retest/candidates.jsonl", candidate_record
    )
    if not candidate_claimed:
        if candidate is not None:
            _log_strategy_status(
                'IMPULSE_RETEST',
                'SKIPPED',
                'CANDIDATE_ALREADY_RECORDED',
                bar_time=bar_time_text,
                signal=signal,
            )
        return
    if candidate is None:
        return

    append_trade_event(
        "STRATEGY_CANDIDATE",
        candidate_id,
        strategy=STRATEGY_ID,
        strategy_version=STRATEGY_VERSION,
        symbol=symbol,
        signal=candidate.signal,
        decision_bar_time=candidate.decision_bar_time,
        entry_reason=candidate.entry_reason,
        entry_conditions=candidate.entry_conditions,
        entry_evidence=candidate.evidence(),
    )

    def block(reason: str, **details) -> None:
        _log_strategy_status(
            'IMPULSE_RETEST',
            'BLOCKED',
            reason,
            bar_time=bar_time_text,
            signal=candidate.signal,
        )
        append_trade_event(
            "STRATEGY_CANDIDATE_BLOCKED",
            candidate_id,
            strategy=STRATEGY_ID,
            symbol=symbol,
            signal=candidate.signal,
            decision_bar_time=candidate.decision_bar_time,
            reason=reason,
            **details,
        )
        print(f"IMPULSE_RETEST blocked: {reason}")

    spread = float(getattr(tick, "ask", 0.0)) - float(getattr(tick, "bid", 0.0))
    if spread < 0 or spread > 0.60:
        block("SPREAD_LIMIT", spread=spread, max_spread=0.60)
        return
    if _cooldown_active_for(STRATEGY_ID):
        block("STRATEGY_COOLDOWN")
        return

    positions = mt5.positions_get(symbol=symbol)
    if positions is None:
        block("POSITION_STATE_UNAVAILABLE")
        return
    same_strategy_positions = sum(
        1 for position in positions
        if int(getattr(position, "magic", 0) or 0) == IMPULSE_RETEST_MAGIC
    )
    position_limits = evaluate_position_limits(
        strategy=STRATEGY_ID,
        current_positions=same_strategy_positions,
        total_positions=len(positions),
    )
    if not position_limits.get("allowed", False):
        block(
            str(position_limits.get("reason") or "POSITION_LIMIT"),
            position_limits=position_limits,
        )
        return

    same_direction_count = sum(
        1 for position in positions
        if (
            candidate.signal == "BUY"
            and getattr(position, "type", None) == mt5.POSITION_TYPE_BUY
        ) or (
            candidate.signal == "SELL"
            and getattr(position, "type", None) == mt5.POSITION_TYPE_SELL
        )
    )
    if same_direction_count >= MAX_SAME_DIRECTION_POSITIONS:
        block("MAX_SAME_DIRECTION_POSITIONS", count=same_direction_count)
        return

    now = datetime.now(timezone.utc)
    market_regime = detect_market_regime(symbol, rates_m15=m15_rates)
    loss_pause = evaluate_loss_pause(
        {
            "symbol": symbol,
            "strategy": STRATEGY_ID,
            "signal": candidate.signal,
            "decision_bar_time": candidate.decision_bar_time,
        },
        market_regime=market_regime,
        now=now,
    )
    if not loss_pause.get("trading_allowed", True):
        block(
            "LOSS_PAUSE_GUARD",
            loss_pause_reason=loss_pause.get("reason"),
        )
        return

    balance = _live_account_balance()
    if balance is None:
        block("ACCOUNT_BALANCE_UNAVAILABLE")
        return
    sync_portfolio_equity(balance)
    risk_decision = evaluate_risk(
        strategy=STRATEGY_ID,
        direction=candidate.signal,
        requested_risk_percent=MIN_EFFECTIVE_RISK_PERCENT,
        candidate_meta={
            "symbol": symbol,
            "rr_ratio": candidate.reward_risk,
            "candidate_id": candidate_id,
        },
    )
    if not risk_decision.approved:
        block(
            risk_decision.rejection_reason or "PORTFOLIO_RISK_REJECTED",
            risk_notes=risk_decision.notes,
        )
        return
    risk_percent = float(
        risk_decision.final_risk_percent or MIN_EFFECTIVE_RISK_PERCENT
    )

    preliminary_request = _build_order_request(
        candidate.signal,
        0.01,
        candidate.risk_distance,
        candidate.reward_distance,
        atr=candidate.atr_at_impulse,
        strategy=STRATEGY_ID,
        tick=tick,
        structural_stop=True,
    )
    entry_price = float(preliminary_request.get("price", 0) or 0)
    stop_price = float(preliminary_request.get("sl", 0) or 0)
    target_price = float(preliminary_request.get("tp", 0) or 0)
    if entry_price <= 0 or stop_price <= 0 or target_price <= 0:
        block("INVALID_FINALIZED_ORDER_GEOMETRY")
        return
    sl_dist = abs(entry_price - stop_price)
    tp_dist = abs(target_price - entry_price)
    final_rr = _finalized_reward_risk(entry_price, stop_price, target_price)
    if final_rr < MIN_RR_RATIO:
        block(
            "FINALIZED_RR_BELOW_MINIMUM",
            sl_distance=sl_dist,
            tp_distance=tp_dist,
            rr_ratio=final_rr,
            minimum_rr=MIN_RR_RATIO,
        )
        return

    session = get_session(now.hour)
    quality_score = 75.0
    lot, raw_lot, adjustments = calculate_smart_lot(
        balance=balance,
        risk_percent=risk_percent,
        sl_dist=sl_dist,
        symbol=symbol,
        quality_score=quality_score,
        session=session,
        recovery_mode=False,
        exec_grade="B",
        ai_score=50,
        brain_score=50,
        session_score=50,
        aggression_mode="SMART",
        strategy=STRATEGY_ID,
        market_regime=market_regime,
        size_mode="REDUCED",
        structural_stop=True,
    )
    lot = min(float(lot), float(MAX_LOT))
    if lot <= 0:
        block(
            "POSITION_SIZING_REJECTED",
            raw_lot=raw_lot,
            sizing_adjustments=adjustments,
        )
        return
    preliminary_request["volume"] = lot

    decision_id = create_trade_correlation_id(
        symbol=symbol,
        strategy=STRATEGY_ID,
        signal=candidate.signal,
        decision_bar_time=candidate.decision_bar_time,
        entry_price=entry_price,
        stop_loss=stop_price,
        take_profit=target_price,
    )
    entry_evidence = candidate.evidence()
    entry_evidence.update({
        "candidate_id": candidate_id,
        "decision_id": decision_id,
        "finalized_stop_price": stop_price,
        "finalized_target_price": target_price,
        "finalized_rr": final_rr,
        "spread_at_decision": spread,
        "market_regime": market_regime,
        "risk_percent": risk_percent,
        "lot": lot,
    })
    append_trade_event(
        "DECISION",
        decision_id,
        candidate_id=candidate_id,
        symbol=symbol,
        strategy=STRATEGY_ID,
        signal=candidate.signal,
        decision_bar_time=candidate.decision_bar_time,
        entry_price=entry_price,
        stop_loss=stop_price,
        take_profit=target_price,
        risk_percent=risk_percent,
        volume=lot,
        entry_reason=candidate.entry_reason,
        entry_conditions=candidate.entry_conditions,
        entry_evidence=entry_evidence,
    )

    result = execute_trade(
        request=preliminary_request,
        strategy=STRATEGY_ID,
        signal=candidate.signal,
        lot=lot,
        sl_dist=sl_dist,
        tp_dist=tp_dist,
        rr_ratio=final_rr,
        risk_percent=risk_percent,
        exec_grade="B",
        final_brain={"final_score": quality_score},
        quality_score=quality_score,
        confidence={"pct": quality_score},
        market_regime=market_regime,
        atr=candidate.atr_at_impulse,
        session=session,
        magic=IMPULSE_RETEST_MAGIC,
        size_mode="REDUCED",
        decision_id=decision_id,
        stop_diagnostics={
            "selected_stop_source": "structure",
            "selected_stop_anchor": {
                "time": candidate.stop_anchor_time,
                "price": candidate.stop_anchor_price,
            },
            "stop_selection_reason": stop_plan.selection_reason,
            "stop_timeframe": "H1",
            "structure_buffer": stop_plan.buffer,
        },
        entry_reason=candidate.entry_reason,
        entry_conditions=candidate.entry_conditions,
        entry_evidence=entry_evidence,
    )
    result_value = (
        result.get("retcode") if isinstance(result, dict)
        else getattr(result, "retcode", None)
    )
    result_comment = (
        result.get("comment") if isinstance(result, dict)
        else getattr(result, "comment", None)
    )
    append_trade_event(
        "DECISION_EXECUTION_RESULT",
        decision_id,
        candidate_id=candidate_id,
        strategy=STRATEGY_ID,
        retcode=result_value,
        comment=result_comment,
        order_ticket=(
            result.get("order") if isinstance(result, dict)
            else getattr(result, "order", None)
        ),
        deal_ticket=(
            result.get("deal") if isinstance(result, dict)
            else getattr(result, "deal", None)
        ),
        fill_price=(
            result.get("price") if isinstance(result, dict)
            else getattr(result, "price", None)
        ),
        fill_volume=(
            result.get("volume") if isinstance(result, dict)
            else getattr(result, "volume", None)
        ),
    )
    if result_value != getattr(mt5, "TRADE_RETCODE_DONE", None):
        print(
            f"IMPULSE_RETEST execution not filled: "
            f"retcode={result_value} comment={result_comment}"
        )
        return

    filled_lot = get_filled_volume(result, lot)
    fill_price = float(getattr(result, "price", 0) or entry_price)
    realized_risk = compute_realized_risk_percent(
        lot=filled_lot,
        entry_price=fill_price,
        sl_price=stop_price,
        balance=balance,
        symbol=symbol,
    )
    record_trade_open(
        ticket=int(result.order),
        strategy=STRATEGY_ID,
        direction=candidate.signal,
        lot=filled_lot,
        risk_percent=realized_risk,
        entry_price=fill_price,
        sl=stop_price,
        tp=target_price,
        symbol=symbol,
        meta={
            "candidate_id": candidate_id,
            "decision_id": decision_id,
            "strategy_version": STRATEGY_VERSION,
            "entry_reason": candidate.entry_reason,
            "entry_conditions": candidate.entry_conditions,
            "entry_evidence": entry_evidence,
        },
    )
    _register_trade_opened(STRATEGY_ID)
    _log_strategy_status(
        'IMPULSE_RETEST',
        'OPENED',
        'ORDER_FILLED',
        bar_time=candidate.decision_bar_time,
        signal=candidate.signal,
    )
    append_trade_event(
        "TRADE_OPENED",
        decision_id,
        candidate_id=candidate_id,
        strategy=STRATEGY_ID,
        ticket=int(result.order),
        volume=filled_lot,
        fill_price=fill_price,
        realized_risk_percent=realized_risk,
        entry_reason=candidate.entry_reason,
        entry_conditions=candidate.entry_conditions,
    )
    print(
        f"IMPULSE_RETEST TRADE OPENED | ticket={result.order} "
        f"signal={candidate.signal} lot={filled_lot:.3f} "
        f"reason={candidate.entry_reason}"
    )



_last_fer3on_plus2_bar_time = None


def _run_fer3on_plus2(symbol: str) -> None:
    """Fer3on Plus 2: IMPULSE_RETEST signals only in the 2 days after a D1 inside bar.

    D1 day start is 22:00 UTC. Independent strategy, own magic and flag.
    """
    global _last_fer3on_plus2_bar_time

    if not FER3ON_PLUS2_RUNTIME_ENABLED:
        _log_strategy_status('FER3ON_PLUS2', 'DISABLED', 'RUNTIME_FLAG_FALSE')
        return
    from core.trading_execution import trading_execution_status

    trading_allowed, trading_reason = trading_execution_status()
    if not trading_allowed:
        _log_strategy_status('FER3ON_PLUS2', 'BLOCKED', trading_reason)
        print(f"FER3ON_PLUS2 order path blocked: {trading_reason}")
        return
    if not MT5_AVAILABLE or mt5 is None:
        _log_strategy_status('FER3ON_PLUS2', 'BLOCKED', 'MT5_UNAVAILABLE')
        return

    m15_rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M15, 1, 120)
    if m15_rates is None or len(m15_rates) < 18:
        _log_strategy_status(
            'FER3ON_PLUS2',
            'WAIT',
            'CLOSED_M15_RATES_UNAVAILABLE',
        )
        print("FER3ON_PLUS2 skipped: CLOSED_M15_RATES_UNAVAILABLE")
        return
    decision_bar_time = int(m15_rates[-1]["time"])
    if decision_bar_time == _last_fer3on_plus2_bar_time:
        _log_strategy_status(
            'FER3ON_PLUS2',
            'WAIT',
            'WAITING_FOR_NEW_M15_BAR',
            bar_time=decision_bar_time,
        )
        return
    _last_fer3on_plus2_bar_time = decision_bar_time

    tick = mt5.symbol_info_tick(symbol)
    if tick is None:
        _log_strategy_status(
            'FER3ON_PLUS2',
            'WAIT',
            'TICK_UNAVAILABLE',
            bar_time=decision_bar_time,
        )
        print("FER3ON_PLUS2 skipped: TICK_UNAVAILABLE")
        return

    from core.fer3on_plus2_strategy import (
        STRATEGY_ID,
        STRATEGY_VERSION,
        M15_HISTORY_BARS,
        build_plus2_candidate,
    )
    from core.trade_event_ledger import (
        append_trade_event,
        claim_candidate_record,
        create_candidate_id,
        create_trade_correlation_id,
    )

    # D1 candles are rebuilt from closed M15 bars (day start 22:00 UTC),
    # so MT5 server time is converted to UTC first.
    m15_long = mt5.copy_rates_from_pos(
        symbol, mt5.TIMEFRAME_M15, 1, M15_HISTORY_BARS
    )
    candidate = None
    if m15_long is None or len(m15_long) < 520:
        evaluation_reason = "M15_HISTORY_UNAVAILABLE_FOR_D1"
    else:
        _offset = int(_mt5_utc_offset_seconds or 0)
        m15_long_utc = [
            {
                "time": int(bar["time"]) - _offset,
                "open": float(bar["open"]),
                "high": float(bar["high"]),
                "low": float(bar["low"]),
                "close": float(bar["close"]),
            }
            for bar in m15_long
        ]
        from core.fer3on_plus4_strategy import _atr as _plus2_atr

        # Same 512 closed bars and ATR the replay parity test used.
        _m15_512 = m15_long[-512:]
        candidate, evaluation_reason = build_plus2_candidate(
            m15_long_utc,
            _m15_512,
            now_utc=int(m15_long_utc[-1]["time"]) + 900,
            buy_entry=float(getattr(tick, "ask", 0.0) or 0.0),
            sell_entry=float(getattr(tick, "bid", 0.0) or 0.0),
            atr=float(_plus2_atr(_m15_512) or 0.0),
        )
    bar_time_text = mt5_timestamp_to_utc(
        decision_bar_time,
        _mt5_utc_offset_seconds or 0,
    )
    signal = candidate.signal if candidate else "NONE"
    candidate_id = create_candidate_id(
        symbol=symbol,
        strategy=STRATEGY_ID,
        signal=signal,
        decision_bar_time=bar_time_text,
    )
    candidate_record = {
        "candidate_id": candidate_id or f"{STRATEGY_ID}:{bar_time_text}",
        "strategy": STRATEGY_ID,
        "strategy_version": STRATEGY_VERSION,
        "symbol": symbol,
        "timeframe": "M15",
        "decision_bar_time": bar_time_text,
        "signal": signal,
        "status": "SIGNAL" if candidate else "WAIT",
        "reason": evaluation_reason,
        "entry_reason": candidate.entry_reason if candidate else "",
        "entry_conditions": candidate.entry_conditions if candidate else [],
        "entry_evidence": candidate.evidence() if candidate else {},
        "logged_at": datetime.now(timezone.utc).isoformat(),
    }
    _log_strategy_status(
        'FER3ON_PLUS2',
        'SIGNAL' if candidate else 'WAIT',
        evaluation_reason,
        bar_time=bar_time_text,
        signal=signal,
    )
    candidate_claimed = claim_candidate_record(
        "data/analytics/fer3on_plus2/candidates.jsonl", candidate_record
    )
    if not candidate_claimed:
        if candidate is not None:
            _log_strategy_status(
                'FER3ON_PLUS2',
                'SKIPPED',
                'CANDIDATE_ALREADY_RECORDED',
                bar_time=bar_time_text,
                signal=signal,
            )
        return
    if candidate is None:
        return

    append_trade_event(
        "STRATEGY_CANDIDATE",
        candidate_id,
        strategy=STRATEGY_ID,
        strategy_version=STRATEGY_VERSION,
        symbol=symbol,
        signal=candidate.signal,
        decision_bar_time=candidate.decision_bar_time,
        entry_reason=candidate.entry_reason,
        entry_conditions=candidate.entry_conditions,
        entry_evidence=candidate.evidence(),
    )

    def block(reason: str, **details) -> None:
        _log_strategy_status(
            'FER3ON_PLUS2',
            'BLOCKED',
            reason,
            bar_time=bar_time_text,
            signal=candidate.signal,
        )
        append_trade_event(
            "STRATEGY_CANDIDATE_BLOCKED",
            candidate_id,
            strategy=STRATEGY_ID,
            symbol=symbol,
            signal=candidate.signal,
            decision_bar_time=candidate.decision_bar_time,
            reason=reason,
            **details,
        )
        print(f"FER3ON_PLUS2 blocked: {reason}")

    spread = float(getattr(tick, "ask", 0.0)) - float(getattr(tick, "bid", 0.0))
    if spread < 0 or spread > 0.60:
        block("SPREAD_LIMIT", spread=spread, max_spread=0.60)
        return
    if _cooldown_active_for(STRATEGY_ID):
        block("STRATEGY_COOLDOWN")
        return

    positions = mt5.positions_get(symbol=symbol)
    if positions is None:
        block("POSITION_STATE_UNAVAILABLE")
        return
    same_strategy_positions = sum(
        1 for position in positions
        if int(getattr(position, "magic", 0) or 0) == FER3ON_PLUS2_MAGIC
    )
    position_limits = evaluate_position_limits(
        strategy=STRATEGY_ID,
        current_positions=same_strategy_positions,
        total_positions=len(positions),
    )
    if not position_limits.get("allowed", False):
        block(
            str(position_limits.get("reason") or "POSITION_LIMIT"),
            position_limits=position_limits,
        )
        return

    same_direction_count = sum(
        1 for position in positions
        if (
            candidate.signal == "BUY"
            and getattr(position, "type", None) == mt5.POSITION_TYPE_BUY
        ) or (
            candidate.signal == "SELL"
            and getattr(position, "type", None) == mt5.POSITION_TYPE_SELL
        )
    )
    if same_direction_count >= MAX_SAME_DIRECTION_POSITIONS:
        block("MAX_SAME_DIRECTION_POSITIONS", count=same_direction_count)
        return

    now = datetime.now(timezone.utc)
    market_regime = detect_market_regime(symbol, rates_m15=m15_rates)
    loss_pause = evaluate_loss_pause(
        {
            "symbol": symbol,
            "strategy": STRATEGY_ID,
            "signal": candidate.signal,
            "decision_bar_time": candidate.decision_bar_time,
        },
        market_regime=market_regime,
        now=now,
    )
    if not loss_pause.get("trading_allowed", True):
        block(
            "LOSS_PAUSE_GUARD",
            loss_pause_reason=loss_pause.get("reason"),
        )
        return

    balance = _live_account_balance()
    if balance is None:
        block("ACCOUNT_BALANCE_UNAVAILABLE")
        return
    sync_portfolio_equity(balance)
    risk_decision = evaluate_risk(
        strategy=STRATEGY_ID,
        direction=candidate.signal,
        requested_risk_percent=MIN_EFFECTIVE_RISK_PERCENT,
        candidate_meta={
            "symbol": symbol,
            "rr_ratio": candidate.reward_risk,
            "candidate_id": candidate_id,
        },
    )
    if not risk_decision.approved:
        block(
            risk_decision.rejection_reason or "PORTFOLIO_RISK_REJECTED",
            risk_notes=risk_decision.notes,
        )
        return
    risk_percent = float(
        risk_decision.final_risk_percent or MIN_EFFECTIVE_RISK_PERCENT
    )

    preliminary_request = _build_order_request(
        candidate.signal,
        0.01,
        candidate.risk_distance,
        candidate.reward_distance,
        atr=candidate.atr_at_impulse,
        strategy=STRATEGY_ID,
        tick=tick,
        structural_stop=True,
    )
    entry_price = float(preliminary_request.get("price", 0) or 0)
    stop_price = float(preliminary_request.get("sl", 0) or 0)
    target_price = float(preliminary_request.get("tp", 0) or 0)
    if entry_price <= 0 or stop_price <= 0 or target_price <= 0:
        block("INVALID_FINALIZED_ORDER_GEOMETRY")
        return
    sl_dist = abs(entry_price - stop_price)
    tp_dist = abs(target_price - entry_price)
    final_rr = _finalized_reward_risk(entry_price, stop_price, target_price)
    if final_rr < MIN_RR_RATIO:
        block(
            "FINALIZED_RR_BELOW_MINIMUM",
            sl_distance=sl_dist,
            tp_distance=tp_dist,
            rr_ratio=final_rr,
            minimum_rr=MIN_RR_RATIO,
        )
        return

    session = get_session(now.hour)
    quality_score = 75.0
    lot, raw_lot, adjustments = calculate_smart_lot(
        balance=balance,
        risk_percent=risk_percent,
        sl_dist=sl_dist,
        symbol=symbol,
        quality_score=quality_score,
        session=session,
        recovery_mode=False,
        exec_grade="B",
        ai_score=50,
        brain_score=50,
        session_score=50,
        aggression_mode="SMART",
        strategy=STRATEGY_ID,
        market_regime=market_regime,
        size_mode="REDUCED",
        structural_stop=True,
    )
    lot = min(float(lot), float(MAX_LOT))
    if lot <= 0:
        block(
            "POSITION_SIZING_REJECTED",
            raw_lot=raw_lot,
            sizing_adjustments=adjustments,
        )
        return
    preliminary_request["volume"] = lot

    decision_id = create_trade_correlation_id(
        symbol=symbol,
        strategy=STRATEGY_ID,
        signal=candidate.signal,
        decision_bar_time=candidate.decision_bar_time,
        entry_price=entry_price,
        stop_loss=stop_price,
        take_profit=target_price,
    )
    entry_evidence = candidate.evidence()
    entry_evidence.update({
        "candidate_id": candidate_id,
        "decision_id": decision_id,
        "finalized_stop_price": stop_price,
        "finalized_target_price": target_price,
        "finalized_rr": final_rr,
        "spread_at_decision": spread,
        "market_regime": market_regime,
        "risk_percent": risk_percent,
        "lot": lot,
    })
    append_trade_event(
        "DECISION",
        decision_id,
        candidate_id=candidate_id,
        symbol=symbol,
        strategy=STRATEGY_ID,
        signal=candidate.signal,
        decision_bar_time=candidate.decision_bar_time,
        entry_price=entry_price,
        stop_loss=stop_price,
        take_profit=target_price,
        risk_percent=risk_percent,
        volume=lot,
        entry_reason=candidate.entry_reason,
        entry_conditions=candidate.entry_conditions,
        entry_evidence=entry_evidence,
    )

    result = execute_trade(
        request=preliminary_request,
        strategy=STRATEGY_ID,
        signal=candidate.signal,
        lot=lot,
        sl_dist=sl_dist,
        tp_dist=tp_dist,
        rr_ratio=final_rr,
        risk_percent=risk_percent,
        exec_grade="B",
        final_brain={"final_score": quality_score},
        quality_score=quality_score,
        confidence={"pct": quality_score},
        market_regime=market_regime,
        atr=candidate.atr_at_impulse,
        session=session,
        magic=FER3ON_PLUS2_MAGIC,
        size_mode="REDUCED",
        decision_id=decision_id,
        stop_diagnostics={
            "selected_stop_source": "structure",
            "selected_stop_anchor": {
                "time": candidate.stop_anchor_time,
                "price": candidate.stop_anchor_price,
            },
            "stop_selection_reason": stop_plan.selection_reason,
            "stop_timeframe": "M15",
            "structure_buffer": stop_plan.buffer,
        },
        entry_reason=candidate.entry_reason,
        entry_conditions=candidate.entry_conditions,
        entry_evidence=entry_evidence,
    )
    result_value = (
        result.get("retcode") if isinstance(result, dict)
        else getattr(result, "retcode", None)
    )
    result_comment = (
        result.get("comment") if isinstance(result, dict)
        else getattr(result, "comment", None)
    )
    append_trade_event(
        "DECISION_EXECUTION_RESULT",
        decision_id,
        candidate_id=candidate_id,
        strategy=STRATEGY_ID,
        retcode=result_value,
        comment=result_comment,
        order_ticket=(
            result.get("order") if isinstance(result, dict)
            else getattr(result, "order", None)
        ),
        deal_ticket=(
            result.get("deal") if isinstance(result, dict)
            else getattr(result, "deal", None)
        ),
        fill_price=(
            result.get("price") if isinstance(result, dict)
            else getattr(result, "price", None)
        ),
        fill_volume=(
            result.get("volume") if isinstance(result, dict)
            else getattr(result, "volume", None)
        ),
    )
    if result_value != getattr(mt5, "TRADE_RETCODE_DONE", None):
        print(
            f"FER3ON_PLUS2 execution not filled: "
            f"retcode={result_value} comment={result_comment}"
        )
        return

    filled_lot = get_filled_volume(result, lot)
    fill_price = float(getattr(result, "price", 0) or entry_price)
    realized_risk = compute_realized_risk_percent(
        lot=filled_lot,
        entry_price=fill_price,
        sl_price=stop_price,
        balance=balance,
        symbol=symbol,
    )
    record_trade_open(
        ticket=int(result.order),
        strategy=STRATEGY_ID,
        direction=candidate.signal,
        lot=filled_lot,
        risk_percent=realized_risk,
        entry_price=fill_price,
        sl=stop_price,
        tp=target_price,
        symbol=symbol,
        meta={
            "candidate_id": candidate_id,
            "decision_id": decision_id,
            "strategy_version": STRATEGY_VERSION,
            "entry_reason": candidate.entry_reason,
            "entry_conditions": candidate.entry_conditions,
            "entry_evidence": entry_evidence,
        },
    )
    _register_trade_opened(STRATEGY_ID)
    _log_strategy_status(
        'FER3ON_PLUS2',
        'OPENED',
        'ORDER_FILLED',
        bar_time=candidate.decision_bar_time,
        signal=candidate.signal,
    )
    append_trade_event(
        "TRADE_OPENED",
        decision_id,
        candidate_id=candidate_id,
        strategy=STRATEGY_ID,
        ticket=int(result.order),
        volume=filled_lot,
        fill_price=fill_price,
        realized_risk_percent=realized_risk,
        entry_reason=candidate.entry_reason,
        entry_conditions=candidate.entry_conditions,
    )
    print(
        f"FER3ON_PLUS2 TRADE OPENED | ticket={result.order} "
        f"signal={candidate.signal} lot={filled_lot:.3f} "
        f"reason={candidate.entry_reason}"
    )



_last_tsm_bar_time = None


def _load_tsm_context_rates(symbol: str, decision_bar_time: int):
    decision_time = decision_bar_time + 15 * 60
    m5_source = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M5, 0, 120)
    h1_source = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_H1, 0, 240)
    d1_source = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_D1, 0, 120)
    if m5_source is None or h1_source is None:
        return None, "M5_OR_H1_CONTEXT_UNAVAILABLE"

    m5_rates = closed_rates_asof(
        m5_source,
        timeframe_seconds=5 * 60,
        decision_time=decision_time,
    )
    h1_rates = closed_rates_asof(
        h1_source,
        timeframe_seconds=60 * 60,
        decision_time=decision_time,
    )
    d1_rates = (
        closed_rates_asof(
            d1_source,
            timeframe_seconds=24 * 60 * 60,
            decision_time=decision_time,
        )
        if d1_source is not None
        else []
    )
    if len(m5_rates) < 4 or len(h1_rates) < 20:
        return None, "M5_OR_H1_CLOSED_CONTEXT_INSUFFICIENT"
    return (m5_rates, h1_rates, d1_rates), None


def _run_tsm(symbol: str) -> None:
    """Evaluate the standalone TSM CHOCH-retest strategy on closed M15 bars."""
    global _last_tsm_bar_time

    if not TSM_RUNTIME_ENABLED:
        _log_strategy_status('TSM', 'DISABLED', 'RUNTIME_FLAG_FALSE')
        return
    from core.trading_execution import trading_execution_status

    trading_allowed, trading_reason = trading_execution_status()
    if not trading_allowed:
        _log_strategy_status('TSM', 'BLOCKED', trading_reason)
        print(f"TSM order path blocked: {trading_reason}")
        return
    if not MT5_AVAILABLE or mt5 is None:
        _log_strategy_status('TSM', 'BLOCKED', 'MT5_UNAVAILABLE')
        return

    m15_rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M15, 1, 512)
    if m15_rates is None or len(m15_rates) < 512:
        _log_strategy_status('TSM', 'WAIT', 'CLOSED_M15_RATES_UNAVAILABLE')
        print("TSM skipped: CLOSED_M15_RATES_UNAVAILABLE")
        return
    decision_bar_time = int(m15_rates[-1]["time"])
    if decision_bar_time == _last_tsm_bar_time:
        _log_strategy_status(
            'TSM',
            'WAIT',
            'WAITING_FOR_NEW_M15_BAR',
            bar_time=decision_bar_time,
        )
        return

    tick = mt5.symbol_info_tick(symbol)
    if tick is None:
        _log_strategy_status(
            'TSM',
            'WAIT',
            'TICK_UNAVAILABLE',
            bar_time=decision_bar_time,
        )
        print("TSM skipped: TICK_UNAVAILABLE")
        return

    context_rates, context_error = _load_tsm_context_rates(
        symbol,
        decision_bar_time,
    )
    if context_rates is None:
        _log_strategy_status(
            'TSM',
            'WAIT',
            context_error or "TSM_CONTEXT_UNAVAILABLE",
            bar_time=decision_bar_time,
        )
        return
    m5_rates, h1_rates, d1_rates = context_rates
    _last_tsm_bar_time = decision_bar_time

    from core.tsm_strategy import STRATEGY_ID, STRATEGY_VERSION, build_tsm_candidate
    from core.trade_event_ledger import (
        append_trade_event,
        claim_candidate_record,
        create_candidate_id,
        create_trade_correlation_id,
    )

    candidate, evaluation_reason = build_tsm_candidate(
        m15_rates,
        buy_entry=float(getattr(tick, "ask", 0.0) or 0.0),
        sell_entry=float(getattr(tick, "bid", 0.0) or 0.0),
        m5_rates=m5_rates,
        h1_rates=h1_rates,
        d1_rates=d1_rates,
    )
    bar_time_text = mt5_timestamp_to_utc(
        decision_bar_time,
        _mt5_utc_offset_seconds or 0,
    )
    signal = candidate.signal if candidate else "NONE"
    candidate_id = create_candidate_id(
        symbol=symbol,
        strategy=STRATEGY_ID,
        signal=signal,
        decision_bar_time=bar_time_text,
    )
    candidate_record = {
        "candidate_id": candidate_id or f"{STRATEGY_ID}:{bar_time_text}",
        "strategy": STRATEGY_ID,
        "strategy_version": STRATEGY_VERSION,
        "symbol": symbol,
        "timeframe": "M15",
        "decision_bar_time": bar_time_text,
        "signal": signal,
        "status": "SIGNAL" if candidate else "WAIT",
        "reason": evaluation_reason,
        "entry_reason": candidate.entry_reason if candidate else "",
        "entry_conditions": candidate.entry_conditions if candidate else [],
        "entry_evidence": candidate.evidence() if candidate else {},
        "logged_at": datetime.now(timezone.utc).isoformat(),
    }
    _log_strategy_status(
        'TSM',
        'SIGNAL' if candidate else 'WAIT',
        evaluation_reason,
        bar_time=bar_time_text,
        signal=signal,
    )
    candidate_claimed = claim_candidate_record(
        "data/analytics/tsm/candidates.jsonl", candidate_record
    )
    if not candidate_claimed:
        if candidate is not None:
            _log_strategy_status(
                'TSM',
                'SKIPPED',
                'CANDIDATE_ALREADY_RECORDED',
                bar_time=bar_time_text,
                signal=signal,
            )
        return
    if candidate is None:
        return

    append_trade_event(
        "STRATEGY_CANDIDATE",
        candidate_id,
        strategy=STRATEGY_ID,
        strategy_version=STRATEGY_VERSION,
        symbol=symbol,
        signal=candidate.signal,
        decision_bar_time=candidate.decision_bar_time,
        entry_reason=candidate.entry_reason,
        entry_conditions=candidate.entry_conditions,
        entry_evidence=candidate.evidence(),
    )

    def block(reason: str, **details) -> None:
        _log_strategy_status(
            'TSM',
            'BLOCKED',
            reason,
            bar_time=bar_time_text,
            signal=candidate.signal,
        )
        append_trade_event(
            "STRATEGY_CANDIDATE_BLOCKED",
            candidate_id,
            strategy=STRATEGY_ID,
            symbol=symbol,
            signal=candidate.signal,
            decision_bar_time=candidate.decision_bar_time,
            reason=reason,
            **details,
        )
        print(f"TSM blocked: {reason}")

    spread = float(getattr(tick, "ask", 0.0)) - float(getattr(tick, "bid", 0.0))
    if spread < 0 or spread > 0.60:
        block("SPREAD_LIMIT", spread=spread, max_spread=0.60)
        return
    if _cooldown_active_for(STRATEGY_ID):
        block("STRATEGY_COOLDOWN")
        return

    positions = mt5.positions_get(symbol=symbol)
    if positions is None:
        block("POSITION_STATE_UNAVAILABLE")
        return
    same_strategy_positions = sum(
        1 for position in positions
        if int(getattr(position, "magic", 0) or 0) == TSM_MAGIC
    )
    position_limits = evaluate_position_limits(
        strategy=STRATEGY_ID,
        current_positions=same_strategy_positions,
        total_positions=len(positions),
    )
    if not position_limits.get("allowed", False):
        block(
            str(position_limits.get("reason") or "POSITION_LIMIT"),
            position_limits=position_limits,
        )
        return

    same_direction_count = sum(
        1 for position in positions
        if (
            candidate.signal == "BUY"
            and getattr(position, "type", None) == mt5.POSITION_TYPE_BUY
        ) or (
            candidate.signal == "SELL"
            and getattr(position, "type", None) == mt5.POSITION_TYPE_SELL
        )
    )
    if same_direction_count >= MAX_SAME_DIRECTION_POSITIONS:
        block("MAX_SAME_DIRECTION_POSITIONS", count=same_direction_count)
        return

    now = datetime.now(timezone.utc)
    market_regime = detect_market_regime(symbol, rates_m15=m15_rates)
    loss_pause = evaluate_loss_pause(
        {
            "symbol": symbol,
            "strategy": STRATEGY_ID,
            "signal": candidate.signal,
            "decision_bar_time": candidate.decision_bar_time,
        },
        market_regime=market_regime,
        now=now,
    )
    if not loss_pause.get("trading_allowed", True):
        block("LOSS_PAUSE_GUARD", loss_pause_reason=loss_pause.get("reason"))
        return

    balance = _live_account_balance()
    if balance is None:
        block("ACCOUNT_BALANCE_UNAVAILABLE")
        return
    sync_portfolio_equity(balance)
    risk_decision = evaluate_risk(
        strategy=STRATEGY_ID,
        direction=candidate.signal,
        requested_risk_percent=MIN_EFFECTIVE_RISK_PERCENT,
        candidate_meta={
            "symbol": symbol,
            "rr_ratio": candidate.reward_risk,
            "candidate_id": candidate_id,
        },
    )
    if not risk_decision.approved:
        block(
            risk_decision.rejection_reason or "PORTFOLIO_RISK_REJECTED",
            risk_notes=risk_decision.notes,
        )
        return
    risk_percent = float(
        risk_decision.final_risk_percent or MIN_EFFECTIVE_RISK_PERCENT
    )

    preliminary_request = _build_order_request(
        candidate.signal,
        0.01,
        candidate.risk_distance,
        candidate.reward_distance,
        atr=candidate.atr_at_decision,
        strategy=STRATEGY_ID,
        tick=tick,
        structural_stop=True,
        structural_target=True,
    )
    entry_price = float(preliminary_request.get("price", 0) or 0)
    stop_price = float(preliminary_request.get("sl", 0) or 0)
    target_price = float(preliminary_request.get("tp", 0) or 0)
    if entry_price <= 0 or stop_price <= 0 or target_price <= 0:
        block("INVALID_FINALIZED_ORDER_GEOMETRY")
        return
    sl_dist = abs(entry_price - stop_price)
    tp_dist = abs(target_price - entry_price)
    final_rr = _finalized_reward_risk(entry_price, stop_price, target_price)
    if sl_dist <= 0 or final_rr < 1.20:
        block(
            "FINALIZED_RR_BELOW_MINIMUM",
            sl_distance=sl_dist,
            tp_distance=tp_dist,
            rr_ratio=final_rr,
        )
        return

    session = get_session(now.hour)
    quality_score = 75
    lot, raw_lot, adjustments = calculate_smart_lot(
        balance=balance,
        risk_percent=risk_percent,
        sl_dist=sl_dist,
        symbol=symbol,
        quality_score=quality_score,
        session=session,
        recovery_mode=False,
        exec_grade="B",
        ai_score=50,
        brain_score=50,
        session_score=50,
        aggression_mode="SMART",
        strategy=STRATEGY_ID,
        market_regime=market_regime,
        size_mode="REDUCED",
        structural_stop=True,
    )
    lot = min(float(lot), float(MAX_LOT))
    if lot <= 0:
        block("POSITION_SIZING_REJECTED", raw_lot=raw_lot, sizing_adjustments=adjustments)
        return
    preliminary_request["volume"] = lot

    decision_id = create_trade_correlation_id(
        symbol=symbol,
        strategy=STRATEGY_ID,
        signal=candidate.signal,
        decision_bar_time=candidate.decision_bar_time,
        entry_price=entry_price,
        stop_loss=stop_price,
        take_profit=target_price,
    )
    entry_evidence = candidate.evidence()
    entry_evidence.update({
        "candidate_id": candidate_id,
        "decision_id": decision_id,
        "finalized_stop_price": stop_price,
        "finalized_target_price": target_price,
        "finalized_rr": final_rr,
        "spread_at_decision": spread,
        "market_regime": market_regime,
        "risk_percent": risk_percent,
        "lot": lot,
    })
    append_trade_event(
        "DECISION",
        decision_id,
        candidate_id=candidate_id,
        symbol=symbol,
        strategy=STRATEGY_ID,
        signal=candidate.signal,
        decision_bar_time=candidate.decision_bar_time,
        entry_price=entry_price,
        stop_loss=stop_price,
        take_profit=target_price,
        risk_percent=risk_percent,
        volume=lot,
        entry_reason=candidate.entry_reason,
        entry_conditions=candidate.entry_conditions,
        entry_evidence=entry_evidence,
    )

    result = execute_trade(
        request=preliminary_request,
        strategy=STRATEGY_ID,
        signal=candidate.signal,
        lot=lot,
        sl_dist=sl_dist,
        tp_dist=tp_dist,
        rr_ratio=final_rr,
        risk_percent=risk_percent,
        exec_grade="B",
        final_brain={"final_score": quality_score},
        quality_score=quality_score,
        confidence={"pct": quality_score},
        market_regime=market_regime,
        atr=candidate.atr_at_decision,
        session=session,
        magic=TSM_MAGIC,
        size_mode="REDUCED",
        decision_id=decision_id,
        stop_diagnostics={
            "selected_stop_source": "structure",
            "selected_stop_anchor": {
                "time": candidate.stop_anchor_time,
                "price": candidate.stop_anchor_price,
            },
            "stop_selection_reason": candidate.stop_selection_reason,
            "stop_timeframe": "M15",
            "structure_buffer": abs(candidate.stop_price - candidate.stop_anchor_price),
            "selected_target_source": candidate.target_source,
            "selected_target_level": candidate.target_level,
            "next_structural_target": candidate.next_target_price,
        },
        entry_reason=candidate.entry_reason,
        entry_conditions=candidate.entry_conditions,
        entry_evidence=entry_evidence,
    )
    result_value = (
        result.get("retcode") if isinstance(result, dict)
        else getattr(result, "retcode", None)
    )
    append_trade_event(
        "DECISION_EXECUTION_RESULT",
        decision_id,
        candidate_id=candidate_id,
        strategy=STRATEGY_ID,
        retcode=result_value,
        comment=(
            result.get("comment") if isinstance(result, dict)
            else getattr(result, "comment", None)
        ),
        order_ticket=(
            result.get("order") if isinstance(result, dict)
            else getattr(result, "order", None)
        ),
        deal_ticket=(
            result.get("deal") if isinstance(result, dict)
            else getattr(result, "deal", None)
        ),
        fill_price=(
            result.get("price") if isinstance(result, dict)
            else getattr(result, "price", None)
        ),
        fill_volume=(
            result.get("volume") if isinstance(result, dict)
            else getattr(result, "volume", None)
        ),
    )
    if result_value != getattr(mt5, "TRADE_RETCODE_DONE", None):
        print(f"TSM execution not filled: retcode={result_value}")
        return

    if isinstance(result, dict):
        order_ticket = result.get("order")
        filled_lot = float(result.get("volume") or lot)
        fill_price = float(result.get("price") or entry_price)
    else:
        order_ticket = getattr(result, "order", None)
        filled_lot = get_filled_volume(result, lot)
        fill_price = float(getattr(result, "price", 0) or entry_price)

    order_ticket = int(order_ticket or 0)
    if order_ticket <= 0:
        append_trade_event(
            "TRADE_OPEN_RECORD_FAILED",
            decision_id,
            candidate_id=candidate_id,
            strategy=STRATEGY_ID,
            reason="FILLED_ORDER_TICKET_MISSING",
            deal_ticket=(
                result.get("deal") if isinstance(result, dict)
                else getattr(result, "deal", None)
            ),
        )
        print("TSM fill reported but order ticket was unavailable; trade record not written")
        return

    realized_risk = compute_realized_risk_percent(
        lot=filled_lot,
        entry_price=fill_price,
        sl_price=stop_price,
        balance=balance,
        symbol=symbol,
    )
    record_trade_open(
        ticket=order_ticket,
        strategy=STRATEGY_ID,
        direction=candidate.signal,
        lot=filled_lot,
        risk_percent=realized_risk,
        entry_price=fill_price,
        sl=stop_price,
        tp=target_price,
        symbol=symbol,
        meta={
            "candidate_id": candidate_id,
            "decision_id": decision_id,
            "strategy_version": STRATEGY_VERSION,
            "entry_reason": candidate.entry_reason,
            "entry_conditions": candidate.entry_conditions,
            "entry_evidence": entry_evidence,
        },
    )
    _register_trade_opened(STRATEGY_ID)
    _log_strategy_status(
        'TSM',
        'OPENED',
        'ORDER_FILLED',
        bar_time=candidate.decision_bar_time,
        signal=candidate.signal,
    )
    append_trade_event(
        "TRADE_OPENED",
        decision_id,
        candidate_id=candidate_id,
        strategy=STRATEGY_ID,
        ticket=order_ticket,
        volume=filled_lot,
        fill_price=fill_price,
        realized_risk_percent=realized_risk,
        entry_reason=candidate.entry_reason,
        entry_conditions=candidate.entry_conditions,
    )
    print(
        f"TSM TRADE OPENED | ticket={order_ticket} signal={candidate.signal} "
        f"lot={filled_lot:.3f} reason={candidate.entry_reason}"
    )


def _submit_live_strategy_plan(symbol: str, plan: dict) -> None:
    """Submit a structurally protected FER3ON +4 market plan."""
    from core.trading_execution import trading_execution_status
    from core.trade_event_ledger import (
        append_trade_event,
        create_trade_correlation_id,
    )

    strategy = str(plan["strategy"]).upper()
    signal = str(plan["signal"]).upper()
    candidate_id = str(plan["candidate_id"])
    decision_bar_time = str(plan["decision_bar_time"])

    def block(reason: str, **details) -> None:
        _log_strategy_status(
            strategy,
            'BLOCKED',
            reason,
            bar_time=decision_bar_time,
            signal=signal,
        )
        append_trade_event(
            "STRATEGY_CANDIDATE_BLOCKED",
            candidate_id,
            strategy=strategy,
            symbol=symbol,
            signal=signal,
            decision_bar_time=decision_bar_time,
            reason=reason,
            **details,
        )
        print(f"{strategy} blocked: {reason}")

    trading_allowed, trading_reason = trading_execution_status()
    if not trading_allowed:
        block("TRADING_EXECUTION_DISABLED", detail=trading_reason)
        return
    if not MT5_AVAILABLE or mt5 is None:
        block("MT5_UNAVAILABLE")
        return
    tick = mt5.symbol_info_tick(symbol)
    if tick is None:
        block("TICK_UNAVAILABLE")
        return

    spread = float(getattr(tick, "ask", 0.0)) - float(
        getattr(tick, "bid", 0.0)
    )
    if spread < 0 or spread > 0.60:
        block("SPREAD_LIMIT", spread=spread, max_spread=0.60)
        return
    if _cooldown_active_for(strategy):
        block("STRATEGY_COOLDOWN")
        return

    magic = magic_from_strategy(strategy)
    if magic <= 0:
        block("STRATEGY_MAGIC_UNAVAILABLE")
        return
    positions = mt5.positions_get(symbol=symbol)
    if positions is None:
        block("POSITION_STATE_UNAVAILABLE")
        return
    same_strategy_positions = sum(
        1 for position in positions
        if int(getattr(position, "magic", 0) or 0) == magic
    )
    position_limits = evaluate_position_limits(
        strategy=strategy,
        current_positions=same_strategy_positions,
        total_positions=len(positions),
    )
    if not position_limits.get("allowed", False):
        block(
            str(position_limits.get("reason") or "POSITION_LIMIT"),
            position_limits=position_limits,
        )
        return

    same_direction_count = sum(
        1 for position in positions
        if (
            signal == "BUY"
            and getattr(position, "type", None) == mt5.POSITION_TYPE_BUY
        ) or (
            signal == "SELL"
            and getattr(position, "type", None) == mt5.POSITION_TYPE_SELL
        )
    )
    if same_direction_count >= MAX_SAME_DIRECTION_POSITIONS:
        block("MAX_SAME_DIRECTION_POSITIONS", count=same_direction_count)
        return

    now = datetime.now(timezone.utc)
    market_regime = detect_market_regime(symbol)
    loss_pause = evaluate_loss_pause(
        {
            "symbol": symbol,
            "strategy": strategy,
            "signal": signal,
            "decision_bar_time": decision_bar_time,
        },
        market_regime=market_regime,
        now=now,
    )
    if not loss_pause.get("trading_allowed", True):
        block("LOSS_PAUSE_GUARD", loss_pause_reason=loss_pause.get("reason"))
        return

    balance = _live_account_balance()
    if balance is None:
        block("ACCOUNT_BALANCE_UNAVAILABLE")
        return
    sync_portfolio_equity(balance)
    reward_risk = float(plan["reward_risk"])
    risk_decision = evaluate_risk(
        strategy=strategy,
        direction=signal,
        requested_risk_percent=MIN_EFFECTIVE_RISK_PERCENT,
        candidate_meta={
            "symbol": symbol,
            "rr_ratio": reward_risk,
            "candidate_id": candidate_id,
        },
    )
    if not risk_decision.approved:
        block(
            risk_decision.rejection_reason or "PORTFOLIO_RISK_REJECTED",
            risk_notes=risk_decision.notes,
        )
        return
    risk_percent = float(
        risk_decision.final_risk_percent or MIN_EFFECTIVE_RISK_PERCENT
    )

    entry_price = float(
        getattr(tick, "ask" if signal == "BUY" else "bid", 0.0) or 0.0
    )
    stop_price = float(plan["stop_price"])
    if entry_price <= 0 or (
        signal == "BUY" and stop_price >= entry_price
    ) or (
        signal == "SELL" and stop_price <= entry_price
    ):
        block("INVALID_STRUCTURAL_STOP_GEOMETRY")
        return
    sl_dist = abs(entry_price - stop_price)
    tp_dist = reward_risk * sl_dist
    if reward_risk < MIN_RR_RATIO:
        block(
            "PLANNED_RR_BELOW_MINIMUM",
            rr_ratio=reward_risk,
            minimum_rr=MIN_RR_RATIO,
        )
        return

    preliminary_request = _build_order_request(
        signal,
        0.01,
        sl_dist,
        tp_dist,
        atr=float(plan["atr"]),
        strategy=strategy,
        tick=tick,
        structural_stop=True,
    )
    if not preliminary_request.get("valid", True):
        block(
            str(preliminary_request.get("reason") or "INVALID_ORDER_REQUEST")
        )
        return
    entry_price = float(preliminary_request.get("price", 0.0) or 0.0)
    stop_price = float(preliminary_request.get("sl", 0.0) or 0.0)
    target_price = float(preliminary_request.get("tp", 0.0) or 0.0)
    if entry_price <= 0 or stop_price <= 0 or target_price <= 0:
        block("INVALID_FINALIZED_ORDER_GEOMETRY")
        return
    sl_dist = abs(entry_price - stop_price)
    tp_dist = abs(target_price - entry_price)
    final_rr = _finalized_reward_risk(entry_price, stop_price, target_price)
    if final_rr < MIN_RR_RATIO:
        block(
            "FINALIZED_RR_BELOW_MINIMUM",
            sl_distance=sl_dist,
            tp_distance=tp_dist,
            rr_ratio=final_rr,
            minimum_rr=MIN_RR_RATIO,
        )
        return

    session = get_session(now.hour)
    quality_score = 75.0
    lot, raw_lot, adjustments = calculate_smart_lot(
        balance=balance,
        risk_percent=risk_percent,
        sl_dist=sl_dist,
        symbol=symbol,
        quality_score=quality_score,
        session=session,
        recovery_mode=False,
        exec_grade="B",
        ai_score=50,
        brain_score=50,
        session_score=50,
        aggression_mode="SMART",
        strategy=strategy,
        market_regime=market_regime,
        size_mode="REDUCED",
        structural_stop=True,
    )
    lot = min(float(lot), float(MAX_LOT))
    if lot <= 0:
        block(
            "POSITION_SIZING_REJECTED",
            raw_lot=raw_lot,
            sizing_adjustments=adjustments,
        )
        return
    preliminary_request["volume"] = lot

    decision_id = create_trade_correlation_id(
        symbol=symbol,
        strategy=strategy,
        signal=signal,
        decision_bar_time=decision_bar_time,
        entry_price=entry_price,
        stop_loss=stop_price,
        take_profit=target_price,
    )
    conditions = list(plan["entry_conditions"])
    entry_reason = str(plan["entry_reason"])
    entry_evidence = dict(plan["evidence"])
    entry_evidence.update({
        "candidate_id": candidate_id,
        "decision_id": decision_id,
        "finalized_stop_price": stop_price,
        "finalized_target_price": target_price,
        "finalized_rr": final_rr,
        "spread_at_decision": spread,
        "market_regime": market_regime,
        "risk_percent": risk_percent,
        "lot": lot,
    })
    append_trade_event(
        "DECISION",
        decision_id,
        candidate_id=candidate_id,
        symbol=symbol,
        strategy=strategy,
        signal=signal,
        decision_bar_time=decision_bar_time,
        entry_price=entry_price,
        stop_loss=stop_price,
        take_profit=target_price,
        risk_percent=risk_percent,
        volume=lot,
        entry_reason=entry_reason,
        entry_conditions=conditions,
        entry_evidence=entry_evidence,
    )

    result = execute_trade(
        request=preliminary_request,
        strategy=strategy,
        signal=signal,
        lot=lot,
        sl_dist=sl_dist,
        tp_dist=tp_dist,
        rr_ratio=final_rr,
        risk_percent=risk_percent,
        exec_grade="B",
        final_brain={"final_score": quality_score},
        quality_score=quality_score,
        confidence={"pct": quality_score},
        market_regime=market_regime,
        atr=float(plan["atr"]),
        session=session,
        magic=magic,
        size_mode="REDUCED",
        decision_id=decision_id,
        stop_diagnostics={
            "selected_stop_source": "structure",
            "selected_stop_anchor": {
                "time": plan.get("stop_anchor_time"),
                "price": plan.get("stop_anchor_price"),
            },
            "stop_selection_reason": stop_plan.selection_reason,
            "stop_timeframe": "M15",
            "structure_buffer": plan.get("stop_buffer"),
        },
        entry_reason=entry_reason,
        entry_conditions=conditions,
        entry_evidence=entry_evidence,
    )
    result_value = (
        result.get("retcode") if isinstance(result, dict)
        else getattr(result, "retcode", None)
    )
    append_trade_event(
        "DECISION_EXECUTION_RESULT",
        decision_id,
        candidate_id=candidate_id,
        strategy=strategy,
        retcode=result_value,
        comment=(
            result.get("comment") if isinstance(result, dict)
            else getattr(result, "comment", None)
        ),
        order_ticket=(
            result.get("order") if isinstance(result, dict)
            else getattr(result, "order", None)
        ),
        deal_ticket=(
            result.get("deal") if isinstance(result, dict)
            else getattr(result, "deal", None)
        ),
        fill_price=(
            result.get("price") if isinstance(result, dict)
            else getattr(result, "price", None)
        ),
        fill_volume=(
            result.get("volume") if isinstance(result, dict)
            else getattr(result, "volume", None)
        ),
    )
    if result_value != getattr(mt5, "TRADE_RETCODE_DONE", None):
        print(
            f"{strategy} execution not filled: retcode={result_value} "
            f"comment={getattr(result, 'comment', None)}"
        )
        return

    order_ticket = int(
        (result.get("order", 0) if isinstance(result, dict)
         else getattr(result, "order", 0)) or 0
    )
    if order_ticket <= 0:
        append_trade_event(
            "TRADE_OPEN_RECORD_FAILED",
            decision_id,
            candidate_id=candidate_id,
            strategy=strategy,
            reason="FILLED_ORDER_TICKET_MISSING",
        )
        print(f"{strategy} fill reported without an order ticket")
        return

    filled_lot = get_filled_volume(result, lot)
    fill_price = float(
        (result.get("price", 0.0) if isinstance(result, dict)
         else getattr(result, "price", 0.0)) or entry_price
    )
    realized_risk = compute_realized_risk_percent(
        lot=filled_lot,
        entry_price=fill_price,
        sl_price=stop_price,
        balance=balance,
        symbol=symbol,
    )
    record_trade_open(
        ticket=order_ticket,
        strategy=strategy,
        direction=signal,
        lot=filled_lot,
        risk_percent=realized_risk,
        entry_price=fill_price,
        sl=stop_price,
        tp=target_price,
        symbol=symbol,
        meta={
            "candidate_id": candidate_id,
            "decision_id": decision_id,
            "strategy_version": plan["strategy_version"],
            "entry_reason": entry_reason,
            "entry_conditions": conditions,
            "entry_evidence": entry_evidence,
        },
    )
    _register_trade_opened(strategy)
    _log_strategy_status(
        strategy,
        'OPENED',
        'ORDER_FILLED',
        bar_time=decision_bar_time,
        signal=signal,
    )
    append_trade_event(
        "TRADE_OPENED",
        decision_id,
        candidate_id=candidate_id,
        strategy=strategy,
        ticket=order_ticket,
        volume=filled_lot,
        fill_price=fill_price,
        realized_risk_percent=realized_risk,
        entry_reason=entry_reason,
        entry_conditions=conditions,
    )
    print(
        f"{strategy} TRADE OPENED | ticket={order_ticket} signal={signal} "
        f"lot={filled_lot:.3f} reason={entry_reason}"
    )


def _smc_snapshot_matches_m15_decision_bar(
    snapshot: dict,
    m15_open_time: int,
) -> bool:
    try:
        m5_open_time = int(snapshot.get('decision_bar_time'))
        return m5_open_time + 5 * 60 == int(m15_open_time) + 15 * 60
    except (TypeError, ValueError, OverflowError):
        return False


_last_plus4_bar_time = None


def _run_fer3on_plus4(symbol: str) -> None:
    global _last_plus4_bar_time

    if not FER3ON_PLUS4_RUNTIME_ENABLED:
        _log_strategy_status('FER3ON_PLUS4', 'DISABLED', 'RUNTIME_FLAG_FALSE')
        return
    if not MT5_AVAILABLE or mt5 is None:
        _log_strategy_status('FER3ON_PLUS4', 'BLOCKED', 'MT5_UNAVAILABLE')
        return
    m15_rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M15, 1, 512)
    if m15_rates is None or len(m15_rates) < 512:
        _log_strategy_status(
            'FER3ON_PLUS4',
            'WAIT',
            'CLOSED_M15_RATES_UNAVAILABLE',
        )
        print("FER3ON_PLUS4 skipped: CLOSED_M15_RATES_UNAVAILABLE")
        return
    decision_bar_time = int(m15_rates[-1]["time"])
    if decision_bar_time == _last_plus4_bar_time:
        _log_strategy_status(
            'FER3ON_PLUS4',
            'WAIT',
            'WAITING_FOR_NEW_M15_BAR',
            bar_time=decision_bar_time,
        )
        return
    _last_plus4_bar_time = decision_bar_time
    tick = mt5.symbol_info_tick(symbol)
    if tick is None:
        _log_strategy_status(
            'FER3ON_PLUS4',
            'WAIT',
            'TICK_UNAVAILABLE',
            bar_time=decision_bar_time,
        )
        print("FER3ON_PLUS4 skipped: TICK_UNAVAILABLE")
        return

    from core.bos_signal import build_bos_signal
    from core.fer3on_plus4_strategy import (
        STRATEGY_ID,
        STRATEGY_VERSION,
        StrategySignal,
        build_fer3on_plus4_candidate,
    )
    from core.impulse_retest_strategy import build_impulse_retest_candidate
    from core.trade_event_ledger import (
        append_trade_event,
        claim_candidate_record,
        create_candidate_id,
    )
    from core.tsm_strategy import build_tsm_candidate

    buy_entry = float(getattr(tick, "ask", 0.0) or 0.0)
    sell_entry = float(getattr(tick, "bid", 0.0) or 0.0)
    bar_time_text = mt5_timestamp_to_utc(
        decision_bar_time,
        _mt5_utc_offset_seconds or 0,
    )
    source_signals = []
    source_status = []

    snapshot = _build_live_snapshot(symbol, strategy="SMC")
    if snapshot.get("ready") is True:
        direction = str(snapshot.get("signal") or "").upper()
        source_entry = float(snapshot.get("entry_price") or 0.0)
        target = snapshot.get("tp_target_price")
        if not _smc_snapshot_matches_m15_decision_bar(
            snapshot,
            decision_bar_time,
        ):
            source_status.append("SMC=WAIT:DECISION_BAR_MISMATCH")
            print("FER3ON_PLUS4 skipped SMC source: DECISION_BAR_MISMATCH")
        elif direction in {"BUY", "SELL"} and source_entry > 0 and target:
            reward_distance = abs(float(target) - source_entry)
            entry = buy_entry if direction == "BUY" else sell_entry
            source_signals.append(
                StrategySignal(
                    strategy="SMC",
                    signal=direction,
                    entry_price=entry,
                    target_price=(
                        entry + reward_distance
                        if direction == "BUY"
                        else entry - reward_distance
                    ),
                    decision_bar_time=bar_time_text,
                )
            )
            source_status.append(f"SMC=SIGNAL:{direction}")
        else:
            source_status.append("SMC=WAIT:INVALID_SIGNAL_OR_TARGET")
    else:
        source_status.append(
            f"SMC=WAIT:{snapshot.get('reason', 'NO_RUNTIME_SNAPSHOT')}"
        )

    if IMPULSE_RETEST_RUNTIME_ENABLED:
        impulse, impulse_reason = build_impulse_retest_candidate(
            m15_rates,
            buy_entry=buy_entry,
            sell_entry=sell_entry,
        )
        if impulse is not None and impulse.decision_bar_time == bar_time_text:
            source_signals.append(
                StrategySignal(
                    strategy="IMPULSE_RETEST",
                    signal=impulse.signal,
                    entry_price=impulse.entry_price,
                    target_price=impulse.target_price,
                    decision_bar_time=impulse.decision_bar_time,
                )
            )
            source_status.append(f"IMPULSE_RETEST=SIGNAL:{impulse.signal}")
        else:
            source_status.append(f"IMPULSE_RETEST=WAIT:{impulse_reason}")
    else:
        source_status.append("IMPULSE_RETEST=DISABLED")

    if TSM_RUNTIME_ENABLED:
        tsm_context, tsm_context_error = _load_tsm_context_rates(
            symbol,
            decision_bar_time,
        )
        if tsm_context is None:
            tsm, tsm_reason = None, tsm_context_error
        else:
            tsm_m5_rates, tsm_h1_rates, tsm_d1_rates = tsm_context
            tsm, tsm_reason = build_tsm_candidate(
                m15_rates,
                buy_entry=buy_entry,
                sell_entry=sell_entry,
                m5_rates=tsm_m5_rates,
                h1_rates=tsm_h1_rates,
                d1_rates=tsm_d1_rates,
            )
        if tsm is not None and tsm.decision_bar_time == bar_time_text:
            source_signals.append(
                StrategySignal(
                    strategy="TSM",
                    signal=tsm.signal,
                    entry_price=tsm.entry_price,
                    target_price=tsm.target_price,
                    decision_bar_time=tsm.decision_bar_time,
                )
            )
            source_status.append(f"TSM=SIGNAL:{tsm.signal}")
        else:
            source_status.append(f"TSM=WAIT:{tsm_reason}")
    else:
        source_status.append("TSM=DISABLED")

    bos, bos_reason = build_bos_signal(
        m15_rates,
        buy_entry=buy_entry,
        sell_entry=sell_entry,
    )
    if bos is not None and bos.decision_bar_time == bar_time_text:
        source_signals.append(
            StrategySignal(
                strategy="BOS",
                signal=bos.signal,
                entry_price=bos.entry_price,
                target_price=bos.target_price,
                decision_bar_time=bos.decision_bar_time,
            )
        )
        source_status.append(f"BOS=SIGNAL:{bos.signal}")
    else:
        source_status.append(f"BOS=WAIT:{bos_reason}")

    candidate, reason = build_fer3on_plus4_candidate(
        source_signals,
        m15_rates,
    )
    active_sources = ",".join(
        f"{item.strategy}:{item.signal}" for item in source_signals
    ) or "NONE"
    if candidate is None:
        _log_strategy_status(
            'FER3ON_PLUS4',
            'WAIT',
            reason,
            bar_time=bar_time_text,
            details=(
                f"active_sources={active_sources};"
                f"source_checks={';'.join(source_status)}"
            ),
        )
        print(f"FER3ON_PLUS4 skipped: {reason}")
        return
    _log_strategy_status(
        'FER3ON_PLUS4',
        'SIGNAL',
        reason,
        bar_time=bar_time_text,
        signal=candidate.signal,
        details=f"active_sources={active_sources};selected={candidate.selected_plan_strategy}",
    )
    candidate_id = create_candidate_id(
        symbol=symbol,
        strategy=STRATEGY_ID,
        signal=candidate.signal,
        decision_bar_time=bar_time_text,
    )
    candidate_record = {
        "candidate_id": candidate_id,
        "strategy": STRATEGY_ID,
        "strategy_version": STRATEGY_VERSION,
        "symbol": symbol,
        "timeframe": "M15",
        "decision_bar_time": bar_time_text,
        "signal": candidate.signal,
        "status": "SIGNAL",
        "reason": reason,
        "entry_reason": "FER3ON_PLUS4: TWO_OR_MORE_SOURCE_SIGNALS",
        "entry_conditions": list(candidate.supporting_signals),
        "entry_evidence": candidate.evidence(),
        "logged_at": datetime.now(timezone.utc).isoformat(),
    }
    if not claim_candidate_record(
        "data/analytics/fer3on_plus4/candidates.jsonl", candidate_record
    ):
        return
    append_trade_event(
        "STRATEGY_CANDIDATE",
        candidate_id,
        strategy=STRATEGY_ID,
        strategy_version=STRATEGY_VERSION,
        symbol=symbol,
        signal=candidate.signal,
        decision_bar_time=bar_time_text,
        entry_reason="FER3ON_PLUS4: TWO_OR_MORE_SOURCE_SIGNALS",
        entry_conditions=list(candidate.supporting_signals),
        entry_evidence=candidate.evidence(),
    )
    _submit_live_strategy_plan(
        symbol,
        {
            "strategy": STRATEGY_ID,
            "strategy_version": STRATEGY_VERSION,
            "candidate_id": candidate_id,
            "signal": candidate.signal,
            "decision_bar_time": bar_time_text,
            "entry_price": candidate.entry_price,
            "stop_price": candidate.stop_price,
            "reward_risk": candidate.reward_risk,
            "atr": float(calculate_atr(m15_rates) or 0.0),
            "stop_anchor_time": candidate.stop_anchor_time,
            "stop_anchor_price": candidate.stop_anchor_price,
            "stop_buffer": candidate.stop_buffer,
            "entry_reason": "FER3ON_PLUS4: TWO_OR_MORE_SOURCE_SIGNALS",
            "entry_conditions": list(candidate.supporting_signals),
            "evidence": candidate.evidence(),
        },
    )


def _log_position_management(cycle: int, decisions: list) -> None:
    """One line per cycle describing what position management did, or why not.

    Prints nothing when no position is open (decisions is empty).
    """
    if not decisions:
        return
    parts = []
    for item in decisions:
        detail = f" ({item['detail']})" if item.get('detail') else ""
        parts.append(
            f"#{item['ticket']} {item['strategy']} {item['side']} "
            f"SL {item['sl_before']:.2f}->{item['sl_after']:.2f} "
            f"{item['action']}:{item['reason']}{detail}"
        )
    print(f"[POSITION_MGMT] cycle={cycle} open={len(decisions)} | " + " | ".join(parts))


def _management_atr(symbol: str) -> float:
    """M5 ATR for open-position management.

    Same source as snapshot['management_atr'] in _build_live_snapshot
    (ATR of the last 120 closed M5 bars), read directly so that management
    does not depend on a snapshot being built on this cycle.
    """
    try:
        if mt5 is None:
            return 0.0
        rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M5, 1, 120)
        if rates is None or len(rates) < 30:
            return 0.0
        return float(calculate_atr(rates) or 0.0)
    except Exception:
        return 0.0


def _run_cycle_position_management(counter: int, snapshot: dict | None = None) -> bool:
    """Manage open positions once per cycle. True when management is healthy.

    Called at the top of every cycle, before every early return, so an open
    position is still managed on a cycle that ends at the weekly-close guard,
    at the SMC pending-order guard, or at the entry readiness gate.
    """
    atr = 0.0
    if snapshot:
        atr = float(
            snapshot.get('management_atr', snapshot.get('atr', 0.0)) or 0.0
        )
    if atr <= 0:
        atr = _management_atr(SYMBOL)
    result = manage_open_positions(SYMBOL, atr)
    _log_position_management(counter, result.get('decisions') or [])
    if not result.get('ok'):
        print(
            f"⚠️ POSITION_MANAGER_DEGRADED | "
            f"errors={result.get('errors', [])}"
        )
        return False
    return True


def _run_cycle_close_sync() -> dict:
    """Sync MT5 closed deals and the reports that follow a close, once per cycle.

    Called at the top of every cycle, before every early return, so a trade
    that closes on a cycle with no entry signal is still written into
    data/history, still reaches the loss-pause counter and still leaves
    open_trades. It used to sit after the entry readiness gate, so a close in
    a no-signal cycle was only picked up at the next restart.

    Returns the sync result. `error` set means this cycle must not trade.
    """
    try:
        history_sync = sync_mt5_history()
        if history_sync.get('error'):
            raise RuntimeError(history_sync['error'])
        _register_confirmed_close_events(history_sync)
        if history_sync.get('close_events'):
            try:
                from core.exit_manager import resolve_exit_outcomes
                _exit_result = resolve_exit_outcomes(_resolver_candles_cache)
                if not _exit_result.get('ok'):
                    print(
                        '[EXIT_SHADOW] Outcome resolver deferred: '
                        f"{_exit_result.get('reason', 'unknown reason')}"
                    )
            except Exception as _exit_shadow_error:
                print(
                    f'⚠️ EXIT_SHADOW_RESOLUTION_FAILED: '
                    f'{_exit_shadow_error}'
                )
            try:
                sync_csv_to_truth_layer()
                from analytics.truth_layer import persist_daily_report
                from analytics.setup_analyzer import persist_setup_analysis_report
                persist_daily_report()
                _setup_report = persist_setup_analysis_report()
                print(
                    '[TRADE_ANALYTICS] close outcomes updated | '
                    f"closed={len(history_sync['close_events'])} "
                    f"strategies={len(_setup_report.get('strategies', {}))}"
                )
            except Exception as _analytics_error:
                print(f'⚠️ TRADE_ANALYTICS_REFRESH_FAILED: {_analytics_error}')
            try:
                from analytics.shadow_system_report import persist_shadow_system_report
                shadow_report = persist_shadow_system_report()
                print(
                    '[SHADOW_SYSTEM_REVIEW] refreshed after close | '
                    f"decisions_due={shadow_report['summary']['decision_required_count']}"
                )
            except Exception as _shadow_report_error:
                print(
                    '⚠️ SHADOW_SYSTEM_REVIEW_FAILED after close: '
                    f'{_shadow_report_error}'
                )
    except Exception as exc:
        print(f'🛑 CLOSE_SYNC_BLOCK | cannot confirm recent MT5 closes: {exc}')
        return {'error': str(exc), 'close_events': []}
    return history_sync


def _run_cycle_pending_fill_register() -> None:
    """Record any captured SMC limit order that has filled, once per cycle.

    An SMC entry is a pending LIMIT order, so nothing records it at placement.
    Called at the top of every cycle, before the close sync and the position
    reconcile: a filled limit trade then gets its open-time row and its
    open_trades entry with the real risk before the reconcile could import the
    position with risk 0, and before a close in the same cycle could write a
    thin SYNC row for it.
    """
    try:
        pending_fills = register_filled_orders(SYMBOL)
    except Exception as exc:
        print(
            '⚠️ PENDING_FILL_REGISTER_FAILED: '
            f'{type(exc).__name__}: {exc}'
        )
        return
    if pending_fills.get('blocked'):
        print(f"🛑 PENDING_FILL_REGISTER_BLOCK | {pending_fills['blocked']}")
    if pending_fills.get('registered'):
        print(
            f"🧾 PENDING_FILL_REGISTERED | count={pending_fills['registered']}"
        )


def _run_cycle_position_reconcile() -> bool:
    """Reconcile open_trades with MT5's real position list, once per cycle.

    Called at the top of every cycle, before every early return, so a trade
    that closed on a cycle with no entry signal leaves open_trades instead of
    blocking every later trade with PER_STRATEGY_MAX_OPEN_HIT until the next
    restart. True when position state could be read and reconciled; False
    blocks entries for this cycle, as before.
    """
    if not MT5_AVAILABLE or mt5 is None:
        return True
    try:
        live_positions = mt5.positions_get(symbol=SYMBOL)
        if live_positions is None:
            print('🛑 RECONCILE_BLOCKED | MT5 position state unavailable')
            return False
        reconcile_result = reconcile_with_live_positions(live_positions)
    except Exception as exc:
        print(f'⚠️ reconcile_with_live_positions failed (non-fatal): {exc}')
        return True
    removed = reconcile_result.get('removed', 0)
    imported = reconcile_result.get('imported', 0)
    if removed:
        print(f'🔧 RECONCILE | removed {removed} stale open_trades entr{"y" if removed == 1 else "ies"} not found on live MT5 positions')
    if imported:
        print(f'🔧 RECONCILE | imported {imported} live MT5 position{"" if imported == 1 else "s"} missing from open_trades (e.g. after a restart)')
    return True


# =============================================================================
# RESILIENCE (unattended window): alerts, cycle crash guard, MT5 reconnect.
# None of this touches a trading decision: no strategy, entry, sizing or price
# logic is read or changed here.
# =============================================================================

_ALERT_STATE: dict[str, str] = {}
_MT5_RECONNECT_ATTEMPTS = 0


def _alert(tag: str, state: str, message: str = '') -> None:
    """Send one Telegram message per state change; a repeated state stays quiet.

    An unconfigured Telegram bot sends nothing: send_telegram_message prints
    one "not configured" line and returns False.
    """
    if _ALERT_STATE.get(tag) == state:
        return
    _ALERT_STATE[tag] = state
    if message:
        send_telegram_message(message)


def _ensure_mt5_connection() -> None:
    """Re-initialise MT5 when the terminal dropped; one attempt per cycle.

    The retry cadence is the cycle itself (CHECK_INTERVAL, already in settings),
    so no new interval, cap or attempt count is introduced, and an attempt is
    never abandoned: the bot retries every cycle until MT5 answers again.
    """
    global _MT5_RECONNECT_ATTEMPTS
    if mt5_connection_alive():
        if _MT5_RECONNECT_ATTEMPTS:
            print(f'✅ MT5_RECONNECTED | after {_MT5_RECONNECT_ATTEMPTS} attempt(s)')
            _alert('mt5', 'up', f'✅ MT5 رجع اشتغل بعد {_MT5_RECONNECT_ATTEMPTS} محاولة')
            _MT5_RECONNECT_ATTEMPTS = 0
        return
    _MT5_RECONNECT_ATTEMPTS += 1
    _reconnected = reconnect_mt5()
    print(
        f'🔌 MT5_RECONNECT | attempt={_MT5_RECONNECT_ATTEMPTS} | '
        f'{"OK" if _reconnected else "FAILED"}'
    )
    if not _reconnected:
        _alert('mt5', 'down', '🛑 MT5 فصل — بحاول أوصل تاني كل دورة')
        return
    print(f'✅ MT5_RECONNECTED | after {_MT5_RECONNECT_ATTEMPTS} attempt(s)')
    _alert('mt5', 'up', f'✅ MT5 رجع اشتغل بعد {_MT5_RECONNECT_ATTEMPTS} محاولة')
    _MT5_RECONNECT_ATTEMPTS = 0


def _handle_cycle_exception(exc: BaseException, counter: int) -> None:
    """Log one unexpected cycle failure; that cycle is skipped, the bot lives on.

    KeyboardInterrupt and SystemExit are not Exception subclasses, so they still
    stop the bot. If the failure came after an order was sent but before its row
    was written, the next cycle's _run_cycle_position_reconcile imports that live
    MT5 position into open_trades with risk_percent 0.0
    (meta.source=reconcile_import), so the position is tracked from the next
    cycle; if MT5 is unreachable at that moment RECONCILE_BLOCKED prints instead
    and entries stay blocked until MT5 answers.
    """
    print(f'🛑 CYCLE_EXCEPTION | cycle={counter} | {type(exc).__name__}: {exc}')
    traceback.print_exc()
    _alert(
        'cycle_exception',
        f'{type(exc).__name__}: {exc}',
        f'🛑 دورة وقعت بخطأ والبوت كمل: {type(exc).__name__}: {exc}',
    )


def main():
    print('=' * 60)
    print('   FER3ON-AI-V3-PLUS-PLUS-PLUS')
    print(f'   إعداد التشغيل | {MAX_DAILY_TRADES} صفقة يومياً')
    print('=' * 60)
    print(f"Time: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')} UTC")
    print(f'MT5 available: {MT5_AVAILABLE}')
    print(f'Shadow-only runtime: {SHADOW_ONLY_RUNTIME} | max cycles: {SHADOW_RUN_MAX_CYCLES or "unlimited"}')

    try:
        if not connect_mt5():
            print('🛑 MT5 connection failed (order execution unavailable)')
    except Exception as exc:
        print(f'MT5 connect warning: {exc}')

    from core.trading_execution import trading_execution_status
    _orders_allowed, _orders_reason = trading_execution_status()
    print(
        f'Order execution: '
        f'{"ENABLED" if _orders_allowed else "BLOCKED"} ({_orders_reason})'
    )

    startup_balance = _live_account_balance()
    if startup_balance is None:
        print('Account balance: unavailable (new orders blocked by risk controls)')
    else:
        print(f'Account balance: ${startup_balance:.2f} (MT5)')
        sync_portfolio_equity(startup_balance)
    _balance_text = f'${startup_balance:.2f}' if startup_balance is not None else 'مش متاح'
    _startup_account = mt5.account_info() if MT5_AVAILABLE else None
    send_telegram_message(
        '▶️ البوت اشتغل | '
        f"حساب {getattr(_startup_account, 'login', '?')} | "
        f'رصيد {_balance_text} | '
        f"MT5 {'متصل' if mt5_connection_alive() else 'مش متصل'} | {BUILD_ID}"
    )
    print(f'Max daily trades: {MAX_DAILY_TRADES}')
    print(f'Testing mode lot caps: {TESTING_MODE_LOT_CAPS}')

    # FIXED: إظهار broker minimum stop distance عند التشغيل
    broker_min = _get_broker_min_stop()
    print(f'Broker XAUUSD min stop distance: {broker_min:.5f} ({broker_min / 0.01:.0f} points)')

    try:
        startup_result = run_startup_check()
        print(f"Startup check: {startup_result.get('startup_status', 'unknown')}")
    except Exception as exc:
        print(f'Startup check skipped: {exc}')
        startup_result = {}

    # FIX: production_ready must reflect genuine system health, not "did a
    # trade get approved this specific heartbeat". Both run_watchdog_cycle()
    # call sites below used to tie production_ready to per-cycle trade
    # approval (one hardcoded to False outright on the loss-pause-guard
    # path) — since most heartbeats correctly reject a trade (that's
    # normal, not a health problem), this made the watchdog report
    # DEGRADED/STARTUP_BLOCK on nearly every single cycle, burying any
    # genuine health signal in constant false-alarm noise.
    _system_startup_ready = startup_result.get('startup_status') == 'SYSTEM_READY'

    # [FER3ON-FIX-2026-08-21] ACCOUNT SCOPE — لازم قبل أي قراءة لـ
    # loss_pause_guard.json أو adaptive_state.json، عشان لو الحساب اتغيّر
    # (ديمو جديد مثلًا) نصفّر العدّادات القديمة قبل ما تأثر على أول دورة.
    try:
        from core.account_scope import ensure_account_scope
        ensure_account_scope()
    except Exception as exc:
        print(f'Account-scope check warning: {exc}')

    try:
        sync_mt5_history()
        update_certification_progress()
    except Exception as exc:
        print(f'History/bootstrap sync warning: {exc}')

    # =========================================================================
    # الإصلاح #1 (حرج): ربط Quant Engine بالصفقات الحقيقية
    # trades.csv يحتوي الصفقات الفعلية — truth_layer كان فارغًا منها.
    # هذا الجسر يُغذّي truth_layer بكل الصفقات المُغلقة من CSV
    # حتى تعمل ميزات V6 (tier, risk_multiplier) بشكل صحيح.
    # =========================================================================
    try:
        sync_csv_to_truth_layer()
    except Exception as exc:
        print(f'⚠️ CSV→TruthLayer sync warning: {exc}')
    try:
        from analytics.truth_layer import persist_daily_report
        from analytics.setup_analyzer import persist_setup_analysis_report
        persist_daily_report()
        setup_report = persist_setup_analysis_report()
        print(
            '[TRADE_ANALYTICS] refreshed from Truth Layer | '
            f"strategies={len(setup_report.get('strategies', {}))}"
        )
    except Exception as exc:
        print(f'⚠️ TRADE_ANALYTICS_REFRESH_FAILED (startup): {exc}')
    try:
        from analytics.shadow_system_report import persist_shadow_system_report
        shadow_report = persist_shadow_system_report()
        print(
            '[SHADOW_SYSTEM_REVIEW] refreshed | '
            f"systems={shadow_report['summary']['system_count']} "
            f"decisions_due={shadow_report['summary']['decision_required_count']}"
        )
    except Exception as exc:
        print(f'⚠️ SHADOW_SYSTEM_REVIEW_FAILED (startup): {exc}')

    print('Entering trading loop. Press Ctrl+C to stop.')
    print('=' * 60)

    counter = 0
    
    # [PHASE1E] Initialize Unified Strategy Bridge (supports all strategies)
    unified_bridge = None
    if _BRIDGE_AVAILABLE:
        try:
            unified_bridge = UnifiedStrategyBridge()
        except Exception as _bridge_init_err:
            print(f"[PHASE1E] Bridge init warning: {_bridge_init_err}")
    
    try:
        while True:
            if SHADOW_RUN_MAX_CYCLES and counter >= SHADOW_RUN_MAX_CYCLES:
                print(f'Runtime cycle limit reached: {counter}. Exiting safely.')
                break
            counter += 1
            loop_start = time.time()
            try:
                _ensure_mt5_connection()
                now = datetime.now(timezone.utc)
                weekly_market_close_blocked = is_weekly_market_close_blocked(now)
                tick = mt5.symbol_info_tick(SYMBOL) if mt5 is not None else None
                observed_tick_age_seconds = _observe_tick_freshness(
                    tick,
                    time.monotonic(),
                )
                tick_error = None
                if tick is None:
                    from core.mt5_compat import mt5_last_error_text

                    tick_error = mt5_last_error_text()
                try:
                    symbol_info = mt5.symbol_info(SYMBOL) if mt5 is not None else None
                except Exception as symbol_info_error:
                    symbol_info = None
                    print(
                        "[MARKET_STATUS_QUERY_FAILED] "
                        f"{type(symbol_info_error).__name__}: {symbol_info_error}"
                    )
                _refresh_mt5_utc_offset(tick, now)

                if not weekly_market_close_blocked:
                    try:
                        from core.daily_trade_manager import manage_daily_positions
                        manage_daily_positions(SYMBOL)
                    except Exception as _daily_management_error:
                        print(f'⚠️ DAILY_POSITION_MANAGEMENT_ERROR (non-fatal): {_daily_management_error}')

                _print_minute_report(
                    counter,
                    now,
                    tick,
                    tick_error,
                    symbol_info,
                    weekly_market_close_blocked,
                    observed_tick_age_seconds,
                )

                # Open-position management runs here, at the top of the cycle and
                # before every early return below: the weekly-close guard, the SMC
                # pending-order guard and the entry readiness gate. It used to sit
                # after the weekly-close guard, so every cycle from Friday 22:00
                # Cairo to Monday 00:00 Cairo `continue`d past it and an open
                # position got no break-even, trailing or TP-ladder management for
                # the whole weekend.
                _management_ok = _run_cycle_position_management(counter)

                # Closed deals and position state are synced here too, at the top
                # of the cycle and before every early return below. They used to
                # sit after the entry readiness gate, so a trade that closed on a
                # cycle with no entry signal stayed OPEN in data/history and in
                # open_trades, and its loss never reached the loss-pause counter,
                # until the next restart. Entry evaluation still stays behind the
                # gate. A captured SMC limit order that has filled is registered
                # just above both, so its open-time row exists before the close
                # sync could write a thin SYNC row for it.
                _run_cycle_pending_fill_register()
                history_sync = _run_cycle_close_sync()
                _reconcile_ok = _run_cycle_position_reconcile()

                if weekly_market_close_blocked:
                    try:
                        from core.weekly_close_manager import (
                            close_bot_positions_for_weekly_close,
                        )

                        weekly_close_result = close_bot_positions_for_weekly_close(
                            symbol=SYMBOL,
                            now=now,
                            mt5_module=mt5,
                            mt5_available=MT5_AVAILABLE,
                        )
                        if (
                            weekly_close_result.get("closed_positions")
                            or weekly_close_result.get("cancelled_orders")
                            or weekly_close_result.get("errors")
                            or weekly_close_result.get("report_unresolved")
                        ):
                            print(
                                "[WEEKLY_CLOSE] "
                                f"closed={weekly_close_result.get('closed_positions', 0)} "
                                f"cancelled_pending="
                                f"{weekly_close_result.get('cancelled_orders', 0)} "
                                f"remaining="
                                f"{weekly_close_result.get('remaining_positions', [])} "
                                f"errors={weekly_close_result.get('errors', [])}"
                            )
                        if weekly_close_result.get("closed_positions"):
                            try:
                                weekly_history_sync = sync_mt5_history()
                                if weekly_history_sync.get("error"):
                                    print(
                                        "[WEEKLY_CLOSE] history sync failed: "
                                        f"{weekly_history_sync['error']}"
                                    )
                                else:
                                    _register_confirmed_close_events(
                                        weekly_history_sync
                                    )
                            except Exception as weekly_sync_error:
                                print(
                                    "[WEEKLY_CLOSE] history sync exception: "
                                    f"{type(weekly_sync_error).__name__}: "
                                    f"{weekly_sync_error}"
                                )
                    except Exception as weekly_close_error:
                        print(
                            "[WEEKLY_CLOSE] execution failed: "
                            f"{type(weekly_close_error).__name__}: {weekly_close_error}"
                        )
                    print(
                        '🛑 WEEKLY_MARKET_CLOSE_BLOCK | '
                        'new entries are blocked; bot positions are liquidated from '
                        'Friday 22:00 Cairo ahead of the 23:00 close'
                    )
                    _alert(
                        'entry_block', 'WEEKLY_CLOSE',
                        '🛑 السوق مقفول (ويك إند) — الدخول متوقف لحد ما يفتح',
                    )
                    time.sleep(CHECK_INTERVAL)
                    continue

                if MT5_AVAILABLE:
                    pending_state = cancel_invalidated_smc_pending_orders(SYMBOL, tick)
                    if not pending_state.get('ok'):
                        print(
                            '🛑 SMC_PENDING_MANAGEMENT_BLOCK | '
                            f"{pending_state.get('reason', 'UNKNOWN')}"
                        )
                        _alert(
                            'entry_block',
                            f'SMC_PENDING:{pending_state.get("reason", "UNKNOWN")}',
                            '🛑 الدخول متوقف: مش قادر أدير أوامر SMC المعلقة',
                        )
                        time.sleep(CHECK_INTERVAL)
                        continue
                    if pending_state.get('cancelled'):
                        print(
                            f"🧹 SMC_PENDING_INVALIDATED | "
                            f"cancelled={pending_state['cancelled']}"
                        )

                try:
                    _run_impulse_retest(SYMBOL)
                except Exception as _impulse_retest_error:
                    print(
                        '🛑 IMPULSE_RETEST_RUNTIME_ERROR | '
                        f'{type(_impulse_retest_error).__name__}: {_impulse_retest_error}'
                    )
                try:
                    _run_tsm(SYMBOL)
                except Exception as _tsm_error:
                    print(
                        '🛑 TSM_RUNTIME_ERROR | '
                        f'{type(_tsm_error).__name__}: {_tsm_error}'
                    )
                try:
                    _run_fer3on_plus4(SYMBOL)
                except Exception as _plus4_error:
                    print(
                        '🛑 FER3ON_PLUS4_RUNTIME_ERROR | '
                        f'{type(_plus4_error).__name__}: {_plus4_error}'
                    )
                try:
                    _run_fer3on_plus2(SYMBOL)
                except Exception as _plus2_error:
                    print(
                        '🛑 FER3ON_PLUS2_RUNTIME_ERROR | '
                        f'{type(_plus2_error).__name__}: {_plus2_error}'
                    )

                snapshot = _build_live_snapshot(SYMBOL)
                primary_snapshot = snapshot
                _smc_details = primary_snapshot.get('smc_details') or {}
                _log_strategy_status(
                    'SMC',
                    'READY' if primary_snapshot.get('ready') else 'WAIT',
                    (
                        'PRIMARY_CANDIDATE_READY'
                        if primary_snapshot.get('ready')
                        else primary_snapshot.get('reason', 'NO_RUNTIME_SNAPSHOT')
                    ),
                    bar_time=primary_snapshot.get('decision_bar_time'),
                    signal=primary_snapshot.get('signal'),
                    details=(
                        f"grade={primary_snapshot.get('entry_grade', 'NONE')};"
                        f"bos={_smc_details.get('bos', 'N/A')};"
                        f"retest={_smc_details.get('retest', 'N/A')};"
                        f"sweep={_smc_details.get('sweep', 'N/A')};"
                        f"htf_aligned={_smc_details.get('higher_timeframe_aligned', 'N/A')}"
                    ),
                )
                snapshot = _select_strategy_snapshot(SYMBOL, snapshot)
                if snapshot is not primary_snapshot:
                    print('[STRATEGY_ROUTER] DAILY selected as directional fallback')

                # Management already ran at the top of this cycle
                # (_run_cycle_position_management, before the weekly-close guard).
                # Entry evaluation stays blocked when management is degraded, as
                # before.
                if not _management_ok:
                    time.sleep(CHECK_INTERVAL)
                    continue

                if not snapshot.get('ready'):
                    _skip_reason = snapshot.get('reason', 'NO_RUNTIME_SNAPSHOT')
                    print(f'V3+++ skipped: {_skip_reason}')
                    time.sleep(CHECK_INTERVAL)
                    continue

                if _MISSED_OPPORTUNITY_AVAILABLE:
                    try:
                        process_missed_opportunities(SYMBOL)
                    except Exception as _missed_eval_err:
                        print(f'⚠️ MISSED_OPPORTUNITY_EVAL_ERROR (non-fatal): {_missed_eval_err}')

                if counter % 60 == 0:
                    try:
                        from analytics.shadow_system_report import persist_shadow_system_report
                        persist_shadow_system_report()
                    except Exception as _shadow_review_refresh_error:
                        print(
                            '⚠️ SHADOW_SYSTEM_REVIEW_REFRESH_FAILED (periodic): '
                            f'{_shadow_review_refresh_error}'
                        )
                    try:
                        from analytics.performance_drift import detect_performance_drift
                        from analytics.performance_repository import get_all_trades
                        drift = detect_performance_drift(
                            [vars(trade) if hasattr(trade, '__dict__') else trade for trade in get_all_trades()]
                        )
                        from analytics.shadow_context_collector import record_performance_snapshot
                        record_performance_snapshot(
                            [vars(trade) if hasattr(trade, '__dict__') else trade for trade in get_all_trades()],
                            drift_result=drift,
                        )
                        if drift.get('alert_count'):
                            print(f"⚠️ PERFORMANCE_DRIFT_SHADOW | alerts={drift['alert_count']}")
                    except Exception as _drift_err:
                        print(f'⚠️ PERFORMANCE_DRIFT_ERROR (non-fatal): {_drift_err}')

                # Proactive opportunity zones are prepared and logged only. They
                # never replace the live decision or reach the order executor.
                if counter % max(1, int(PROACTIVE_OPPORTUNITY_SCAN_INTERVAL)) == 0:
                    try:
                        from core.entry_controller import scan_opportunity_zones, log_entry_plan
                        if PROACTIVE_OPPORTUNITY_SCAN_ENABLED:
                            for _zone in scan_opportunity_zones(
                                symbol=SYMBOL,
                                rates=snapshot.get('rates'),
                                atr=snapshot.get('atr'),
                                structure_analysis=snapshot.get('structure_analysis'),
                                strategy=snapshot.get('strategy') or 'SMC',
                            ):
                                log_entry_plan(_zone)
                    except Exception as _zone_err:
                        print(f'⚠️ PROACTIVE_OPPORTUNITY_SCAN_ERROR (non-fatal): {_zone_err}')

                # =====================================================================
                # 🌑 SHADOW LEARNING ENGINE — استخراج رؤى من الإشارات المرفوضة
                # =====================================================================
                if _SHADOW_LEARNING_AVAILABLE and counter % 60 == 0:  # كل 60 دورة
                    try:
                        shadow_engine = ShadowLearningEngine()
                        shadow_result = shadow_engine.run()
                        if shadow_result.get('status') == 'success':
                            shadow_wr = shadow_result.get('observed_win_rate')
                            if shadow_wr is not None:
                                print(
                                    f"🌑 SHADOW_LEARNING | resolved="
                                    f"{shadow_result.get('signals_analyzed')} rejected signals "
                                    f"| observed_wr={shadow_wr:.2%}"
                                )
                        elif shadow_result.get('status') == 'insufficient_data':
                            print(
                                f"🌑 SHADOW_LEARNING | waiting for resolved candle outcomes "
                                f"(unresolved={shadow_result.get('unresolved_signals', 0)})"
                            )
                    except Exception as e:
                        print(f"⚠️ SHADOW_LEARNING_ERROR: {e}")

                # =====================================================================
                # 🎯 MULTI-DIMENSIONAL REGIME ANALYZER — تحديد السياق والاستراتيجية
                # =====================================================================
                recommended_strategy = snapshot.get('strategy', 'SMC')
                regime_confidence = 0.5
                regime_params = {}

                if _MULTI_REGIME_AVAILABLE:
                    try:
                        _regime_rates = snapshot.get('rates')
                        regime_analyzer = MultiDimensionalRegimeAnalyzer(
                            rates_data=_regime_rates if _regime_rates is not None else []
                        )
                        regime_context = regime_analyzer.analyze()
                        recommended_strategy = regime_context.recommended_strategy
                        regime_confidence = regime_context.strategy_confidence
                        regime_params = regime_context.suggested_parameters
                        try:
                            from analytics.shadow_context_collector import record_regime_observation
                            record_regime_observation(
                                symbol=SYMBOL,
                                primary_regime=regime_context.primary_regime,
                                recommended_strategy=recommended_strategy,
                                strategy_confidence=regime_confidence,
                                observed_strategy=snapshot.get('strategy', 'SMC'),
                                session=snapshot.get('session', 'UNKNOWN'),
                            )
                        except Exception as _regime_log_err:
                            print(f'⚠️ REGIME_SHADOW_LOG_ERROR (non-fatal): {_regime_log_err}')

                        print(f"🎯 REGIME | {regime_context.primary_regime} "
                              f"| Strategy: {recommended_strategy} "
                              f"| Confidence: {regime_confidence:.0%} | OBSERVED")
                    except Exception as e:
                        print(f"⚠️ MULTI_REGIME_ERROR: {e}")

                prior_strategy = str(snapshot.get('strategy') or 'SMC').upper()
                snapshot = _select_strategy_snapshot(
                    SYMBOL,
                    snapshot,
                    recommended_strategy=recommended_strategy,
                    recommendation_confidence=regime_confidence,
                )
                if snapshot.get('strategy') == 'DAILY' and prior_strategy != 'DAILY':
                    print('[STRATEGY_ROUTER] DAILY selected by regime recommendation')

                active_strategy = str(snapshot.get('strategy') or 'SMC').upper()

                # [PHASE1E] Convert selected strategy snapshot to SignalSnapshot for tracing/tracking
                # This is non-breaking: both dict and SignalSnapshot exist in parallel
                smc_signal_snapshot = None
                if unified_bridge is not None:
                    try:
                        smc_signal_snapshot = unified_bridge.from_dict_snapshot(
                            dict_snapshot=snapshot,
                            strategy=active_strategy
                        )
                        if smc_signal_snapshot:
                            print(f"[PHASE1E] {active_strategy} | Signal ID: {smc_signal_snapshot.signal_id[:16]}... | "
                                  f"Confidence: {smc_signal_snapshot.confidence}% | "
                                  f"Quality: {smc_signal_snapshot.quality}%")
                    except Exception as _bridge_convert_err:
                        print(f"⚠️ [PHASE1E] SMC Snapshot conversion warning (non-fatal): {_bridge_convert_err}")

                # FER3ON PHASE 0.5 (2026-09-01): Resolver cycle
                # Resolve PENDING records in shadow ledgers against real candles
                # This populates rejected_win_rate and entry_plan outcomes every cycle
                try:
                    _run_resolvers_cycle(snapshot)
                except Exception as e:
                    print(f'⚠️ RESOLVERS_CYCLE_FAILED: {e}')

                # Position state was reconciled at the top of this cycle
                # (_run_cycle_position_reconcile), before the weekly-close guard.
                # Entries stay blocked when MT5 position state could not be read,
                # exactly as before.
                if not _reconcile_ok:
                    time.sleep(CHECK_INTERVAL)
                    continue

                # V3.5 PHASE-1: ASIA session hard filter — documented 22% WR / 86
                # trades. Stays off until proven otherwise on real data.
                _session_now = snapshot.get('session')
                if _session_now == 'ASIA' and not ASIA_TRADING_ENABLED:
                    print(f'🛑 ASIA_SESSION_BLOCK | trading disabled for this session')
                    time.sleep(CHECK_INTERVAL)
                    continue

                if _session_now == 'OFF_HOURS' and _off_hours_cap_hit():
                    print(f'🛑 OFF_HOURS_CAP_HIT | max={OFF_HOURS_MAX_TRADES}/day')
                    time.sleep(CHECK_INTERVAL)
                    continue

                try:
                    limits = get_loss_limits_status(balance=_account_balance())
                    if limits['daily_used'] >= limits['daily_limit']:
                        print(f"🛑 DAILY_HALT | used={limits['daily_used']:.2f}% / limit={limits['daily_limit']:.2f}%")
                        time.sleep(60)
                        continue
                    if limits['weekly_used'] >= limits['weekly_limit']:
                        print(f"🛑 WEEKLY_HALT | used={limits['weekly_used']:.2f}% / limit={limits['weekly_limit']:.2f}%")
                        time.sleep(60)
                        continue
                except Exception as limits_err:
                    print(f"🛑 [PHASE2] Loss limits unavailable; blocking entries: {limits_err}")
                    limits = {'daily_used': float('inf'), 'daily_limit': 0.0,
                              'weekly_used': float('inf'), 'weekly_limit': 0.0}
                    time.sleep(CHECK_INTERVAL)
                    continue

                if maybe_skip_analysis(
                    time.time(),
                    snapshot.get('rates'),
                    snapshot.get('atr'),
                    snapshot.get('market_regime'),
                    snapshot.get('session'),
                    snapshot.get('confidence', {}).get('pct', 0),
                ):
                    time.sleep(CHECK_INTERVAL)
                    continue

                # PHASE 2 is the canonical runtime authority. It normalizes the
                # snapshot and performs the same unified decision before sizing or
                # execution; no second authority call is allowed after execution.
                authority_result = None
                if _PHASE2_AUTHORITY_AVAILABLE:
                    try:
                        phase2_authority = get_unified_authority()
                        strategy_phase2_result = phase2_authority.decide_for_strategy(
                            active_strategy, snapshot,
                            risk_limits_hit=snapshot.get('risk_limits_hit', False),
                            cooldown_active=_cooldown_active_for(active_strategy),
                            daily_loss_capped=limits.get('daily_used', 0) >= limits.get('daily_limit', 0),
                            hour=now.hour,
                            minute=now.minute,
                        )
                        if strategy_phase2_result:
                            authority_result = strategy_phase2_result
                            print(f"[PHASE2] {active_strategy} Authority | Decision: {strategy_phase2_result.decision} | Score: {strategy_phase2_result.composite_score:.1f}")
                    except Exception as e:
                        print(f"⚠️ [PHASE2] SMC authority warning: {e}")

                if authority_result is None:
                    from core.unified_decision import DecisionResult
                    authority_result = DecisionResult(
                        decision='HARD_BLOCK', composite_score=0.0,
                        risk_multiplier=0.0, size_mode='NONE',
                        reasons=['HARD_BLOCK:CANONICAL_AUTHORITY_UNAVAILABLE'],
                        penalties={'authority_unavailable': 100.0}, bonuses={},
                        hard_block_reason='CANONICAL_AUTHORITY_UNAVAILABLE',
                    )
                runtime_decision = decision_to_runtime_format(authority_result)
                print(format_authority_log(authority_result))
                _log_strategy_status(
                    active_strategy,
                    (
                        'AUTHORIZED'
                        if runtime_decision.get('approved')
                        else 'BLOCKED'
                    ),
                    (
                        getattr(authority_result, 'decision', None)
                        or getattr(authority_result, 'hard_block_reason', None)
                        or 'AUTHORITY_REJECTED'
                    ),
                    bar_time=snapshot.get('decision_bar_time'),
                    signal=snapshot.get('signal'),
                )

                _mode_val = runtime_decision.get('mode', 'NONE')
                _quality_mode = snapshot.get('quality_gate', {}).get('mode', 'N/A')
                from core.trade_event_ledger import (
                    build_entry_attribution,
                    create_candidate_id,
                    create_snapshot_correlation_id,
                )
                _entry_attribution = build_entry_attribution(snapshot, runtime_decision)
                _candidate_decision_id = create_snapshot_correlation_id(
                    snapshot,
                    symbol=SYMBOL,
                    strategy=active_strategy,
                )
                _candidate_id = create_candidate_id(
                    symbol=SYMBOL,
                    strategy=active_strategy,
                    signal=str(snapshot.get('signal') or ''),
                    decision_bar_time=snapshot.get('decision_bar_time'),
                )
                print(
                    f'V3-FIXED gate: quality={_quality_mode} '
                    f'authority={_mode_val}'
                )

                # ═════════════════════════════════════════════════════════════
                # ARCHITECTURE FIX #3: UNIFIED ALLOCATOR EVALUATION
                # Evaluate opportunity ONCE for all strategies (SMC + runners).
                # This prevents runners from trading on weak signals while SMC
                # waits, or vice versa. All strategies see the same ranking.
                # ═════════════════════════════════════════════════════════════
                _central_opp_rank = None
                _central_risk_multiplier = 1.0
                if _PHASE5_ALLOCATOR_AVAILABLE:
                    try:
                        from core.opportunity_allocator import rank_opportunity
                        _conf = snapshot.get('confidence')
                        _conf_pct = (_conf.get('pct') if isinstance(_conf, dict) else _conf) or 0
                        _exec_grade = snapshot['execution'].get('grade', 'C')

                        _central_opp_rank = rank_opportunity(
                            quality_score=float(snapshot.get('quality_score', 0) or 0),
                            confidence_pct=float(_conf_pct or 0),
                            market_regime=str(snapshot.get('market_regime', 'UNKNOWN') or 'UNKNOWN'),
                            session=str(snapshot.get('session', 'UNKNOWN') or 'UNKNOWN'),
                            smc_strength=float(snapshot.get('smc_strength', 0) or 0),
                            mtf_strength=int(snapshot.get('mtf_strength', 0) or 0),
                            execution_grade=str(_exec_grade or 'UNKNOWN'),
                            daily_bias_alignment=bool(snapshot.get('daily_bias_aligned', False)),
                            candidate_id=_candidate_id or None,
                            symbol=SYMBOL,
                            strategy=active_strategy,
                            direction=str(snapshot.get('signal') or ''),
                            decision_bar_time=snapshot.get('decision_bar_time'),
                        )
                        if _central_opp_rank and not _central_opp_rank.should_reject:
                            _central_risk_multiplier = _central_opp_rank.risk_adjustment
                            print(f"[PHASE5-CENTRAL] Opportunity | Grade: {_central_opp_rank.grade} | Score: {_central_opp_rank.score:.0f}")
                    except Exception as _central_alloc_err:
                        print(f"⚠️ [PHASE5-CENTRAL] Allocator failed (all strategies get baseline): {_central_alloc_err}")
                        _central_opp_rank = None

                # =================================================================
                # FAIE — Phase-2 spec §5: Shadow-Logging Call Site
                # OPTIONAL, LOGGING-ONLY — see docs/FAIE/PHASE_2_SPECIFICATION.md §5.
                # Runs ChiefDecisionOfficer on the SAME DecisionContext already
                # built for decide_trade() above and appends the advisory
                # Decision to data/faie/shadow_log.jsonl. Zero effect on
                # runtime_decision, snapshot, or any core state — never raises
                # (log_faie_shadow_decision swallows every failure internally),
                # and is entirely gated behind FAIE_SHADOW_LOGGING_ENABLED
                # (enabled by default).
                # =================================================================
                if _FAIE_SHADOW_AVAILABLE and _candidate_id:
                    try:
                        _faie_logged = _log_faie_shadow_decision(
                            snapshot['decision_context'],
                            candidate_id=_candidate_id or None,
                            real_decision_summary={
                                'decision': getattr(authority_result, 'decision', None),
                                'composite_score': getattr(authority_result, 'composite_score', None),
                                'risk_multiplier': getattr(authority_result, 'risk_multiplier', None),
                                'size_mode': getattr(authority_result, 'size_mode', None),
                            },
                        )
                        if not _faie_logged:
                            print("[FAIE] Shadow decision was not persisted (non-fatal)")
                    except Exception as _faie_shadow_err:
                        # Defense in depth: log_faie_shadow_decision already
                        # catches everything internally and returns False on
                        # failure rather than raising, but this call site stays
                        # wrapped too so a future change to that contract can
                        # never take down the real decision loop.
                        print(f"[FAIE] Shadow logging cycle error (non-fatal): {_faie_shadow_err}")

                # =================================================================
                # FER3ON PHASE 1 — REJECTED_SHADOW counterfactual sidecar.
                # LOGGING ONLY: logs rejected signals for later outcome resolution.
                # Never reads back into the decision; module itself swallows all
                # errors, and this guard is a second belt.
                # =================================================================
                try:
                    # Phase 2 — Entry Controller advisory plan (log-only until
                    # PHASE2_ENTRY_CONTROLLER_LIVE_ENABLED is switched on for Demo).
                    try:
                        from core.entry_controller import plan_entry, log_entry_plan
                        _ep_sig = str(snapshot.get('signal', 'NONE') or 'NONE').upper()
                        if _ep_sig in ('BUY', 'SELL') and _candidate_id:
                            _ep = plan_entry(
                                signal_id=_candidate_id or None,
                                candidate_id=_candidate_id or None,
                                decision_bar_time=snapshot.get('decision_bar_time'),
                                symbol=SYMBOL,
                                direction=_ep_sig,
                                signal_price=float(snapshot.get('entry_price', 0) or 0),
                                atr=float(snapshot.get('atr', 0) or 0),
                                baseline_sl_dist=float(snapshot.get('sl_dist', 0) or 0),
                                baseline_tp_dist=float(snapshot.get('tp_dist', 0) or 0),
                                structure_analysis=snapshot.get('structure_analysis'),
                                strategy=snapshot.get('strategy') or 'SMC',
                            )
                            log_entry_plan(_ep)
                    except Exception:
                        pass

                    # FER3ON AUDIT FIX 2026-09-01: Log ONLY true rejections, not sizing tiers.
                    # Previous bug: recorded EXECUTE_FULL/EXECUTE_REDUCED as "rejected".
                    # Now: log only when verdict == REJECT, and capture which gate rejected.
                    from analytics.shadow_counterfactual import log_rejected_shadow
                    _cf_verdict = str(runtime_decision.get('verdict', ''))
                    _cf_mode = str(_mode_val or '').upper()

                    # Log rejected signal (true rejection, not sizing tier reduction)
                    if _cf_verdict == 'REJECT' or 'HARD_BLOCK' in str(runtime_decision.get('hard_block_reason', '')):
                        _cf_conf = snapshot.get('confidence')
                        _cf_gate = snapshot.get('quality_gate')
                        _cf_ctx = snapshot.get('decision_context')
                        _cf_quality_mode = _cf_gate.get('mode', 'UNKNOWN') if isinstance(_cf_gate, dict) else 'UNKNOWN'

                        # Determine which gate stage rejected the signal
                        _cf_gate_stage = 'UNKNOWN'
                        if _cf_quality_mode == 'REJECT':
                            _cf_gate_stage = 'quality_gate'
                        elif not runtime_decision.get('approved', True):
                            _cf_gate_stage = 'authority'  # Portfolio risk authority
                        elif snapshot.get('reason') == 'NEWS_HIGH_IMPACT':
                            _cf_gate_stage = 'news_filter'
                        elif 'BLOCK' in str(runtime_decision.get('reason', '')):
                            _cf_gate_stage = 'hard_block'

                        # Capture the ACTUAL rejection reason
                        _cf_rejection_reason = (
                            runtime_decision.get('hard_block_reason')
                            or runtime_decision.get('reason')
                            or _cf_quality_mode
                            or 'UNKNOWN'
                        )

                        _shadow_signal_id = _candidate_id
                        if not _shadow_signal_id:
                            print(
                                '[SHADOW] Rejected signal not logged: closed decision-bar '
                                'timestamp is unavailable'
                            )
                            _shadow_logged = False
                        else:
                            _shadow_logged = log_rejected_shadow({
                                'signal_id': _shadow_signal_id,
                                'candidate_id': _candidate_id,
                                'decision_id': _candidate_decision_id or None,
                                'symbol': SYMBOL,
                                'direction': snapshot.get('signal', 'NONE'),
                                'signal_time': datetime.now(timezone.utc).isoformat(),
                                'decision_bar_time': snapshot.get('decision_bar_time'),
                                'entry_price': float(snapshot.get('entry_price', 0) or 0),
                                'sl_dist': float(snapshot.get('sl_dist', 0) or 0),
                                'tp_dist': float(snapshot.get('tp_dist', 0) or 0),
                                'atr': float(snapshot.get('atr', 0) or 0),
                                'regime': snapshot.get('market_regime', 'UNKNOWN'),
                                'session': snapshot.get('session', 'UNKNOWN'),
                                'strategy': getattr(_cf_ctx, 'strategy', None) or snapshot.get('strategy') or 'SMC',
                                'confidence': _cf_conf.get('pct') if isinstance(_cf_conf, dict) else _cf_conf,
                                'quality_score': snapshot.get('quality_score', 0),
                                'reject_reason': _cf_rejection_reason,
                                'gate_stage': _cf_gate_stage,
                                'quality_gate_mode': _cf_quality_mode,
                                'verdict': _cf_verdict,
                                'entry_reason': _entry_attribution['entry_reason'],
                                'entry_conditions': _entry_attribution['entry_conditions'],
                                'entry_evidence': _entry_attribution['entry_evidence'],
                                'sltp_mode': 'ATR_PROFILE',
                                'config_revision': 'recovery_atr_v1',
                                'tp1_rr': float(MULTI_TP_PROFILE.get(
                                    str(getattr(_cf_ctx, 'strategy', None) or snapshot.get('strategy') or 'SMC').upper(),
                                    MULTI_TP_PROFILE.get('SMC', {}),
                                ).get('tp1_rr', 0.0) or 0.0),
                                'tp1_pct': float(MULTI_TP_PROFILE.get(
                                    str(getattr(_cf_ctx, 'strategy', None) or snapshot.get('strategy') or 'SMC').upper(),
                                    MULTI_TP_PROFILE.get('SMC', {}),
                                ).get('tp1_pct', 0.0) or 0.0),
                                'breakeven_buffer_atr': float(BREAKEVEN_BUFFER_ATR),
                                'risk_per_trade_percent': float(RISK_PER_TRADE_PERCENT),
                                'max_lot': float(MAX_LOT),
                            })
                        if not _shadow_logged:
                            print(
                                '[REJECTED_SHADOW] record was not persisted '
                                f'for signal={_shadow_signal_id}'
                            )
                except Exception as _rejected_shadow_error:
                    print(f'⚠️ REJECTED_SHADOW_LOG_FAILED: {_rejected_shadow_error}')

                # =================================================================
                # FER3ON PHASE 4+5 — DECISION LEDGER + OPPORTUNITY ALLOCATOR.
                # ADVISORY/LOGGING ONLY sidecar. Both modules swallow every error
                # internally (same contract as shadow_counterfactual); these two
                # try/except guards are the second belt. LIVE flags default False
                # in settings: nothing here can touch the real decision path.
                # =================================================================
                try:
                    from core.decision_ledger import log_decision as _dl_log
                    _dl_conf = snapshot.get('confidence')
                    _dl_log({
                        'signal_id': f"hb-{datetime.now(timezone.utc).isoformat()}",
                        'symbol': SYMBOL,
                        'direction': snapshot.get('signal', 'NONE'),
                        'strategy': snapshot.get('strategy') or 'SMC',
                        'regime': snapshot.get('market_regime', 'UNKNOWN'),
                        'session': snapshot.get('session', 'UNKNOWN'),
                        'stage': 'AUTHORITY',
                        'decision': str(_mode_val or 'UNKNOWN'),
                        'reason': str(_mode_val or 'UNKNOWN'),
                        'confidence': _dl_conf.get('pct') if isinstance(_dl_conf, dict) else _dl_conf,
                        'quality_score': snapshot.get('quality_score', 0),
                        'entry_reason': _entry_attribution['entry_reason'],
                        'entry_conditions': _entry_attribution['entry_conditions'],
                        'entry_evidence': _entry_attribution['entry_evidence'],
                        'mode': 'LIVE',
                    })
                except Exception:
                    pass
                try:
                    from core.opportunity_allocator import evaluate_opportunity as _oa_eval
                    _oa_conf = snapshot.get('confidence')
                    _oa_conf_pct = (_oa_conf.get('pct') if isinstance(_oa_conf, dict) else _oa_conf) or 0

                    # حساب المقاييس الحقيقية من البيانات بدل القيم الوهمية
                    _exec_quality = calculate_execution_quality_score()
                    _regime_fit = calculate_regime_fit_score(
                        snapshot.get('strategy') or 'SMC',
                        snapshot.get('market_regime', 'UNKNOWN')
                    )

                    _oa_eval({
                        'signal_id': f"hb-{datetime.now(timezone.utc).isoformat()}",
                        'strategy': snapshot.get('strategy') or 'SMC',
                        'session': snapshot.get('session', 'UNKNOWN'),
                        'regime': snapshot.get('market_regime', 'UNKNOWN'),
                        'edge': float(_oa_conf_pct) / 100.0,
                        'probability': float(_oa_conf_pct) / 100.0,
                        'market_space': float(snapshot.get('quality_score', 0) or 0) / 100.0,
                        'execution_quality': _exec_quality,
                        'regime_fit': _regime_fit,
                    }, daily_pnl=0.0, consecutive_losses=0, regime_clear=True)
                except Exception:
                    pass

                # =================================================================
                # PHASE 3 — INSTITUTIONAL SHADOW ARCHITECTURE
                # Runs as a fully independent sidecar after core decision.
                # Does NOT modify runtime_decision, snapshot, or any core state.
                # Any error here is caught and logged — never affects trading.
                # =================================================================
                if _PHASE3_AVAILABLE and _candidate_id:
                    try:
                        _p3_open_trades = []
                        try:
                            from core.portfolio_risk_authority import get_portfolio_state
                            _p3_open_trades = list(get_portfolio_state().open_trades or [])
                        except Exception:
                            pass

                        _p3_input = Phase3Input(
                            candidate_id=_candidate_id or "",
                            strategy=snapshot.get('decision_context', {}).strategy
                                if hasattr(snapshot.get('decision_context', {}), 'strategy')
                                else snapshot.get('strategy', 'SMC'),
                            signal=snapshot.get('decision_context', {}).signal
                                if hasattr(snapshot.get('decision_context', {}), 'signal')
                                else snapshot.get('signal', 'NONE'),
                            symbol=SYMBOL,
                            quality_score=float(snapshot.get('quality_score', 0) or 0),
                            confidence_pct=float(
                                snapshot.get('confidence', {}).get('pct', 50) or 50
                            ),
                            composite_score=float(
                                snapshot.get('decision_context', {}).get('composite_score', 50)
                                if isinstance(snapshot.get('decision_context', {}), dict)
                                else getattr(snapshot.get('decision_context', {}), 'composite_score', 50)
                                or 50
                            ),
                            actual_decision=str(_mode_val or 'UNKNOWN'),
                            open_trades=_p3_open_trades,
                            account_balance=float(_account_balance() or 1000),
                            equity=float(_account_balance() or 1000),
                            session=str(snapshot.get('session', 'UNKNOWN') or 'UNKNOWN'),
                            market_regime=str(snapshot.get('market_regime', 'UNKNOWN') or 'UNKNOWN'),
                            ml_score=float(
                                snapshot.get('ml', {}).get('score', 50)
                                if isinstance(snapshot.get('ml'), dict)
                                else 50
                            ),
                            gold_macro_factors=None,  # سيُضاف لاحقاً من data feed
                        )
                        _p3_out = run_phase3_shadow(_p3_input)
                        _last_phase3_shadow_decision = _p3_out.final_brain_decision
                        _last_phase3_ml_timestamp = _p3_input.timestamp

                    except Exception as _p3_err:
                        print(f"[PHASE3] Shadow cycle error (non-fatal): {_p3_err}")
                # =================================================================
                # END PHASE 3 SHADOW
                # =================================================================

                # =================================================================
                # V3.0.1-SLTP-FIXED: LOSS-PAUSE GUARD
                # بعد خسارتين متتاليتين → انتظر إشارة CHoCH/BOS جديدة
                # =================================================================
                # Closed deals were synced at the top of this cycle
                # (_run_cycle_close_sync, before the weekly-close guard), so
                # `history_sync` already holds this cycle's closes and the
                # loss-pause counter is current. Entries stay blocked when that
                # sync failed, exactly as before.
                if history_sync.get('error'):
                    _alert(
                        'entry_block', 'CLOSE_SYNC_BLOCK',
                        '🛑 الدخول متوقف: مش قادر أتأكد من إغلاق الصفقات على MT5',
                    )
                    time.sleep(CHECK_INTERVAL)
                    continue

                loss_pause = evaluate_loss_pause(
                    snapshot_or_symbol=snapshot,
                    market_regime=snapshot.get('market_regime'),
                    now=now,
                )
                if not loss_pause.get('trading_allowed', True):
                    print(
                        f'V3-FIXED blocked: LOSS_PAUSE_GUARD active — '
                        f'{loss_pause.get("reason", "")}'
                    )
                    _alert(
                        'entry_block',
                        f'LOSS_PAUSE:{loss_pause.get("reason", "")}',
                        '⏸️ الدخول متوقف مؤقتًا بعد خسائر: '
                        f'{loss_pause.get("reason", "")}',
                    )
                    # skip rest of cycle, but still run post-sync, watchdog, etc.
                    regime = snapshot.get('market_regime')
                    try:
                        update_certification_progress()
                    except Exception:
                        pass
                    try:
                        metrics_pair = analyze_trades()
                        metrics = metrics_pair[1] if isinstance(metrics_pair, tuple) else {}
                        write_daily_performance_report(metrics=metrics)
                    except Exception:
                        pass
                    loss_pause_status = get_loss_pause_status()
                    telegram_status = check_telegram_health()
                    run_watchdog_cycle(
                        mt5_available=MT5_AVAILABLE,
                        memory_available=True,
                        telegram_available=telegram_status["available"],
                        cpu_ok=True,
                        db_ok=True,
                        production_ready=_system_startup_ready,
                        signal_quality=int(snapshot.get('quality_score', 0)),
                        process_alive=True,
                        cpu_percent=0.0,
                        disk_ok=True,
                        loop_frozen=False,
                        feed_ok=snapshot.get('tick') is not None,
                        ram_ok=True,
                        ram_percent=0.0,
                        rss_mb=0.0,
                        rss_growth_mb=0.0,
                        ai_memory_healthy=True,
                        ai_memory_rows=0,
                        db_latency_ms=0.0,
                        telegram_latency_ms=telegram_status["latency_ms"] or 0.0,
                        loop_latency_sec=time.time() - loop_start,
                        historical_degradation=1 if loss_pause_status.get('pause_active') else 0,
                    )
                    time.sleep(CHECK_INTERVAL)
                    continue

                # Reconcile before evaluating the primary strategy so position
                # state is fresh for risk checks.
                if MT5_AVAILABLE and mt5 is not None:
                    try:
                        _live_positions_pre_runners = mt5.positions_get(symbol=SYMBOL)
                        if _live_positions_pre_runners is not None:
                            _reconcile_result_pre = reconcile_with_live_positions(_live_positions_pre_runners)
                            _removed_pre = _reconcile_result_pre.get('removed', 0)
                            _imported_pre = _reconcile_result_pre.get('imported', 0)
                            if _removed_pre or _imported_pre:
                                print(f'🔧 PRE-RUNNER RECONCILE | removed={_removed_pre} imported={_imported_pre}')
                    except Exception as exc:
                        print(f'⚠️ pre-runner reconciliation (non-fatal): {exc}')

                # ─────────────────────────────────────────────────────────────
                # FER3ON ARCHITECTURE FIX #1: SNAPSHOT FRESHNESS
                # Before SMC execution, rebuild snapshot to ensure prices, ATR,
                # and market structure reflect current market state (not 5+ sec old).
                # The primary strategy gets fresh data before execution.
                # ─────────────────────────────────────────────────────────────
                if runtime_decision.get('approved'):
                    try:
                        snapshot_fresh = _build_live_snapshot(
                            SYMBOL,
                            strategy=active_strategy,
                        )
                        if (
                            snapshot_fresh
                            and snapshot_fresh.get('ready') is True
                            and snapshot_fresh.get('signal') == snapshot.get('signal')
                            and snapshot_fresh.get('strategy') == active_strategy
                            and isinstance(snapshot_fresh.get('quality_gate'), dict)
                            and isinstance(snapshot_fresh.get('execution'), dict)
                        ):
                            snapshot = snapshot_fresh
                            print(f'[FRESHNESS] Snapshot refreshed | Price: {snapshot.get("entry_price", 0):.2f} | ATR: {snapshot.get("atr", 0):.2f}')
                        elif snapshot_fresh:
                            print('[FRESHNESS] Signal, strategy, or fields changed; retaining authority-reviewed snapshot')
                    except Exception as _snapshot_refresh_err:
                        print(f'⚠️ [FRESHNESS] Snapshot refresh failed (using stale): {_snapshot_refresh_err}')

                lot = 0  # Initialize lot before use
                if runtime_decision.get('approved'):
                    # ─────────────────────────────────────────────────────────
                    # SIZE-TIER RESOLUTION — authority gates EXECUTION,
                    # quality and execution grade determine LOT SIZE TIER.
                    #
                    # Rule:  authority  → sole arbiter of whether to execute
                    #        quality    → sets the lot-size tier (FULL/REDUCED/MICRO)
                    #        execution  → further refines lot via exec_grade in
                    #                     calculate_smart_lot (unchanged)
                    #
                    # When authority says FULL but quality says EXECUTE_REDUCED,
                    # we execute at REDUCED — not FULL, not blocked.
                    # When execution grade is REJECT, we fall back to MICRO tier
                    # but still execute (authority approved; exec_grade passed
                    # through to calculate_smart_lot which will apply its own
                    # multiplier — it does NOT zero out lot for REJECT grade).
                    # ─────────────────────────────────────────────────────────
                    _TIER_RANK = {'MICRO': 0, 'REDUCED': 1, 'FULL': 2}
                    _QUALITY_TIER_MAP = {
                        'STRICT_PASS':     'FULL',
                        'EXECUTE_FULL':    'FULL',
                        'ADAPTIVE_PASS':   'REDUCED',
                        'EXECUTE_REDUCED': 'REDUCED',
                        'EXECUTE_MICRO':   'MICRO',
                        'REJECT':          'MICRO',   # authority overrides; minimum tier
                    }
                    _auth_mode = runtime_decision.get('mode', 'MICRO')
                    _qual_raw  = snapshot['quality_gate'].get('mode', 'REJECT')
                    _qual_mode = _QUALITY_TIER_MAP.get(_qual_raw, 'MICRO')
                    # Take the most conservative (smallest rank) of the two
                    _effective_mode = (
                        _auth_mode
                        if _TIER_RANK.get(_auth_mode, 0) <= _TIER_RANK.get(_qual_mode, 0)
                        else _qual_mode
                    )
                    _smc_confirmed = bool(snapshot.get('smc_confirmed', False))
                    _smc_grade = str(snapshot.get('entry_grade', 'NONE') or 'NONE').upper()
                    _candle = snapshot.get('candle') or {}
                    _candle_gate = _candle.get('gate_v3') or {}
                    _two_candle_confirmation = bool(
                        _candle_gate.get('m5_aligned')
                        and _candle_gate.get('m15_aligned')
                    )
                    strategy_confirmation = (
                        _smc_confirmed and bool(_candle.get('confirmed'))
                        if active_strategy == 'DAILY'
                        else _smc_confirmed and _two_candle_confirmation
                    )
                    if not strategy_confirmation:
                        _effective_mode = 'REDUCED'
                    if _smc_grade == 'NONE':
                        _effective_mode = 'MICRO'
                    _exec_grade_used = snapshot['execution'].get('grade', 'C')
                    _exec_approved   = snapshot['execution'].get('approved', False)
                    print(
                        f'V3-FIXED sizing: auth={_auth_mode} | qual={_qual_raw}→{_qual_mode} '
                        f'| effective={_effective_mode} '
                        f'| strategy={active_strategy} confirmed={strategy_confirmation} '
                        f'| exec_grade={_exec_grade_used} exec_approved={_exec_approved}'
                    )

                    # =============================================================
                    # PHASE 5 — OPPORTUNITY ALLOCATOR INTEGRATION (already evaluated centrally)
                    # Use the pre-computed _central_opp_rank from before runners were invoked.
                    # This ensures SMC uses the same ranking as other strategies.
                    # =============================================================
                    _opp_rank = _central_opp_rank
                    _risk_multiplier_from_allocator = 1.0

                    if _PHASE5_ALLOCATOR_AVAILABLE and _opp_rank is not None:
                        print(f"[PHASE5-SMC] Using central ranking | Grade: {_opp_rank.grade} | Score: {_opp_rank.score:.0f}")
                        _risk_multiplier_from_allocator = effective_risk_adjustment(
                            _opp_rank,
                            live_enabled=PHASE5_OPPORTUNITY_ALLOCATOR_LIVE_ENABLED,
                        )

                        if _opp_rank.should_reject:
                            if PHASE5_OPPORTUNITY_ALLOCATOR_LIVE_ENABLED:
                                print(f"[PHASE5] ALLOCATOR_REJECT | {_opp_rank.reasoning}")
                                print('FINAL_DECISION: REJECTED_BY_ALLOCATOR')
                                time.sleep(CHECK_INTERVAL)
                                continue
                            print(
                                f"[PHASE5] ADVISORY_WEAK | {_opp_rank.reasoning}"
                                " | live sizing unchanged"
                            )
                        else:
                            if PHASE5_OPPORTUNITY_ALLOCATOR_LIVE_ENABLED:
                                print(f"[PHASE5] Applying sizing: risk_mult={_risk_multiplier_from_allocator:.2f}")
                            else:
                                print("[PHASE5] ADVISORY_ONLY | live sizing unchanged")

                    # This remains the nominal sizing input; the final stop-loss
                    # risk is independently capped against the live 10% limit.
                    _auth_risk_mult = float(runtime_decision.get('risk_multiplier', 0.5) or 0.5)
                    _combined_risk_mult = _auth_risk_mult * _risk_multiplier_from_allocator
                    risk_percent = round(max(
                        MIN_EFFECTIVE_RISK_PERCENT,
                        min(MAX_RISK_TOTAL, RISK_PER_TRADE_PERCENT * _combined_risk_mult)
                    ), 3)

                    # =========================================================
                    # POSITION CHECK & AUTHORITY GATE
                    # =========================================================
                    positions = mt5.positions_get(symbol=SYMBOL) if MT5_AVAILABLE else None

                    # FER3ON FINAL [SAFETY-1]: positions_get() returned None means MT5 state is unknown.
                    # This is not "safe to proceed" — it's "data unavailable, must not trade".
                    # Fail-closed: treat None/False as a hard block, never assume zero positions.
                    if MT5_AVAILABLE and positions is None:
                        print(f'🛑 POSITION_CHECK_FAILED | MT5 state unknown, blocking trade (fail-closed)')
                        time.sleep(CHECK_INTERVAL)
                        continue

                    same_direction_count = 0
                    if positions:
                        signal_type = snapshot['signal']
                        for pos in positions:
                            if (
                                signal_type == "BUY"
                                and pos.type == mt5.POSITION_TYPE_BUY
                            ):
                                same_direction_count += 1
                            elif (
                                signal_type == "SELL"
                                and pos.type == mt5.POSITION_TYPE_SELL
                            ):
                                same_direction_count += 1

                        if same_direction_count >= MAX_SAME_DIRECTION_POSITIONS:
                            print(
                                f"🚫 MAX SAME DIRECTION REACHED ({same_direction_count}/{MAX_SAME_DIRECTION_POSITIONS})"
                            )
                            time.sleep(CHECK_INTERVAL)
                            continue

                    # =========================================================
                    # V3.5 PHASE-1 FIX: Portfolio Risk Authority gate.
                    # evaluate_risk() MUST be called BEFORE calculate_smart_lot()
                    # to ensure final_risk_percent is used for lot sizing.
                    # Previously this was called AFTER lot sizing, which meant
                    # lot could exceed what the authority actually approved.
                    # =========================================================
                    # Keep the in-memory authority synchronized with the broker
                    # balance before it evaluates any risk limits. The snapshot
                    # may have been built earlier in the heartbeat, and the
                    # account can change after a closed trade.
                    current_live_balance = _live_account_balance()
                    if current_live_balance is None:
                        print('🛑 ACCOUNT_BALANCE_CHECK_FAILED | MT5 balance unavailable, blocking trade (fail-closed)')
                        time.sleep(CHECK_INTERVAL)
                        continue
                    snapshot['balance'] = current_live_balance
                    sync_portfolio_equity(current_live_balance)

                    risk_decision = evaluate_risk(
                        strategy=active_strategy,
                        direction=snapshot['signal'],
                        requested_risk_percent=risk_percent,
                        candidate_meta={'symbol': SYMBOL},
                        ml_advice_boost=0.0,
                        ml_advice_enabled=False,
                    )
                    try:
                        from analytics.authority_impact import record_risk_decision
                        record_risk_decision(
                            strategy=active_strategy, direction=snapshot['signal'],
                            requested_risk_percent=risk_percent, decision=risk_decision,
                        )
                    except Exception as _impact_log_err:
                        print(f'⚠️ AUTHORITY_IMPACT_LOG_FAILED (non-fatal): {_impact_log_err}')
                    if not risk_decision.approved:
                        print(f"🛑 PORTFOLIO_RISK_BLOCK | {risk_decision.rejection_reason} | {risk_decision.notes}")
                        time.sleep(CHECK_INTERVAL)
                        continue

                    # FER3ON FINAL [EXPOSURE-4]: Authority computes final_risk_percent based on
                    # position limits, daily/weekly loss caps, and other portfolio constraints.
                    # Use this computed value instead of the nominal risk_percent that was
                    # requested before the authority's constraints were applied.
                    # This ensures lot sizing is consistent with what the authority actually approved.
                    final_risk_for_sizing = float(risk_decision.final_risk_percent or risk_percent)
                    if final_risk_for_sizing != risk_percent:
                        print(f'🔧 RISK_ADJUSTED | requested={risk_percent:.3f}% → approved={final_risk_for_sizing:.3f}% by authority')
                        risk_percent = final_risk_for_sizing

                    # ═════════════════════════════════════════════════════════════
                    # ARCHITECTURE FIX #5: CONSISTENCY VALIDATION
                    # The broker balance was synchronized immediately before the
                    # authority gate. Keep this check as a diagnostic guard only;
                    # never replace a fresh broker value with stale in-memory data.
                    # ═════════════════════════════════════════════════════════════
                    try:
                        from core.portfolio_risk_authority import get_portfolio_state
                        _portfolio = get_portfolio_state()
                        _snapshot_balance = float(snapshot.get('balance', 0) or 0)
                        _authority_balance = float(_portfolio.current_equity or 0)

                        if abs(_snapshot_balance - _authority_balance) > 1.0:  # Tolerance: $1
                            print(f'⚠️ [CONSISTENCY] Balance mismatch | snapshot=${_snapshot_balance:.2f} != authority=${_authority_balance:.2f}')
                            print(f'   Broker balance retained as ground truth; authority will resync next cycle')
                    except Exception as _consistency_err:
                        print(f'⚠️ [CONSISTENCY] Check failed (non-fatal): {_consistency_err}')

                    # NOW calculate lot using the authority-approved risk_percent
                    lot, raw_lot, lot_adjustments = calculate_smart_lot(
                        balance=snapshot['balance'],
                        risk_percent=risk_percent,
                        sl_dist=snapshot['sl_dist'],
                        symbol=SYMBOL,
                        quality_score=snapshot['quality_score'],
                        session=snapshot['session'],
                        recovery_mode=False,
                        exec_grade=_exec_grade_used,
                        ai_score=snapshot['ml'].get('ml_score', 50),
                        brain_score=snapshot['brain'].get('master_score', 50),
                        session_score=snapshot['decision_context'].context_score,
                        aggression_mode='SMART',
                        strategy=active_strategy,
                        market_regime=snapshot['market_regime'],
                        size_mode=_effective_mode,
                        structural_stop=(
                            (snapshot.get('adaptive_sltp') or {}).get(
                                'selected_stop_source'
                            ) == 'structure'
                        ),
                    )
                    print(f'POSITION SIZING | raw_lot={raw_lot} final_lot={lot} adjustments={lot_adjustments}')
                    if lot > MAX_LOT:
                        lot = MAX_LOT
                        print(f'🛡 LOT_CAPPED | to MAX_LOT={MAX_LOT}')

                    if _cooldown_active_for(active_strategy):
                        print(f"🛑 COOLDOWN_BLOCK | {active_strategy} | {TRADE_COOLDOWN}s window")
                        time.sleep(CHECK_INTERVAL)
                        continue

                    if lot > 0 and MT5_AVAILABLE and SHADOW_ONLY_RUNTIME:
                        _virtual_id = _candidate_id
                        try:
                            from analytics.shadow_counterfactual import log_virtual_shadow
                            if _virtual_id and _virtual_id not in _virtual_shadow_seen:
                                _virtual_logged = log_virtual_shadow({
                                    'signal_id': _virtual_id,
                                    'candidate_id': _candidate_id,
                                    'symbol': SYMBOL,
                                    'direction': snapshot.get('signal', 'NONE'),
                                    'signal_time': datetime.now(timezone.utc).isoformat(),
                                    'entry_price': float(snapshot.get('entry_price', current_price) or current_price),
                                    'sl_dist': float(snapshot.get('sl_dist', 0) or 0),
                                    'tp_dist': float(snapshot.get('tp_dist', 0) or 0),
                                    'atr': float(snapshot.get('atr', 0) or 0),
                                    'regime': snapshot.get('market_regime', 'UNKNOWN'),
                                    'session': snapshot.get('session', 'UNKNOWN'),
                                    'strategy': active_strategy,
                                    'confidence': (snapshot.get('confidence') or {}).get('pct', 0) if isinstance(snapshot.get('confidence'), dict) else snapshot.get('confidence', 0),
                                    'quality_score': snapshot.get('quality_score', 0),
                                    'config_revision': 'recovery_atr_v1',
                                    'sltp_mode': 'ATR_PROFILE',
                                    'virtual_reason': 'SHADOW_ONLY_RUNTIME',
                                })
                                if _virtual_logged:
                                    _virtual_shadow_seen.add(_virtual_id)
                                    _virtual_shadow_failed.discard(_virtual_id)
                                elif _virtual_id not in _virtual_shadow_failed:
                                    print(f'⚠️ VIRTUAL_SHADOW_LOG_ERROR: record was not persisted for signal {_virtual_id}; will retry')
                                    _virtual_shadow_failed.add(_virtual_id)
                        except Exception as _virtual_shadow_err:
                            if _virtual_id not in _virtual_shadow_failed:
                                print(f'⚠️ VIRTUAL_SHADOW_LOG_ERROR: {_virtual_shadow_err}; will retry signal {_virtual_id}')
                                _virtual_shadow_failed.add(_virtual_id)

                    if lot > 0 and MT5_AVAILABLE and not SHADOW_ONLY_RUNTIME:

                        from core.sl_tp_finalizer import is_structural_stop

                        request = _build_order_request(
                            snapshot['signal'],
                            lot,
                            snapshot['sl_dist'],
                            snapshot['tp_dist'],
                            atr=snapshot.get('atr', 0.0),
                            strategy=active_strategy,
                            tick=snapshot.get('tick'),
                            structural_stop=is_structural_stop(
                                snapshot.get('adaptive_sltp')
                            ),
                            market_regime=snapshot.get('market_regime'),
                            confidence=snapshot.get('confidence', 1.0),
                            limit_price=(
                                snapshot.get('entry_price')
                                if active_strategy == 'SMC' else None
                            ),
                        )
                        if request.get('valid') is False:
                            print(
                                '🛑 ORDER_BUILD_BLOCKED | '
                                f"{request.get('reason', 'INVALID_REQUEST')}"
                            )
                            time.sleep(CHECK_INTERVAL)
                            continue
                        if active_strategy == 'SMC':
                            final_rr = _finalized_reward_risk(
                                request.get('price'),
                                request.get('sl'),
                                request.get('tp'),
                            )
                            if final_rr < MIN_RR_RATIO:
                                print(
                                    '🛑 ORDER_BUILD_BLOCKED | '
                                    f'FINALIZED_RR_BELOW_MINIMUM '
                                    f'rr={final_rr:.3f} minimum={MIN_RR_RATIO:.3f}'
                                )
                                time.sleep(CHECK_INTERVAL)
                                continue

                        _snap_structure = snapshot.get('structure') or {}
                        _snap_structure_analysis = snapshot.get('structure_analysis') or {}
                        _snap_liquidity = snapshot.get('liquidity') or {}
                        _liq_bias = _snap_liquidity.get('bias')
                        _liq_map_dir = 'UP' if _liq_bias == 'BUY' else 'DOWN' if _liq_bias == 'SELL' else 'NEUTRAL'
                        from core.trade_event_ledger import (
                            append_trade_event,
                            create_trade_correlation_id,
                        )
                        _stop_diagnostics = snapshot.get('adaptive_sltp') or {}
                        _stop_anchor = _stop_diagnostics.get('selected_stop_anchor') or {}
                        _decision_id = create_trade_correlation_id(
                            symbol=SYMBOL,
                            strategy=active_strategy,
                            signal=snapshot['signal'],
                            decision_bar_time=snapshot.get('decision_bar_time'),
                            entry_price=request.get('price'),
                            stop_loss=request.get('sl'),
                            take_profit=request.get('tp'),
                        )
                        _entry_attribution = build_entry_attribution(
                            snapshot, runtime_decision
                        )
                        append_trade_event(
                            'DECISION',
                            _decision_id,
                            candidate_id=_candidate_id or None,
                            symbol=SYMBOL,
                            strategy=active_strategy,
                            signal=snapshot['signal'],
                            decision_bar_time=snapshot.get('decision_bar_time'),
                            atr=float(snapshot.get('atr', 0) or 0),
                            entry_price=request.get('price'),
                            stop_loss=request.get('sl'),
                            take_profit=request.get('tp'),
                            stop_source=_stop_diagnostics.get('selected_stop_source'),
                            stop_anchor=_stop_anchor,
                            stop_selection_reason=_stop_diagnostics.get('stop_selection_reason'),
                            stop_timeframe=_stop_diagnostics.get('stop_timeframe'),
                            stop_reason=_stop_diagnostics.get('stop_reason'),
                            stop_buffer=_stop_diagnostics.get('structure_buffer'),
                            entry_reason=_entry_attribution['entry_reason'],
                            entry_conditions=_entry_attribution['entry_conditions'],
                            entry_evidence=_entry_attribution['entry_evidence'],
                        )

                        result = execute_trade(
                            request=request,
                            strategy=active_strategy,
                            signal=snapshot['signal'],
                            lot=lot,
                            sl_dist=snapshot['sl_dist'],
                            tp_dist=snapshot['tp_dist'],
                            rr_ratio=snapshot['execution'].get('rr_ratio', 0),
                            risk_percent=risk_percent,
                            exec_grade=_exec_grade_used,
                            final_brain={'final_score': snapshot['brain'].get('master_score', 50)},
                            quality_score=snapshot['quality_score'],
                            confidence=snapshot['confidence'],
                            market_regime=snapshot['market_regime'],
                            atr=snapshot['atr'],
                            session=snapshot['session'],
                            magic=DAILY_MAGIC if active_strategy == 'DAILY' else SMC_MAGIC,
                            tp_tiers=snapshot.get('tp_tiers'),
                            choch_state=_snap_structure.get('structure', 'UNKNOWN'),
                            choch_strength=_snap_structure_analysis.get('choch_strength', 'WEAK'),
                            liq_map_score=_snap_liquidity.get('score', 0),
                            liq_map_dir=_liq_map_dir,
                            mtf_strength=snapshot.get('mtf_strength', 0),
                            mtf_structural=1 if _snap_structure.get('mtf_aligned') else 0,
                            size_mode=_effective_mode,
                            decision_id=_decision_id,
                            stop_diagnostics=_stop_diagnostics,
                            entry_reason=_entry_attribution['entry_reason'],
                            entry_conditions=_entry_attribution['entry_conditions'],
                            entry_evidence=_entry_attribution['entry_evidence'],
                        )
                        # Shape-agnostic read of the two fields this block branches
                        # on: execute_trade returns the MT5 result object for a
                        # market fill and the pending-order dict for a limit order.
                        _result_retcode = (
                            result.get('retcode')
                            if isinstance(result, dict)
                            else getattr(result, 'retcode', None)
                        )
                        _result_order = (
                            result.get('order')
                            if isinstance(result, dict)
                            else getattr(result, 'order', None)
                        )
                        append_trade_event(
                            'DECISION_EXECUTION_RESULT',
                            _decision_id,
                            retcode=_result_retcode,
                            comment=(
                                result.get('comment')
                                if isinstance(result, dict)
                                else getattr(result, 'comment', None)
                            ),
                            order_ticket=_result_order,
                            deal_ticket=(
                                result.get('deal')
                                if isinstance(result, dict)
                                else getattr(result, 'deal', None)
                            ),
                            fill_price=(
                                result.get('price')
                                if isinstance(result, dict)
                                else getattr(result, 'price', None)
                            ),
                            fill_volume=(
                                result.get('volume')
                                if isinstance(result, dict)
                                else getattr(result, 'volume', None)
                            ),
                        )

                        if (
                            request.get('action') == mt5.TRADE_ACTION_PENDING
                            and _result_retcode == mt5.TRADE_RETCODE_PLACED
                        ):
                            print(
                                '⏳ SMC LIMIT ORDER PLACED | '
                                f"ticket={_result_order} entry={request['price']} "
                                f"expires={request['expiration']}"
                            )
                        elif result is not None and getattr(result, "retcode", None) == mt5.TRADE_RETCODE_DONE:
                            filled_lot = get_filled_volume(result, request.get('volume', lot))
                            print(f'✅ TRADE OPENED | ticket={result.order} lot={filled_lot}')
                            _register_trade_opened(active_strategy)
                            _log_strategy_status(
                                active_strategy,
                                'OPENED',
                                'ORDER_FILLED',
                                bar_time=snapshot.get('decision_bar_time'),
                                signal=snapshot.get('signal'),
                            )
                            if snapshot.get('session') == 'OFF_HOURS':
                                _register_off_hours_trade()

                            # =================================================================
                            # SMART COUNTER-TRADING ADVISORY [FER3ON-FIX-2026-09-02]
                            # After opening primary trade, evaluate if a counter position
                            # would be beneficial based on strong signal bias.
                            # This is ADVISORY ONLY — logged but not auto-executed to avoid
                            # increasing exposure during high-bias periods.
                            # =================================================================
                            if _SMART_COUNTER_AVAILABLE:
                                try:
                                    _counter_pos = get_counter_position(
                                        original_signal=snapshot['signal'],
                                        original_lot=filled_lot,
                                        original_sl=snapshot['sl_dist'],
                                        original_tp=snapshot['tp_dist'],
                                    )
                                    if _counter_pos and _counter_pos.get('enabled'):
                                        print(
                                            f'[SMART-COUNTER-ADVISORY] | Signal: {_counter_pos["counter_signal"]} | '
                                            f'Lot: {_counter_pos["counter_lot"]} | '
                                            f'Confidence: {_counter_pos["confidence"]} | '
                                            f'{_counter_pos["reasoning"]}'
                                        )
                                        # تسجيل الاستشارة (للتحليل اللاحق)
                                        # لكن لا تنفذ تلقائياً الآن (التنفيذ اختياري يدوي)
                                        log_counter_trade(snapshot['signal'], _counter_pos)
                                except Exception as _counter_trading_err:
                                    print(f"⚠️ [SMART-COUNTER] Advisory calculation failed (non-fatal): {_counter_trading_err}")

                            try:
                                _entry_price_val = float(getattr(result, 'price', 0) or 0)
                                _sl_price_val = float(request.get('sl', 0) or 0)
                                _realized_risk_pct = compute_realized_risk_percent(
                                    lot=filled_lot,
                                    entry_price=_entry_price_val,
                                    sl_price=_sl_price_val,
                                    balance=_account_balance(),
                                )
                                record_trade_open(
                                    ticket=int(result.order),
                                    strategy=active_strategy,
                                    direction=snapshot['signal'],
                                    lot=filled_lot,
                                    # FER3ON FINAL [EXPOSURE-1]: record the ACTUAL
                                    # realized risk (from final lot + SL), not the
                                    # nominal pre-sizing risk_percent — see
                                    # FER3ON_FINAL_CHANGELOG.md [EXPOSURE-1].
                                    risk_percent=_realized_risk_pct,
                                    entry_price=_entry_price_val,
                                    sl=_sl_price_val,
                                    tp=float(request.get('tp', 0) or 0),
                                    symbol=SYMBOL,
                                    meta={'quality_score': snapshot['quality_score'], 'session': snapshot.get('session')},
                                )
                            except Exception as exc:
                                print(f'⚠️ record_trade_open failed: {exc}')
                        else:
                            _skip_comment = None
                            _skip_retcode = None
                            if isinstance(result, dict):
                                _skip_comment = result.get("comment")
                                _skip_retcode = result.get("retcode")
                            else:
                                _skip_comment = getattr(result, "comment", None)
                                _skip_retcode = getattr(result, "retcode", None)
                            print(
                                f"V3-FIXED execution skipped | reason={_skip_comment or 'UNKNOWN'}"
                                f" retcode={_skip_retcode}"
                            )
                    else:
                        # lot=0 (sizing computed zero) or MT5 not available — not a policy block.
                        print(
                            f'V3-FIXED skip: lot={lot:.3f} MT5_AVAILABLE={MT5_AVAILABLE}'
                            f' | effective_mode={_effective_mode} exec_grade={_exec_grade_used}'
                        )
                else:
                    # Authority rejected — the sole legitimate block path.
                    _block_reason = (
                        runtime_decision.get('hard_block_reason')
                        or runtime_decision.get('reason')
                        or 'AUTHORITY_REJECTED'
                    )
                    print(f'V3-FIXED blocked: AUTHORITY | {_block_reason}')

                try:
                    certification = update_certification_progress()
                    analytics_result = analyze_trades()
                    metrics = analytics_result[1] if isinstance(analytics_result, tuple) else {}
                    write_daily_performance_report(metrics=metrics)
                except Exception as exc:
                    print(f'Post-cycle sync warning: {exc}')
                    history_sync = {}
                    certification = {}

                # =================================================================
                # PHASE 3 — Notify trade close (updates STRATEGY_DNA, FINAL_BRAIN)
                # =================================================================
                if _PHASE3_AVAILABLE:
                    for closed_event in history_sync.get('close_events', []):
                        try:
                            _phase3_notify_trade_closed(
                                ticket=int(closed_event.get('ticket') or 0),
                                strategy=str(closed_event.get('strategy') or 'UNKNOWN'),
                                session=str(snapshot.get('session', 'UNKNOWN') or 'UNKNOWN'),
                                regime=str(snapshot.get('market_regime', 'UNKNOWN') or 'UNKNOWN'),
                                was_winner=closed_event.get('result') == 'WIN',
                                profit=float(closed_event.get('profit') or 0.0),
                                shadow_final_brain_decision=_last_phase3_shadow_decision,
                                ml_prediction_timestamp=_last_phase3_ml_timestamp,
                            )
                        except Exception as _p3_close_err:
                            print(f"[PHASE3] Trade close notify error (non-fatal): {_p3_close_err}")
                # =================================================================
                # END PHASE 3 TRADE CLOSE
                # =================================================================

                quota = get_quota_state()
                ai_memory_rows = int(certification.get('closed_trade_count', 0) or 0)

                # =================================================================
                # SMART COUNTER-TRADING SUMMARY [FER3ON-FIX-2026-09-02]
                # Log periodic counter-trading stats for monitoring
                # =================================================================
                if _SMART_COUNTER_AVAILABLE and counter % 100 == 0:  # Every 100 cycles
                    try:
                        _ct_summary = get_counter_trading_summary()
                        if _ct_summary.get('total_counter_trades', 0) > 0:
                            print(
                                f"[SMART-COUNTER] Summary | "
                                f"Total: {_ct_summary['total_counter_trades']} | "
                                f"Wins: {_ct_summary['wins']} | "
                                f"SR: {_ct_summary['success_rate']}% | "
                                f"Avg Conf: {_ct_summary['avg_confidence']}"
                            )
                    except Exception as _ct_summary_err:
                        print(f"⚠️ [SMART-COUNTER] Summary calculation failed: {_ct_summary_err}")

                telegram_status = check_telegram_health()
                run_watchdog_cycle(
                    mt5_available=MT5_AVAILABLE,
                    memory_available=True,
                    telegram_available=telegram_status["available"],
                    cpu_ok=True,
                    db_ok=True,
                    production_ready=_system_startup_ready,
                    signal_quality=int(snapshot['quality_score']),
                    process_alive=True,
                    cpu_percent=0.0,
                    disk_ok=True,
                    loop_frozen=False,
                    feed_ok=snapshot.get('tick') is not None,
                    ram_ok=True,
                    ram_percent=0.0,
                    rss_mb=0.0,
                    rss_growth_mb=0.0,
                    ai_memory_healthy=True,
                    ai_memory_rows=ai_memory_rows,
                    db_latency_ms=0.0,
                    telegram_latency_ms=telegram_status["latency_ms"] or 0.0,
                    loop_latency_sec=time.time() - loop_start,
                    historical_degradation=0 if quota.get('remaining_total', 0) > 0 else 1,
                )
                _alert('entry_block', '')
            except Exception as _cycle_exc:
                _handle_cycle_exception(_cycle_exc, counter)
                time.sleep(CHECK_INTERVAL)
                continue

            # ═════════════════════════════════════════════════════════════
            # ARCHITECTURE FIX #6: ADAPTIVE SLEEP FOR REDUCED LATENCY
            # If heartbeat processing took N seconds, sleep for
            # (CHECK_INTERVAL - N) instead of fixed CHECK_INTERVAL.
            # This reduces per-cycle latency from 65 sec to ~60 sec when
            # processing is slow, and allows faster re-entry when idle.
            # ═════════════════════════════════════════════════════════════
            cycle_elapsed = time.time() - loop_start
            if SHADOW_RUN_MAX_CYCLES and counter >= SHADOW_RUN_MAX_CYCLES:
                print(f'Runtime cycle limit reached: {counter}. Exiting safely.')
                break
            adaptive_sleep = max(1.0, CHECK_INTERVAL - cycle_elapsed)  # Min 1 second
            if cycle_elapsed > 5.0:  # Only log if processing was slow
                print(f"[LATENCY] Cycle: {cycle_elapsed:.1f}s | Sleeping: {adaptive_sleep:.1f}s")
            time.sleep(adaptive_sleep)
    except KeyboardInterrupt:
        print('\nShutdown requested. Exiting.')


if __name__ == '__main__':
    main()