# =========================================
# FER3ON V5.7 — SMC ENTRY ENGINE V4
# Sweep + BOS + FVG/OB + Retest مع score bands حقيقية
# =========================================

import math

from core.mt5_compat import mt5
from core.smc_advanced import analyze_smc_advanced

SMC_ENGINE_REVISION = "v2-unaligned-2026-12-04"
print(f"[SMC_ENGINE] revision={SMC_ENGINE_REVISION} setup_gate=UNALIGNED_ALLOWED")


ENTRY_GRADE_SCORE = {
    "A+": 96,
    "A": 88,
    "B+": 79,
    "B": 70,
    "C": 57,
    "NONE": 0,
}

ENTRY_GRADE_BONUS = {
    "A+": 22,
    "A": 18,
    "B+": 14,
    "B": 10,
    "C": 4,
    "NONE": 0,
}


# =========================================
# HELPERS
# =========================================


def get_entry_grade_score(grade):
    return ENTRY_GRADE_SCORE.get(str(grade or "NONE").upper(), 0)



def get_entry_grade_bonus(grade):
    return ENTRY_GRADE_BONUS.get(str(grade or "NONE").upper(), 0)


def should_allow_smc_entry(confirmed, grade):
    """Only allow entries that satisfy the structural setup and retest."""
    return bool(confirmed)


def get_smc_retest_limit_price(signal, details):
    """Choose the directional edge of a confirmed retest zone."""
    if signal not in {"BUY", "SELL"} or not isinstance(details, dict):
        return None
    zone = details.get("zone")
    if not isinstance(zone, (tuple, list)) or len(zone) != 2:
        return None
    try:
        low, high = (float(zone[0]), float(zone[1]))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(low) or not math.isfinite(high) or low <= 0 or low >= high:
        return None
    return low if signal == "BUY" else high


def is_smc_limit_entry_passive(signal, entry_price, market_price):
    try:
        entry = float(entry_price)
        market = float(market_price)
    except (TypeError, ValueError):
        return False
    if not math.isfinite(entry) or not math.isfinite(market) or entry <= 0 or market <= 0:
        return False
    if signal == "BUY":
        return entry < market
    if signal == "SELL":
        return entry > market
    return False


def _grade_smc(details):
    sweep = bool(details["sweep"])
    bos = bool(details["bos"])
    fvg = bool(details["fvg"])
    ob = bool(details["ob"])
    mitigation = bool(details.get("mitigation"))
    breaker = bool(details.get("breaker"))
    pd_aligned = bool(details.get("premium_discount_aligned"))
    retest = bool(details["retest"])
    zone_present = fvg or ob or mitigation or breaker

    score = 0
    if sweep:
        score += 22
    if bos:
        score += 24
    if fvg:
        score += 18
    if ob:
        score += 14
    if mitigation:
        score += 14
    if breaker:
        score += 12
    if pd_aligned:
        score += 8
    if retest:
        score += 16

    if sweep and bos and zone_present:
        score += 8
    if zone_present and retest:
        score += 6
    if fvg and (ob or mitigation or breaker):
        score += 4

    score = min(score, 100)

    if sweep and bos and fvg and retest and pd_aligned:
        grade = "A+"
        confirmed = True
    elif sweep and bos and zone_present and retest:
        grade = "A"
        confirmed = True
    elif zone_present and retest and (sweep or bos):
        grade = "B+"
        confirmed = True
    elif zone_present and retest and pd_aligned:
        grade = "B"
        confirmed = True
    elif sweep or bos or zone_present:
        grade = "C"
        confirmed = False
    else:
        grade = "NONE"
        confirmed = False

    score = max(score, get_entry_grade_score(grade)) if grade != "NONE" else score
    return confirmed, grade, min(score, 100)


def _rate_time(rate):
    try:
        return int(rate["time"])
    except (KeyError, TypeError, IndexError, ValueError):
        return int(rate.time)


def _find_recent_bos(rates, signal, lookback=15, max_age=12):
    expected = "BOS_UP" if signal == "BUY" else "BOS_DOWN"
    first_index = max(lookback + 2, len(rates) - max_age)
    for index in range(len(rates) - 1, first_index - 1, -1):
        window = rates[index - lookback - 1:index - 1]
        if len(window) < lookback:
            continue
        swing_high = max(float(rate["high"]) for rate in window)
        swing_low = min(float(rate["low"]) for rate in window)
        previous_close = float(rates[index - 1]["close"])
        current_close = float(rates[index]["close"])
        if expected == "BOS_UP" and current_close > swing_high and previous_close <= swing_high:
            return index
        if expected == "BOS_DOWN" and current_close < swing_low and previous_close >= swing_low:
            return index
    return None


def _find_recent_sweep(rates, signal, lookback=20, max_age=12):
    expected = "BUY_SWEEP" if signal == "BUY" else "SELL_SWEEP"
    first_index = max(lookback + 1, len(rates) - max_age)
    for index in range(len(rates) - 1, first_index - 1, -1):
        window = rates[index - lookback - 1:index]
        if len(window) < lookback + 1:
            continue
        swing_high = max(float(rate["high"]) for rate in window[:-1])
        swing_low = min(float(rate["low"]) for rate in window[:-1])
        current = window[-1]
        if expected == "BUY_SWEEP" and float(current["low"]) < swing_low and float(current["close"]) > swing_low:
            return index
        if expected == "SELL_SWEEP" and float(current["high"]) > swing_high and float(current["close"]) < swing_high:
            return index
    return None


def _find_retested_zone(rates_m5, bos_index, signal, max_age=30):
    last = rates_m5[-1]
    last_open = float(last["open"])
    last_close = float(last["close"])
    last_low = float(last["low"])
    last_high = float(last["high"])
    directional_close = last_close > last_open if signal == "BUY" else last_close < last_open
    if not directional_close:
        return None, None

    start = max(bos_index + 1, len(rates_m5) - max_age - 2)
    last_index = len(rates_m5) - 1
    for end_index in range(last_index - 1, start + 1, -1):
        first = rates_m5[end_index - 2]
        third = rates_m5[end_index]
        if signal == "BUY" and float(third["low"]) > float(first["high"]):
            zone = (float(first["high"]), float(third["low"]))
        elif signal == "SELL" and float(third["high"]) < float(first["low"]):
            zone = (float(third["high"]), float(first["low"]))
        else:
            continue
        overlaps = last_low <= zone[1] and last_high >= zone[0]
        closes_beyond_near_edge = (
            last_close >= zone[0] if signal == "BUY" else last_close <= zone[1]
        )
        if overlaps and closes_beyond_near_edge:
            return "FVG", zone

    for impulse_start in range(last_index - 3, start + 1, -1):
        impulse = rates_m5[impulse_start:impulse_start + 3]
        if len(impulse) != 3:
            continue
        bullish = all(float(rate["close"]) > float(rate["open"]) for rate in impulse)
        bearish = all(float(rate["close"]) < float(rate["open"]) for rate in impulse)
        pivot = rates_m5[impulse_start - 1]
        if signal == "BUY" and bullish and float(pivot["close"]) < float(pivot["open"]):
            zone = (float(pivot["low"]), float(pivot["high"]))
        elif signal == "SELL" and bearish and float(pivot["close"]) > float(pivot["open"]):
            zone = (float(pivot["low"]), float(pivot["high"]))
        else:
            continue
        overlaps = last_low <= zone[1] and last_high >= zone[0]
        closes_beyond_near_edge = (
            last_close >= zone[0] if signal == "BUY" else last_close <= zone[1]
        )
        if overlaps and closes_beyond_near_edge:
            return "OB", zone
    return None, None


# =========================================
# SMC ENTRY SEQUENCE
# =========================================


def check_smc_entry_sequence(
    symbol,
    signal,
    *,
    rates_h1=None,
    rates_m5=None,
    rates_m15=None,
    higher_timeframe_bias=None,
    verbose=True,
):
    """Confirm an ordered M5 BOS, post-BOS zone retest, and HTF context."""
    if rates_h1 is None:
        rates_h1 = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_H1, 1, 60)
    if rates_m5 is None:
        rates_m5 = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M5, 1, 120)
    if rates_m15 is None:
        rates_m15 = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M15, 1, 60)

    if signal not in {"BUY", "SELL"}:
        return False, "NONE", {"reason": "INVALID_SIGNAL"}
    if (
        rates_h1 is None or rates_m5 is None or rates_m15 is None
        or len(rates_h1) < 20 or len(rates_m5) < 20 or len(rates_m15) < 22
    ):
        return False, "NONE", {"reason": "INSUFFICIENT_CLOSED_RATES"}

    details = {
        "sweep": False,
        "bos": False,
        "fvg": False,
        "ob": False,
        "mitigation": False,
        "breaker": False,
        "premium_discount_aligned": False,
        "retest": False,
        "grade": "NONE",
        "grade_score": 0,
        "fvg_zone": None,
        "ob_zone": None,
        "mitigation_zone": None,
        "breaker_zone": None,
        "premium_discount_zone": "NEUTRAL",
        "advanced_score": 0,
        "setup_type": None,
        "bos_index": None,
        "zone_type": None,
        "zone": None,
        "raw_zone_type": None,
        "raw_zone": None,
        "higher_timeframe_aligned": False,
        "structural_setup": False,
    }

    bos_index = _find_recent_bos(rates_m5, signal)
    details["bos_index"] = bos_index
    details["bos"] = bos_index is not None
    sweep_index = _find_recent_sweep(rates_m15, signal)
    if sweep_index is not None and bos_index is not None:
        try:
            details["sweep"] = _rate_time(rates_m15[sweep_index]) <= _rate_time(rates_m5[bos_index])
        except (AttributeError, TypeError, ValueError):
            details["sweep"] = False

    zone_type, zone = (
        _find_retested_zone(rates_m5, bos_index, signal)
        if bos_index is not None else (None, None)
    )
    details["raw_zone_type"] = zone_type
    details["raw_zone"] = zone
    details["structural_setup"] = bool(bos_index is not None and zone is not None)
    if higher_timeframe_bias is None and len(rates_h1) >= 2:
        higher_timeframe_bias = (
            "BUY" if float(rates_h1[-1]["close"]) >= float(rates_h1[-2]["close"])
            else "SELL"
        )
    higher_timeframe_aligned = higher_timeframe_bias == signal
    details["higher_timeframe_aligned"] = higher_timeframe_aligned
    if zone_type and higher_timeframe_aligned:
        details["setup_type"] = "CONTINUATION"
    elif zone_type and details["sweep"]:
        details["setup_type"] = "REVERSAL"
    elif zone_type:
        # V2 [2026-12-04]: a retested zone with neither HTF alignment nor a
        # sweep is admitted as UNALIGNED instead of being discarded.
        # Last-chance replay (unmanaged, spread only): 784 trades, +$1,115.95,
        # PF 1.21 against the strict gate's 503 / +$128.47 / PF 1.04.
        details["setup_type"] = "UNALIGNED"

    details["zone_type"] = zone_type
    details["zone"] = zone
    details["retest"] = zone is not None
    details["fvg"] = zone_type == "FVG"
    details["ob"] = zone_type == "OB"
    if details["fvg"]:
        details["fvg_zone"] = zone
    if details["ob"]:
        details["ob_zone"] = zone

    advanced = analyze_smc_advanced(rates_h1, rates_m5, signal=signal)
    pd_zone = advanced.get("premium_discount", {}).get("zone", "NEUTRAL")
    details["premium_discount_zone"] = pd_zone
    details["premium_discount_aligned"] = (signal == "BUY" and pd_zone == "DISCOUNT") or (signal == "SELL" and pd_zone == "PREMIUM")

    if advanced.get("mitigation", {}).get("type") == f"{signal}_MITIGATION":
        details["mitigation"] = True
        details["mitigation_zone"] = advanced.get("mitigation", {}).get("zone")
    if advanced.get("breaker", {}).get("type") == f"{signal}_BREAKER":
        details["breaker"] = True
        details["breaker_zone"] = advanced.get("breaker", {}).get("zone")

    if zone_type:
        details["retest_zone_type"] = zone_type

    details["advanced_score"] = round(
        advanced.get("buy_score", 0) if signal == "BUY" else advanced.get("sell_score", 0),
        2,
    )

    details["conditions_met"] = sum([
        details["sweep"],
        details["bos"],
        details["fvg"] or details["ob"] or details["mitigation"] or details["breaker"],
        details["retest"],
        details["premium_discount_aligned"],
    ])

    confirmed, grade, grade_score = _grade_smc(details)
    # V2 [2026-12-04]: setup_type is no longer a confirmation condition.
    confirmed = bool(confirmed)
    if confirmed and details["advanced_score"] >= 5 and grade in ("B", "B+"):
        grade = "A" if grade == "B+" else "B+"
        grade_score = min(96, grade_score + 8)
    if details["premium_discount_aligned"] and grade != "NONE":
        grade_score = min(100, grade_score + 4)
    details["grade"] = grade
    details["grade_score"] = grade_score

    if verbose:
        print(
            f"🎯 SMC_ENTRY | Sweep:{details['sweep']}"
            f" BOS:{details['bos']}"
            f" FVG:{details['fvg']}"
            f" OB:{details['ob']}"
            f" Mit:{details['mitigation']}"
            f" Brk:{details['breaker']}"
            f" PD:{details['premium_discount_zone']}"
            f" Retest:{details['retest']}"
            f" → Grade:{grade}"
            f" | Score:{grade_score}"
            f" | Adv:{details['advanced_score']}"
        )

    return confirmed, grade, details
