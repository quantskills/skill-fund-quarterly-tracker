"""先形成截至各披露日可见的事件，再交给成交层。无价格输入。"""

from bisect import bisect_right
from dataclasses import dataclass
import math
import pandas as pd
import numpy as np

from panda_cn import quarter_end, month, require, QUALITY

ASHARE = r"(?:(?:60|68)\d{4}\.SH|(?:00|30)\d{4}\.SZ)"
EVENT = [
    "quarter",
    "kind",
    "rank",
    "stock",
    "name",
    "signal",
    "entry",
    "votes",
    "weight_sum_pp",
    "new",
    "elite_new",
    "cuts",
    "previous_holders",
    "cut_share",
    "veto",
    "in_ten",
    "sample_fund",
    "sample_sector",
    "sample_ratio_pp",
    "sample_score",
    "metric_date",
]
TRACE = [
    "quarter",
    "kind",
    "stock",
    "signal",
    "fund",
    "filed",
    "prior_filed",
    "metric_date",
    "score",
    "elite",
    "ratio_pp",
    "prev_ratio_pp",
    "shares_change",
    "sector",
    "sector_weight",
]
LABELS = {"A": "绩优避雷后", "B": "普通新进", "P": "绩优新进", "R": "减仓股反事实"}


def numeric(values):
    return pd.to_numeric(values, errors="coerce").replace([np.inf, -np.inf], np.nan)


@dataclass
class Report:
    positions: pd.DataFrame
    industry: pd.DataFrame
    stats: dict


def first_report(q, h, s, as_of):
    """上季去重不依赖于本季。行业和持仓须在同日披露。"""
    lo, hi = month(q, as_of)

    def select(df):
        return df[
            df.symbol.str.fullmatch(r"\d{6}\.OF", na=False)
            & df.info_date.eq(quarter_end(q))
            & df.date.between(lo, hi)
        ].copy()

    x = select(h)
    x = x[x.report_type.eq(f"010{q.quarter}")]
    require(pd.to_datetime(x.date, format="%Y%m%d", errors="coerce").notna().all(), "持仓披露日格式异常")
    stats = dict(quarter=str(q), holding_rows=len(h), same_period_funds=x.symbol.nunique())
    x = x[x.date.eq(x.groupby("symbol").date.transform("min"))].drop_duplicates().copy()
    for c in ["hold_volume", "market_value", "ratio"]:
        x[c] = numeric(x[c])
    x["bad"] = (
        x.holding_symbol.eq("")
        | ~x.hold_volume.gt(0)
        | ~x.market_value.gt(0)
        | ~x.ratio.between(0, 100)
        | x.duplicated(["symbol", "holding_symbol"], keep=False)
    )
    counts = x.groupby("symbol").bad.agg(["size", "sum"])
    ok = counts.index[(counts["size"] == 10) & (counts["sum"] == 0)]
    x = x[x.symbol.isin(ok)].sort_values(["symbol", "holding_symbol"])
    stats["complete_ten"] = len(ok)
    x = x.rename(
        columns={
            "symbol": "fund",
            "holding_symbol": "stock",
            "holding_name": "name",
            "date": "filed",
            "ratio": "ratio_pp",
            "hold_volume": "qty",
        }
    )
    x = x[["fund", "stock", "name", "filed", "ratio_pp", "qty"]]
    ind = select(s).rename(columns={"symbol": "fund", "date": "filed"})
    ind = ind.merge(x[["fund", "filed"]].drop_duplicates(), on=["fund", "filed"], validate="many_to_one")
    indexed = ind.loc[ind.invest_type.eq("指数投资"), "fund"].unique()
    ind = ind[
        ind.industry_standard.str.startswith("证监会")
        & ind.invest_type.eq("综合投资")
        & ~ind.fund.isin(indexed)
    ].copy()
    ind["ratio"] = numeric(ind.ratio)
    total = ind[ind.industry_name.eq("行业投资合计")][["fund", "ratio"]].drop_duplicates()
    total = (
        total[~total.fund.duplicated(keep=False)].set_index("fund").rename(columns={"ratio": "alloc"})
    )
    lead = ind[~ind.industry_name.isin(["行业投资合计", ""]) & ind.ratio.gt(0)]
    lead = lead.sort_values(
        ["fund", "ratio", "industry_name"], ascending=[True, False, True]
    ).drop_duplicates("fund")
    lead = lead.set_index("fund")[["industry_name", "ratio"]].rename(
        columns={"industry_name": "sector", "ratio": "sector_weight"}
    )
    return Report(x, total.join(lead), stats)


def representatives(report):
    x = report.positions
    eligible = report.industry.index[report.industry.alloc.ge(0.50)]
    x = x[x.fund.isin(eligible)].sort_values(["fund", "stock"]).copy()
    # Equal quantities across ten distinct securities identify parallel share classes.
    x["part"] = x.stock + "=" + x.qty.map(lambda v: float(v).hex())
    keys = x.groupby("fund", sort=True).part.agg("|".join)
    ids = keys.index[~keys.duplicated()]
    return x[x.fund.isin(ids)].drop(columns="part"), len(keys)


def quality(ids, metrics, period):
    m = metrics.loc[metrics.symbol.isin(ids), QUALITY].drop_duplicates().copy()
    require(m.date.nunique() <= 1 and (m.date <= quarter_end(period)).all(), "业绩时点超过季末")
    cols = QUALITY[2:]
    for c in cols:
        m[c] = numeric(m[c])
    m = m[~m.symbol.duplicated(keep=False)].dropna(subset=cols).copy()
    m = m[m.max_drawdown_1year.le(0)].set_index("symbol")
    m["score"] = m[cols].rank(pct=True, method="average").mean(axis=1)
    m = m.rename_axis("fund").reset_index().sort_values(["score", "fund"], ascending=[False, True])
    m["elite"] = np.arange(len(m)) < math.ceil(len(m) * 0.25)
    return m.set_index("fund")[["score", "elite"]]


def signals(q, previous, current, metrics, days, next_day):
    prev, n_eligible = representatives(previous)
    ids = prev.fund.unique()
    require(len(ids) > 0, f"{q} 上季没有符合口径的持仓")
    perf = quality(ids, metrics, q)
    require(len(perf) > 0, f"{q} 没有可用业绩")
    md = metrics.date.iloc[0]
    require(md == max(d for d in days if d <= quarter_end(q)), f"{q} 业绩日期不是季末交易日")
    trace = []
    out = []
    old = prev.set_index(["fund", "stock"])[["ratio_pp", "qty"]].add_prefix("prev_")
    held = prev.groupby("stock").fund.nunique().to_dict()
    cur = current.positions
    z = cur[cur.fund.isin(ids) & cur.stock.str.fullmatch(ASHARE)].copy()
    z = z.join(old, on=["fund", "stock"]).join(perf, on="fund").join(current.industry, on="fund")
    z = z.join(prev.groupby("fund").filed.min().rename("prior_filed"), on="fund")
    require((z.prior_filed < z.filed).all() and (z.filed > md).all(), "输入披露顺序错误")
    z["elite"] = z.elite.eq(True)
    z["shares_change"] = z.qty / z.prev_qty - 1
    z["B"] = z.prev_qty.isna() & z.ratio_pp.ge(3)
    z["P"] = z.B & z.elite
    z["R"] = z.qty.le(0.8 * z.prev_qty) & (z.prev_ratio_pp - z.ratio_pp).ge(0.5 - 1e-10)
    stats = {
        **current.stats,
        "prior_eligible": n_eligible,
        "prior_unique": len(ids),
        "scored": len(perf),
        "elite_funds": int(perf.elite.sum()),
        "metric_date": md,
        "current_matched": z.fund.nunique(),
        "first_filed": z.filed.min() if len(z) else "",
        "last_filed": z.filed.max() if len(z) else "",
    }
    z = z[z.B | z.R].sort_values(["filed", "fund"])
    schedule = days + [next_day]
    for stock, g in z.groupby("stock", sort=True):
        active = set()
        n = held.get(stock, 0)
        records = g.to_dict("records")
        buckets = {k: [] for k in "RBP"}
        for i, row in enumerate(records):
            for k, v in buckets.items():
                if row[k]:
                    v.append(row)
            date = row["filed"]
            if i + 1 < len(records) and records[i + 1]["filed"] == date:
                continue
            cuts = len(buckets["R"])
            for k, b in buckets.items():  # R before P, including simultaneous disclosures
                if (
                    k in active
                    or (k == "R" and not (n >= 10 and cuts >= 3 and cuts * 10 >= n))
                    or len(b) < 2
                ):
                    continue
                active.add(k)
                example = min(b, key=lambda t: (-t["ratio_pp"], t["fund"]))
                out.append(
                    dict(
                        quarter=str(q),
                        kind=k,
                        stock=stock,
                        name=example["name"],
                        signal=date,
                        entry=schedule[bisect_right(schedule, date)],
                        votes=len(b),
                        weight_sum_pp=round(sum(t["ratio_pp"] for t in b), 6),
                        new=len(buckets["B"]),
                        elite_new=len(buckets["P"]),
                        cuts=cuts,
                        previous_holders=n,
                        cut_share=cuts / n if n else 0,
                        veto=(k == "P" and "R" in active),
                        sample_fund=example["fund"],
                        sample_sector=example["sector"],
                        sample_ratio_pp=example["ratio_pp"],
                        sample_score=example["score"],
                        metric_date=md,
                    )
                )
                for t in b:
                    trace.append(
                        dict(
                            quarter=str(q),
                            kind=k,
                            stock=stock,
                            signal=date,
                            metric_date=md,
                            **{a: t[a] for a in TRACE[4:] if a != "metric_date"},
                        )
                    )
            if len(active) == 3:
                break
    events = pd.DataFrame(out, columns=EVENT).sort_values(
        ["kind", "signal", "votes", "weight_sum_pp", "stock"], ascending=[True, True, False, False, True]
    )
    events["rank"] = events.groupby("kind").cumcount() + 1
    events["in_ten"] = events["rank"].le(10)
    for key in "BPR":
        stats[key] = int(events.kind.eq(key).sum())
    stats["blocked_P"] = int((events.veto & events.in_ten).sum())
    return events, pd.DataFrame(trace, columns=TRACE), stats
