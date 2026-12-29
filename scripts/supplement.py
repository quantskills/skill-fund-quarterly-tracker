"""Exploratory all-event cross-check. Never supplies capital weights or decisions."""

import pandas as pd
import numpy as np
from inputs import complete_quarters, OOS, FROZEN, quote_block
from panda_cn import QUOTE, require
from signals import numeric
from ledger import Market, WINDOWS, COSTS, gate


def panels(src, events, days, end):
    sample = complete_quarters(days, OOS, end)
    calendar = [d for d in days if d <= min(FROZEN, end)]
    loc = {d: i for i, d in enumerate(calendar)}
    for q in sample:
        e = events[(events.quarter == q) & events.kind.isin(["P", "R"])]
        if e.empty:
            continue
        lo = e.entry.min()
        hi = calendar[min(len(calendar) - 1, loc[e.entry.max()] + 80)]
        raw = pd.concat(quote_block(src, lo, hi, sorted(e.stock.unique())), ignore_index=True)
        require(
            not raw.empty
            and not raw.duplicated(["symbol", "date"]).any()
            and raw.date.isin(calendar).all(),
            f"{q} 全池行情为空、重复或越界",
        )
        for col in QUOTE[2:]:
            raw[col] = numeric(raw[col])
        yield e, calendar[loc[lo] : loc[hi] + 1], raw


def observe(src, events, days, end, idx, study=None):
    buy, sell = COSTS["base"]
    result = []
    for e, calendar, prices in panels(src, events, days, end):
        market = Market(prices, idx)
        if study is not None:
            study.observe(e, market)
        for x in e.itertuples():
            first = market.quote.get((x.stock, x.entry))
            blocked = gate(first, "buy")
            for h in WINDOWS:
                r = dict(
                    quarter=x.quarter,
                    kind=x.kind,
                    stock=x.stock,
                    signal=x.signal,
                    entry=x.entry,
                    veto=x.veto,
                    window=h,
                    status=blocked,
                    exit="",
                    net=0.0,
                    csi300=0.0,
                    csi500=0.0,
                )
                result.append(r)
                if blocked:
                    continue
                for date in calendar[calendar.index(x.entry) + h :]:
                    last = market.quote.get((x.stock, date))
                    if gate(last, "sell"):
                        continue
                    a, b = (
                        np.array(market.reference(date, 0)) / np.array(market.reference(x.entry, 0)) - 1
                    )
                    r.update(
                        status="closed",
                        exit=date,
                        net=last.open * (1 - sell) / (first.open * (1 + buy)) - 1,
                        csi300=a,
                        csi500=b,
                    )
                    break
                else:
                    r.update(status="unresolved", net=np.nan, csi300=np.nan, csi500=np.nan)
    if not result:
        return {}
    detail = pd.DataFrame(result)
    periods = []
    for (q, h), g in detail.groupby(["quarter", "window"]):
        p = g[g.kind == "P"]
        for k, group in [
            ("P", p),
            ("R", g[g.kind == "R"]),
            ("conflict", p[p.veto]),
            ("P_cash", p.assign(net=p.net.mask(p.veto, 0.0))),
        ]:
            ok = group.status.eq("closed")
            pending = group.status.eq("unresolved")
            periods.append(
                dict(
                    quarter=q,
                    window=h,
                    pool=k,
                    events=len(group),
                    filled=int(ok.sum()),
                    blocked=int((~ok & ~pending).sum()),
                    unresolved=int(pending.sum()),
                    positive=int((ok & group.net.gt(0)).sum()),
                    net=group.net.mean(),
                    csi300=group.csi300.mean(),
                    csi500=group.csi500.mean(),
                )
            )
    qr = pd.DataFrame(periods)
    agg = (
        qr.groupby(["window", "pool"])
        .agg(
            quarters=("net", "count"),
            events=("events", "sum"),
            filled=("filled", "sum"),
            blocked=("blocked", "sum"),
            unresolved=("unresolved", "sum"),
            positive=("positive", "sum"),
            net=("net", "mean"),
            csi300=("csi300", "mean"),
            csi500=("csi500", "mean"),
        )
        .reset_index()
    )
    agg["excess300"] = agg.net - agg.csi300
    agg["excess500"] = agg.net - agg.csi500
    return dict(event_check=agg, event_quarters=qr, event_detail=detail)
