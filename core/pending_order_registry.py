# =============================================================================
# FER3ON — PENDING ORDER REGISTRY
# =============================================================================
"""Entry metadata for a pending (limit) order, captured at placement.

Why this exists: an SMC entry is a pending LIMIT order. execute_trade returns
PLACED with no deal, so the open-time records it writes for a market fill
(persist_trade_log, save_trade_memory, record_trade_open) never run for it.
When the order fills later nothing registers the fill, so the position enters
open_trades through the reconcile import with risk_percent = 0, and the closed
row is written as exec_grade "SYNC" with no quality_score, rr_ratio or
confidence - thinner than every other strategy's rows.

This module keeps the metadata that only exists at placement on disk
(data/memory/pending_order_entries.json, same convention as
loss_pause_guard.json) and writes the same open-time records a market entry
writes once the order fills.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

from core.account_scope import get_cached_account_id
from core.mt5_compat import mt5, MT5_AVAILABLE
from core.mt5_time import mt5_tick_time_fields

_STATE_PATH = os.path.join('data', 'memory', 'pending_order_entries.json')


def _ensure_state_dir() -> None:
    try:
        os.makedirs(os.path.dirname(_STATE_PATH), exist_ok=True)
    except OSError:
        pass


def _load_entries() -> dict:
    _ensure_state_dir()
    if not os.path.exists(_STATE_PATH):
        return {}
    try:
        with open(_STATE_PATH, 'r', encoding='utf-8') as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        print(f'⚠️ PENDING_ENTRY_STATE_UNREADABLE | {type(exc).__name__}: {exc}')
        return {}
    if not isinstance(data, dict):
        print('⚠️ PENDING_ENTRY_STATE_UNREADABLE | state is not an object')
        return {}
    return {
        str(key): value
        for key, value in data.items()
        if isinstance(value, dict)
    }


def _save_entries(entries: dict) -> None:
    _ensure_state_dir()
    try:
        with open(_STATE_PATH, 'w', encoding='utf-8') as handle:
            json.dump(entries, handle, indent=2)
    except OSError as exc:
        print(f'⚠️ PENDING_ENTRY_STATE_SAVE_FAILED | {type(exc).__name__}: {exc}')


def remember_placed_order(order_ticket, metadata: dict) -> bool:
    """Store the entry metadata of one working pending order."""
    try:
        ticket = int(order_ticket or 0)
    except (TypeError, ValueError):
        ticket = 0
    if ticket <= 0:
        print('⚠️ PENDING_ENTRY_NOT_CAPTURED | MT5 returned no order ticket')
        return False
    entries = _load_entries()
    entries[str(ticket)] = {
        **metadata,
        'order_ticket': ticket,
        'account_id': get_cached_account_id(),
        'placed_at_epoch': int(datetime.now(timezone.utc).timestamp()),
    }
    _save_entries(entries)
    print(
        f'🧾 PENDING_ENTRY_CAPTURED | ticket={ticket}'
        f" | strategy={metadata.get('strategy')}"
        f" | quality={metadata.get('quality_score')}"
        f" | rr={metadata.get('rr_ratio')}"
        f" | risk={metadata.get('risk_percent')}"
    )
    return True


def forget_placed_order(order_ticket, reason: str) -> None:
    """Drop one captured order that will never fill (cancelled, expired)."""
    try:
        ticket = str(int(order_ticket or 0))
    except (TypeError, ValueError):
        return
    entries = _load_entries()
    if entries.pop(ticket, None) is None:
        return
    _save_entries(entries)
    print(f'🧹 PENDING_ENTRY_FORGOTTEN | ticket={ticket} | {reason}')


def register_filled_orders(symbol: str) -> dict:
    """Write the open-time records for every captured order that has filled.

    An order that is still on the book is left alone. An order that left the
    book is looked up in MT5's deal history: a matching opening deal means it
    filled and gets registered; no opening deal means it was cancelled or
    expired, so its record is dropped.
    """
    summary = {'registered': 0, 'waiting': 0, 'dropped': 0, 'blocked': ''}
    entries = _load_entries()
    if not entries:
        return summary
    if not MT5_AVAILABLE or mt5 is None:
        summary['blocked'] = 'MT5_UNAVAILABLE'
        return summary
    try:
        orders = mt5.orders_get(symbol=symbol)
    except Exception as exc:
        summary['blocked'] = f'PENDING_ORDER_QUERY_FAILED:{exc}'
        return summary
    if orders is None:
        summary['blocked'] = 'PENDING_ORDER_QUERY_UNAVAILABLE'
        return summary

    working = {int(getattr(order, 'ticket', 0) or 0) for order in orders}
    account_id = get_cached_account_id()
    deals = None
    for key in list(entries):
        metadata = entries[key]
        ticket = int(metadata.get('order_ticket') or 0)
        stored_account = str(metadata.get('account_id') or '')
        if stored_account and not account_id:
            # MT5 has not reported the account yet; decide on a later cycle
            # instead of dropping a live order's metadata.
            summary['waiting'] += 1
            continue
        if stored_account and stored_account != account_id:
            print(
                f'🧹 PENDING_ENTRY_DROPPED | ticket={ticket} | captured on '
                f'account {stored_account}, current account is {account_id}'
            )
            entries.pop(key)
            summary['dropped'] += 1
            continue
        if ticket in working:
            summary['waiting'] += 1
            continue
        if deals is None:
            deals = _deal_history(entries)
            if deals is None:
                summary['blocked'] = 'DEAL_HISTORY_UNAVAILABLE'
                _save_entries(entries)
                return summary
        fill = _opening_fill(deals, ticket)
        if fill is None:
            print(
                f'🧹 PENDING_ENTRY_DROPPED | ticket={ticket} | left the book '
                'with no fill deal (cancelled or expired)'
            )
            entries.pop(key)
            summary['dropped'] += 1
            continue
        try:
            _write_open_records(metadata, fill)
        except Exception as exc:
            # The entry stays so the next cycle retries; every write below is
            # idempotent for one ticket.
            print(
                f'🛑 PENDING_ENTRY_REGISTER_FAILED | ticket={ticket} | '
                f'{type(exc).__name__}: {exc}'
            )
            continue
        entries.pop(key)
        summary['registered'] += 1
    _save_entries(entries)
    return summary


def _deal_history(entries: dict):
    """Deal history covering every captured order, in one query."""
    placed = [
        int(metadata.get('placed_at_epoch') or 0)
        for metadata in entries.values()
        if int(metadata.get('placed_at_epoch') or 0) > 0
    ]
    if not placed:
        return None
    # Deal times come back in the broker's server time while these bounds are
    # UTC, and the server offset is unverified (core/mt5_time assumes UTC+02 in
    # winter and UTC+03 in summer), so the window carries a day of slack at the
    # start. The +1h upper bound matches mt5_history_sync's own.
    start = datetime.fromtimestamp(min(placed), timezone.utc) - timedelta(days=1)
    end = datetime.now(timezone.utc) + timedelta(hours=1)
    try:
        return mt5.history_deals_get(start, end)
    except Exception as exc:
        print(f'⚠️ PENDING_ENTRY_DEAL_QUERY_FAILED | {type(exc).__name__}: {exc}')
        return None


def _opening_fill(deals, order_ticket: int):
    """The opening deal of a filled pending order, keyed by its order ticket."""
    for deal in deals:
        if int(getattr(deal, 'order', 0) or 0) != order_ticket:
            continue
        if getattr(deal, 'entry', None) != 0:  # DEAL_ENTRY_IN
            continue
        position_ticket = int(getattr(deal, 'position_id', 0) or 0)
        if position_ticket <= 0:
            continue
        return {
            'position_ticket': position_ticket,
            'price': float(getattr(deal, 'price', 0) or 0),
            'volume': float(getattr(deal, 'volume', 0) or 0),
        }
    return None


def _current_tick(symbol: str):
    try:
        return mt5.symbol_info_tick(symbol) if MT5_AVAILABLE and mt5 else None
    except Exception as exc:
        print(f'⚠️ PENDING_ENTRY_TICK_UNAVAILABLE | {type(exc).__name__}: {exc}')
        return None


def _account_balance() -> float:
    if not MT5_AVAILABLE or mt5 is None:
        return 0.0
    try:
        info = mt5.account_info()
    except Exception:
        return 0.0
    return float(getattr(info, 'balance', 0.0) or 0.0) if info is not None else 0.0


def _write_open_records(metadata: dict, fill: dict) -> None:
    """Write the open-time records a market fill writes, for one filled order."""
    from core.ai_memory import save_trade_memory
    from core.data_integrity import (
        HISTORY_COLUMNS,
        HISTORY_FILE,
        find_csv_row,
        upsert_csv_row,
    )
    from core.portfolio_risk_authority import (
        get_portfolio_state,
        record_trade_open,
    )
    from core.risk_manager import compute_realized_risk_percent
    from core.settings import BUILD_ID
    from core.trade_logger import log_trade as persist_trade_log

    ticket = int(fill['position_ticket'])
    symbol = str(metadata.get('symbol') or '')
    strategy = str(metadata.get('strategy') or 'UNKNOWN')
    signal = str(metadata.get('signal') or '')
    volume = float(fill.get('volume') or metadata.get('volume') or 0.0)
    entry_price = float(fill.get('price') or metadata.get('entry_price') or 0.0)
    stop_price = float(metadata.get('stop_price') or 0.0)
    target_price = float(metadata.get('target_price') or 0.0)

    entry_fields = {
        'strategy': strategy,
        'session': metadata.get('session'),
        'market_regime': metadata.get('market_regime'),
        'exec_grade': metadata.get('exec_grade'),
        'rr_ratio': metadata.get('rr_ratio'),
        'quality_score': metadata.get('quality_score'),
        'brain_score': metadata.get('brain_score'),
        'decision_id': metadata.get('decision_id'),
        'entry_reason': metadata.get('entry_reason') or '',
        'entry_conditions': metadata.get('entry_conditions') or '',
        'entry_price': entry_price,
        'stop_price': stop_price,
        'target_price': target_price,
        'sl_dist': metadata.get('sl_dist'),
        'tp_dist': metadata.get('tp_dist'),
        'stop_source': metadata.get('stop_source') or '',
        'stop_anchor_price': metadata.get('stop_anchor_price'),
        'stop_anchor_index': metadata.get('stop_anchor_index'),
        'stop_anchor_label': metadata.get('stop_anchor_label') or '',
        'stop_reason': metadata.get('stop_reason') or '',
        'stop_buffer': metadata.get('stop_buffer'),
    }
    memory_fields = {
        key: value
        for key, value in entry_fields.items()
        if key not in ('strategy', 'signal')  # passed to save_trade_memory directly
    }
    memory_fields.update(
        atr=metadata.get('atr'),
        confidence_score=metadata.get('confidence_pct'),
        confidence_pct=metadata.get('confidence_pct'),
        tp_tiers=metadata.get('tp_tiers'),
        magic=int(metadata.get('magic') or 0),
        volume=volume,
        decision_reason='PENDING_ORDER_FILLED',
        choch_state=metadata.get('choch_state'),
        choch_strength=metadata.get('choch_strength'),
        liq_map_score=metadata.get('liq_map_score'),
        liq_map_dir=metadata.get('liq_map_dir'),
        mtf_strength=metadata.get('mtf_strength'),
        mtf_structural=metadata.get('mtf_structural'),
    )

    existing = find_csv_row(HISTORY_FILE, HISTORY_COLUMNS, 'ticket', ticket)
    if existing:
        # Already recorded - the order filled and closed while the bot was not
        # running, so the close sync wrote a thin SYNC row. Merge the captured
        # entry metadata into that row instead of adding a second row for the
        # same ticket, and leave its result and profit alone.
        upsert_csv_row(HISTORY_FILE, HISTORY_COLUMNS, 'ticket', ticket, entry_fields)
        save_trade_memory(
            ticket=ticket,
            strategy=strategy,
            signal=signal,
            result=str(existing.get('result') or 'OPEN'),
            profit=existing.get('profit') or 0,
            date_source=str(existing.get('date_source') or 'MT5_DEALS'),
            **memory_fields,
        )
        print(
            f'🧾 PENDING_ENTRY_MERGED | ticket={ticket} | entry metadata added '
            'to the row already on file'
        )
        return

    tick_fields = mt5_tick_time_fields(_current_tick(symbol), utc_now=datetime.now(timezone.utc))
    save_trade_memory(
        ticket=ticket,
        strategy=strategy,
        signal=signal,
        result='OPEN',
        profit=0,
        date=tick_fields['utc_time'],
        open_time_utc=tick_fields['utc_time'],
        open_time_server=tick_fields['server_time'],
        open_time_server_epoch=tick_fields['server_epoch'],
        open_time_server_epoch_ms=tick_fields['server_epoch_ms'],
        date_source=tick_fields['date_source'],
        time_offset_seconds=tick_fields['time_offset_seconds'],
        server_timezone_assumption=tick_fields['server_timezone_assumption'],
        hour=datetime.now(timezone.utc).hour,
        **memory_fields,
    )

    tracked = {
        int(trade.get('ticket', -1))
        for trade in get_portfolio_state().open_trades
    }
    if ticket not in tracked:
        record_trade_open(
            ticket=ticket,
            strategy=strategy,
            direction=signal,
            lot=volume,
            risk_percent=compute_realized_risk_percent(
                lot=volume,
                entry_price=entry_price,
                sl_price=stop_price,
                balance=_account_balance(),
                symbol=symbol,
            ),
            entry_price=entry_price,
            sl=stop_price,
            tp=target_price,
            symbol=symbol,
            meta={
                'quality_score': metadata.get('quality_score'),
                'session': metadata.get('session'),
                'planned_risk_percent': metadata.get('risk_percent'),
                'source': 'PENDING_ORDER_FILLED',
            },
        )

    persist_trade_log(
        trade_number=ticket,
        signal=signal,
        lot=volume,
        profit=0,
        result='OPEN',
        open_time_utc=tick_fields['utc_time'],
        open_time_server=tick_fields['server_time'],
        open_time_server_epoch=tick_fields['server_epoch'],
        open_time_server_epoch_ms=tick_fields['server_epoch_ms'],
        date_source=tick_fields['date_source'],
        time_offset_seconds=tick_fields['time_offset_seconds'],
        server_timezone_assumption=tick_fields['server_timezone_assumption'],
        risk_percent=metadata.get('risk_percent'),
        magic=int(metadata.get('magic') or 0),
        build_id=BUILD_ID,
        **entry_fields,
    )
    print(
        f'✅ PENDING_ENTRY_REGISTERED | order={metadata.get("order_ticket")} '
        f'| ticket={ticket} | strategy={strategy} | lot={volume}'
        f' | entry={entry_price}'
    )
