"""信号标签只读取当时收盘与上季持仓。前瞻比较使用独立的事件账本。"""

from bisect import bisect_right
import numpy as np
import pandas as pd

from inputs import FROZEN, OOS, complete_quarters, quote_block
from ledger import COSTS, Market, gate, valid, leg
from panda_cn import QUOTE, require
from signals import numeric

FIELDS = [
    "observation",
    "prior_date",
    "period_close",
    "past250",
    "since_period",
    "prior_funds",
    "breadth",
    "high_breadth",
    "runup",
    "state",
]
STATES = {
    "unknown": "涨幅缺数",
    "double_high": "已翻倍 · 高覆盖",
    "double_low": "已翻倍 · 低覆盖",
    "other_high": "未翻倍 · 高覆盖",
    "other_low": "未翻倍 · 低覆盖",
}
HORIZONS = ("10", "20", "60", "250", "next_year")


def prices_for(src, stocks, lo, hi, days):
    """只查边界附近的行情。每段单独核时序，禁止重复行或跨段调整。"""
    stocks = sorted(set(stocks))
    require(0 <= lo <= hi < len(days), "行情请求日期越界")
    parts = []
    for i in range(0, len(stocks), 400):
        parts += quote_block(src, days[lo], days[hi], stocks[i : i + 400])
    data = pd.concat(parts, ignore_index=True)
    require(
        not data.duplicated(["symbol", "date"]).any() and data.date.isin(days[lo : hi + 1]).all(),
        "补充行情日期或唯一性异常",
    )
    for k in QUOTE[2:]:
        data[k] = numeric(data[k])
    return data


def classify(gain, broad):
    if not np.isfinite(gain):
        return "unknown", "unknown"
    group = "double" if gain >= 1 else "other"
    return group, group + ("_high" if broad else "_low")


def tag(src, events, coverage, days):
    counts = coverage.set_index("quarter").prior_unique
    out = []
    for q, group in events[events.kind.isin(["P", "R"])].groupby("quarter"):
        period = bisect_right(days, pd.Period(q).end_time.strftime("%Y%m%d")) - 1
        obs = {d: bisect_right(days, d) - 1 for d in group.signal.unique()}
        lo, hi = min(obs.values()), max(obs.values())
        require(0 <= period <= lo and lo >= 250, "交易日历不足 250 日")
        recent = prices_for(src, group.stock, period, hi, days)
        past = prices_for(src, group.stock, lo - 250, hi - 250, days)
        close = pd.concat([recent, past]).set_index(["symbol", "date"]).close.to_dict()
        n = int(counts.loc[q])
        for r in group.itertuples():
            k = obs[r.signal]
            require(
                days[k] <= r.signal < r.entry and 0 <= r.previous_holders <= n and n > 0,
                "标签分母或时序无效",
            )
            now = close.get((r.stock, days[k]), np.nan)

            def change(j):
                old = close.get((r.stock, days[j]), np.nan)
                return now / old - 1 if valid(now) and valid(old) else np.nan

            gain = change(k - 250)
            fraction = r.previous_holders / n
            high = r.previous_holders * 100 >= n
            style, state = classify(gain, high)
            out.append(
                [
                    q,
                    r.kind,
                    r.stock,
                    days[k],
                    days[k - 250],
                    days[period],
                    gain,
                    change(period),
                    n,
                    fraction,
                    high,
                    style,
                    state,
                ]
            )
    return pd.DataFrame(out, columns=["quarter", "kind", "stock", *FIELDS])


def calendar_years(group, days):
    """每股每个披露年保留首次事件。须能观察到再下一年首个开盘。"""
    g = group.sort_values(["signal", "stock"]).copy()
    for year, rows in g.groupby(g.signal.str[:4]):
        lo = bisect_right(days, year + "1231")
        hi = bisect_right(days, str(int(year) + 1) + "1231")
        if hi < len(days) and lo < hi:
            yield year, rows.drop_duplicates("stock"), lo, hi


def boundaries(src, p, days):
    """250 日退出区间与次自然年边界。超过截止日的季/年不纳入。"""
    loc = {d: i for i, d in enumerate(days)}
    for q, g in p.groupby("quarter"):
        start = loc[g.entry.min()] + 250
        last = loc[g.entry.max()] + 250
        if last < len(days):
            yield q, g, prices_for(src, g.stock, start, min(last + 20, len(days) - 1), days)
    for year, g, lo, hi in calendar_years(p, days):
        data = pd.concat(
            [
                prices_for(src, g.stock, lo, lo, days),
                prices_for(src, g.stock, hi, min(hi + 20, len(days) - 1), days),
            ]
        )
        yield year, g, data


def trade(x, market, days, i, j, horizon, delay=0, rule="hold"):
    """在交易日历上选两端。仅卖出可顺延，买入受阻时名额留现金。"""
    require(0 <= i < j < len(days) and days[i] > x.signal, "补充检验交易日期无效")
    first = market.quote.get((x.stock, days[i]))
    result = dict(
        quarter=x.quarter,
        stock=x.stock,
        signal=x.signal,
        entry=days[i],
        planned_exit=days[j],
        horizon=horizon,
        delay=delay,
        rule=rule,
        status=gate(first, "buy"),
        exit="",
        net=0.0,
        csi300=0.0,
        csi500=0.0,
    )
    if result["status"]:
        return result
    buy, sell = COSTS["base"]
    for d in days[j : j + 21]:
        last = market.quote.get((x.stock, d))
        if gate(last, "sell"):
            continue
        a, b = np.array(market.reference(d, 0)) / np.array(market.reference(days[i], 0)) - 1
        result.update(
            status="closed",
            exit=d,
            net=last.open * (1 - sell) / (first.open * (1 + buy)) - 1,
            csi300=a,
            csi500=b,
        )
        return result
    result.update(status="unresolved", net=np.nan, csi300=np.nan, csi500=np.nan)
    return result


class Study:
    """只处理绩优新进；与既有全池检验共享行情读取，不回写信号或主账本。"""

    def __init__(self, src, buy, days, end, idx):
        self.days = [d for d in days if d <= min(end, FROZEN)]
        self.loc = {d: i for i, d in enumerate(self.days)}
        eligible = complete_quarters(days, OOS, end)
        self.p = buy[buy.quarter.isin(eligible)].copy()
        self.records = []
        self.tails = {}
        for key, g, data in boundaries(src, self.p, self.days):
            if "Q" in key:
                self.tails[key] = data
            else:
                m = Market(data, idx)
                _, _, i, j = next(calendar_years(g, self.days))
                for x in g.itertuples():
                    self.records.append(trade(x, m, self.days, i, j, "next_year"))

    def observe(self, e, market):
        q = e.quarter.iloc[0]
        has_tail = q in self.tails
        if has_tail:
            tail = self.tails.pop(q)
            market.quote.update({(r.symbol, r.date): r for r in tail.itertuples(index=False)})
        for x in e[e.kind == "P"].itertuples():
            i = self.loc[x.entry]
            for h in [10, 20, 60] + ([250] if has_tail else []):
                self.records.append(trade(x, market, self.days, i, i + h, str(h)))
            for lag in (5, 10):
                self.records.append(trade(x, market, self.days, i + lag, i + lag + 20, "20", lag))
                self.records.append(trade(x, market, self.days, i + lag, i + 20, "20", lag, "same_exit"))

    def export(self, reference):
        if not self.records:
            return {}
        require(not self.tails, "长窗口缺少对应的交易行情")
        df = pd.DataFrame(self.records)
        keys = ["quarter", "stock", "signal"]
        df = df.merge(self.p[keys + ["name", "rank", *FIELDS]], on=keys, validate="many_to_one")
        df["excess300"] = df.net - df.csi300
        df["excess500"] = df.net - df.csi500
        df["period"] = df.quarter.where(df.horizon != "next_year", df.signal.str[:4])
        first = df[df.delay.eq(0)]
        original = first[first.horizon.isin(["10", "20", "60"])].copy()
        original["window"] = original.horizon.astype(int)
        ref = reference[reference.kind.eq("P")]
        check = original.merge(ref, on=keys + ["entry", "window"], suffixes=("", "_ref"), validate="1:1")
        require(
            len(original) == len(check) == len(ref)
            and all(
                np.allclose(check[k], check[k + "_ref"], equal_nan=True)
                for k in ["net", "csi300", "csi500"]
            ),
            "原全池结果不一致",
        )
        periods, summary, contrast = compare_groups(first)
        wait, wait_periods = compare_wait(df[df.horizon.eq("20")])
        return dict(
            research_events=df,
            research_periods=periods,
            research_groups=summary,
            research_spreads=contrast,
            delay_compare=wait,
            delay_quarters=wait_periods,
        )


def grouping(g):
    yield "all", g
    for col in ["runup", "state"]:
        for name, sample in g.groupby(col):
            if col == "state" and name == "unknown":
                continue
            yield name, sample
    for high, scope in g.groupby("high_breadth"):
        yield ("high" if high else "low"), scope


def metrics(g):
    unresolved = g.status.eq("unresolved")
    closed = g.status.eq("closed")
    return dict(
        n=len(g),
        filled=int(closed.sum()),
        blocked=int((~closed & ~unresolved).sum()),
        unresolved=int(unresolved.sum()),
        net=g.net.mean(),
        median=g.net.median(),
        excess300=g.excess300.mean(),
        excess500=g.excess500.mean(),
    )


def difference(g):
    """按同一期两组配对。留一法范围是敏感性描述，不是置信区间。"""
    diff = g.excess500.dropna().to_numpy()
    loo = (diff.sum() - diff) / (len(diff) - 1) if len(diff) > 1 else [np.nan]
    return dict(
        periods=len(diff),
        net=g.net.mean(),
        excess300=g.excess300.mean(),
        excess500=g.excess500.mean(),
        wins500=int((diff > 0).sum()),
        loo_min500=min(loo),
        loo_max500=max(loo),
    )


def compare_groups(first):
    rows = []
    for (h, period), g in first.groupby(["horizon", "period"]):
        for key, x in grouping(g):
            rows.append(dict(horizon=h, period=period, group=key, **metrics(x)))
    series = pd.DataFrame(rows)
    totals = []
    pairs = []
    for h, s in series.groupby("horizon"):
        views = {name: g.set_index("period") for name, g in s.groupby("group")}
        for name, g in views.items():
            totals.append(
                dict(
                    horizon=h,
                    group=name,
                    n=g.n.sum(),
                    filled=g.filled.sum(),
                    blocked=g.blocked.sum(),
                    unresolved=g.unresolved.sum(),
                    median=g["median"].mean(),
                    **difference(g),
                )
            )
        for a, b in [
            ("double", "other"),
            ("high", "low"),
            ("double_high", "other_high"),
            ("double_low", "other_low"),
            ("double_high", "double_low"),
        ]:
            if a not in views or b not in views:
                continue
            both = views[a].index.intersection(views[b].index)
            both = both[views[a].loc[both].excess500.notna() & views[b].loc[both].excess500.notna()]
            if len(both):
                left, right = views[a].loc[both], views[b].loc[both]
                pairs.append(
                    dict(
                        horizon=h,
                        left=a,
                        right=b,
                        n_left=left.n.sum(),
                        n_right=right.n.sum(),
                        **difference(
                            left[["net", "excess300", "excess500"]]
                            - right[["net", "excess300", "excess500"]]
                        ),
                    )
                )
    return (
        series,
        pd.DataFrame(totals),
        pd.DataFrame(
            pairs,
            columns=[
                "horizon",
                "left",
                "right",
                "n_left",
                "n_right",
                "periods",
                "net",
                "excess300",
                "excess500",
                "wins500",
                "loo_min500",
                "loo_max500",
            ],
        ),
    )


def compare_wait(df):
    """比较同一批事件，保留买入受阻的现金情形，并另列两边均成交子集。"""
    cols = ["net", "excess300", "excess500"]
    keys = ["quarter", "stock"]
    base = df[df.delay.eq(0)].set_index(keys, verify_integrity=True)
    total = []
    periods = []
    for (lag, rule), part in df[df.delay.gt(0)].groupby(["delay", "rule"]):
        right = part.set_index(keys, verify_integrity=True)
        require(set(right.index) == set(base.index), "延迟对照样本未配齐")
        right = right.reindex(base.index)
        ok = (base.status != "unresolved") & (right.status != "unresolved")
        filled = (base.status == "closed") & (right.status == "closed")
        for key, mask in [("all", ok), ("both_filled", filled)]:
            if not mask.any():
                continue
            delta = right.loc[mask, cols] - base.loc[mask, cols]
            q = delta.groupby(level="quarter").mean()
            attrs = dict(delay=lag, rule=rule, sample=key)
            for period, row in q.iterrows():
                periods.append(dict(**attrs, quarter=period, n=len(delta.loc[period]), **row.to_dict()))
            total.append(
                dict(
                    **attrs,
                    n=len(delta),
                    unresolved=int((~ok).sum()),
                    original=base.loc[mask, "net"].groupby(level="quarter").mean().mean(),
                    delayed=right.loc[mask, "net"].groupby(level="quarter").mean().mean(),
                    **difference(q),
                )
            )
    return pd.DataFrame(total), pd.DataFrame(periods)


def early_exit(events, prices, idx, t):
    """同一批主组合名额收到同季预警后的退出对照。"""
    if "nav" not in t:
        return {}
    original = t["nav"].query("segment=='oos' and book=='A' and window==20 and cost=='base'")
    if original.empty:
        return {}
    rows = t["orders"].query("segment=='oos' and book=='A' and window==20 and cost=='base'")
    quarters = sorted(rows.quarter.unique())
    picks = events[events.in_ten & events.kind.eq("P") & events.quarter.isin(quarters)]
    alarms = {
        (x.quarter, x.stock): (x.signal, x.entry) for x in events[events.kind.eq("R")].itertuples()
    }
    a, tx, path, _ = leg(
        Market(prices, idx),
        original.date.tolist(),
        picks.sort_values(["entry", "signal", "rank", "stock"]).itertuples(),
        "A",
        20,
        "base",
        "oos",
        quarters,
        alarms=alarms,
    )
    key = ["quarter", "stock"]
    side = rows[key + ["name", "entry", "exit", "net", "status"]].copy()
    side["warning"] = [alarms.get((x.quarter, x.stock), ("", ""))[0] for x in side.itertuples()]
    side["warning_open"] = [alarms.get((x.quarter, x.stock), ("", ""))[1] for x in side.itertuples()]
    side = side.merge(
        pd.DataFrame(tx)[key + ["exit", "net", "status"]],
        on=key,
        validate="1:1",
        suffixes=("", "_early"),
    )
    require(
        len(side) == len(rows)
        and (
            side.status.isin(["closed", "open", "open_blocked"])
            == side.status_early.isin(["closed", "open", "open_blocked"])
        ).all(),
        "提前退出对照改变了入场",
    )
    side["changed"] = side.exit_early.ne("") & ((side.exit_early < side.exit) | side.exit.eq(""))
    side["delta"] = numeric(side.net_early) - numeric(side.net)
    affected = side[side.changed]
    require(
        ((affected.warning >= affected.entry) & (affected.warning < affected.exit_early)).all(),
        "提前退出使用了未来信息",
    )
    fixed = t["windows"].query("segment=='oos' and book=='A' and window==20 and cost=='base'").iloc[0]
    return dict(
        exit_pairs=side,
        exit_nav=pd.DataFrame(dict(date=path.date, original=original.net.to_numpy(), early=path.net)),
        exit_summary=pd.DataFrame(
            [
                dict(
                    n=len(side),
                    changed=len(affected),
                    better=int((affected.delta > 1e-12).sum()),
                    worse=int((affected.delta < -1e-12).sum()),
                    original=fixed.net,
                    early=a["net"],
                    delta=a["net"] - fixed.net,
                    original_mdd=fixed.mdd,
                    early_mdd=a["mdd"],
                    mdd_delta=a["mdd"] - fixed.mdd,
                )
            ]
        ),
    )


def scenarios(prices, idx, t):
    """事后账户敏感性。资金、初始名额、拒单和复投均沿用主账本。"""
    nav = t["nav"].query("segment=='oos' and book=='A' and window==20 and cost=='base'")
    if nav.empty:
        return {}
    main = (
        t["quarterly"]
        .query("segment=='oos' and book=='A' and window==20 and cost=='base'")
        .set_index("quarter")
        .net
    )
    periods = sorted(main.index)
    fixed = t["buy_pool"]
    fixed = fixed[fixed.in_ten & fixed.quarter.isin(periods)].copy()
    days = nav.date.tolist()
    loc = {d: i for i, d in enumerate(days)}
    market = Market(prices, idx)
    summary = []
    trades = []
    by_quarter = []
    lines = pd.DataFrame(dict(date=days))
    doubled = fixed.runup.eq("double")
    high = fixed.high_breadth.eq(True)
    empty = pd.Series(False, index=fixed.index)
    for name, mask, lag in [
        ("original", empty, 0),
        ("skip_high", high, 0),
        ("skip_double", doubled, 0),
        ("skip_both", high & doubled, 0),
        ("wait_5", empty, 5),
        ("wait_10", empty, 10),
    ]:
        picked = fixed.copy()
        change = mask & ~fixed.veto
        removed = change.groupby(fixed.quarter).sum().reindex(periods, fill_value=0)
        picked["veto"] = fixed.veto | mask
        picked["entry"] = [days[loc[d] + lag] for d in fixed.entry]
        stats, tx, path, q = leg(
            market,
            days,
            picked.sort_values(["entry", "signal", "rank", "stock"]).itertuples(),
            "A",
            20,
            "base",
            "oos",
            periods,
        )
        lines[name] = path.net
        if name == "original":
            require(np.allclose(path.net, nav.net, rtol=0, atol=1e-10), "原始组合路径发生变化")
        now = pd.DataFrame(q).set_index("quarter").net
        delta = now - main
        even = main * (1 - removed / 10)
        residual = now - even if not lag else pd.Series(np.nan, index=periods)
        for q in periods:
            by_quarter.append(
                dict(
                    scenario=name,
                    quarter=q,
                    net=now[q],
                    base=main[q],
                    diff=delta[q],
                    skipped=removed[q],
                    proportional=even[q] if not lag else np.nan,
                    selection=residual[q],
                )
            )
        trades.extend(dict(scenario=name, **r) for r in tx)
        summary.append(
            dict(
                scenario=name,
                signals=len(picked),
                changed=int(change.sum()) if not lag else int((~fixed.veto).sum()),
                filled=stats["filled"],
                open=stats["open"],
                net=stats["net"],
                mdd=stats["mdd"],
                delta=stats["net"] - (nav.net.iloc[-1] - 1),
                excess300=stats["excess300"],
                excess500=stats["excess500"],
                periods=len(periods),
                wins=int((delta > 1e-12).sum()),
                mean_delta=delta.mean(),
                selection=residual.mean(),
            )
        )
    return dict(
        decisions=pd.DataFrame(summary),
        decision_quarters=pd.DataFrame(by_quarter),
        decision_orders=pd.DataFrame(trades),
        decision_nav=lines,
    )
