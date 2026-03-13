#!/usr/bin/env python3
"""
compute_stats.py — Full trading statistics engine for the trading audit dashboard skill.

Usage:
    python compute_stats.py --trades /path/to/trades.json --starting-equity 2080.60
    
Outputs a JSON file with all computed statistics ready for dashboard injection.

v2.0 additions:
  - Rolling period comparison (30/60/90-day windows)
  - Kelly Criterion (Full Kelly + Half Kelly) sizing
  - Drawdown recovery modelling
  - Streak & tilt detection
  - Hourly P&L heatmap
  - Risk-of-ruin calculator
  - Multi-instrument correlation matrix
  - Transaction cost / swap drag analysis
  - Wilson confidence interval on win rate
"""

import json
import math
import random
import argparse
from datetime import datetime, date, timedelta
from collections import defaultdict


def load_trades(path):
    with open(path) as f:
        trades = json.load(f)
    for t in trades:
        try:
            dt = datetime.strptime(t['datetime'], '%Y-%m-%d %H:%M:%S')
        except Exception:
            try:
                dt = datetime.strptime(t['date'], '%Y-%m-%d')
            except Exception:
                dt = None
        if dt:
            t['hour'] = dt.hour
            t['weekday'] = dt.strftime('%A')
        else:
            t['hour'] = None
            t['weekday'] = None
    trades.sort(key=lambda t: t.get('datetime', t.get('date', '')))
    return trades


def get_session(hour):
    if hour is None:
        return 'Unknown'
    if 0 <= hour < 8:
        return 'Asian'
    elif 8 <= hour < 13:
        return 'London'
    else:
        return 'New York'


def compute_core_metrics(trades):
    results = [t['total_result'] for t in trades]
    winners = [r for r in results if r > 0]
    losers  = [r for r in results if r <= 0]
    win_rate      = len(winners) / len(trades) if trades else 0
    avg_win       = sum(winners) / len(winners) if winners else 0
    avg_loss      = abs(sum(losers) / len(losers)) if losers else 0
    gross_profit  = sum(winners)
    gross_loss    = abs(sum(losers))
    profit_factor = gross_profit / gross_loss if gross_loss > 0 else 999
    expectancy    = win_rate * avg_win - (1 - win_rate) * avg_loss
    net_pnl       = sum(results)
    max_win       = max(results) if results else 0
    max_loss      = min(results) if results else 0
    trades_per_day = len(trades) / max(len(set(t['date'] for t in trades)), 1)
    return {
        'total_trades': len(trades),
        'winners': len(winners),
        'losers': len(losers),
        'win_rate': win_rate,
        'win_rate_pct': round(win_rate * 100, 1),
        'avg_win': round(avg_win, 2),
        'avg_loss': round(avg_loss, 2),
        'gross_profit': round(gross_profit, 2),
        'gross_loss': round(gross_loss, 2),
        'profit_factor': round(profit_factor, 2),
        'expectancy': round(expectancy, 2),
        'net_pnl': round(net_pnl, 2),
        'max_win': round(max_win, 2),
        'max_loss': round(max_loss, 2),
        'trades_per_day': round(trades_per_day, 1),
    }


def compute_daily_pnl(trades):
    daily = defaultdict(float)
    for t in trades:
        daily[t['date']] += t['total_result']
    return dict(sorted(daily.items()))


def compute_equity_curve(daily_pnl, starting_equity):
    curve = []
    running = starting_equity
    for date_str, pnl in sorted(daily_pnl.items()):
        running += pnl
        curve.append({'date': date_str, 'equity': round(running, 2)})
    return curve


def compute_max_drawdown(equity_curve, starting_equity):
    peak = starting_equity
    max_dd = 0
    max_dd_pct = 0
    for point in equity_curve:
        eq = point['equity']
        if eq > peak:
            peak = eq
        dd = peak - eq
        dd_pct = dd / peak if peak > 0 else 0
        if dd > max_dd:
            max_dd = dd
            max_dd_pct = dd_pct
    return round(max_dd, 2), round(max_dd_pct * 100, 1)


def compute_sharpe(daily_pnl):
    values = list(daily_pnl.values())
    if len(values) < 2:
        return 0
    mu = sum(values) / len(values)
    variance = sum((v - mu) ** 2 for v in values) / len(values)
    sigma = math.sqrt(variance)
    if sigma == 0:
        return 0
    return round((mu / sigma) * math.sqrt(252), 2)


# ─── NEW: Wilson Confidence Interval ───────────────────────────────────────

def compute_win_rate_confidence(wins, n, z=1.96):
    if n == 0:
        return 0.0, 100.0
    p = wins / n
    denom = 1 + z**2 / n
    centre = (p + z**2 / (2 * n)) / denom
    half = (z * math.sqrt(p * (1 - p) / n + z**2 / (4 * n**2))) / denom
    lo = max(0.0, round((centre - half) * 100, 1))
    hi = min(100.0, round((centre + half) * 100, 1))
    return lo, hi


# ─── NEW: Kelly Criterion ───────────────────────────────────────────────────

def compute_kelly(win_rate, avg_win, avg_loss):
    if avg_win == 0 or avg_loss == 0:
        return {'full_kelly_pct': 0, 'half_kelly_pct': 0, 'note': 'Insufficient data'}
    lr = 1 - win_rate
    full_kelly = (win_rate / avg_loss) - (lr / avg_win)
    full_kelly_pct = round(full_kelly * 100, 1)
    half_kelly_pct = round(full_kelly_pct / 2, 1)
    capped = full_kelly_pct > 50
    return {
        'full_kelly_pct': min(full_kelly_pct, 50),
        'half_kelly_pct': min(half_kelly_pct, 25),
        'capped': capped,
        'note': (
            f"Full Kelly: {full_kelly_pct:.1f}% of equity per trade. "
            f"Half-Kelly (recommended): {half_kelly_pct:.1f}%. "
            + ("Capped at 50% display — use Half-Kelly in practice." if capped else
               "Half-Kelly captures ~75% of max growth rate with lower ruin risk.")
        )
    }


# ─── NEW: Risk of Ruin ──────────────────────────────────────────────────────

def compute_risk_of_ruin(win_rate, avg_win, avg_loss, current_equity, ruin_pct=0.5):
    if avg_win == 0 or avg_loss == 0 or current_equity == 0:
        return {'ror_pct': None, 'ror_2x_pct': None, 'note': 'Insufficient data'}
    edge = win_rate - (1 - win_rate) * (avg_loss / avg_win)
    ruin_equity = current_equity * ruin_pct
    if edge <= 0:
        return {'ror_pct': 100.0, 'ror_2x_pct': 100.0, 'note': 'Negative edge — ruin is certain over time.'}
    ratio = (1 - edge) / (1 + edge)
    if ratio >= 1:
        ror = 100.0
    else:
        ror = round(ratio ** (ruin_equity / avg_loss) * 100, 2)
    ror_2x = round(ratio ** (ruin_equity / (avg_loss * 2)) * 100, 2) if ratio < 1 else 100.0
    return {
        'ror_pct': ror,
        'ror_2x_pct': ror_2x,
        'note': (
            f"At current sizing: {ror:.2f}% probability of 50%+ drawdown. "
            f"At 2x lot size: {ror_2x:.2f}%. "
            + ("Risk of ruin is low — scaling is mathematically justified." if ror < 1
               else "Risk of ruin warrants caution before scaling up.")
        )
    }


# ─── NEW: Drawdown Recovery Modelling ──────────────────────────────────────

def compute_drawdown_recovery(max_dd, expectancy, trades_per_day):
    if expectancy <= 0 or trades_per_day == 0:
        return {'recovery_trades': None, 'recovery_days': None,
                'note': 'Negative expectancy — cannot project recovery.'}
    recovery_trades = math.ceil(max_dd / expectancy)
    recovery_days = round(recovery_trades / trades_per_day, 1)
    return {
        'recovery_trades': recovery_trades,
        'recovery_days': recovery_days,
        'note': (
            f"At {expectancy:.2f}/trade expectancy and {trades_per_day} trades/day, "
            f"recovery from max drawdown ({max_dd:.2f}) requires ~{recovery_trades} trades "
            f"({recovery_days} trading days)."
        )
    }


def compute_loss_streaks(trades):
    results = [t['total_result'] for t in trades]
    max_streak = 0
    current_streak = 0
    current_start = 0
    for i, r in enumerate(results):
        if r < 0:
            current_streak += 1
            if current_streak > max_streak:
                max_streak = current_streak
        else:
            current_streak = 0
            current_start = i + 1
    # Tilt detection
    tilt_detected = False
    tilt_detail = ''
    for i in range(len(trades) - 3):
        if trades[i]['total_result'] < 0 and trades[i+1]['total_result'] < 0:
            post = [trades[i+j]['total_result'] for j in range(2, min(5, len(trades)-i))]
            if sum(1 for r in post if r < 0) >= 2:
                tilt_detected = True
                tilt_detail = f"At trade {i+1}: 2+ consecutive losses followed by further losses — possible revenge trading."
                break
    return {
        'max_loss_streak': max_streak,
        'tilt_detected': tilt_detected,
        'tilt_detail': tilt_detail or 'No clear tilt pattern detected.',
    }


# ─── NEW: Streak & Momentum Analytics ──────────────────────────────────────

def compute_streak_analytics(trades):
    results = [t['total_result'] for t in trades]
    current_streak = 0
    current_streak_type = 'none'
    for r in reversed(results):
        if r > 0:
            if current_streak_type in ('win', 'none'):
                current_streak_type = 'win'
                current_streak += 1
            else:
                break
        else:
            if current_streak_type in ('loss', 'none'):
                current_streak_type = 'loss'
                current_streak += 1
            else:
                break

    overconfidence_detected = False
    overconfidence_detail = ''
    sizes = [t.get('size', 0) for t in trades]
    baseline_size = sum(sizes) / len(sizes) if sizes else 0
    for i in range(2, len(trades) - 1):
        if results[i] > 0 and results[i-1] > 0 and results[i-2] > 0:
            next_size = trades[i+1].get('size', 0) if i+1 < len(trades) else 0
            if next_size > baseline_size * 1.2:
                overconfidence_detected = True
                overconfidence_detail = (
                    f"Post 3-win streak at trade {i+1}: size {next_size} "
                    f"vs baseline {baseline_size:.1f} (+{(next_size/baseline_size-1)*100:.0f}%)"
                )
                break

    hot_streak_pnl = None
    cold_streak_pnl = None
    if len(results) >= 10:
        windows = [sum(results[i:i+10]) for i in range(len(results) - 9)]
        hot_streak_pnl = round(max(windows), 2)
        cold_streak_pnl = round(min(windows), 2)

    return {
        'current_streak': current_streak,
        'current_streak_type': current_streak_type,
        'overconfidence_detected': overconfidence_detected,
        'overconfidence_detail': overconfidence_detail or 'No post-win size escalation detected.',
        'hot_10_trade_pnl': hot_streak_pnl,
        'cold_10_trade_pnl': cold_streak_pnl,
    }


# ─── NEW: Rolling Period Comparison ────────────────────────────────────────

def compute_rolling_periods(trades, daily_pnl):
    if not trades or not daily_pnl:
        return {}
    all_dates = sorted(daily_pnl.keys())
    try:
        last_date = datetime.strptime(all_dates[-1], '%Y-%m-%d').date()
    except Exception:
        return {}
    windows = {}
    for days in [30, 60, 90]:
        cutoff = last_date - timedelta(days=days)
        window_trades = [t for t in trades if t.get('date', '') >= cutoff.strftime('%Y-%m-%d')]
        if not window_trades:
            windows[f'{days}d'] = None
            continue
        w_results = [t['total_result'] for t in window_trades]
        w_winners = [r for r in w_results if r > 0]
        w_losers  = [r for r in w_results if r <= 0]
        w_wr  = len(w_winners) / len(w_results) if w_results else 0
        w_gp  = sum(w_winners)
        w_gl  = abs(sum(w_losers))
        w_pf  = round(w_gp / w_gl, 2) if w_gl > 0 else 999
        w_net = round(sum(w_results), 2)
        windows[f'{days}d'] = {
            'trades': len(window_trades),
            'win_rate_pct': round(w_wr * 100, 1),
            'profit_factor': w_pf,
            'net_pnl': w_net,
            'avg_daily_pnl': round(w_net / max(days, 1), 2),
        }
    trend = 'stable'
    if windows.get('30d') and windows.get('90d'):
        diff = windows['30d']['win_rate_pct'] - windows['90d']['win_rate_pct']
        if diff > 3:
            trend = 'improving'
        elif diff < -3:
            trend = 'declining'
    return {'windows': windows, 'trend': trend}


# ─── NEW: Hourly P&L Heatmap ────────────────────────────────────────────────

def compute_hourly_heatmap(trades):
    hours_with_data = [t for t in trades if t.get('hour') is not None]
    if len(hours_with_data) < len(trades) * 0.5:
        return None
    hourly = defaultdict(list)
    for t in hours_with_data:
        hourly[t['hour']].append(t['total_result'])
    heatmap = {}
    for h in range(24):
        r = hourly.get(h, [])
        wins = [x for x in r if x > 0]
        heatmap[h] = {
            'trades': len(r),
            'total_pnl': round(sum(r), 2) if r else 0,
            'avg_pnl': round(sum(r) / len(r), 2) if r else 0,
            'win_rate_pct': round(len(wins) / len(r) * 100, 1) if r else 0,
        }
    active = [(h, v) for h, v in heatmap.items() if v['trades'] >= 3]
    best_hour  = max(active, key=lambda x: x[1]['avg_pnl'])[0] if active else None
    worst_hour = min(active, key=lambda x: x[1]['avg_pnl'])[0] if active else None
    return {
        'heatmap': heatmap,
        'best_hour': best_hour,
        'worst_hour': worst_hour,
        'best_hour_label':  f"{best_hour:02d}:00 UTC"  if best_hour  is not None else 'N/A',
        'worst_hour_label': f"{worst_hour:02d}:00 UTC" if worst_hour is not None else 'N/A',
    }


# ─── NEW: Multi-instrument Matrix ──────────────────────────────────────────

def compute_instrument_matrix(trades):
    instruments = defaultdict(list)
    for t in trades:
        instruments[t.get('instrument', 'Unknown')].append({'date': t['date'], 'pnl': t['total_result']})
    if len(instruments) <= 1:
        return None
    inst_stats = {}
    for inst, tlist in instruments.items():
        results = [x['pnl'] for x in tlist]
        wins = [r for r in results if r > 0]
        losses = [r for r in results if r <= 0]
        net = sum(results)
        wr  = len(wins) / len(results) if results else 0
        pf  = sum(wins) / abs(sum(losses)) if losses else 999
        daily = defaultdict(float)
        for x in tlist:
            daily[x['date']] += x['pnl']
        dv = list(daily.values())
        mu = sum(dv) / len(dv) if dv else 0
        sigma = math.sqrt(sum((v - mu)**2 for v in dv) / len(dv)) if len(dv) > 1 else 0
        sharpe_proxy = round((mu / sigma) * math.sqrt(252), 2) if sigma > 0 else 0
        inst_stats[inst] = {
            'trades': len(results),
            'win_rate_pct': round(wr * 100, 1),
            'profit_factor': round(pf, 2),
            'net_pnl': round(net, 2),
            'avg_pnl': round(net / len(results), 2),
            'sharpe_proxy': sharpe_proxy,
        }
    best  = max(inst_stats, key=lambda k: inst_stats[k]['sharpe_proxy'])
    worst = min(inst_stats, key=lambda k: inst_stats[k]['sharpe_proxy'])
    return {'instruments': inst_stats, 'best_by_sharpe': best, 'worst_by_sharpe': worst, 'count': len(instruments)}


# ─── NEW: Cost Drag Analysis ────────────────────────────────────────────────

def compute_cost_drag(trades, gross_profit):
    total_swap   = sum(t.get('swap_cost', 0) for t in trades)
    total_spread = sum(t.get('spread_cost', 0) for t in trades)
    estimated = False
    if total_swap == 0 and total_spread == 0:
        total_spread = len(trades) * 0.20
        estimated = True
    total_cost = total_swap + total_spread
    cost_pct = round(total_cost / gross_profit * 100, 1) if gross_profit > 0 else 0
    return {
        'total_swap_cost': round(total_swap, 2),
        'total_spread_cost': round(total_spread, 2),
        'total_cost_drag': round(total_cost, 2),
        'cost_pct_of_gross': cost_pct,
        'estimated': estimated,
        'note': (
            f"{'Estimated ' if estimated else ''}Total cost drag: {total_cost:.2f} "
            f"({cost_pct:.1f}% of gross profit). "
            + ("Using 0.20/trade typical CFD spread estimate — actual costs not in export." if estimated else
               "Actual swap + spread data extracted from trade records.")
        )
    }


# ─── Unchanged from v1.0 ────────────────────────────────────────────────────

def compute_session_stats(trades):
    sessions = defaultdict(list)
    for t in trades:
        sessions[get_session(t.get('hour'))].append(t['total_result'])
    result = {}
    for sess in ['Asian', 'London', 'New York']:
        r = sessions.get(sess, [])
        if not r:
            result[sess] = None
            continue
        wins = [x for x in r if x > 0]
        result[sess] = {'trades': len(r), 'winners': len(wins),
                        'win_rate': round(len(wins)/len(r)*100),
                        'total_pnl': round(sum(r),2), 'avg_pnl': round(sum(r)/len(r),2)}
    return result


def compute_dow_stats(trades):
    dow = defaultdict(list)
    for t in trades:
        if t.get('weekday'):
            dow[t['weekday']].append(t['total_result'])
    result = {}
    for day in ['Monday','Tuesday','Wednesday','Thursday','Friday']:
        r = dow.get(day, [])
        wins = [x for x in r if x > 0]
        result[day] = {'trades': len(r), 'winners': len(wins),
                       'win_rate': round(len(wins)/len(r)*100) if r else 0,
                       'total_pnl': round(sum(r),2), 'avg_pnl': round(sum(r)/len(r),2) if r else 0}
    return result


def compute_size_stats(trades):
    sizes = defaultdict(list)
    for t in trades:
        sz = t.get('size')
        if sz:
            sizes[sz].append(t['total_result'])
    result = {}
    for sz in sorted(sizes.keys()):
        r = sizes[sz]
        wins = [x for x in r if x > 0]
        result[str(sz)] = {'trades': len(r), 'winners': len(wins),
                           'win_rate': round(len(wins)/len(r)*100),
                           'total_pnl': round(sum(r),2), 'avg_pnl': round(sum(r)/len(r),2)}
    return result


def compute_revenge_factor(trades):
    post_loss = []
    for i, t in enumerate(trades):
        if t['total_result'] < 0:
            for j in range(1, 4):
                if i+j < len(trades):
                    post_loss.append(trades[i+j])
    if not post_loss:
        return {'post_loss_trades': 0, 'post_loss_avg_size': 0, 'post_loss_avg_result': 0,
                'baseline_avg_size': 0, 'revenge_detected': False}
    baseline_sizes = [t.get('size',0) for t in trades if t.get('size')]
    post_sizes     = [t.get('size',0) for t in post_loss if t.get('size')]
    baseline_avg = sum(baseline_sizes)/len(baseline_sizes) if baseline_sizes else 0
    post_avg     = sum(post_sizes)/len(post_sizes) if post_sizes else 0
    post_result  = sum(t['total_result'] for t in post_loss)/len(post_loss)
    return {
        'post_loss_trades': len(post_loss),
        'post_loss_avg_size': round(post_avg, 2),
        'post_loss_avg_result': round(post_result, 2),
        'baseline_avg_size': round(baseline_avg, 2),
        'revenge_detected': post_avg > baseline_avg * 1.15,
        'size_increase_pct': round((post_avg/baseline_avg-1)*100, 1) if baseline_avg else 0,
    }


def compute_order_type_stats(trades):
    ot = defaultdict(list)
    for t in trades:
        ot[t.get('order_type','Unknown')].append(t['total_result'])
    result = {}
    for k, r in ot.items():
        wins = [x for x in r if x > 0]
        result[k] = {'trades': len(r), 'win_rate': round(len(wins)/len(r)*100) if r else 0,
                     'avg_pnl': round(sum(r)/len(r),2) if r else 0, 'total_pnl': round(sum(r),2)}
    return result


def monte_carlo(results, starting_equity, trades_per_day, n_sims=10000, seed=42):
    random.seed(seed)
    today = date.today()
    remaining = [date(today.year, m, 1).strftime('%b %Y') for m in range(today.month, 13)]
    if not remaining:
        return {}, []
    trades_per_month = int(trades_per_day * 20)
    scenarios = {}
    for month_idx, month_label in enumerate(remaining):
        endpoints = []
        for _ in range(n_sims):
            eq = starting_equity
            for _ in range(month_idx + 1):
                for _ in range(trades_per_month):
                    eq += random.choice(results)
            endpoints.append(eq)
        endpoints.sort()
        scenarios[month_label] = {
            'bear': round(endpoints[int(0.10*n_sims)], 0),
            'base': round(endpoints[int(0.50*n_sims)], 0),
            'bull': round(endpoints[int(0.90*n_sims)], 0),
        }
    return scenarios, remaining


def compute_vulnerability_scorecard(core, size_stats, session_stats, dow_stats):
    scorecard = {}
    max_loss_ratio = abs(core['max_loss'])/core['avg_loss'] if core['avg_loss'] > 0 else 0
    if max_loss_ratio < 3:
        sl_icon, sl_label = '🟢','Disciplined'
        sl_detail = f"Max loss ({abs(core['max_loss']):.2f}) is {max_loss_ratio:.1f}x avg loss."
    elif max_loss_ratio < 5:
        sl_icon, sl_label = '🟡','Moderate'
        sl_detail = f"Max loss ({abs(core['max_loss']):.2f}) is {max_loss_ratio:.1f}x avg loss. Occasional overrides."
    else:
        sl_icon, sl_label = '🔴','Risk Present'
        sl_detail = f"Max loss ({abs(core['max_loss']):.2f}) is {max_loss_ratio:.1f}x avg loss. SL override pattern."
    scorecard['stop_loss'] = {'icon': sl_icon, 'label': sl_label, 'detail': sl_detail}
    negative_sizes = [k for k,v in size_stats.items() if v['total_pnl'] < 0]
    if not negative_sizes:
        ps_icon, ps_label, ps_detail = '🟢','Consistent','All position sizes produce positive net P&L.'
    elif len(negative_sizes) == 1:
        ps_icon, ps_label = '🔴','Risk Present'
        ps_detail = f"Size {negative_sizes[0]} generates negative P&L."
    else:
        ps_icon, ps_label = '🔴','Deteriorating'
        ps_detail = f"Multiple negative sizes: {', '.join(negative_sizes)}."
    scorecard['position_sizing'] = {'icon': ps_icon, 'label': ps_label, 'detail': ps_detail}
    valid_days = {d:v for d,v in dow_stats.items() if v['trades'] > 0}
    worst_wr = min((v['win_rate'] for v in valid_days.values()), default=100)
    if worst_wr >= 85:
        ot_icon, ot_label, ot_detail = '🟡','Moderate',f"Worst day WR {worst_wr}%. Acceptable."
    elif worst_wr >= 80:
        ot_icon, ot_label, ot_detail = '🟡','Elevated',f"Worst day WR {worst_wr}%. Monitor."
    else:
        ot_icon, ot_label, ot_detail = '🔴','Elevated',f"Worst day WR {worst_wr}%. Over-trading detected."
    scorecard['over_trading'] = {'icon': ot_icon, 'label': ot_label, 'detail': ot_detail}
    pf = core['profit_factor']
    if pf >= 3.0:
        pf_icon, pf_label, pf_detail = '🟢','Excellent',f"PF {pf} is institutional-grade."
    elif pf >= 1.5:
        pf_icon, pf_label, pf_detail = '🟡','Moderate',f"PF {pf} is viable but fragile."
    else:
        pf_icon, pf_label, pf_detail = '🔴','Weak',f"PF {pf} below sustainable threshold."
    scorecard['profit_factor'] = {'icon': pf_icon, 'label': pf_label, 'detail': pf_detail}
    wr_pct = core['win_rate_pct']
    if wr_pct >= 88:
        wr_icon, wr_label, wr_detail = '🟢','Reliable',f"{wr_pct}% WR. Above critical threshold."
    elif wr_pct >= 82:
        wr_icon, wr_label, wr_detail = '🟡','Watch Zone',f"{wr_pct}% WR. Monitor rolling 20-trade WR."
    else:
        wr_icon, wr_label, wr_detail = '🔴','Critical',f"{wr_pct}% WR below break-even. Reduce frequency."
    scorecard['win_rate'] = {'icon': wr_icon, 'label': wr_label, 'detail': wr_detail}
    return scorecard


def compute_recommendations(core, size_stats, session_stats, dow_stats, order_stats,
                             kelly=None, risk_of_ruin=None, streaks=None, rolling=None):
    recs = []
    negative_sizes = [(k,v) for k,v in size_stats.items() if v['total_pnl'] < 0]
    if negative_sizes:
        worst_sz, wd = max(negative_sizes, key=lambda x: abs(x[1]['total_pnl']))
        recs.append({
            'title': f"Eliminate Position Size {worst_sz} — Immediately",
            'body': (f"Size-{worst_sz} expectancy: {wd['avg_pnl']:.2f}/trade vs overall {core['expectancy']:.2f}. "
                     f"WR collapses to {wd['win_rate']}%. Net loss: {wd['total_pnl']:.2f} over {wd['trades']} trades."),
            'impact': f"Estimated recovery: {abs(wd['total_pnl']):.0f} direct."})
    if kelly and kelly.get('half_kelly_pct', 0) > 0:
        recs.append({
            'title': f"Optimal Sizing: Half-Kelly = {kelly['half_kelly_pct']}% of Equity/Trade",
            'body': kelly['note'],
            'impact': "Mathematically optimal sizing maximises long-run growth rate."})
    if streaks and (streaks.get('tilt_detected') or streaks.get('overconfidence_detected')):
        tilt_parts = []
        if streaks.get('tilt_detected'):
            tilt_parts.append(streaks.get('tilt_detail',''))
        if streaks.get('overconfidence_detected'):
            tilt_parts.append(streaks.get('overconfidence_detail',''))
        recs.append({
            'title': "Implement Circuit-Breaker Rules to Neutralise Behavioural Leaks",
            'body': ' '.join(tilt_parts) + ' Rule: 30-min break after 2 consecutive losses; revert to baseline size after 3 consecutive wins.',
            'impact': "Prevents single session from wiping multi-session gains."})
    if core['max_loss'] != 0:
        ratio = abs(core['max_loss'])/core['avg_loss']
        if ratio > 3:
            stop = round(core['avg_loss']*2, 0)
            recs.append({
                'title': f"Hard Stop of {stop:.0f} Per Trade",
                'body': (f"Largest loss ({abs(core['max_loss']):.2f}) is {ratio:.1f}x avg. "
                         f"Hard stop at {stop:.0f} (2x avg) would have saved {abs(core['max_loss'])-stop:.0f}."),
                'impact': "Eliminates catastrophic loss events."})
    valid_sessions = {k:v for k,v in session_stats.items() if v}
    if len(valid_sessions) >= 2:
        best_s = max(valid_sessions.items(), key=lambda x: x[1]['avg_pnl'])
        worst_s = min(valid_sessions.items(), key=lambda x: x[1]['avg_pnl'])
        gap = best_s[1]['avg_pnl'] - worst_s[1]['avg_pnl']
        if gap > best_s[1]['avg_pnl']*0.3:
            recs.append({
                'title': f"Migrate Volume from {worst_s[0]} to {best_s[0]}",
                'body': (f"{worst_s[0]}: {worst_s[1]['avg_pnl']:.2f}/trade vs {best_s[0]}: {best_s[1]['avg_pnl']:.2f}. "
                         f"Gap x {worst_s[1]['trades']} trades = ~{gap*worst_s[1]['trades']*0.5:.0f} recoverable alpha."),
                'impact': f"~{gap*worst_s[1]['trades']*0.5:.0f} from session reallocation."})
    if rolling and rolling.get('trend') == 'declining':
        recs.append({
            'title': "Performance Trend Alert: Win Rate Declining Over Last 30 Days",
            'body': (f"30d WR ({rolling['windows']['30d']['win_rate_pct']}%) is >3pp below "
                     f"90d baseline ({rolling['windows']['90d']['win_rate_pct']}%). Possible strategy drift. "
                     "Reduce size by 50% until 30d WR recovers."),
            'impact': "Prevents compounding losses during performance regression."})
    return recs[:5]


# ─── Main ───────────────────────────────────────────────────────────────────

def run(trades_path, starting_equity):
    trades = load_trades(trades_path)
    if not trades:
        print(json.dumps({'error': 'No trades found'}))
        return

    results = [t['total_result'] for t in trades]
    core          = compute_core_metrics(trades)
    daily_pnl     = compute_daily_pnl(trades)
    equity_curve  = compute_equity_curve(daily_pnl, starting_equity)
    max_dd, max_dd_pct = compute_max_drawdown(equity_curve, starting_equity)
    sharpe        = compute_sharpe(daily_pnl)
    session_stats = compute_session_stats(trades)
    dow_stats     = compute_dow_stats(trades)
    size_stats    = compute_size_stats(trades)
    revenge       = compute_revenge_factor(trades)
    order_stats   = compute_order_type_stats(trades)
    scorecard     = compute_vulnerability_scorecard(core, size_stats, session_stats, dow_stats)

    current_equity = starting_equity + core['net_pnl']
    wr_ci_lo, wr_ci_hi = compute_win_rate_confidence(core['winners'], core['total_trades'])
    kelly         = compute_kelly(core['win_rate'], core['avg_win'], core['avg_loss'])
    ror           = compute_risk_of_ruin(core['win_rate'], core['avg_win'], core['avg_loss'], current_equity)
    dd_recovery   = compute_drawdown_recovery(max_dd, core['expectancy'], core['trades_per_day'])
    loss_streaks  = compute_loss_streaks(trades)
    streak_analytics = compute_streak_analytics(trades)
    rolling       = compute_rolling_periods(trades, daily_pnl)
    hourly        = compute_hourly_heatmap(trades)
    inst_matrix   = compute_instrument_matrix(trades)
    cost_drag     = compute_cost_drag(trades, core['gross_profit'])

    recs = compute_recommendations(
        core, size_stats, session_stats, dow_stats, order_stats,
        kelly=kelly, risk_of_ruin=ror,
        streaks={**loss_streaks, **streak_analytics},
        rolling=rolling
    )

    mc_result = monte_carlo(results, current_equity, core['trades_per_day'])
    mc_scenarios, mc_months = mc_result if isinstance(mc_result, tuple) else ({}, [])

    return_pct = core['net_pnl'] / starting_equity * 100 if starting_equity else 0
    dates = sorted(set(t['date'] for t in trades))

    output = {
        'meta': {'period_start': dates[0] if dates else '', 'period_end': dates[-1] if dates else '',
                 'trading_days': len(dates)},
        'core': core,
        'starting_equity': round(starting_equity, 2),
        'current_equity':  round(current_equity, 2),
        'return_pct':      round(return_pct, 1),
        'max_drawdown':    max_dd,
        'max_drawdown_pct': max_dd_pct,
        'sharpe':          sharpe,
        'equity_curve':    equity_curve,
        'session_stats':   session_stats,
        'dow_stats':       dow_stats,
        'size_stats':      size_stats,
        'revenge':         revenge,
        'order_stats':     order_stats,
        'scorecard':       scorecard,
        'recommendations': recs,
        'monte_carlo': {'months': mc_months, 'scenarios': mc_scenarios},
        # v2.0 new fields
        'win_rate_ci': {
            'lower': wr_ci_lo, 'upper': wr_ci_hi,
            'label': f"{wr_ci_lo}–{wr_ci_hi}% (95% CI)",
            'note': (f"True WR is {wr_ci_lo}–{wr_ci_hi}% at 95% confidence ({core['total_trades']} trades). "
                     + (" ⚠️ Small sample — interpret WR with caution." if core['total_trades'] < 100 else "")),
        },
        'kelly':             kelly,
        'risk_of_ruin':      ror,
        'dd_recovery':       dd_recovery,
        'loss_streaks':      loss_streaks,
        'streak_analytics':  streak_analytics,
        'rolling_periods':   rolling,
        'hourly_heatmap':    hourly,
        'instrument_matrix': inst_matrix,
        'cost_drag':         cost_drag,
    }

    out_path = '/home/claude/computed_stats.json'
    with open(out_path, 'w') as f:
        json.dump(output, f, indent=2)
    print(f"Stats written to {out_path}")
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--trades', required=True)
    parser.add_argument('--starting-equity', type=float, required=True)
    args = parser.parse_args()
    run(args.trades, args.starting_equity)
