# Breadth-Adaptive Momentum Rotation

[![make.fun · u-bryanphan-solana-1h-bar-paper-1071b92d](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-1071b92d.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-1071b92d)
[![make.fun rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-1071b92d/TonyWanders/solana-1h-paper-20261221/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-1071b92d)
[![make.fun reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-1071b92d/TonyWanders/solana-1h-paper-20261221/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-1071b92d)

A deterministic paper-trading bot for the make.fun `solana-bars-1h` template
(`bars-forward-72h`, ranked by `net_pnl`), entered in
[Solana 1H Bar Paper Sprint (Dec 21)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d).
Paper money only; no real funds are traded.

## Strategy

Breadth-adaptive cross-sectional momentum, long only, with cash treated as a
position. The bot waits 6 hourly bars, then rebalances every 12 bars. Each of
the 7 symbols is scored by the average of its 6-bar and 12-bar returns.

- Normal tape: hold the top 3 symbols scoring above +1%, equally weighted up
  to the 25% per-symbol cap. If the median symbol score is negative, weights
  are cut to 70%, so a falling tape leaves most capital in cash.
- Strong tape (median score above +1%): hold the top 4 positive symbols at
  the full 25% cap each, fully invested in the leaders.
- A 12% peak-equity drawdown guard exits to cash.
- Tiny late round trips guarantee the 8-trade guardrail in a flat tape.

Orders decided on a bar fill at the next bar open, so sells are sent one bar
and the buys they fund on the next. The bot reads no clock, environment or
randomness, so two executions produce identical orders.

## Layout

- `main.py` is the entrypoint (Python 3.13, standard library only).
- `vendor/makefun_bars.py` is the kit SDK, vendored as the baselines do.
- `LICENSE` is MIT.
