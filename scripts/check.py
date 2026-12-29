#!/usr/bin/env python3
"""Audit a result directory without live credentials. --cache adds private snapshot replay."""
import argparse
from bisect import bisect_right
import json
from pathlib import Path
import tempfile

import numpy as np
import pandas as pd

from panda_cn import sha, require, Source, digest
from run import produce, BASE


def audit(out, cache=None):
    root = Path(out)
    meta = json.loads((root / "meta.json").read_text(encoding="utf8"))
    require(sha((BASE / "references/freeze.md").read_bytes()) == meta["freeze_sha256"], "冻结方案不同")
    for plan in ["extension", "decision"]:
        require(
            sha((BASE / "references" / (plan + ".md")).read_bytes()) == meta[plan + "_sha256"],
            "探索方案版本不同",
        )
    for name, sig in {**meta["products"], "sources.json": meta["sources_sha256"]}.items():
        require(
            Path(name).name == name
            and (root / name).is_file()
            and not (root / name).is_symlink()
            and sha((root / name).read_bytes()) == sig,
            "产物指纹不符",
        )
    src = json.loads((root / "sources.json").read_text(encoding="utf8"))
    key = digest(
        [meta["mode"], meta["as_of"], src["sdk"], [(c["request"], c["sha256"]) for c in src["calls"]]]
    )
    require(key == src["input_sha256"] == meta["input_sha256"], "来源摘要不符")
    read = lambda name: pd.read_csv(
        root / (name + ".csv"),
        dtype={
            "signal": str,
            "entry": str,
            "date": str,
            "filed": str,
            "prior_filed": str,
            "metric_date": str,
            "prior_or_same": str,
            "next_open": str,
            "exit": str,
            "planned_exit": str,
            "observation": str,
            "period_close": str,
            "prior_date": str,
            "horizon": str,
            "period": str,
            "warning": str,
            "warning_open": str,
            "exit_early": str,
        },
        keep_default_na=False,
    )
    parts = [read("baseline"), read("buy_pool"), read("risk_pool")]
    pools = pd.concat([f for f in parts if not f.empty] or parts[:1], ignore_index=True)
    timing = read("timing")
    trace = read("contributions")
    require(
        (timing.prior_or_same <= timing.signal).all() and (timing.next_open > timing.signal).all(),
        "信号未映射到下一交易日",
    )
    if len(pools):
        require(
            (pools.signal <= meta["as_of"]).all()
            and not pools.duplicated(["quarter", "stock", "kind"]).any(),
            "池内日期或唯一性异常",
        )
        require(
            pools.entry.eq(pools.signal.map(timing.set_index("signal").next_open)).all(), "首日不一致"
        )
        require(
            (trace.prior_filed < trace.metric_date).all()
            and (trace.metric_date < trace.filed).all()
            and (trace.filed <= trace.signal).all(),
            "信息时序异常",
        )
        group = ["quarter", "stock", "kind", "signal"]
        counted = trace.groupby(group).fund.nunique()
        expected = pools[pools.in_ten].set_index(group).votes
        require(expected.eq(counted.reindex(expected.index)).all(), "组合票数不符")
        require(trace[trace.kind.eq("P")].elite.eq(True).all(), "有非绩优票")
    if cache:
        # Independent next-trading-day check from raw calendar blocks, not from the exported events.
        cal = []
        for call in src["calls"]:
            if call["fn"] != "get_trade_cal":
                continue
            name = call["sha256"]
            require(len(name) == 64 and set(name) <= set("0123456789abcdef"), "缓存指纹格式不合法")
            path = Path(cache) / "cn-v1" / (name + ".csv.gz")
            require(sha(path.read_bytes()) == name, "交易日历损坏")
            cal += pd.read_csv(path, dtype=str).nature_date.tolist()
        cal = sorted(cal) + [meta["next_open"]]
        require(
            all(cal[bisect_right(cal, d)] == e for d, e in zip(pools.signal, pools.entry)),
            "首个交易日复算不符",
        )
    for name in ["buy_pool", "risk_pool"]:
        group = read(name)
        if group.empty:
            continue
        require(
            (
                (group.prior_date < group.observation)
                & (group.period_close <= group.observation)
                & (group.observation <= group.signal)
                & (group.signal < group.entry)
            ).all(),
            "股价观察日越界",
        )
        require(
            np.allclose(group.previous_holders / group.prior_funds, group.breadth, atol=1e-10, rtol=0)
            and (group.high_breadth == (group.previous_holders * 100 >= group.prior_funds)).all(),
            "覆盖率错误",
        )
        require((group.past250.eq("") == group.runup.eq("unknown")).all(), "缺历史涨幅处理不符")
        if cache:
            loc = {d: i for i, d in enumerate(cal)}
            require(
                all(
                    loc[r.observation] - loc[r.prior_date] == 250
                    and loc[r.entry] == loc[r.observation] + 1
                    for r in group.itertuples()
                ),
                "回看期或开盘不符",
            )
    if "decisions.csv" in meta["products"]:
        paths = read("decision_nav")
        for row in read("decisions").itertuples():
            vector = np.r_[1.0, paths[row.scenario].to_numpy()]
            require(
                abs(vector[-1] - 1 - row.net) < 1e-9
                and abs((vector / np.maximum.accumulate(vector) - 1).min() - row.mdd) < 1e-9,
                "扩展组合净值不符",
            )
        early = read("exit_pairs")
        changed = early[early.changed]
        require(
            (
                (changed.entry <= changed.warning)
                & (changed.warning < changed.warning_open)
                & (changed.warning_open <= changed.exit_early)
            ).all(),
            "预警提前使用",
        )
        for r in read("delay_compare").itertuples():
            require(abs(r.delayed - r.original - r.net) < 1e-9, "延迟差值不符")
        for h in ("10", "20", "60", "250", "next_year", "wait_5", "wait_10"):
            if "research_" + h + ".csv" not in meta["products"]:
                continue
            events = read("research_" + h)
            require(
                ((events.signal < events.entry) & (events.entry < events.planned_exit)).all(),
                "扩展窗口时序不符",
            )
            if h == "next_year":
                require(
                    not events.duplicated(["period", "stock"]).any()
                    and (
                        events.entry.str[:4].astype(int) == events.signal.str[:4].astype(int) + 1
                    ).all(),
                    "次年去重或年份错误",
                )
            elif cache:
                require(
                    all(
                        loc[x.planned_exit] - loc[x.entry]
                        == int(x.horizon) - (x.delay if x.rule == "same_exit" else 0)
                        and loc[x.entry] == loc[x.observation] + 1 + x.delay
                        for x in events.itertuples()
                    ),
                    "延迟或持有期不符",
                )
            require(events[events.status.eq("unresolved")].net.eq("").all(), "未决收益不应填零")
    closed = 0
    paths = 0
    if "orders.csv" in meta["products"]:
        ledger = read("orders")
        w = read("windows")
        paths = len(w)
        nav = read("nav")
        if "nav_checked.csv" in meta["products"]:
            nav = pd.concat([nav, read("nav_checked")])
        for _, g in ledger[ledger.status.eq("closed")].groupby("cost"):
            k = 2 if g.cost.iloc[0] == "double" else 1
            calc = (
                g.exit_px.astype(float) * (1 - 0.0015 * k) / (g.entry_px.astype(float) * (1 + 0.001 * k))
                - 1
            )
            require(np.allclose(calc, g.net.astype(float), atol=1e-9, rtol=0), "扣费收益复算不符")
            require((g.entry < g.exit).all() and (g.planned_exit <= g.exit).all(), "提前卖出")
            require(
                np.allclose(
                    g.qty.astype(float) * g.entry_px.astype(float) * (1 + 0.001 * k),
                    g.cash_before,
                    atol=1e-9,
                    rtol=0,
                ),
                "买入资金不符",
            )
            if cache:
                require(
                    all(
                        cal.index(x.exit) - cal.index(x.entry) == x.window + x.blocked_exit_days
                        for x in g.itertuples()
                    ),
                    "持有天数不符",
                )
            closed += len(g)
        labels = ["segment", "window", "book", "cost"]
        lookup = w.set_index(labels)
        for label, z in nav.groupby(labels):
            row = lookup.loc[label]
            require(
                z.date.is_monotonic_increasing
                and z.date.is_unique
                and z.positions.between(0, 20).all()
                and z.cash.ge(0).all(),
                "账户异常",
            )
            for field, suffix in [("net", ""), ("csi300", "300"), ("csi500", "500")]:
                path = pd.Series([1.0, *z[field]])
                dd = (path / path.cummax() - 1).min()
                require(
                    abs(dd - row["mdd" + suffix]) < 1e-9 and abs(path.iloc[-1] - 1 - row[field]) < 1e-9,
                    "净值或最大回撤复算不符",
                )
    if cache:
        with tempfile.TemporaryDirectory() as folder:
            produce(Source(cache, src), meta["mode"], meta["as_of"], Path(folder))
            other = json.loads((Path(folder) / "meta.json").read_text())
            require(other["products"] == meta["products"], "同一快照复算结果不同")
    return dict(
        consistent=True,
        mode=meta["mode"],
        as_of=meta["as_of"],
        input_sha256=key,
        events=len(pools),
        votes=len(trace),
        closed_ledger_rows=closed,
        paths=paths,
        verified_products=len(meta["products"]),
        private_replay=bool(cache),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--cache")
    args = parser.parse_args()
    print(json.dumps(audit(args.out, args.cache), ensure_ascii=False))
