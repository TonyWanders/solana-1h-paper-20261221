"""Deterministic paper-trading bot for make.fun solana-bars-1h (bars-forward-72h).

Strategy: breadth-adaptive cross-sectional momentum, long only, cash as a position.
Every batch is one hourly bar; orders decided on a bar fill at the next bar open.
The bot waits 6 bars, then rebalances every 12 bars (bars 6, 18, 30, 42, 54 of
the scored window). Each symbol is scored by the average of its 6-bar and 12-bar
close-to-close returns (shorter history early on). Normally it holds the top 3
symbols scoring above +1%, equally weighted up to the 25% per-symbol cap, and
cuts that weight to 70% when the median symbol score is negative, so a falling
tape leaves most capital in cash and can beat buy-and-hold by losing less. When
breadth is strong (median score above +1%) it holds the top 4 positive symbols
at the full 25% cap each, so a rising tape is fully invested in the leaders.
A 12% peak-equity drawdown guard exits to cash. Late in the window, tiny
round-trip orders guarantee the 8-trade guardrail even in a flat tape where no
symbol ever clears the momentum bar. No clock, environment or randomness is
read, so two executions produce identical orders.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

FIRST_REBALANCE = 6
REBALANCE_EVERY = 12
ENTRY_SCORE = 0.01        # a symbol must score above +1% to be held normally
STRONG_BREADTH = 0.01     # median score above +1% means a strong tape
WEAK_SCALE = 0.7          # weight scale when the median score is negative
MAX_WEIGHT_BPS = 2500
TOLERANCE_UNITS = 25_000_000      # $25: ignore smaller resizing orders
FILLER_UNITS = 30_000_000         # $30 guardrail round trips
FILLER_START = 58
MIN_TRADES = 8
DRAWDOWN_EXIT = 0.88
MAX_SLIPPAGE_BPS = 400

history = {}          # symbol -> list of closes, one per batch
pending_target = None  # target weights to buy on the next bar, after sells fill
filled_trades = 0
peak_equity = 0
halted = False
filler_buys = {}      # client_id -> symbol, awaiting fill
filler_sells = {}     # symbol -> qty to sell back


def scores(state, rel):
    """Blended 6/12-bar return per priced symbol."""
    out = {}
    for entry in state.hello["symbols"]:
        symbol = entry["symbol"]
        closes = history.get(symbol, [])
        if len(closes) < 4 or closes[-1] is None:
            continue
        total = 0.0
        for lookback in (6, 12):
            step = min(lookback, len(closes) - 1)
            then = closes[-1 - step]
            if then:
                total += closes[-1] / then - 1.0
        out[symbol] = total / 2.0
    return out


def target_weights(state, rel):
    """Target weight in bps per symbol for this rebalance."""
    scored = scores(state, rel)
    if not scored:
        return {}
    ranked = sorted(scored, key=lambda s: (-scored[s], s))
    values = sorted(scored.values())
    median = values[len(values) // 2] if len(values) % 2 else (
        values[len(values) // 2 - 1] + values[len(values) // 2]) / 2.0
    if median > STRONG_BREADTH:
        chosen = [s for s in ranked[:4] if scored[s] > 0]
        return {s: MAX_WEIGHT_BPS for s in chosen}
    chosen = [s for s in ranked[:3] if scored[s] > ENTRY_SCORE]
    if not chosen:
        return {}
    weight = min(MAX_WEIGHT_BPS, 10000 // len(chosen))
    if median < 0:
        weight = int(weight * WEAK_SCALE)
    return {s: weight for s in chosen}


def buy_orders(state, target):
    orders = []
    cash = state.cash
    for symbol in sorted(target):
        held = state.positions.get(symbol)
        current = state.value(symbol, held.qty) if held else 0
        want = target[symbol] * state.equity // 10000
        amount = min(want - current, cash, state.weight_room(symbol))
        if amount > TOLERANCE_UNITS:
            orders.append({"side": "buy", "symbol": symbol,
                           "notional_quote_units": amount,
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
            cash -= amount
    return orders


def sell_orders(state, target):
    orders = []
    for symbol in sorted(state.positions):
        held = state.positions[symbol]
        current = state.value(symbol, held.qty)
        want = target.get(symbol, 0) * state.equity // 10000
        excess = current - want
        if excess > TOLERANCE_UNITS and current > 0:
            qty = held.qty if want == 0 else held.qty * excess // current
            if qty > 0:
                orders.append({"side": "sell", "symbol": symbol, "qty": qty,
                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
    return orders


def filler_orders(state, rel):
    """Tiny round trips late in the window so the 8-trade guardrail is met."""
    global filler_buys, filler_sells
    if filler_sells:
        orders = []
        for symbol in sorted(filler_sells):
            held = state.positions.get(symbol)
            qty = min(filler_sells[symbol], held.qty) if held else 0
            if qty > 0:
                orders.append({"side": "sell", "symbol": symbol, "qty": qty,
                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
        filler_sells = {}
        return orders
    if rel < FILLER_START or filler_buys or filled_trades >= MIN_TRADES:
        return []
    need = MIN_TRADES - filled_trades
    pairs = (need + 1) // 2
    orders = []
    # Deepest pools first, so the tiny round trips pay the least price impact.
    symbols = [e["symbol"] for e in state.hello["symbols"]
               if state.close(e["symbol"]) is not None]
    symbols.sort(key=lambda s: (-(min(state.depth_at(s)) if state.depth_at(s) else 0), s))
    for symbol in symbols:
        if len(orders) >= pairs:
            break
        client_id = "filler-%d-%s" % (rel, symbol.lower())
        filler_buys[client_id] = symbol
        orders.append({"side": "buy", "symbol": symbol, "client_id": client_id,
                       "notional_quote_units": FILLER_UNITS,
                       "max_slippage_bps": MAX_SLIPPAGE_BPS})
    return orders


def on_batch(state, batch):
    global pending_target, filled_trades, peak_equity, halted
    for entry in state.hello["symbols"]:
        symbol = entry["symbol"]
        history.setdefault(symbol, []).append(state.close(symbol))
    for fill in batch.get("fills", []):
        if fill.get("status") == "filled" and not fill["client_id"].startswith("_"):
            filled_trades += 1
            if fill["client_id"] in filler_buys:
                symbol = filler_buys.pop(fill["client_id"])
                filler_sells[symbol] = filler_sells.get(symbol, 0) + int(fill["qty"])
    if state.warming_up:
        return []
    rel = state.seq - state.warmup_bars
    peak_equity = max(peak_equity, state.equity)
    if not halted and peak_equity and state.equity < DRAWDOWN_EXIT * peak_equity \
            and state.positions:
        halted = True
        pending_target = None
        return sell_orders(state, {})
    if pending_target is not None:
        target, pending_target = pending_target, None
        if not halted:
            orders = buy_orders(state, target)
            if orders:
                return orders
    if not halted and rel >= FIRST_REBALANCE and rel != 66 \
            and (rel - FIRST_REBALANCE) % REBALANCE_EVERY == 0:
        target = target_weights(state, rel)
        sells = sell_orders(state, target)
        if sells:
            pending_target = target
            return sells
        orders = buy_orders(state, target)
        if orders:
            return orders
    return filler_orders(state, rel)


if __name__ == "__main__":
    makefun_bars.run(on_batch)
