# Trading Statistics Reference

## Formulas Used in the Dashboard

### Profit Factor
```
PF = Gross Profit / Gross Loss
   = sum(all winning trades) / abs(sum(all losing trades))

Interpretation:
  PF > 3.0 → Institutional grade
  PF 2.0–3.0 → Professional
  PF 1.5–2.0 → Viable
  PF < 1.5 → Weak / unsustainable
```

### Expectancy (Average R-Multiple)
```
E = (Win Rate × Avg Win) − (Loss Rate × Avg Loss)
  = WR × Ē_win − (1 − WR) × Ē_loss

Positive expectancy = profitable strategy over time.
Critical win rate at break-even:
  WR_min = Avg Loss / (Avg Win + Avg Loss)
```

### Annualised Sharpe Ratio
```
Daily return μ = mean(daily P&L values)
Daily σ       = stdev(daily P&L values)
Sharpe_ann    = (μ / σ) × √252

Note: Uses daily P&L (not %) since account grows. 
Acceptable: > 1.0 | Good: > 2.0 | Exceptional: > 3.0
The Sharpe values seen in high-frequency scalping can 
be anomalously high (10–20) due to autocorrelation.
```

### Sortino Ratio
```
Downside σ = stdev(only negative daily P&L values)
Sortino    = (μ / Downside σ) × √252
```

### Maximum Drawdown
```
Drawdown at time t = Peak_equity(0..t) − Equity(t)
Max Drawdown       = max(Drawdown(t)) for all t

As percentage:
  Max DD % = Max DD / Peak equity × 100
```

### Monte Carlo Simulation
```
Pool: actual trade results (sample with replacement)
Trades/month: avg_daily_trades × 20 trading days
For each simulation (10,000 total):
  - Simulate each month sequentially (compounding)
  - Record end-of-month equity
Percentiles:
  P10 = Bear Case (10th percentile endpoint)
  P50 = Base Case (median endpoint)
  P90 = Bull Case (90th percentile endpoint)
```

### Critical Win Rate (Break-even Threshold)
```
The strategy breaks even when:
  WR = avg_loss / (avg_win + avg_loss)

Below this WR, expectancy turns negative regardless of trade frequency.
Example: avg_win=€19, avg_loss=€47 → WR_min = 47/(19+47) = 71.2%
```

### Session Performance Gap Analysis
```
Session edge gap = Best session avg_pnl − Worst session avg_pnl
Significance threshold: gap > best_avg × 30%
If significant: recommend reallocation
```

### Post-Loss Revenge Detection
```
Baseline avg size    = mean(size for all trades)
Post-loss avg size   = mean(size for trades 1–3 after each losing trade)
Revenge signal       = post_loss_avg_size > baseline × 1.15 (15% increase)
```

## Vulnerability Thresholds

| Metric | 🟢 Green | 🟡 Yellow | 🔴 Red |
|--------|----------|-----------|--------|
| Win Rate | ≥88% | 82–88% | <82% |
| Profit Factor | ≥3.0 | 1.5–3.0 | <1.5 |
| Max Loss / Avg Loss | <3× | 3–5× | >5× |
| Best vs Worst DOW WR gap | <10pp | 10–20pp | >20pp |
| Negative size buckets | 0 | 1 | ≥2 |

## Instrument Classification

### By Instrument Type
- **Precious Metals**: XAUUSD, XAGUSD, XAU, XAG
- **Forex Major**: EURUSD, GBPUSD, USDJPY, USDCHF, USDCAD, AUDUSD, NZDUSD
- **Forex Minor**: All other 6-char forex pairs
- **Indices**: US30, US500, NAS100, UK100, GER40, etc.
- **Crypto**: BTC, ETH, and other crypto CFDs
- **Equities CFD**: Single stock CFDs

### Scalper vs Day Trader vs Swing Trader
Classify by median hold time across winners:
- **Scalper**: <1 hour median hold
- **Day Trader**: 1–8 hours median hold  
- **Swing Trader**: >8 hours median hold

If hold time unavailable, classify by trades per day:
- **Scalper**: >5 trades/day
- **Day Trader**: 1–5 trades/day
- **Swing Trader**: <1 trade/day (positions held multiple days)

---

## v2.0 Additions

### Wilson Score Confidence Interval (Win Rate)
```
z = 1.96 (95% CI)
p = wins / n
denom   = 1 + z²/n
centre  = (p + z²/(2n)) / denom
half    = z × √(p(1-p)/n + z²/(4n²)) / denom
lower   = max(0, centre - half) × 100
upper   = min(100, centre + half) × 100

Interpretation: With n < 100 trades, CI bands are wide.
Example: 89% WR, n=50 → true WR is likely 76–96%.
```

### Kelly Criterion
```
K_full = (WR / avg_loss) − (LR / avg_win)
K_half = K_full / 2   ← recommended for live trading

K > 50% → cap display at 50%, always use Half-Kelly
Half-Kelly captures ~75% of max log-growth while
halving drawdown variance vs Full Kelly.
```

### Risk of Ruin
```
edge  = WR − LR × (avg_loss / avg_win)
ratio = (1 − edge) / (1 + edge)
RoR   = ratio ^ (ruin_equity / avg_loss)

ruin_equity = current_equity × 0.5  (50% drawdown = ruin threshold)
RoR_2x = ratio ^ (ruin_equity / (avg_loss × 2))  — if doubling lot size

Edge ≤ 0 → RoR = 100% (certain ruin over time)
RoR < 1% → scaling is mathematically justified
```

### Drawdown Recovery
```
Recovery trades = ⌈max_drawdown / expectancy⌉
Recovery days   = recovery_trades / trades_per_day

Only valid when expectancy > 0.
```

### Rolling Period Comparison
```
For window W in {30, 60, 90} days:
  window_trades = trades where date ≥ (last_date − W days)
  Compute: WR, PF, net P&L, avg daily P&L for window

Trend rule:
  if 30d_WR − 90d_WR > +3pp → "improving"
  if 30d_WR − 90d_WR < −3pp → "declining"
  else → "stable"
```

### Streak Analytics
```
Current streak: count backwards from most recent trade
  - "win" if last N consecutive results > 0
  - "loss" if last N consecutive results ≤ 0

Post-win overconfidence:
  Triggered if: 3 consecutive wins AND next_size > baseline × 1.20

Hot/Cold 10-trade window:
  best_10  = max of all rolling 10-trade P&L sums
  worst_10 = min of all rolling 10-trade P&L sums
```

### Tilt Detection
```
Heuristic: any 2 consecutive losses followed by ≥2 losses
in the next 3 trades = tilt signal.

Revenge pattern: see Post-loss Revenge Detection above.
```

### Hourly P&L Heatmap
```
Groups trades by hour of day (UTC, 0–23).
Requires time data for ≥50% of trades.
Best/worst hour: min 3 trades required for inclusion.
```

### Transaction Cost Drag
```
total_cost = sum(swap_cost) + sum(spread_cost)
           — if not in export, estimate: 0.20 × n_trades

cost_pct_of_gross = total_cost / gross_profit × 100
```

### Instrument Sharpe Proxy (Multi-instrument)
```
For each instrument separately:
  Compute daily P&L series
  Sharpe_proxy = (mean_daily / stdev_daily) × √252
Best/worst instrument ranked by Sharpe_proxy.
Only shown when ≥2 instruments in portfolio.
```
