"""自融资、按披露日下单的事件组合。价格进入本层之前，顺序和名额已锁定。"""

import math
import numpy as np
import pandas as pd
from panda_cn import INDICES, require
from inputs import complete_quarters, DEV, OOS, FROZEN

WINDOWS = (10, 20, 60)
COSTS = {"base": (0.001, 0.0015), "double": (0.002, 0.003)}
BOOKS = "BPAR"


def valid(n):
    return math.isfinite(n) and n > 0


def gate(row, side):
    if row is None or not valid(row.open):
        return "missing_open"
    if row.trade_status != 0:
        return "halt" if row.trade_status == 1 else "unknown_status"
    limit = row.limit_up if side == "buy" else row.limit_down
    if not valid(limit):
        return "missing_limit"
    if side == "buy" and row.open >= limit - 1e-7:
        return "limit_up"
    if side == "sell" and row.open <= limit + 1e-7:
        return "limit_down"
    return ""


def drawdown(series):
    path = np.r_[1.0, series]
    return float((path / np.maximum.accumulate(path) - 1).min())


class Market:
    def __init__(self, prices, idx):
        self.quote = {(r.symbol, r.date): r for r in prices.itertuples(index=False)}
        self.index = {(r.symbol, r.date): (r.open, r.close) for r in idx.itertuples(index=False)}

    def reference(self, day, field):
        return [self.index[k, day][field] for k in INDICES]


def leg(market, calendar, orders, book, window, cost, segment, quarters, alarms=None):
    """20 个账户，初始每个 5%。每行以收盘计值，退出行锁定当日开盘净款。"""
    buy, sell = COSTS[cost]
    loc = {d: i for i, d in enumerate(calendar)}
    # [日, 子账户, 本策略/匹配沪深300/匹配中证500]
    values = np.ones((len(calendar), 20, 3), dtype=float) / 20
    held = np.zeros((len(calendar), 20), dtype=bool)
    last_exit = np.full(20, -1, dtype=int)
    transactions = []
    returns = {q: np.zeros(3) for q in quarters}
    for x in orders:
        if x.kind != ("P" if book == "A" else book):
            continue
        slot = (int(x.quarter[-1]) % 2) * 10 + x.rank - 1
        require(0 <= slot < 20 and x.signal < x.entry, "不合法的名额或入场时点")
        a = loc.get(x.entry, len(calendar))
        target = a + window
        if alarms is not None:
            alert = alarms.get((x.quarter, x.stock))
            if alert and alert[0] >= x.entry:
                require(alert[1] > alert[0], "预警须在更晚的开盘才能执行")
                target = min(target, loc.get(alert[1], len(calendar)))
        row = dict(
            segment=segment,
            book=book,
            cost=cost,
            window=window,
            quarter=x.quarter,
            rank=x.rank,
            slot=slot + 1,
            stock=x.stock,
            name=x.name,
            signal=x.signal,
            entry=x.entry,
            planned_exit=calendar[target] if target < len(calendar) else "",
            exit="",
            status="",
            blocked_exit_days=0,
            first_exit_obstacle="",
            stale_closes=0,
            cash_before=0.0,
            entry_px=None,
            exit_px=None,
            qty=0.0,
            fees=0.0,
            value_after=None,
            net=None,
            csi300=None,
            csi500=None,
        )
        transactions.append(row)
        if book == "A" and x.veto:
            row["status"] = "veto"
            continue
        if a == len(calendar):
            row["status"] = "pending"
            continue
        if last_exit[slot] >= a:
            row["status"] = "slot_busy"
            continue
        balances = values[a, slot].copy()
        row["cash_before"] = balances[0]
        opening = market.quote.get((x.stock, x.entry))
        obstacle = gate(opening, "buy")
        if obstacle:
            row["status"] = obstacle
            continue
        initial = np.array([opening.open, *market.reference(x.entry, 0)])
        units = balances / initial
        units[0] /= 1 + buy
        row.update(entry_px=opening.open, qty=units[0], fees=units[0] * opening.open * buy)
        price = opening.open
        closed = False
        for i in range(a, len(calendar)):
            d = calendar[i]
            obs = market.quote.get((x.stock, d))
            if i >= target:
                stop = gate(obs, "sell")
                if not stop:
                    closing = np.array([obs.open * (1 - sell), *market.reference(d, 0)])
                    values[i:, slot] = units * closing
                    row.update(
                        status="closed",
                        exit=d,
                        exit_px=obs.open,
                        fees=row["fees"] + units[0] * obs.open * sell,
                    )
                    last_exit[slot] = i
                    closed = True
                    break
                if not row["first_exit_obstacle"]:
                    row["first_exit_obstacle"] = stop
                row["blocked_exit_days"] += 1
            if obs is not None and valid(obs.close):
                price = obs.close
            else:
                row["stale_closes"] += 1
            values[i, slot] = units * np.array([price, *market.reference(d, 1)])
            held[i, slot] = True
        if not closed:
            last_exit[slot] = len(calendar)
            row["status"] = "open_blocked" if target < len(calendar) else "open"
        final = values[-1, slot].copy()
        delta = final / balances - 1
        returns[x.quarter] += delta / 10
        row.update(net=delta[0], csi300=delta[1], csi500=delta[2], value_after=final[0])
    nav = values.sum(axis=1)
    require(np.isfinite(nav).all() and (nav > 0).all(), "净值异常")
    keys = dict(segment=segment, book=book, cost=cost, window=window)
    daily = pd.DataFrame(
        dict(
            date=calendar,
            **keys,
            net=nav[:, 0],
            csi300=nav[:, 1],
            csi500=nav[:, 2],
            positions=held.sum(axis=1),
            cash=(values[:, :, 0] * (~held)).sum(axis=1),
        )
    )
    quarterly = [dict(**keys, quarter=q, net=r[0], csi300=r[1], csi500=r[2]) for q, r in returns.items()]
    n = nav[-1] - 1
    fills = [r for r in transactions if r["qty"] > 0]
    done = [r for r in fills if r["status"] == "closed"]
    m = dict(
        **keys,
        start=calendar[0],
        through=calendar[-1],
        quarters=len(quarters),
        signals=len(transactions),
        filled=len(fills),
        closed=len(done),
        open=len(fills) - len(done),
        veto=sum(r["status"] == "veto" for r in transactions),
        pending=sum(r["status"] == "pending" for r in transactions),
        blocked=sum(
            r["status"] not in ("veto", "closed", "open", "open_blocked", "pending")
            for r in transactions
        ),
        delayed=sum(r["blocked_exit_days"] > 0 for r in fills),
        stale_closes=sum(r["stale_closes"] for r in fills),
        fees=sum(r["fees"] for r in fills),
        net=n[0],
        csi300=n[1],
        csi500=n[2],
        excess300=n[0] - n[1],
        excess500=n[0] - n[2],
        mdd=drawdown(nav[:, 0]),
        mdd300=drawdown(nav[:, 1]),
        mdd500=drawdown(nav[:, 2]),
        max_positions=int(held.sum(axis=1).max()),
        wins=sum(r["net"] > 0 for r in done),
    )
    for k, symbol in zip(("300", "500"), INDICES):
        bh = (
            np.array([market.index[symbol, d][1] for d in calendar])
            / market.index[symbol, calendar[0]][0]
        )
        m["hold" + k] = bh[-1] - 1
        m["hold_mdd" + k] = drawdown(bh)
    return m, transactions, daily, quarterly


def intervals(qtable):
    items = []
    for window, g in qtable[(qtable.segment == "oos") & (qtable.cost == "base")].groupby("window"):
        groups = {b: t.set_index("quarter").sort_index() for b, t in g.groupby("book")}
        a, b, p, r = (groups[c] for c in "ABPR")
        for name, delta in [
            ("A-B", a.net - b.net),
            ("A-300", a.net - a.csi300),
            ("A-500", a.net - a.csi500),
            ("P-B", p.net - b.net),
            ("A-P", a.net - p.net),
            ("cash-R", -r.net),
        ]:
            vals = delta.to_numpy()
            rng = np.random.default_rng(1207)
            boot = rng.choice(vals, size=(10000, len(vals)), replace=True).mean(axis=1)
            lo, hi = np.quantile(boot, [0.025, 0.975])
            items.append(
                dict(
                    window=window,
                    pair=name,
                    quarters=len(vals),
                    positive=int((vals > 0).sum()),
                    mean=vals.mean(),
                    lower=lo,
                    upper=hi,
                )
            )
    return pd.DataFrame(
        items, columns=["window", "pair", "quarters", "positive", "mean", "lower", "upper"]
    )


def review(results, ci):
    result = {"verdict": "待满共同窗口", "best_descriptive": None, "windows": [], "pass": False}
    main = results[results.segment.eq("oos")]
    if main.empty:
        return result
    for h, part in main.groupby("window"):
        g = part[part.cost == "base"].set_index("book")
        d = part[part.cost == "double"].set_index("book")
        a, b, p, r = [g.loc[k] for k in "ABPR"]
        bands = ci[(ci.window == h) & ci.pair.isin(["A-B", "A-300", "A-500"])]
        lower = bool(len(bands) == 3 and (bands.lower > 0).all())

        def positive(table):
            x = table.loc["A"]
            return bool(min(x.excess300, x.excess500, x.net - table.loc["B", "net"]) > 0)

        usable = bool(a.quarters == len(OOS) and not (part.open + part.pending).sum())
        passed = bool(h == 20 and usable and lower and positive(g) and positive(d))
        result["windows"].append(
            dict(
                window=int(h),
                lower_bound_pass=lower,
                complete=usable,
                net=float(a.net),
                mdd=float(a.mdd),
                excess300=float(a.excess300),
                excess500=float(a.excess500),
                vs_base=float(a.net - b.net),
                min_excess=float(min(a.excess300, a.excess500)),
                quality_delta=float(p.net - b.net),
                veto_delta=float(a.net - p.net),
                veto_count=int(a.veto),
                risk_cash_delta=float(-r.net),
                missed=int(r.wins),
                resolved=int(r.closed),
                double_pass=positive(d),
                passes=passed,
            )
        )
        if h == 20:
            result.update(
                {
                    "pass": passed,
                    "verdict": "20 日通过预设条件" if passed else "证据不足，未确认有效窗口",
                }
            )
    if all(w["complete"] for w in result["windows"]):
        result["best_descriptive"] = max(result["windows"], key=lambda z: z["min_excess"])["window"]
    return result


def evaluate(events, prices, idx, days, quarters, end, mode):
    market = Market(prices, idx)
    metrics, records, nav, quarterly = [], [], [], []
    parts = {}
    if mode == "verify":
        parts = {"dev": complete_quarters(days, DEV, end), "oos": complete_quarters(days, OOS, end)}
    common = sum(parts.values(), [])
    parts["tracking"] = [q for q in quarters if q not in common and (q != "2023Q4" or mode == "daily")]
    for segment, groups in parts.items():
        top = events[events.in_ten & events.quarter.isin(groups)].sort_values(
            ["entry", "signal", "rank", "stock"]
        )
        if top.empty:
            continue
        final = end if segment == "tracking" else min(FROZEN, end)
        available = [d for d in days if top.entry.min() <= d <= final]
        if not available:
            continue
        calendar = available
        if segment != "tracking":
            # Identical marked span for all three windows, including any delayed exits.
            horizon = available.index(top.entry.max()) + 60
            for x in top.itertuples():
                j = available.index(x.entry) + 60
                while j < len(available) and gate(market.quote.get((x.stock, available[j])), "sell"):
                    j += 1
                horizon = max(horizon, j)
            calendar = available[: horizon + 1]
        orders = list(top.itertuples(index=False))
        for h in WINDOWS:
            for cost in COSTS if segment == "oos" else ["base"]:
                for book in BOOKS:
                    m, tx, path, qr = leg(market, calendar, orders, book, h, cost, segment, groups)
                    metrics.append(m)
                    records.extend(tx)
                    nav.append(path)
                    quarterly.extend(qr)
    if not metrics:
        return {}, {
            "verdict": "等待首个可观察开盘",
            "best_descriptive": None,
            "windows": [],
            "pass": False,
        }
    summary = pd.DataFrame(metrics)
    qr = pd.DataFrame(quarterly)
    ci = intervals(qr)
    return dict(
        windows=summary,
        orders=pd.DataFrame(records),
        nav=pd.concat(nav, ignore_index=True),
        quarterly=qr,
        intervals=ci,
    ), review(summary, ci)
