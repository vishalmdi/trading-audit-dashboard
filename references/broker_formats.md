# Broker Column Mapping Reference

## Trading 212 PDF (Activity Statement)

**Detection**: `"Trading 212"` + `"CFD account - executed trades"` in PDF text

**CFD Trade Table Columns** (in order):
1. EXECUTION TIME (date on one line, time on next)
2. INSTRUMENT (e.g., XAUUSD)
3. CURRENCY
4. ORDER ID (11-digit number)
5. ORDER TYPE (Limit | Market | OCO | Trailing stop)
6. DIRECTION (Buy | Sell)
7. VENUE (OTC)
8. POSITION SIZE (integer lots)
9. AVERAGE PRICE (entry price — dash "-" if opening entry)
10. EXECUTION PRICE (exit/fill price)
11. VALUE
12. SPREAD
13. FX RATE
14. FX FEE (always negative, e.g., €-0.32)
15. RESULT (P&L in EUR, positive=profit)
16. DIVIDEND ADJUSTMENTS (usually "-")
17. OVERNIGHT INTEREST (usually "-" or negative)
18. TOTAL RESULT (final EUR amount including all charges)

**Key Parsing Rule**: Skip rows where AVERAGE PRICE is "-" (opening/entry side of trade).
Only parse closing entries (AVERAGE PRICE populated = entry reference from opening trade).

**Overview section fields**:
- `Closed result` = realised P&L for period
- `Account value` = current CFD account balance
- `Available margin` = free margin

---

## MetaTrader 4 CSV Export

**Detection**: columns `Open Time`, `Close Time`, `Type`, `Symbol`, `Lots`, `Profit`

| MT4 Column | Normalised Field |
|---|---|
| `Close Time` | datetime |
| `Type` | order_type + direction (buy/sell prefix) |
| `Symbol` | instrument |
| `Lots` | size |
| `Profit` | total_result |
| `S/L` | stop_loss_price |
| `T/P` | take_profit_price |

---

## MetaTrader 5 CSV Export

Similar to MT4 but columns may be:
`Position ID`, `Symbol`, `Type`, `Volume`, `Price`, `S/L`, `T/P`,
`Time`, `State`, `Comment`, `Profit`

**Note**: MT5 shows open/close on separate rows. Match by `Position ID`.
Alternatively, use the "Deals" report which shows closed trades directly.

---

## Interactive Brokers (IBKR) Flex Query CSV

**Detection**: `"Interactive Brokers"` | `"IBKR"` in header row

| IBKR Column | Normalised Field |
|---|---|
| `TradeDate` or `DateTime` | date |
| `Buy/Sell` | direction |
| `Symbol` or `Description` | instrument |
| `Quantity` | size |
| `FifoPnlRealized` or `Realized P/L` | total_result |
| `AssetClass` | filter to `CFD` or `FOP` or `FUT` |

**Filter**: Only rows where `AssetClass` is `CFD`, `FUT`, `FOP`, or `OPT`

---

## eToro CSV Export

**Detection**: `"eToro"` in header or filename

| eToro Column | Normalised Field |
|---|---|
| `Date` | date |
| `Type` | direction (BUY/SELL) |
| `Asset` | instrument |
| `Units` | size |
| `Profit` | total_result |
| `Status` | filter to `Closed` only |

---

## Binance Futures CSV

**Detection**: `"Binance"` or crypto symbols (BTCUSDT, ETHUSDT, etc.)

| Binance Column | Normalised Field |
|---|---|
| `Time` | datetime |
| `Side` | direction |
| `Symbol` | instrument |
| `Quantity` | size |
| `Realized Profit` | total_result |

**Filter**: Only rows where `Realized Profit` != 0 (closing trades)

---

## Generic CSV Heuristics

If broker cannot be detected, try these column name patterns (case-insensitive):

**Date columns** (try in order):
`close_date`, `close time`, `date`, `time`, `trade_date`, `closedate`

**Direction columns**:
`direction`, `side`, `type`, `action`, `buy/sell`, `buysell`
Values: `buy`/`long` → "Buy", `sell`/`short` → "Sell"

**Instrument columns**:
`symbol`, `instrument`, `ticker`, `pair`, `market`, `asset`, `currency`

**Size columns**:
`size`, `lots`, `volume`, `quantity`, `units`, `amount`, `contracts`

**P&L columns** (try in order):
`profit`, `pnl`, `p&l`, `net_pnl`, `net p/l`, `realized_pnl`, `result`,
`closed_pnl`, `realised_pnl`, `total_result`, `net profit`

---

## Currency Symbol Detection

Detect from instrument name or statement currency header:
- EUR accounts: `€` prefix
- USD accounts: `$` prefix  
- GBP accounts: `£` prefix
- Other: use `currency_code + " "` prefix

When instrument is e.g. XAUUSD:
- Result currency is USD if account is USD, or EUR if account shows EUR amounts
- Use whatever currency the result column is in
