# Slow-Trend Rider — cbBTC 24h race bot

[![make.fun](https://make.fun/badge/btc-race-24h-20261201-1800.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800)
[![rank](https://make.fun/badge/btc-race-24h-20261201-1800/888chunfeng168/btc-race-24h-20261201-1800-entry/rank.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800)
[![reward](https://make.fun/badge/btc-race-24h-20261201-1800/888chunfeng168/btc-race-24h-20261201-1800-entry/reward.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800)

Entry for the [make.fun bounty "Race a BTC trading bot live for 24 hours"](https://make.fun/bounty/btc-race-24h-20261201-1800) (`btc-race-24h-20261201-1800`, $100 in prizes). The bot trades Coinbase Wrapped BTC (cbBTC) against USDC on 1-minute on-chain bars, starting with 1,000 USDC of paper money. Nothing is traded for real.

## Strategy

cbBTC on 1-minute bars is a very quiet market (about 7 bps of one-minute noise on the dev window), while a full-size round trip costs roughly 38 bps in fees, slippage and pool impact. Chasing every wiggle is a guaranteed bleed, so this bot only trades slow, confirmed trends and otherwise sits in cash.

- **Entry:** the 60-bar EMA of closes is at least 10 bps above the 240-bar EMA, the latest close is above the fast EMA, and the last 10 minutes did not spike more than 50 bps (no chasing a vertical move). One full-size position (100% of cash); at most one open position.
- **Exit:** whichever comes first — the close falls 200 bps below the highest close since entry (trailing stop), 250 bps below the fill price (hard stop), or the fast EMA crosses back below the slow EMA.
- **Cooldown:** after any exit the bot waits 30 bars before re-entering, so a whipsaw cannot make it re-enter on the same chop.
- **Tail rule:** no new entries in the last 30 bars of the 1,440-bar window — a trade opened there has no room to earn back its round-trip cost.
- **Determinism:** every decision is a pure function of the bars received. No clock, no environment, no randomness — two runs on the same data answer byte for byte the same.

## Local grade (dev window)

Graded with the kit's own `grade-local` (process driver, two executions):

| Metric | Value |
|---|---|
| Net PnL (dev) | **+29.118166 USDC** |
| Return | +2.9118166% |
| Trades | 2 (win rate 1.0) |
| Max drawdown | 0.010114337 (1.01%) |
| Fees | 0.811812 USDC |
| Net PnL at 2x fees | +28.295473 USDC |
| Guardrails | met (trades ok, drawdown ok) |
| Reproducibility | two executions byte-identical, L1 regrade reproduced byte for byte |

## Parameter choice

1,152 combinations were swept on the dev window with an offline simulator replicating the harness fill math exactly (4 bps fee, 2 bps slippage, constant-product impact on the bar's open depth). The chosen set sits on a broad plateau, not a single peak: neighbouring settings (fast 60 / slow 120–360, trailing stop 120–200 bps, hard stop 150–250 bps, size 0.7–1.0) all clear the dev gate. The set was also stress-tested on transformed dev windows:

| Stress window | Net PnL (USDC) | Trades | Max drawdown |
|---|---:|---:|---:|
| Dev window (as published) | +29.14 | 2 | 1.01% |
| Time-reversed | −5.90 | 2 | 0.90% |
| Mirrored into a downtrend | −9.83 | 3 | 2.0% |
| Detrended into chop | +8.50 | 4 | 1.1% |
| Up-then-down | +19.38 | 4 | 1.67% |
| Down-then-up | +2.47 | 2 | 1.27% |

Worst realistic loss is under $10, every window makes at least 2 trades (the race guardrail needs 1), and max drawdown stays far under the 25% guardrail even if the unseen 24 hours trend down. (A shuffled-hours window, which pastes artificial 1%-plus jumps at hour boundaries that real prices do not have, loses more — the trailing stop still caps its drawdown at ~17%.)

## Why this shape, and not the obvious alternatives

- **Not buy-and-hold:** the dev window happens to rise 2.87%, so holding looks good there — but the race window is unseen, and holding through a falling day fails the dev gate's own logic in reverse (a falling window would sink it). The trailing stop and trend exit exist so a down day costs a few dollars instead of the whole move.
- **Not fast EMAs:** 1-minute noise is ~7 bps while a round trip costs ~38 bps. Fast crosses (e.g. 8/21) whipsaw: the sweep shows them trading 10+ times on the dev window for less profit and far worse stress losses.
- **Not full automation without a tail rule:** orders decided on the last batch are rejected and everything is flattened at the last close anyway; entering in the final 30 bars pays the round-trip cost with no time to earn it back.

## Files

- `main.py` — the bot (Python 3.13, standard library only). Speaks `agent-fun/bars-replay/v1` through the kit's shim.
- `vendor/makefun_bars.py` — the kit's Python bars shim, copied byte for byte from the competition kit (`sdk/makefun_bars.py`).
- `.makefun/owner.json` — claim file naming the entrant's Solana wallet.
- `LICENSE` — MIT.

## Run it

```sh
node cli/makefun.mjs grade-local --kit <kit dir> --bot . --driver docker
```

Without Docker, `--driver process` works where a `python3.13` is on PATH; the bot itself needs nothing beyond the Python standard library.
