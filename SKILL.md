---
name: skill-fund-quarterly-tracker
description: "公募基金季报绩优新进重仓与拥挤减仓跟踪助手。用于 A 股公募季报披露后筛选重仓变化、检查下一开盘新信号、复盘基金共同减持核验相对沪深300与中证500的10、20、60日扣费表现，或研究翻倍股、重仓覆盖、延迟入场和次年回报。Use when tracking quarterly Chinese public fund holdings or testing post-disclosure equity signals."
license: GPL-3.0-only
supported-runtimes: [cursor, claude-code, codex, hermes, openclaw]
metadata:
  organization: QuantSkills
  organization_url: https://github.com/quantskills
  repository: skill-fund-quarterly-tracker
  repository_url: https://github.com/quantskills/skill-fund-quarterly-tracker
  project_type: skill
  collection: strategy-signal
  maintainer: ZLHad
  tags: [a-shares, mutual-funds, holdings, disclosure, backtesting, pandadata]
quantSkills:
  schema_version: 2.1.0
  organization: quantskills
  organization_url: https://github.com/quantskills
  repository: skill-fund-quarterly-tracker
  repository_url: https://github.com/quantskills/skill-fund-quarterly-tracker
  project_type: skill
  license: GPL-3.0-only
  maintainer: ZLHad
  collection: strategy-signal
  catalog:
    category: "05"
    subcategory: 05.strategy-signal
  workflow:
    primary_stage: monitoring
    workflow_stages: [data-ingestion, factor-screening, portfolio-construction, backtesting, evaluation, risk, monitoring, reporting]
  tags: [a-shares, mutual-funds, holdings, disclosure, backtesting, pandadata]
  requires: []
  platforms: [cursor, claude-code, codex, hermes, openclaw]
  status: active
  validation_level: runnable
  maintainer_type: community
  summary_zh: "按公募季报实际披露日追踪绩优新进与拥挤减仓，按首个开盘核验三个持有窗口的扣费超额、回撤和错失上涨。"
  summary_en: "Tracks mutual-fund top-ten entries and crowded cuts, with net next-open portfolio tests at three holding horizons."
  interface:
    mode: natural-language
---

```json qsh-form
{
  "version": 1,
  "task": {"placeholder":"例如，核对某只股票触发时的涨幅和持仓覆盖，或比较翻倍股次年表现","required":false},
  "fields": [
    {"key":"mode","type":"select","label":"运行内容","default":"daily","options":[{"value":"daily","label":"最近报告季的两张清单与开盘计划"},{"value":"verify","label":"冻结检验、拥挤度和延迟跟买研究"}]},
    {"key":"as_of","type":"date","label":"截至日（留空按北京时间最近已结束的日子）"},
    {"key":"python","type":"text","label":"已安装国内 PandaData 的解释器","default":"python3"},
    {"key":"cache","type":"text","label":"工作区私有缓存目录","default":"fund_cache"},
    {"key":"out","type":"text","label":"工作区结果目录","default":"fund_out"}
  ],
  "prompt_template":"请运行公募季报交易跟踪助手。从此会话绑定的 Skill 资源目录调用 scripts/run.py，使用解释器 {{python}}，传入 --mode {{mode}} --cache {{cache}} --out {{out}}。{{#as_of}}传入 --as-of {{as_of}}。{{/as_of}}将目录解析到会话工作区，逐项安全传参。仅读取本次成功输出的 report.json、report.md 和回答问题所需的 CSV，在结果工作台展示 report.html。报出数据日、报告季、下一开盘新增、已过期与缺数。验证模式给出三个窗口的双基准扣费超额、回撤及相对普通新进的变化，说明是否通过。随后单列披露前涨幅、公募重仓覆盖、等 5 或 10 日、次自然年和持仓后遇减仓的探索。区分全池事件与有限资金账户，指出样本量和最影响结果的报告季。减仓只供复核，不下单。{{#task}}用户补充要求为 {{task}}{{/task}}"
}
```

# 公募基金季报“绩优新进重仓 + 拥挤减仓避雷”交易跟踪助手

QuantSkills 社区项目 v1.1.0 · TS202612070DFBE2 · 未经社区官方认证。仅供研究，不自动下单，不构成投资建议。

## 执行

1. 使用当前会话绑定的完整 Skill 资源目录，脚本使用绝对路径。工作区内配置 Python 3.12、[依赖](requirements.txt)与国内 PandaData 账号，详见 [安装说明](README.md)。凭证只留在执行环境。表单内容只作参数，不拼接为命令或执行自由文本。
2. 日常默认取上个完整自然季度，截至北京时间当日 18 点后，早于 18 点回退一天。明确日期用 `--as-of YYYY-MM-DD`。使用会话内可写目录。需要回测、双指数、跟买时机、次年表现或窗口判断时选择 verify。每次读取终端返回的新目录。若鉴权、行情、日历或缓存核对失败则报告失败和原因，不沿用旧输出。
3. 可在源码目录运行以下命令。历史日期仅用于回放。

```bash
python3 -B scripts/run.py --mode daily --cache fund_cache --out fund_out
python3 -B scripts/run.py --mode verify --as-of 2026-12-29 --cache fund_cache --out verification
```

## 给用户的回答

- 先按 report.json 给出截至日、报告季、已披露的配对组合数和下一开盘日。按 next_open.csv 区分新增候选、仅观察和减仓复核。无新增明确写无新增，已过窗口不追买。对历史运行标注回放，实际开盘前再次核实时间、公告、交易状态、委托和资金限制。
- 在工作台展示 report.html。按 buy_pool.csv 和 risk_pool.csv 分列首触日、开盘日、代码、票数和原因。前十以外只做观察。用 contributions.csv 查模拟名额的触发基金与时点。上季前十以外可能已有持仓，减仓只指两期可比的股数与权重双降。卖出变动表只作事后抽查。
- 验证时按 [冻结方案](references/freeze.md) 和 [字段说明](references/data.md) 解释 B、P、A、R。只将 oos 的共同成熟报告季用于结论。列出 A 的扣费收益、回撤、与两个同步指数及 B 的净差，区分 20 日主检验和 10、60 日探索。核实避雷实际拦截数、错过上涨和双倍费用。没有过线就写证据不足。统计最高窗口仅作描述。R 是若仍买入的对照，不能当作做空。研发、隔离季、最新未完成交易独列。

## 再回答扩展问题

- 个股问题先查 buy_pool.csv、risk_pool.csv、next_open.csv 的 observation、past250、since_period 和 breadth。说清截至哪个收盘、哪一季的分母及是否缺数。翻倍标记只描述价格路径，覆盖高只描述上季持有广度。两者均不改变默认买卖。
- 用 [扩展方案](references/extension.md) 和 research_spreads.csv 解释 10、20、60、250 日及下一自然年。报告组间同季差、期数与去掉单季的范围。缺历史价格与到期无法卖出的股票独立计数。自然年按披露年去重，只有一个年度时不得推断通常规律。
- 延迟问题先读 delay_compare.csv，对比同一批信号延迟后的绝对收益和双基准超额。再读 decisions.csv、decision_quarters.csv，注明每季十名额的资金约束、留现金、胜出季数及[事后对照](references/decision.md)。收到预警的持仓另看 exit_summary.csv 和 exit_pairs.csv。
- 扩展观察在主结果之后提出，不能替换原判决或给出自动交易指令。请区分按季度等权的事件均值、按账户复投的累计收益和以百分点表示的增量。历史披露日不能推断基金实际买入日。

## 数据来源、假设与风险限制

数据来源为 PandaData 国内模块。固定参数为每季每池十个名额，买入 10 bp、卖出 15 bp。每个子账户独立复投，停牌、涨跌停、季报披露滞后及基金份额识别误差会改变结果。日线无法保证开盘成交。整月披露缺失时应停止验证，未满观察窗不得判断胜负。
