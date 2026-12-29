"""Offline, self-contained workbench report. No remote fonts, scripts or data."""

from html import escape
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from signals import LABELS


def day(d):
    return f"{d[:4]}-{d[4:6]}-{d[6:]}" if isinstance(d, str) and len(d) == 8 else "—"


def pct(x):
    return f"{x:+.2%}" if pd.notna(x) else "—"


def points(x):
    return f"{x*100:+.2f}" if pd.notna(x) else "—"


def plain(table):
    return json.loads(table.to_json(orient="records", force_ascii=False, double_precision=12))


def text(v):
    return escape(str(v)) if pd.notna(v) and str(v) else "—"


def grid(headings, rows, style=""):
    if not rows:
        return '<p class="quiet">截至当日，尚无符合条件的记录。</p>'
    head = "".join(f'<th scope="col">{text(h)}</th>' for h in headings)
    body = "".join(
        "<tr>" + "".join(f"<td>{text(value)}</td>" for value in row) + "</tr>" for row in rows
    )
    return f'<div class="scroll {style}" tabindex="0"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def pool_grid(df, k):
    rows = []
    for r in df.itertuples():
        num = f"{r.votes} / {r.previous_holders}" if k == "R" else f"{r.votes} / {r.new}"
        rows.append(
            [
                r.rank,
                r.name,
                r.stock,
                num,
                day(r.signal)[5:],
                day(r.entry)[5:],
                "冲突留现金" if r.veto else r.action,
            ]
        )
    return grid(
        ["序", "股票", "代码", "减仓 / 上季" if k == "R" else "绩优 / 全部", "触发", "开盘", "当前状态"],
        rows,
        "pool",
    )


def plot(nav, h):
    sub = nav[(nav.segment == "oos") & (nav.window == h) & (nav.cost == "base")]
    a = sub[sub.book == "A"]
    if a.empty:
        return ""
    series = [
        ("绩优避雷后", a.net, "#006a60"),
        ("普通新进", sub[sub.book == "B"].net, "#aa5a25"),
        ("同步沪深300", a.csi300, "#4c6ebb"),
        ("同步中证500", a.csi500, "#815991"),
    ]
    lo = math.floor(min(1, min(y.min() for _, y, _ in series)) * 10) / 10
    hi = max(lo + 0.2, math.ceil(max(1, max(y.max() for _, y, _ in series)) * 10) / 10)
    X = lambda i: 58 + 834 * i / len(a)
    Y = lambda val: 25 + 205 * (hi - val) / (hi - lo)
    lines = []
    for v in np.linspace(lo, hi, 5):
        y = Y(v)
        lines.append(
            f'<path d="M58 {y} H892" stroke="#dce4e1"/><text x="47" y="{y+5}" text-anchor="end">{v:.2f}</text>'
        )
    ticks = np.linspace(0, len(a) - 1, min(6, len(a)), dtype=int)
    for i in ticks:
        anchor = "start" if i == 0 else "end" if i == ticks[-1] else "middle"
        lines.append(
            f'<text x="{X(i+1)}" y="258" text-anchor="{anchor}">{day(a.date.iloc[i])[:7]}</text>'
        )
    lines.append(f'<path d="M58 {Y(1)} H892" stroke="#83908c" stroke-dasharray="5 4"/>')
    for label, values, color in reversed(series):
        pts = " ".join(f"{X(i):.1f},{Y(v):.1f}" for i, v in enumerate([1, *values]))
        width = 3.2 if label == "绩优避雷后" else 1.9
        lines.append(
            f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="{width}" stroke-linejoin="round"><title>{label}</title></polyline>'
        )
        lines.append(f'<circle cx="892" cy="{Y(values.iloc[-1])}" r="3.5" fill="{color}"/>')
    legend = "".join(
        f'<span><i style="background:{color}"></i>{label} <b>{values.iloc[-1]:.3f}</b></span>'
        for label, values, color in series
    )
    return f'<div class="legend">{legend}</div><div class="scroll" tabindex="0"><svg viewBox="0 0 912 275" role="img" aria-label="{h} 日组合及同步指数单位净值">{"".join(lines)}</svg></div>'


def results(t, decision):
    if "windows" not in t or not decision["windows"]:
        return "", []
    w = t["windows"]
    oos = w[w.segment == "oos"]
    a = oos[(oos.cost == "base") & (oos.book == "A")].sort_values("window")
    base = oos[(oos.cost == "base") & (oos.book == "B")].set_index("window")
    main = a[a.window == 20].iloc[0]
    chosen = decision["best_descriptive"]
    first = f"以两项超额中较低的一项排名，{chosen} 日排第一。" if chosen else "尚未走完十个共同报告季。"
    if chosen and max(x["min_excess"] for x in decision["windows"]) <= 0:
        first += "三个窗口都没有同时跑赢两条基准。"
    notes = [
        f'{decision["verdict"]}。{first}',
        f'20 日主组合净收益 {pct(main.net)}，相对普通新进 {points(main.net-base.loc[20,"net"])} 个百分点。'
        f"进入模拟的 {int(main.signals)} 笔中，成交 {int(main.filled)} 笔，避雷拦截 {int(main.veto)} 笔。",
    ]
    items = [
        [
            str(r.window) + " 日",
            pct(r.net),
            points(r.excess300),
            points(r.excess500),
            points(r.net - base.loc[r.window, "net"]),
            pct(r.mdd),
            pct(r.mdd300),
            pct(r.mdd500),
        ]
        for r in a.itertuples()
    ]
    items2 = [
        [
            d["window"],
            points(d["quality_delta"]),
            d["veto_count"],
            points(d["veto_delta"]),
            points(d["risk_cash_delta"]),
            f'{d["missed"]} / {d["resolved"]}',
        ]
        for d in decision["windows"]
    ]
    s = f"""<section id="test"><div class="caption">02 &nbsp; / &nbsp; 时间留出 · {int(main.quarters)} 个共同报告季</div>
    <h2>{text(decision["verdict"])}</h2><p>{first} {notes[1]}</p>
    {grid(['持有','扣费收益','超额 300','超额 500','相对普通','组合回撤','300 回撤','500 回撤'],items,'windows')}
    <p class="quiet">超额与净差单位为百分点。回撤为收盘最大回撤。两条价格指数跟随每一笔实际买卖，闲置资金同为现金。净值从 1 开始，期间为 {day(main.start)} 至 {day(main.through)}。</p>"""
    for h in [20, 10, 60]:
        attr = "open" if h == 20 else ""
        label = " · 主检验" if h == 20 else " · 探索"
        s += f'<details {attr}><summary>{h} 日净值{label}</summary>{plot(t["nav"],h)}</details>'
    s += f"""</section><section><div class="caption">03 &nbsp; / &nbsp; 交易决策</div>
    <h2>绩优筛选和减仓预警分别改变了什么？</h2>
    {grid(['天数','绩优 − 普通','拦截笔数','避雷增量','现金 − 跟买减仓股','错过上涨 / 成交'],items2)}
    <p>减仓池单独模拟跟买，留现金减去跟买收益为正才代表避开损失。错过上涨按扣费后盈利笔数计。遇到后续披露，不改写早已发出的交易。</p>"""
    if main.veto == 0:
        s += (
            '<p class="note">最先入选的名额没有触发冲突，主组合无法检验避雷过滤的增量。下表把样本扩大到整季所有事件。</p>'
            if "event_check" in t
            else "<p>主组合未触发冲突，无法检验过滤增量。</p>"
        )
    if "event_check" in t:
        rows = []
        for h, g in t["event_check"].groupby("window"):
            frame = g.set_index("pool")
            p, r, v, c = [frame.loc[k] for k in ["P", "R", "conflict", "P_cash"]]
            rows.append(
                [
                    h,
                    int(p.events),
                    pct(p.net),
                    int(r.events),
                    pct(r.net),
                    int(v.events),
                    pct(v.net),
                    points(c.net - p.net),
                ]
            )
        s += f"""<h3>全池事件补充观察</h3>
        {grid(['天数','新进数','新进均值','预警数','预警均值','冲突数','冲突均值','跳过冲突增量'],rows)}
        <p class="quiet">每季事件等权后各季等权，均值已扣费，未成交留现金，未决单另列。增量单位为百分点。冲突只看新进触发当日已知的预警。这是事件统计，不可按事后总数分配资金。</p>"""
    ci = t["intervals"]
    names = {
        "A-B": "主组合减普通新进",
        "A-300": "主组合减沪深300",
        "A-500": "主组合减中证500",
        "cash-R": "现金减跟买减仓股",
    }
    rows = [
        [names[r.pair], f"{r.positive} / {r.quarters}", points(r.mean), points(r.lower), points(r.upper)]
        for r in ci[ci.window.eq(20)].itertuples()
        if r.pair in names
    ]
    s += f"""<details open><summary>20 日每季配对净差 · 百分点</summary>
    {grid(['同季比较','正差季度','均值','95% 下界','95% 上界'],rows)}
    <p class="quiet">每季十个名额，按季重采样一万次。这里只描述小样本稳定性，与上面的累计复利净差口径不同。</p></details>"""
    variants = w[(w.window == 20) & (w.segment.isin(["oos", "status_checked"]))]
    rows = []
    for segment, cost, title in [
        ("oos", "base", "主口径"),
        ("oos", "double", "双倍成本"),
        ("status_checked", "base", "普通日线补状态"),
    ]:
        for r in variants[
            (variants.segment == segment)
            & (variants.cost == cost)
            & (variants.book.isin(["A", "B", "R"]))
        ].itertuples():
            rows.append(
                [
                    title,
                    LABELS[r.book],
                    f"{r.filled} / {r.signals}",
                    pct(r.net),
                    pct(r.mdd),
                    points(r.excess300),
                    points(r.excess500),
                ]
            )
            if segment == "status_checked" and r.book == "A":
                notes.append(
                    f"用普通日线核对缺失交易状态后，20 日净收益 {pct(r.net)}，这项事后核查单列。"
                )
    s += f"""<details open><summary>20 日成本与交易状态复核</summary>
    {grid(['处理','组合','成交 / 信号','净收益','最大回撤','超额 300','超额 500'],rows)}
    <p class="quiet">主口径对状态未知的买单留现金。核查只从国内普通日线补缺失状态，价格仍用前复权。全程持有沪深300与中证500的价格收益为 {pct(main.hold300)}、{pct(main.hold500)}，回撤为 {pct(main.hold_mdd300)}、{pct(main.hold_mdd500)}。</p></details></section>"""
    return s, notes


def render(header, t, decision, dest):
    q = header["quarter"]
    coverage = t["coverage"]
    c = coverage.iloc[-1]
    p = t["buy_pool"][t["buy_pool"].quarter.eq(q)]
    r = t["risk_pool"][t["risk_pool"].quarter.eq(q)]
    upcoming = t["next_open"]
    candidates = upcoming[upcoming.action.eq("开盘候选")]
    alarms = upcoming[upcoming.kind.eq("R")]
    watch = upcoming[upcoming.action.eq("仅观察")]
    excluded = upcoming[upcoming.action.eq("冲突留现金")]
    title = "公募季报交易跟踪"
    desc = f"{len(candidates)} 只开盘候选，{len(alarms)} 只新增预警"
    if upcoming.empty:
        desc = "下一开盘无新增信号"
    if not c.current_matched:
        desc = "尚无可配对季报，等待披露"
    status = f"可配对 {c.current_matched:,} 个组合，上季去重后 {c.prior_unique:,} 个，业绩可评 {c.scored:,} 个，绩优 {c.elite_funds:,} 个。"
    today = f'截至 {day(header["as_of"])}，下一开盘 {day(header["next_open"])}。'
    first = f"{q} · {desc}"
    hint = f"本次新增另有 {len(watch)} 只仅观察、{len(excluded)} 只冲突留现金。"
    if upcoming.empty:
        hint = (
            "仅供复盘，已过首次开盘的标的不追买。"
            if len(p) + len(r)
            else "暂无可用信号，不能将缺报解读为减仓。"
        )
    from reading import analysis, context

    panel, explore_notes, research = analysis(t)
    states, state_notes = context(p, r, upcoming)
    check, notes = results(t, decision)
    if header["mode"] == "verify" and not decision["windows"]:
        notes = [decision["verdict"] + "。本次没有完整的样本外比较。"]
    if header["mode"] == "daily":
        decision = {**decision, "verdict": "单季跟踪，不作样本外判定"}
    current = []
    if "windows" in t:
        for row in t["windows"].query('segment == "tracking" and book == "A"').itertuples():
            if row.quarters == 1 and q in t["quarterly"].query('segment == "tracking"').quarter.values:
                current.append(
                    [
                        row.window,
                        row.signals,
                        row.filled,
                        row.closed,
                        row.open,
                        row.pending,
                        pct(row.net) if row.filled else "—",
                        "盯市中" if row.open else "待开盘" if row.pending else "已结算",
                    ]
                )
    extra = ""
    if current:
        extra = (
            "<details><summary>本季独立试算 · 未到期仅盯市</summary>"
            + grid(["天数", "名额", "已买", "已结", "未平", "待开", "账户收益", "进度"], current)
            + "</details>"
        )
    more = ""
    if len(coverage) > 1:
        hist = [
            [x.quarter, x.prior_unique, x.scored, x.current_matched, x.B, x.P, x.R, x.blocked_P]
            for x in coverage.itertuples()
        ]
        more = (
            "<details><summary>每季数据覆盖与触发数量</summary>"
            + grid(
                ["报告季", "上季去重", "可评分", "本季配对", "普通", "绩优", "预警", "前十冲突"], hist
            )
            + "</details>"
        )
    follow = upcoming[upcoming.action.ne("仅观察")]
    listed = [
        [x.name, x.stock, day(x.signal)[5:], x.votes, x.action] for x in follow.head(16).itertuples()
    ]
    now_table = (
        (
            "<h3>下一开盘优先复核</h3>"
            + grid(["股票", "代码", "触发", "票数", "动作"], listed, "upcoming")
            + '<p class="quiet">最多展示 16 项，完整新增见 next_open.csv。候选仅供模拟，复核不等于卖出。</p>'
        )
        if listed
        else ""
    )
    last_note = (
        "本期仅跟踪清单和单季试算，使用验证模式查历史结论。"
        if header["mode"] == "daily"
        else decision["verdict"]
    )
    if header["mode"] == "verify" and decision["windows"]:
        main = next(w for w in decision["windows"] if w["window"] == 20)
        last_note += f'。20 日净收益 {pct(main["net"])}，较普通新进 {points(main["vs_base"])} 个百分点。'
    message = dict(
        **header,
        headline=first,
        action=hint,
        paired=int(c.current_matched),
        eligible=int(c.prior_unique),
        buy_pool=len(p),
        risk_pool=len(r),
        new_candidates=len(candidates),
        new_risks=len(alarms),
        watch=len(watch),
        cash_veto=len(excluded),
        priority=plain(follow),
        evaluation=decision,
        notes=notes + state_notes,
        research=research,
        exploration_notes=explore_notes,
    )
    (dest / "report.json").write_text(
        json.dumps(message, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf8"
    )
    md = [
        f"# {title} · {q}",
        today,
        desc + "。" + hint,
        status,
        f"本季累计绩优新进 {len(p)} 只，减仓预警 {len(r)} 只。已过首次开盘的标的不追买。",
        *state_notes,
        *notes,
    ]
    if decision["windows"]:
        md += [
            "## 成熟样本外组合",
            "| 天数 | 扣费收益 | 相对沪深300（百分点） | 相对中证500（百分点） | 相对普通（百分点） | 最大回撤 |\n|---:|---:|---:|---:|---:|---:|\n"
            + "\n".join(
                f'| {v["window"]} | {pct(v["net"])} | {points(v["excess300"])} | {points(v["excess500"])} | {points(v["vs_base"])} | {pct(v["mdd"])} |'
                for v in decision["windows"]
            ),
        ]
        md += ["20 日为主检验，其余只作探索。净差为累计收益相减。减仓股买入为反事实，不代表做空。"]
    if explore_notes:
        md += [
            "## 披露前涨幅、上季覆盖与跟买时机 · 事后探索",
            *explore_notes,
            "全池按季内等权再按季等权，账户按名额复投。翻倍指触发前 250 个交易日收盘涨幅至少 100%，高覆盖指上季至少 1% 的代表组合重仓。次年只有完整观察到的自然年。研究不改变原规则。",
        ]
    for name, group in [("绩优新进", p), ("拥挤减仓", r)]:
        md += ["## " + name + " · 最早触发的十只"]
        if group.empty:
            md += ["无记录。"]
        else:
            md += [
                "| 股票 | 触发日 | 首次开盘 | 组合票数 | 处理 |\n|---|---|---|---:|---|\n"
                + "\n".join(
                    f"| {text(x.name)} {x.stock} | {day(x.signal)} | {day(x.entry)} | {x.votes} | {x.action} |"
                    for x in group.head(10).itertuples()
                )
            ]
    md += [
        "下一开盘完整清单见 next_open.csv。新进仅指进入前十，减仓只认同股数量与权重双降。每季每池取最早十个名额，买 10 bp、卖 15 bp。仅供研究，不构成投资建议。"
    ]
    (dest / "report.md").write_text("\n\n".join(md) + "\n", encoding="utf8")
    css = Path(__file__).with_name("report.css").read_text(encoding="utf8")
    mode = "冻结检验" if header["mode"] == "verify" else "单季跟踪"
    links = '<nav><a href="#pools">季度清单</a>'
    if states:
        links += '<a href="#state">披露时涨幅</a>'
    if check:
        links += '<a href="#test">冻结检验</a>'
    if panel:
        links += '<a href="#study">拥挤与跟买</a><a href="#decisions">账户对照</a>'
    links += "</nav>"
    doc = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <link rel="icon" href="data:,"><title>{title} · {q}</title><style>{css}</style></head><body>
    <main><header><strong><span class="mark">季</span>{title}</strong><span>{mode} &nbsp; / &nbsp; {day(header["as_of"])}</span></header>
    <div class="hero"><div><div class="over">{q} &nbsp; · &nbsp; {day(header["next_open"])} 开盘</div>
    <h1>{desc}</h1><p>{hint}</p></div><div class="stat"><div><b>{len(p)}</b>绩优新进</div><div><b>{len(r)}</b>减仓预警</div></div></div>
    <div class="strap"><b>研究判断</b><span>{last_note}</span></div>
    {links}<section id="pools"><div class="caption">01 &nbsp; / &nbsp; 逐日披露 · {q} 累计</div>
    <h2>哪些股票进入跟踪范围？</h2><p>{status} 业绩截面 {day(c.metric_date)}，最后配对披露日 {day(c.last_filed)}。</p>
    {now_table}<div class="split"><div><h3><em></em>绩优新进 <small>最早触发的十只</small></h3>{pool_grid(p.head(10),'P')}
    <p class="quiet">至少两只绩优组合新进前十，单只基金权重不低于 3%。此前可能已小额持有。</p></div>
    <div><h3><em class="rust"></em>拥挤减仓 <small>最早触发的十只</small></h3>{pool_grid(r.head(10),'R')}
    <p class="quiet">上季至少十只持有。股数降两成且权重降 0.5 个百分点的组合至少三只，且占上季持有数一成以上。</p></div></div>
    {states}{extra}{more}</section>{check}{panel}
    <section><div class="caption">使用边界</div>
    <h3>只跟踪披露后可见的变化</h3>
    <p>日期按北京时间。每季每池只模拟最早十个名额，每个子账户初始 5%，奇偶季度各用一组。首次开盘遇涨停或状态不明放弃买入，卖出受阻顺延。买卖分别计 10、15 bp，未模拟最小佣金、整手或冲击容量。</p>
    <p>仅覆盖季后首月披露、上季达到权益配置门槛且连续两季有完整十只股票的场外基金。重合持仓去重是近似。未进前十不代表清仓。基金赎回、分拆和股价波动都可能影响判断。历史数据可能修订，无法核实当年每条入库时刻。</p>
    <p class="quiet">在工作台查看 buy_pool.csv、risk_pool.csv 与 next_open.csv。逐笔执行见 orders.csv，时间顺序见 contributions.csv。结果仅供研究，历史回放不构成交易指令。</p></section>
    <footer>PandaData 国内模块 &nbsp; / &nbsp; TS202612070DFBE2 &nbsp; / &nbsp; v{header["version"]} &nbsp; / &nbsp; 输入 {header["input_sha256"][:16]}</footer>
    </main></body></html>"""
    (dest / "report.html").write_text(doc, encoding="utf8")
