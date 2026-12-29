"""工作台的扩展阅读区。只用本次输出中的值，禁止用旧结论填补缺数。"""

import pandas as pd
from disclosure import STATES, HORIZONS

SCENARIOS = {
    "original": "原规则",
    "skip_high": "跳过高覆盖",
    "skip_double": "跳过已翻倍",
    "skip_both": "同时满足才跳过",
    "wait_5": "等 5 日再买",
    "wait_10": "等 10 日再买",
}


def context(p, r, upcoming):
    from report import grid, pct, day

    if "state" not in p or (p.empty and r.empty):
        return "", []
    groups = pd.concat([p, r], ignore_index=True)
    n = int(p.runup.eq("double").sum())
    high = int(p.high_breadth.eq(True).sum())
    both = int(p.state.eq("double_high").sum())
    missing = int(p.runup.eq("unknown").sum())
    note = f"本季绩优新进中，触发前 250 日已翻倍 {n} 只，公募覆盖高 {high} 只，两者同时出现 {both} 只。涨幅缺数 {missing} 只。"

    def table(g):
        rows = [
            [
                x.name,
                x.stock,
                "新进" if x.kind == "P" else "预警",
                day(x.observation),
                pct(x.since_period),
                pct(x.past250),
                f"{x.breadth:.2%}",
                STATES[x.state],
            ]
            for x in g.itertuples()
        ]
        return grid(
            ["股票", "代码", "池", "观察收盘", "季末以来", "过去 250 日", "上季覆盖", "状态"], rows
        )

    part = upcoming if len(upcoming) else p[p.in_ten]
    label = "下一开盘新增" if len(upcoming) else "本季最早十只新进 · 仅复盘"
    body = f"""<div id="state"><h3>披露时，股价已经走了多远？</h3><p>{note}</p>
    <p class="quiet">覆盖指上季持有该股的代表组合占全部合格代表的比例，达到 1% 记为高。按触发日或此前最近交易日收盘计算。季末以来涨幅和过去 250 个交易日涨幅都无法反推基金成本，标签不改变模拟名额。</p>"""
    if not part.empty:
        body += (
            f"<details open><summary>{label} · 最多展示 10 条</summary>{table(part.head(10))}</details>"
        )
    body += f"<details><summary>展开本季两池的 {len(groups):,} 条记录，可按股票名称或代码查找</summary>{table(groups)}</details></div>"
    return body, [note]


def analysis(t):
    from report import grid, pct, points, plain

    if "research_groups" not in t:
        return "", [], {}
    sums = t["research_groups"]
    spreads = t["research_spreads"]
    delay = t["delay_compare"]
    decisions = t["decisions"]
    cohort = t["research_periods"]
    snap = {
        k: plain(t[k])
        for k in ["research_groups", "research_spreads", "delay_compare", "exit_summary", "decisions"]
    }
    notes = []

    def contrast(h, group):
        g = spreads[(spreads.horizon == h) & (spreads.left == group)]
        return g.iloc[0] if len(g) else None

    base = sums[(sums.horizon == "20") & (sums.group == "all")].iloc[0]
    name = {"10": "10 日", "20": "20 日", "60": "60 日", "250": "250 日", "next_year": "次自然年"}
    label = {"double": "已翻倍 − 未翻倍", "high": "高覆盖 − 低覆盖"}
    htm = f"""<section id="study"><div class="caption">04 &nbsp; / &nbsp; 扩展研究 · 已看过主检验结果</div>
    <h2>上涨和机构扎堆，哪一种更值得警惕？</h2>
    <p>先看全部 {base.n:,} 次绩优新进。每只股票每个报告季只计首次信号，先在季内等权，再把报告季等权。以下数字用于解释信号，不能作为可投入资金的累计回报。</p>"""
    table = []
    for h in HORIZONS:
        for k, title in label.items():
            v = contrast(h, k)
            if v is None:
                continue
            band = "—" if pd.isna(v.loo_min500) else f"{points(v.loo_min500)} 至 {points(v.loo_max500)}"
            table.append(
                [
                    name[h],
                    title,
                    f"{v.n_left:,} / {v.n_right:,}",
                    points(v.net),
                    points(v.excess500),
                    f"{v.wins500} / {v.periods}",
                    band,
                ]
            )
    if table:
        htm += grid(
            ["观察期", "左组减右组", "两组事件数", "收益差", "超额差 500", "超额差为正", "每次去掉一期"],
            table,
        )
    htm += '<p class="quiet">单位为百分点。超额差 500 是两组各自扣除同期中证500后的差。只比两组都可观测的时期。最后一列是逐一去掉一期后均值的范围，不是置信区间。次自然年按披露年份去重。</p>'
    for k, h in [("high", "20"), ("double", "10"), ("double", "250"), ("double", "next_year")]:
        v = contrast(h, k)
        if v is None:
            continue
        unit = "年" if h == "next_year" else "季"
        message = f"{name[h]}，{label[k]}的中证500超额差为 {points(v.excess500)} 个百分点，左组在 {v.periods} {unit}中领先 {v.wins500} {unit}。"
        if h == "250":
            x = cohort[(cohort.horizon == h) & cohort.group.isin(["double", "other"])]
            z = x.pivot(index="period", columns="group", values="excess500").dropna()
            if len(z) > 1:
                dif = z.double - z.other
                outlier = (dif - dif.mean()).abs().idxmax()
                n = x[(x.period == outlier) & (x.group == "double")].n.iloc[0]
                message += f"影响最大的是 {outlier}，翻倍组仅 {n} 个事件，去掉这季后差值为 {points(dif.drop(outlier).mean())} 个百分点。"
        if h == "next_year":
            message += f"翻倍组仅 {v.n_left} 只，不能据此判断次年规律。"
        notes.append(message)
    htm += "".join(f'<p class="note">{n}</p>' for n in notes if n.startswith(("20 日", "250 日")))
    large = cohort[(cohort.horizon == "250") & cohort.group.isin(["double", "other"])]
    if len(large):
        gap = large.pivot(index="period", columns="group", values="excess500")
        counts = large.pivot(index="period", columns="group", values="n")
        if {"double", "other"} <= set(gap):
            delta = (gap.double - gap.other).dropna()
            bars = ""
            scale = max(0.01, delta.abs().max())
            for period, v in delta.items():
                w = 48 * abs(v) / scale
                style = f"width:{w:.2f}%;left:{50 if v>=0 else 50-w:.2f}%;background:{'#006a60' if v>=0 else '#ad592a'}"
                bars += f'<div class="bar"><span>{period}</span><small>{int(counts.loc[period,"double"])} 只</small><div><i style="{style}"></i></div><b>{points(v)}</b></div>'
            htm += (
                '<figure><h3>持有 250 日，翻倍组相对未翻倍组</h3><p class="quiet">各季中证500超额差 · 百分点。左侧列示当季翻倍股数量。横线越长，两组差异越大。</p>'
                + bars
                + "</figure>"
            )
    groups = {"double": "已翻倍", "other": "未翻倍", "high": "高覆盖", "low": "低覆盖", **STATES}
    rows = []
    missing = []
    for h in HORIZONS:
        z = sums[sums.horizon == h].set_index("group")
        if "all" not in z.index:
            continue
        a = z.loc["all"]
        if a.unresolved:
            missing.append(f"{name[h]}有 {int(a.unresolved)} 个未决事件")
        for key, title in groups.items():
            if key in z.index:
                g = z.loc[key]
                rows.append(
                    [
                        name[h],
                        title,
                        int(g.n),
                        int(g.blocked),
                        int(g.unresolved),
                        pct(g.net),
                        pct(g["median"]),
                        points(g.excess300),
                        points(g.excess500),
                    ]
                )
    htm += (
        "<details><summary>按涨幅、覆盖率及交叉分组查看回报</summary>"
        + grid(
            [
                "观察期",
                "组别",
                "事件",
                "未买",
                "未决",
                "净收益",
                "期内中位数均值",
                "超额 300",
                "超额 500",
            ],
            rows,
        )
        + "</details>"
    )
    if missing:
        note = "，".join(missing) + "，不填零、不算完成。长期统计仅作探索。"
        notes.append(note)
        htm += f'<p class="quiet">{note}</p>'
    htm += '<p class="quiet">250 日按入场起算，仅取本季全部信号都已到期的报告季。次自然年另按披露年每股取首个信号，次年首个开盘买、再下一年首个开盘卖。年度窗口重叠，缺涨幅不归入未翻倍组。</p>'
    htm += "<h3>再等几天买，错过了什么？</h3>"
    waits = delay[delay["sample"].eq("all")]
    rows = []
    for x in waits.itertuples():
        rule = "仍持有 20 日" if x.rule == "hold" else "原计划日退出"
        rows.append(
            [
                f"{x.delay} 日",
                rule,
                pct(x.original),
                pct(x.delayed),
                points(x.net),
                points(x.excess300),
                points(x.excess500),
                f"{x.wins500} / {x.periods}",
            ]
        )
        if x.rule == "hold":
            notes.append(
                f"全池等 {x.delay} 日后再持有 20 日，平均净收益由 {pct(x.original)} 变为 {pct(x.delayed)}，对沪深300和中证500的超额分别变化 {points(x.excess300)}、{points(x.excess500)} 个百分点。"
            )
    htm += grid(
        ["多等", "退出规则", "原净收益", "延迟净收益", "净差", "超额差 300", "超额差 500", "500 改善季"],
        rows,
    )
    htm += '<p class="quiet">每一行使用同一批信号。延迟从首个可计划开盘起算，买入受阻记现金。固定退出日会缩短持有时间。扣除同期指数后的结果随基准改变，不能从中推出基金实际买入日。</p></section>'
    htm += '<section id="decisions"><div class="caption">05 &nbsp; / &nbsp; 事后账户对照 · 保留所有试算</div><h2>只买最早十只，改一条规则会怎样？</h2>'
    rows = []
    for x in decisions.itertuples():
        rows.append(
            [
                SCENARIOS[x.scenario],
                x.changed,
                x.filled,
                pct(x.net),
                pct(x.mdd),
                points(x.delta),
                points(x.excess300),
                points(x.excess500),
                f"{x.wins}/{x.periods}" if x.scenario != "original" else "—",
            ]
        )
        if x.scenario == "skip_double":
            z = t["decision_quarters"].query('scenario=="skip_double"')
            blank = z[z.skipped.eq(10)].quarter.tolist()
            msg = f"跳过翻倍股改变 {x.changed} 个名额，累计收益变化 {points(x.delta)} 个百分点。相比每季按相同比例少投入，按季等权的额外差异为 {points(x.selection)} 个百分点。"
            if blank:
                msg += "、".join(blank) + " 的十个名额全部留现金。"
            notes.append(msg)
        if x.scenario == "wait_10":
            notes.append(
                f"同一批最早名额改为等 10 日，累计净收益 {pct(x.net)}，{x.periods} 季中 {x.wins} 季超过原规则。"
            )
    htm += grid(
        ["20 日账户", "改动", "成交", "扣费收益", "回撤", "较原规则", "超额 300", "超额 500", "改善季"],
        rows,
    )
    htm += f'<p class="note">{notes[-2]}</p><p>{notes[-1]} 这里的样本、资金分配与上面的全池均值不同，不能用事后最高收益替代主检验。</p>'
    htm += '<p class="quiet">改动包括原本可能因交易限制买不到的名额。跳过后留现金。减少投入的对照按当季跳过数均摊减仓，仅用于归因。延迟操作保留原信号日的判断，收益差单位为百分点。</p>'
    x = t["exit_summary"].iloc[0]
    msg = f"持有后收到预警，下一可卖开盘提前退出改变 {int(x.changed)} 笔，其中 {int(x.better)} 笔更好、{int(x.worse)} 笔更差。累计净收益 {pct(x.original)} → {pct(x.early)}，最大回撤幅度 {abs(x.original_mdd):.2%} → {abs(x.early_mdd):.2%}。"
    notes.append(msg)
    htm += f'<h3>已经买入，又遇到机构减仓</h3><p>{msg}</p><p class="quiet">提前退出缩短了风险暴露时间。预警适合复核，尚无依据自动卖出。所有新增比较使用已看过的历史样本，未修改原信号和交易动作。</p></section>'
    return htm, notes, snap
