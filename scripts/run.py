#!/usr/bin/env python3
"""QuantStudio Skill entry. Credentials and source data stay in the private workspace."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import uuid

import pandas as pd
from inputs import batches, fetch_market, stock_audit, snapshot, FROZEN, status_check
from ledger import evaluate, WINDOWS
from panda_cn import Source, QualityError, require, sha, datestr, stamp

BASE = Path(__file__).resolve().parents[1]
VERSION = "1.1.0"


def save_json(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf8"
    )


def esc_cell(v):
    if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + v
    return v


def write_csv(path, table):
    table = table.copy()
    for col in table.select_dtypes(include="object"):
        table[col] = table[col].map(esc_cell)
    table.to_csv(path, index=False, encoding="utf-8-sig", float_format="%.12g", lineterminator="\n")


def action(r, next_day):
    if r.entry != next_day:
        return "已过期"
    if r.kind == "R":
        return "复核存量持仓"
    if not r.in_ten:
        return "仅观察"
    return "冲突留现金" if r.veto else "开盘候选"


def prepare_lists(events, contributions, days, nxt):
    index = {d: i for i, d in enumerate(days + [nxt])}
    dates = days + [nxt]
    pools = events[events.kind.isin(["P", "R"])].copy()
    pools["action"] = [action(r, nxt) for r in pools.itertuples()]
    for h in WINDOWS:
        pools[f"planned_{h}"] = pools.entry.map(
            lambda day: dates[index[day] + h] if index[day] + h < len(dates) else ""
        )
    top = events[events.in_ten][["quarter", "stock", "kind", "rank"]]
    trace = contributions.merge(top, on=["quarter", "stock", "kind"], validate="many_to_one")
    trace = trace.sort_values(["quarter", "kind", "rank", "filed", "fund"])
    return dict(
        buy_pool=pools[pools.kind == "P"],
        risk_pool=pools[pools.kind == "R"],
        baseline=events[events.kind == "B"],
        next_open=pools[pools.entry == nxt],
        contributions=trace,
    )


def produce(src, mode, end, dest):
    from report import render

    days, nxt, events, trace, coverage = batches(src, mode, end)
    tables = prepare_lists(events, trace, days, nxt)
    tables["coverage"] = coverage
    from disclosure import tag, Study, early_exit, scenarios

    labels = tag(src, events, coverage, days)
    for k in ["buy_pool", "risk_pool", "next_open"]:
        tables[k] = tables[k].merge(labels, how="left", on=["quarter", "kind", "stock"], validate="1:1")
    schedule = days + [nxt]
    tables["timing"] = pd.DataFrame(
        [
            dict(
                signal=d,
                prior_or_same=schedule[schedule.index(g.entry.iloc[0]) - 1],
                next_open=g.entry.iloc[0],
                triggered=len(g),
            )
            for d, g in events.groupby("signal")
        ],
        columns=["signal", "prior_or_same", "next_open", "triggered"],
    )

    prices, idx = fetch_market(src, events, days, end)
    computed, decision = evaluate(events, prices, idx, days, coverage.quarter.tolist(), end, mode)
    tables.update(computed)
    tables["change_audit"] = stock_audit(src, trace)
    extra = {}
    if mode == "verify":
        from supplement import observe

        study = Study(src, tables["buy_pool"], days, end, idx)
        tables.update(observe(src, events, days, end, idx, study))
        if "event_detail" in tables:
            tables.update(study.export(tables["event_detail"]))
        tables.update(early_exit(events, prices, idx, tables))
        if "exit_summary" in tables:
            tables.update(scenarios(prices, idx, tables))
        checked, extra = status_check(src, prices)
        if extra["recovered"]:
            other, alt = evaluate(events, checked, idx, days, coverage.quarter.tolist(), end, mode)
            decision["checked_verdict"] = alt["verdict"]
            for name in ["windows", "orders", "quarterly", "nav"]:
                if name not in other:
                    continue
                more = other[name][other[name].segment == "oos"].copy()
                more["segment"] = "status_checked"
                tables[name] = pd.concat([tables[name], more], ignore_index=True)
            if "intervals" in other:
                tables["checked_intervals"] = other["intervals"]
    sources = snapshot(src, mode, end)
    freeze = sha((BASE / "references/freeze.md").read_bytes())
    header = dict(
        task="TS202612070DFBE2",
        version=VERSION,
        mode=mode,
        as_of=end,
        last_trade=days[-1],
        next_open=nxt,
        quarter=coverage.quarter.iloc[-1],
        input_sha256=sources["input_sha256"],
        freeze_sha256=freeze,
        extension_sha256=sha((BASE / "references/extension.md").read_bytes()),
        decision_sha256=sha((BASE / "references/decision.md").read_bytes()),
        oos_ceiling=FROZEN,
        status_check=extra,
    )
    save_json(dest / "sources.json", sources)
    for name, df in tables.items():
        if name == "research_events":
            # Keep each result within the QuantStudio preview budget.
            for h, block in df[df.delay.eq(0)].groupby("horizon"):
                write_csv(dest / f"research_{h}.csv", block)
            for lag, block in df[df.delay.gt(0)].groupby("delay"):
                write_csv(dest / f"research_wait_{lag}.csv", block)
            continue
        if name == "nav":
            checked = df.segment.eq("status_checked")
            if checked.any():
                write_csv(dest / "nav_checked.csv", df[checked])
                df = df[~checked]
        write_csv(dest / (name + ".csv"), df)
    render(header, tables, decision, dest)
    products = {
        p.name: sha(p.read_bytes())
        for p in sorted(dest.iterdir())
        if p.name not in ("sources.json", "meta.json")
    }
    save_json(
        dest / "meta.json",
        dict(
            **header,
            created=stamp(),
            replay=src.replay is not None,
            products=products,
            sources_sha256=sha((dest / "sources.json").read_bytes()),
        ),
    )
    return sources["input_sha256"]


def run(args):
    os.umask(0o077)
    replay = None
    if args.replay:
        replay = json.loads(Path(args.replay).read_text(encoding="utf8"))
        require(
            args.expected_sha and args.expected_sha == replay["input_sha256"],
            "离线模式请提供原始输入 SHA-256",
        )
        require(not args.mode or args.mode == replay["mode"], "回放模式不符")
        require(not args.as_of or datestr(args.as_of) == replay["as_of"], "回放日期不符")
        end = datestr(replay["as_of"])
        mode = replay["mode"]
    else:
        require(not args.expected_sha, "--expected-sha 须配合 --replay")
        end = datestr(args.as_of)
        mode = args.mode or "daily"
    require(mode in ("verify", "daily"), "未知模式")
    cwd = Path.cwd().resolve()
    base = BASE.parent / "fund-work" if cwd.is_relative_to(BASE) else cwd
    cache = (base / Path(args.cache).expanduser()).resolve()
    out = (base / Path(args.out).expanduser()).resolve()
    require(
        not cache.is_relative_to(BASE) and not out.is_relative_to(BASE),
        "缓存和结果请放在 Skill 源码目录以外的可写工作区",
    )
    require(not out.is_relative_to(cache) and not cache.is_relative_to(out), "缓存和结果请用分开的目录")
    if out.exists() and any(out.iterdir()):
        out = out / (mode + "-" + end + "-" + uuid.uuid4().hex[:8])
    out.parent.mkdir(exist_ok=True, parents=True)
    src = Source(cache, replay)
    with tempfile.TemporaryDirectory(prefix=".fund-", dir=out.parent) as work:
        tmp = Path(work)
        key = produce(src, mode, end, tmp)
        out.mkdir(exist_ok=True)
        require(not any(out.iterdir()), "输出目录已被使用")
        for p in sorted(tmp.iterdir(), key=lambda f: f.name == "meta.json"):
            p.rename(out / p.name)
    print(json.dumps(dict(status="ok", out=str(out), as_of=end, input_sha256=key), ensure_ascii=False))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="公募季报新进与减仓跟踪")
    p.add_argument("--mode", choices=["daily", "verify"])
    p.add_argument("--as-of")
    p.add_argument("--cache", default="fund_cache")
    p.add_argument("--out", default="fund_out")
    p.add_argument("--replay", help="原始 sources.json")
    p.add_argument("--expected-sha", help="原始 input_sha256")
    try:
        run(p.parse_args())
    except QualityError as exc:
        sys.exit("停止：" + str(exc))
    except (OSError, KeyError, ValueError, ImportError) as exc:
        sys.exit("停止：" + type(exc).__name__ + "，请核对运行环境、目录权限、字段和数据快照。")
