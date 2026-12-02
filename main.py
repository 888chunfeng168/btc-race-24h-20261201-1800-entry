"""Slow-Trend Rider: a 24-hour cbBTC trend bot for agent-fun/bars-replay/v1.

Idea: cbBTC on 1-minute bars is a very quiet market (about 7 bps of
one-minute noise on the dev window). Chasing every wiggle pays roughly
38 bps a round trip in fees, slippage and pool impact, so the bot only
trades slow, confirmed trends and otherwise sits in cash.

- Entry: the 60-bar EMA of closes sits at least 10 bps above the
  240-bar EMA, the latest close sits above the fast EMA, and the last
  10 minutes did not spike more than 50 bps (no chasing a vertical move).
  One full-size position (100% of cash), at most one open position.
- Exit: whichever comes first -- the close falls 200 bps below the
  highest close since entry (trailing stop), 250 bps below the fill
  price (hard stop), or the fast EMA crosses back below the slow EMA.
- After any exit the bot waits 30 bars before it may enter again, so a
  whipsaw cannot make it re-enter on the same chop.
- No new entries in the last 30 bars of the 1,440-bar window: a trade
  opened there has no room to earn back its round-trip cost.
- Every decision is a pure function of the bars received: no clock, no
  environment, no randomness, so two runs on the same data answer
  byte for byte the same.

Parameter choice: 1,152 combinations were swept on the dev window
with an offline simulator replicating the harness fill math exactly
(4 bps fee, 2 bps slippage, constant-product impact on the bar's open
depth). The chosen set sits on a broad plateau, not a single peak:
neighbouring settings (fast 60 / slow 120-360, trail 120-200 bps,
stop 150-250 bps, size 0.7-1.0) all clear the dev gate, and the
chosen set also survives stress windows built from the dev data
(time-reversed, mirrored into a downtrend, detrended into chop,
up-then-down and down-then-up) with worst realistic losses under
$10 and at least 2 trades on every one of them, so the race
guardrail (at least 1 trade, drawdown at most 25%) is met with room
to spare even if the unseen 24 hours trend down.

Local grade (kit grade-local, process driver): dev net PnL
+29.118166 USDC, 2 trades, max drawdown 0.010114337, fees
0.811812 USDC, guardrails met, two executions byte-identical.

Only the standard library is used, plus the kit's own bars shim copied
byte for byte into vendor/ (see vendor/makefun_bars.py).
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"

# Strategy constants, swept on the dev window and picked on the plateau,
# not on a single peak (see README for the sweep table).
FAST_LEN = 60            # fast EMA length, in bars
SLOW_LEN = 240           # slow EMA length, in bars
ENTRY_GAP_BPS = 10       # fast EMA must clear slow EMA by this much
TRAIL_BPS = 200          # trailing stop below the peak close since entry
STOP_BPS = 250           # hard stop below the fill price
COOLDOWN_BARS = 30       # bars to wait after an exit before re-entering
NO_ENTRY_AFTER = 1410    # scored-bar index after which no new entries
SPIKE_BPS = 50           # refuse to chase a 10-bar rise larger than this
SPIKE_LOOKBACK = 10      # bars for the spike check
MAX_SLIPPAGE_BPS = 200   # per-order slippage cap vs the latest close
MIN_NOTIONAL = 1_000_000  # 1 USDC, in quote units (micro-USDC)


class Rider:
    """Keeps the trend state: closes, EMAs, entry fill and cooldown."""

    def __init__(self):
        self.closes = []
        self.ema_fast = None
        self.ema_slow = None
        self.entry_price = None
        self.peak = None
        self.cooldown_until_seq = -1

    def _note_fills(self, batch, seq):
        """Fold this batch's fills into the entry/cooldown state."""
        for fill in batch.get("fills", []):
            if fill.get("symbol") != SYMBOL or fill.get("status") != "filled":
                continue
            if fill.get("side") == "buy":
                self.entry_price = int(fill["price"])
                self.peak = self.entry_price
            elif fill.get("side") == "sell":
                self.entry_price = None
                self.peak = None
                self.cooldown_until_seq = seq + COOLDOWN_BARS

    def on_batch(self, state, batch):
        bar = None
        for candidate in batch.get("bars", []):
            if candidate.get("symbol") == SYMBOL:
                bar = candidate
                break
        if bar is None:
            return []
        self._note_fills(batch, state.seq)
        close = int(bar["c"])
        self.closes.append(close)
        if self.ema_fast is None:
            self.ema_fast = float(close)
            self.ema_slow = float(close)
        else:
            alpha_fast = 2.0 / (FAST_LEN + 1)
            alpha_slow = 2.0 / (SLOW_LEN + 1)
            self.ema_fast = close * alpha_fast + self.ema_fast * (1.0 - alpha_fast)
            self.ema_slow = close * alpha_slow + self.ema_slow * (1.0 - alpha_slow)
        if state.warming_up:
            return []
        holding = state.positions.get(SYMBOL)
        qty = holding.qty if holding is not None else 0
        if qty > 0:
            if self._should_exit(close):
                return [{
                    "side": "sell",
                    "symbol": SYMBOL,
                    "qty": qty,
                    "max_slippage_bps": MAX_SLIPPAGE_BPS,
                }]
            return []
        if not self._entry_ready(state, close):
            return []
        notional = state.cash
        room = state.weight_room(SYMBOL)
        if room < notional:
            notional = room
        if notional < MIN_NOTIONAL:
            return []
        return [{
            "side": "buy",
            "symbol": SYMBOL,
            "notional_quote_units": notional,
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        }]

    def _should_exit(self, close):
        """True when the open position must be closed on this bar.

        Updates the trailing peak first, then checks the hard stop
        (below the fill price), the trailing stop (below the peak
        close since entry) and the trend exit (fast EMA back below
        the slow EMA). Any one of the three closes the position.
        """
        if self.peak is None:
            # Position without a recorded fill (should not happen):
            # anchor the stops at the current close so the next bar
            # can still exit on a real move.
            self.peak = close
            self.entry_price = close
        if close > self.peak:
            self.peak = close
        stop_hit = (
            self.entry_price is not None
            and close < self.entry_price * (1.0 - STOP_BPS / 10000.0)
        )
        trail_hit = close < self.peak * (1.0 - TRAIL_BPS / 10000.0)
        trend_gone = self.ema_fast < self.ema_slow
        return stop_hit or trail_hit or trend_gone

    def _entry_ready(self, state, close):
        """True when a flat bot may open a new position on this bar."""
        # Bars are counted from the scored window, so a warm-up does
        # not eat into the no-entry tail of the window.
        scored_seq = state.seq - state.warmup_bars
        if len(self.closes) < SLOW_LEN:
            return False
        if scored_seq >= NO_ENTRY_AFTER:
            return False
        if state.seq < self.cooldown_until_seq:
            return False
        if self.ema_fast <= self.ema_slow * (1.0 + ENTRY_GAP_BPS / 10000.0):
            return False
        if close <= self.ema_fast:
            return False
        if len(self.closes) > SPIKE_LOOKBACK:
            ten_ago = self.closes[-1 - SPIKE_LOOKBACK]
            if close >= ten_ago * (1.0 + SPIKE_BPS / 10000.0):
                return False
        return True


def main():
    rider = Rider()
    makefun_bars.run(rider.on_batch)


if __name__ == "__main__":
    main()
