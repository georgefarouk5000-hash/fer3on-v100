import csv
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from analytics.csv_truth_bridge import _csv_row_to_trade_record
from core import ai_memory, data_integrity, trade_logger
from core import institutional_dashboard, strategy_kill_switch
from core import trade_executor
from core import mt5_history_sync
from core.mt5_time import UNRESOLVED, server_epoch_to_utc
from tools.repair_trade_timestamps import (
    _compare_history_with_deals,
    _direct_deal_positions,
    _parse_csv_text,
    _scope_plans_to_account,
    build_repair_plan,
)


def test_normalize_missing_date_does_not_invent_current_time():
    row = data_integrity.normalize_row({"ticket": "1"})

    assert row["date"] == ""
    assert row["date_source"] == "MISSING"


def test_normalize_unresolved_date_stays_blank():
    row = data_integrity.normalize_row({
        "ticket": "2",
        "date": "UNRESOLVED",
        "date_source": "UNRESOLVED",
        "profit": 12.5,
    })

    assert row["date"] == ""
    assert row["date_source"] == "UNRESOLVED"
    assert row["profit"] == 12.5


def test_bom_csv_round_trip_preserves_dates_and_removes_bom(tmp_path):
    path = tmp_path / "trades.csv"
    path.write_bytes(
        b"\xef\xbb\xbfdate,ticket,profit,result\r\n"
        b"2026-11-27T09:40:30+00:00,1,5,WIN\r\n"
        b"2026-11-28T10:00:00+00:00,2,-2,LOSS\r\n"
    )

    rows = data_integrity.read_csv_records(str(path))
    data_integrity.dump_rows(str(path), data_integrity.HISTORY_COLUMNS, rows)

    assert path.read_bytes()[:3] != b"\xef\xbb\xbf"
    with path.open(encoding="utf-8", newline="") as stream:
        saved = list(csv.DictReader(stream))
    assert [row["date"] for row in saved] == [
        "2026-11-27T09:40:30+00:00",
        "2026-11-28T10:00:00+00:00",
    ]


def test_git_csv_text_parser_handles_a_bom_header():
    rows = _parse_csv_text(
        "\ufeffdate,ticket\n2026-07-27T03:28:59+00:00,123\n"
    )

    assert rows[0]["date"] == "2026-07-27T03:28:59+00:00"


def test_upsert_result_does_not_change_any_trade_date(tmp_path):
    path = tmp_path / "trades.csv"
    path.write_text(
        "date,ticket,profit,result\n"
        "2026-11-27T09:40:30+00:00,1,5,OPEN\n"
        "2026-11-28T10:00:00+00:00,2,-2,LOSS\n",
        encoding="utf-8",
    )

    data_integrity.upsert_csv_row(
        str(path),
        data_integrity.HISTORY_COLUMNS,
        "ticket",
        "1",
        {"result": "WIN"},
    )

    rows = data_integrity.read_csv_records(str(path))
    assert [row["date"] for row in rows] == [
        "2026-11-27T09:40:30+00:00",
        "2026-11-28T10:00:00+00:00",
    ]
    assert rows[0]["result"] == "WIN"


def test_new_trade_log_keeps_post_confirmation_tick_fields(tmp_path, monkeypatch):
    path = tmp_path / "trades.csv"
    event_time = "2026-11-27T09:40:30+00:00"
    server_time = "2026-11-27T11:40:30"
    monkeypatch.setattr(trade_logger, "CSV_FILE", str(path))
    monkeypatch.setattr(trade_logger, "get_cached_account_id", lambda: "")

    trade_logger.log_trade(
        123,
        "BUY",
        0.01,
        0,
        result="OPEN",
        strategy="DAILY",
        open_time_utc=event_time,
        open_time_server=server_time,
        open_time_server_epoch="1795794030",
        open_time_server_epoch_ms="1795794030000",
        time_offset_seconds=7200,
        server_timezone_assumption="Measured from post-confirmation tick",
        date_source="BOT_TICK_POST_CONFIRMATION",
    )

    with path.open(encoding="utf-8-sig", newline="") as stream:
        row = next(csv.DictReader(stream))
    assert row["date"] == event_time
    assert row["open_time_utc"] == event_time
    assert row["open_time_server"] == server_time
    assert row["open_time_server_epoch"] == "1795794030"
    assert row["open_time_server_epoch_ms"] == "1795794030000"
    assert row["close_time_utc"] == ""
    assert row["time_offset_seconds"] == "7200"
    assert row["date_source"] == "BOT_TICK_POST_CONFIRMATION"


def test_new_trade_log_can_record_unresolved_tick_without_inventing_utc(
    tmp_path, monkeypatch
):
    path = tmp_path / "trades.csv"
    monkeypatch.setattr(trade_logger, "CSV_FILE", str(path))
    monkeypatch.setattr(trade_logger, "get_cached_account_id", lambda: "")

    trade_logger.log_trade(
        124,
        "BUY",
        0.01,
        0,
        result="OPEN",
        strategy="DAILY",
        open_time_utc="",
        open_time_server="2026-03-15T12:00:00",
        open_time_server_epoch="1773576000",
        date_source=UNRESOLVED,
    )

    with path.open(encoding="utf-8-sig", newline="") as stream:
        row = next(csv.DictReader(stream))
    assert row["date"] == ""
    assert row["open_time_utc"] == ""
    assert row["date_source"] == UNRESOLVED


def test_executor_tick_capture_failure_is_nonfatal(monkeypatch):
    class BrokenMT5:
        @staticmethod
        def symbol_info_tick(_symbol):
            raise RuntimeError("tick unavailable")

    logged = []
    monkeypatch.setattr(trade_executor, "mt5", BrokenMT5())
    monkeypatch.setattr(trade_executor, "MT5_AVAILABLE", True)
    monkeypatch.setattr(
        trade_executor,
        "_log_executor_exception",
        lambda event, exc, **extra: logged.append((event, str(exc), extra)),
    )

    fields = trade_executor._capture_post_confirmation_tick_time("EURUSD", "DAILY")

    assert fields["date_source"] == UNRESOLVED
    assert fields["utc_time"] == ""
    assert logged == [(
        "POST_CONFIRMATION_TICK_TIME_CAPTURE_FAILED",
        "tick unavailable",
        {"strategy": "DAILY", "symbol": "EURUSD"},
    )]


def test_ai_memory_keeps_open_date_and_persists_close_time(tmp_path, monkeypatch):
    path = tmp_path / "ai_memory.csv"
    open_time = "2026-11-27T09:40:30+00:00"
    close_time = "2026-11-27T10:00:30+00:00"
    monkeypatch.setattr(ai_memory, "AI_MEMORY_FILE", str(path))
    monkeypatch.setattr(ai_memory, "get_cached_account_id", lambda: "")
    monkeypatch.setattr(ai_memory, "deal_exists", lambda ticket: path.exists())

    ai_memory.save_trade_memory(
        123,
        "DAILY",
        "BUY",
        "OPEN",
        0,
        date=open_time,
        open_time_utc=open_time,
        date_source="BOT_OPEN",
    )
    ai_memory.save_trade_memory(
        123,
        "DAILY",
        "BUY",
        "WIN",
        5,
        close_time_utc=close_time,
        date_source="MT5_DEALS",
        time_offset_seconds=0,
    )

    with path.open(encoding="utf-8-sig", newline="") as stream:
        row = next(csv.DictReader(stream))
    assert row["date"] == open_time
    assert row["open_time_utc"] == open_time
    assert row["close_time_utc"] == close_time


def test_ai_memory_clears_date_when_close_time_is_unresolved(tmp_path, monkeypatch):
    path = tmp_path / "ai_memory.csv"
    monkeypatch.setattr(ai_memory, "AI_MEMORY_FILE", str(path))
    monkeypatch.setattr(ai_memory, "get_cached_account_id", lambda: "")
    monkeypatch.setattr(ai_memory, "deal_exists", lambda ticket: path.exists())

    ai_memory.save_trade_memory(
        125,
        "DAILY",
        "BUY",
        "OPEN",
        0,
        date="2026-03-15T10:00:00+00:00",
        open_time_utc="2026-03-15T10:00:00+00:00",
        date_source="BOT_OPEN",
    )
    ai_memory.save_trade_memory(
        125,
        "DAILY",
        "BUY",
        "WIN",
        12.5,
        date=UNRESOLVED,
        close_time_utc=UNRESOLVED,
        date_source=UNRESOLVED,
    )

    with path.open(encoding="utf-8-sig", newline="") as stream:
        row = next(csv.DictReader(stream))
    assert row["date"] == ""
    assert row["date_source"] == UNRESOLVED
    assert row["profit"] == "12.5"


def test_csv_truth_bridge_uses_separate_utc_times_and_excludes_unresolved():
    opened = "2026-11-27T09:40:30+00:00"
    closed = "2026-11-27T10:00:30+00:00"
    record = _csv_row_to_trade_record({
        "ticket": "123",
        "strategy": "DAILY",
        "date": closed,
        "date_source": "MT5_DEALS",
        "open_time_utc": opened,
        "close_time_utc": closed,
    })

    assert record.open_time == opened
    assert record.close_time == closed
    assert record.duration_sec == 1200

    unresolved = _csv_row_to_trade_record({
        "ticket": "124",
        "strategy": "DAILY",
        "date": "2026-11-29T23:38:12+00:00",
        "date_source": "UNRESOLVED",
    })
    assert unresolved.open_time == ""
    assert unresolved.close_time == ""
    assert unresolved.session == "UNKNOWN"


def test_unknown_timestamps_do_not_enter_kill_switch_window(
    tmp_path, monkeypatch
):
    path = tmp_path / "trades.csv"
    path.write_text(
        "date,ticket,strategy,result,profit,date_source,account_id,build_id\n"
        "2026-11-30T00:00:00+00:00,1,DAILY,LOSS,-50,UNRESOLVED,,build\n"
        "2026-11-30T00:00:00+00:00,2,DAILY,LOSS,-5,MT5_DEALS,,build\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(strategy_kill_switch, "TRADES_CSV_PATH", str(path))
    monkeypatch.setattr(strategy_kill_switch, "_current_account_id", lambda: "")

    import core.build_scope

    monkeypatch.setattr(
        core.build_scope,
        "filter_current_build_rows",
        lambda rows, date_field: rows,
    )

    rows = strategy_kill_switch._read_recent_trades(hours=48)

    assert [row["ticket"] for row in rows] == ["2"]


def test_market_date_group_uses_unknown_bucket_for_unresolved_rows():
    rows = [
        {
            "date": "2026-11-30T00:00:00+00:00",
            "date_source": "UNRESOLVED",
            "profit": 20,
        },
        {
            "date": "2026-11-30T00:00:00+00:00",
            "date_source": "MT5_DEALS",
            "profit": 5,
        },
    ]

    assert institutional_dashboard._group_pnl(rows, 10) == {
        "2026-11-30": 5,
        "UNKNOWN": 20,
    }


@pytest.mark.parametrize(
    "server_time",
    [
        datetime(2026, 3, 8, 0, 0, tzinfo=timezone.utc),
        datetime(2026, 3, 29, 23, 59, tzinfo=timezone.utc),
        datetime(2026, 10, 25, 0, 0, tzinfo=timezone.utc),
        datetime(2026, 11, 1, 23, 59, tzinfo=timezone.utc),
    ],
)
def test_mt5_deal_epoch_in_dst_uncertainty_window_stays_unresolved(server_time):
    assert server_epoch_to_utc(server_time.timestamp()) == UNRESOLVED


def test_direct_deal_index_does_not_assign_utc_inside_dst_window():
    opening = datetime(2026, 3, 15, 12, 0, tzinfo=timezone.utc).timestamp()
    closing = datetime(2026, 3, 15, 12, 10, tzinfo=timezone.utc).timestamp()
    deals = [
        SimpleNamespace(
            position_id=1, entry=0, time=opening, ticket=11, order=101,
            volume=0.01, profit=0, commission=0, swap=0, fee=0,
        ),
        SimpleNamespace(
            position_id=1, entry=1, time=closing, ticket=12, order=102,
            volume=0.01, profit=1, commission=0, swap=0, fee=0,
        ),
    ]

    positions = _direct_deal_positions(deals)

    assert positions["1"]["open_time"] is None
    assert positions["1"]["close_time"] is None
    assert positions["deal:12"]["event_time"] is None


def test_history_sync_keeps_profit_when_close_time_is_unresolved(
    tmp_path, monkeypatch
):
    opening_time = datetime(2026, 3, 15, 12, 0, tzinfo=timezone.utc).timestamp()
    closing_time = datetime(2026, 3, 15, 12, 10, tzinfo=timezone.utc).timestamp()
    deals = [
        SimpleNamespace(
            ticket=701,
            position_id=700,
            order=700,
            entry=0,
            type=0,
            time=opening_time,
            time_msc=int(opening_time * 1000),
            volume=0.01,
            price=3000.0,
            profit=0.0,
            commission=0.0,
            swap=0.0,
            fee=0.0,
            comment="open",
            magic=123,
            symbol="XAUUSD",
        ),
        SimpleNamespace(
            ticket=702,
            position_id=700,
            order=700,
            entry=1,
            type=0,
            time=closing_time,
            time_msc=int(closing_time * 1000),
            volume=0.01,
            price=3010.0,
            profit=10.0,
            commission=0.0,
            swap=0.0,
            fee=0.0,
            comment="close",
            magic=123,
            symbol="XAUUSD",
        ),
    ]

    class FakeMT5:
        @staticmethod
        def history_deals_get(*_args):
            return deals

    persisted_rows = []
    saved_memory = []
    saved_truth = []
    monkeypatch.setattr(mt5_history_sync, "MT5_AVAILABLE", True)
    monkeypatch.setattr(mt5_history_sync, "mt5", FakeMT5())
    monkeypatch.setattr(mt5_history_sync, "initialize_mt5_history", lambda: None)
    monkeypatch.setattr(
        mt5_history_sync,
        "shadow_reconcile_open_records",
        lambda: {"candidates": 0, "logged": 0},
    )
    monkeypatch.setattr(mt5_history_sync, "_load_history_sync_baseline", lambda: None)
    monkeypatch.setattr(mt5_history_sync, "FILE_NAME", str(tmp_path / "mt5.csv"))
    monkeypatch.setattr(
        mt5_history_sync, "HISTORY_FILE", str(tmp_path / "trades.csv")
    )
    monkeypatch.setattr(
        mt5_history_sync,
        "DEAL_EVENTS_FILE",
        str(tmp_path / "deal-events.jsonl"),
    )
    monkeypatch.setattr(
        mt5_history_sync,
        "read_csv_records",
        lambda *_args: [],
    )
    monkeypatch.setattr(
        mt5_history_sync,
        "get_cached_account_id",
        lambda: "test-account",
    )
    monkeypatch.setattr(
        mt5_history_sync,
        "resolve_trade_identity",
        lambda **_kwargs: {
            "strategy": "DAILY",
            "magic": 123,
            "raw_magic": 123,
            "magic_mismatch": False,
        },
    )
    monkeypatch.setattr(
        mt5_history_sync,
        "upsert_csv_row",
        lambda _path, _columns, _key, _ticket, updates: persisted_rows.append(updates),
    )
    monkeypatch.setattr(
        mt5_history_sync,
        "save_trade_memory",
        lambda **kwargs: saved_memory.append(kwargs),
    )
    monkeypatch.setattr(
        mt5_history_sync,
        "append_trade",
        lambda record: saved_truth.append(record),
    )
    for name in (
        "append_trade_event",
        "record_trade_outcome",
        "register_win",
        "register_loss",
        "record_trade_close",
        "record_trade_partial_close",
    ):
        monkeypatch.setattr(mt5_history_sync, name, lambda *args, **kwargs: None)
    monkeypatch.setattr(
        mt5_history_sync,
        "update_certification_progress",
        lambda: {"closed_trade_count": 1},
    )

    result = mt5_history_sync.sync_mt5_history()

    assert result["synced"] == 1
    assert result["history_rows"] == 1
    assert persisted_rows[0]["profit"] == 10.0
    assert persisted_rows[0]["date"] == UNRESOLVED
    assert persisted_rows[0]["date_source"] == UNRESOLVED
    assert saved_memory[0]["profit"] == 10.0
    assert saved_memory[0]["date_source"] == UNRESOLVED
    assert saved_truth[0].profit == 10.0
    assert saved_truth[0].open_time == UNRESOLVED
    assert saved_truth[0].close_time == UNRESOLVED
    with (tmp_path / "mt5.csv").open(encoding="utf-8", newline="") as stream:
        history_values = next(csv.reader(stream))
    history_row = dict(zip(mt5_history_sync.MT5_HISTORY_COLUMNS, history_values))
    assert history_row["profit"] == "10.0"
    assert history_row["close_time"] == UNRESOLVED


def test_dry_run_prefers_direct_mt5_utc_evidence_from_fake_temp_files(tmp_path):
    source_files = {
        "trades.csv": [{
            "date": "2026-11-29T23:38:12+00:00",
            "ticket": "123",
            "signal": "BUY",
            "lot": "0.01",
            "profit": "5.00",
            "result": "WIN",
            "strategy": "DAILY",
            "date_source": "",
        }],
        "history.csv": [],
        "execution.csv": [],
        "baseline.csv": [{
            "date": "2026-11-27T09:40:30+00:00",
            "ticket": "123",
            "signal": "BUY",
            "lot": "0.01",
            "profit": "5.00",
            "result": "WIN",
            "strategy": "DAILY",
            "exec_grade": "A",
        }],
    }
    loaded = {}
    for name, rows in source_files.items():
        path = tmp_path / name
        columns = list(rows[0]) if rows else ["ticket"]
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=columns)
            writer.writeheader()
            writer.writerows(rows)
        with path.open(encoding="utf-8", newline="") as stream:
            loaded[name] = list(csv.DictReader(stream))

    opened = datetime(2026, 11, 27, 9, 40, 30, tzinfo=timezone.utc)
    closed = datetime(2026, 11, 27, 10, 0, 30, tzinfo=timezone.utc)
    direct_position = {
        "open_time": opened,
        "close_time": closed,
        "open_volume": 0.01,
        "net_profit": 5.0,
        "is_fully_closed": True,
    }
    direct_deal = {
        "entry": 1,
        "event_time": closed,
        "position": direct_position,
        "is_final_close": True,
    }
    plans = build_repair_plan(
        loaded["trades.csv"],
        mt5_history_rows=loaded["history.csv"],
        execution_rows=loaded["execution.csv"],
        direct_positions={"deal:123": direct_deal},
        baseline_rows=loaded["baseline.csv"],
    )

    assert plans[0]["source"] == "MT5_DEALS"
    assert plans[0]["open_time_utc"] == "2026-11-27T09:40:30+00:00"
    assert plans[0]["close_time_utc"] == "2026-11-27T10:00:30+00:00"
    assert plans[0]["date"] == "2026-11-27T10:00:30+00:00"
    assert plans[0]["resolved"] is True


def test_unresolved_trade_does_not_inherit_unverified_timestamps():
    current = {
        "date": "2026-11-29T23:38:12+00:00",
        "ticket": "123",
        "signal": "BUY",
        "lot": "0.01",
        "profit": "5.00",
        "result": "WIN",
        "strategy": "DAILY",
    }
    history = {
        "ticket": "123",
        "strategy": "DAILY",
        "volume": "0.01",
        "position_net_profit": "5.00",
        "open_time": "2026-11-27T09:40:30+00:00",
        "close_time": "2026-11-27T10:00:30+00:00",
    }
    baseline = {
        **current,
        "date": "2026-11-27T09:40:30+00:00",
        "exec_grade": "A",
    }

    plans = build_repair_plan(
        [current],
        mt5_history_rows=[history],
        execution_rows=[],
        direct_positions={},
        baseline_rows=[baseline],
    )

    assert plans[0]["matching_mt5_history_candidate"] is True
    assert plans[0]["source"] == "UNRESOLVED"
    assert plans[0]["date_source"] == "UNRESOLVED"
    assert plans[0]["date"] == current["date"]
    assert plans[0]["open_time_utc"] == ""
    assert plans[0]["close_time_utc"] == ""


def test_git_sync_baseline_timestamp_remains_candidate_until_verified():
    current = {
        "date": "2026-11-29T23:38:12+00:00",
        "ticket": "123",
        "signal": "BUY",
        "lot": "0.01",
        "profit": "5.00",
        "result": "WIN",
        "strategy": "DAILY",
    }
    baseline = {
        **current,
        "date": "2026-08-05T13:00:00+00:00",
        "exec_grade": "SYNC",
    }

    plans = build_repair_plan(
        [current],
        mt5_history_rows=[],
        execution_rows=[],
        direct_positions={},
        baseline_rows=[baseline],
    )

    assert plans[0]["source"] == "GIT_BASELINE_CANDIDATE"
    assert plans[0]["candidate_date_utc"] == baseline["date"]
    assert plans[0]["resolved"] is False
    assert plans[0]["date"] == current["date"]
    assert plans[0]["close_time_utc"] == ""


def test_direct_time_is_not_applied_to_other_or_unidentified_accounts():
    rows = [
        {
            "date": "2026-11-29T23:38:12+00:00",
            "ticket": "1",
            "signal": "BUY",
            "lot": "0.01",
            "profit": "5.00",
            "result": "WIN",
            "strategy": "DAILY",
            "account_id": "other",
        },
        {
            "date": "2026-11-29T23:38:12+00:00",
            "ticket": "2",
            "signal": "BUY",
            "lot": "0.01",
            "profit": "5.00",
            "result": "WIN",
            "strategy": "DAILY",
            "account_id": "",
        },
    ]
    opened = datetime(2026, 11, 27, 9, 40, 30, tzinfo=timezone.utc)
    closed = datetime(2026, 11, 27, 10, 0, 30, tzinfo=timezone.utc)
    positions = {}
    for ticket in ("1", "2"):
        position = {
            "open_time": opened,
            "close_time": closed,
            "open_volume": 0.01,
            "net_profit": 5.0,
            "is_fully_closed": True,
        }
        positions[f"deal:{ticket}"] = {
            "entry": 1,
            "event_time": closed,
            "position": position,
            "is_final_close": True,
        }
    plans = build_repair_plan(
        rows,
        mt5_history_rows=[],
        execution_rows=[],
        direct_positions=positions,
        baseline_rows=[],
    )

    _scope_plans_to_account(
        rows,
        plans,
        current_account_id="current",
        baseline_rows=[],
    )

    assert plans[0]["source"] == "UNRESOLVED_ACCOUNT_MISMATCH"
    assert plans[0]["close_time_utc"] == ""
    assert plans[1]["source"] == "MT5_DEALS_ACCOUNT_UNKNOWN"
    assert plans[1]["close_time_utc"] == ""
    assert plans[1]["candidate_close_time_utc"] == closed.isoformat()


def test_history_offset_diagnostics_use_deal_ticket_epoch_as_reference():
    direct_close = SimpleNamespace(
        ticket=123,
        entry=1,
        time=datetime(2026, 11, 10, 11, 0, tzinfo=timezone.utc).timestamp(),
    )
    result = _compare_history_with_deals(
        [direct_close],
        [{
            "ticket": "123",
            "close_time": "2026-11-10T09:00:00+00:00",
        }],
    )

    assert result["matched_close_deals"] == 1
    assert result["stored_minus_direct_seconds_counts"] == {"-7200": 1}
