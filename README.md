# 公募基金季报“绩优新进重仓 + 拥挤减仓避雷”交易跟踪助手

[English](README.en.md) · [披露日回放](examples/buy/report.md) · [减仓预警](examples/risk/report.md) · [历史检验](examples/sample_out/report.md) · [运行证据与校验](EVIDENCE_INDEX.md)

QuantSkills 社区项目 v1.1.0 · TS202612070DFBE2 · 研究用途，不构成投资建议，不自动下单。

季报披露后，先看哪些股票在下一次开盘首次满足条件，再查是哪几只基金触发。报告把尚可跟踪的名额、只观察的股票、已有持仓要复核的风险和过期事件分开。每次运行自动定位上个完整自然季度。季报披露期间可以每天收盘后重跑，不需改季度参数。

**使用建议**　冻结历史检验没有确认可用持有窗口。可用作季报信息筛选和复核工具，不建议据此机械跟单。新进只表示这次进入持仓前十。两期股数与权重同时下降也可能受赎回等因素影响。

![披露时的股价变化和公募持有覆盖](examples/screens/context.png)

## 季报跟买值得做吗？

在 2024Q1 至 2026Q2 的十个共同成熟报告季中，每季取最早满足条件的十只。以下均为按首次可见信号后的首个交易日开盘模拟的累计收益，超额按同名额、同开盘区间价格指数相减。

| 持有交易日 | 绩优新进及当时可知的减仓过滤 | 普通新进 | 对沪深300 | 对中证500 | 主组合最大回撤 |
|---|---:|---:|---:|---:|---:|
| 10 | −6.84% | +7.47% | −13.02 点 | −16.92 点 | 16.96% |
| 20 | −10.74% | +6.89% | −15.22 点 | −20.81 点 | 29.78% |
| 60 | −5.53% | +3.02% | −16.18 点 | −20.42 点 | 28.61% |

表中“点”为百分点。加入绩优条件，20 日累计收益比普通新进低 17.63 个百分点，只有 2 季改善。100 个名额没有一次在入池时已触发减仓预警。检验否定了沿用这套规则直接跟单的理由，尚不足以判断所有公募季报策略。

## 如果披露时股价已经翻倍

日常清单增加两个判断。股价从最近 250 个交易日前到触发时收盘涨了多少？上季的合格基金组合中有多大比例将它列入前十？例如，2026 年三季报药明康德在 10 月 24 日触发，观察的是 10 月 23 日收盘。相对 250 个交易日前涨 47.90%，相对季末跌 13.52%，上季重仓覆盖率为 8.80%。三个数字回答的问题不同，实际建仓成本仍未知。

验证模式在原任务之后给出四项事后研究。数据截至 2026-12-29，全部使用国内 PandaData。

- **短期拥挤。** 全池 3,020 次绩优新进中，以上季持有覆盖 1% 为界。高覆盖组相对低覆盖组的中证500超额差在 10、20 日分别为 −1.23、−1.71 个百分点，60 日为 +0.47 个百分点。它可以提示短期复核，不能证明机构造成了下跌。
- **过去翻倍和次年表现。** 250 日窗口仅 7 季。翻倍组相对未翻倍组的中证500超额差为 +17.10 个百分点，去掉仅有 8 个翻倍事件的 2024Q3 后变成 −7.30 个百分点。下一自然年只覆盖 2025 年，翻倍组仅 12 只。无法确认翻倍后次年必然更弱。两个窗口各有 4 和 2 个未决事件，均值排除未决记录。
- **延迟跟买。** 全池首开入场与额外等 5、10 个交易日再持有 20 日的扣费事件均值为 +2.10%、+1.76%、+1.47%。相对中证500的超额反而提高，相对沪深300则下降。限制为每季最早十只时，等 10 日累计 +4.41%，仅 4 季改善。全池均值不能当作账户回报。
- **改变一笔交易是否有用。** 跳过 48 个已翻倍名额后，账户累计 +4.59%，两季完全空仓。相对每季同等比例降低投入，选股额外贡献平均仅为每季 +0.20 个百分点。若持有期间遇预警便提前退出，20 笔中 12 笔更好，组合最大回撤降至 26.91%，累计收益降至 −11.73%。

![各季度翻倍组相对未翻倍组的超额差，2024Q3 对均值影响最大](examples/screens/long.png)

[扩展方案](references/extension.md)与[账户对照](references/decision.md)记录研究顺序。未用同一批已观察的结果重选阈值或更改默认交易。历史回放不保证未来结果。

## 在 QuantStudio 中加载

1. 可从 [v1.1.0 源码包](https://github.com/quantskills/skill-fund-quarterly-tracker/archive/refs/tags/v1.1.0.zip) 下载实测版本，解压后将目录名改为 `skill-fund-quarterly-tracker`，保留整个 skill-fund-quarterly-tracker 文件夹。将它放在工作区的 `quantskills-drafts/skill/` 下，在 [QuantStudio](https://github.com/quantskills/QuantStudio) 的技能创作入口选择已有草稿，让创作助手按原样保存为本地技能。核对声明、scripts、references 与 tests 都已包含。只粘贴声明将丢失计算程序。[版本 v1.1.0](https://github.com/quantskills/skill-fund-quarterly-tracker/tree/v1.1.0) 对应本次工作台实测源码。
2. 在会话的可写工作区新建 Python 3.12 环境，安装 [requirements.txt](requirements.txt)。本次使用国内 panda-data 1.0.7、pandas 2.3.3、NumPy 1.26.4。SDK 登录缓存需可写，避免共用只读环境。账号从环境变量 PANDA_USERNAME、PANDA_PASSWORD 或用户自己的 ~/.pandadata/pandadata.env 中 DEFAULT_USERNAME、DEFAULT_PASSWORD 读取。也可用 PANDA_CREDENTIAL_FILE 指定已有文件的绝对路径。凭证不进入表单、源码或证据包。
3. 在「我的创建」打开此技能，在会话表单填解释器绝对路径、方法、日期、工作区缓存和结果目录。选单季跟踪或冻结检验后应用并运行。查看本次实际输出中的 report.html。日期留空时北京时间 18 点后含当天，否则取前一自然日。若开盘已过，请勿按昨晚指令追买。已存在非空结果目录会自动产生子目录。
4. 首次验证需要联网查询多季数据，时间取决于数据权限和响应速度。SDK 限额或超时后保留缓存，恢复后重新运行。复用历史块，在线重查交易日历与所需指数；正在披露的最近日期刷新持仓和行业。想排除历史修订影响请另用新缓存目录作比较。使用完保管好私有缓存，严禁公开上传。

## 三次可复现运行

在源码目录的上一级执行，路径按本地情况替换。日期参数是截至日，历史运行一律按当时数据回放。缓存、报告和虚拟环境放在源码树外。

```bash
python3.12 -m venv .panda-env
S=skill-fund-quarterly-tracker
.panda-env/bin/python -m pip install -r "$S/requirements.txt"
.panda-env/bin/python -B "$S/scripts/run.py" --mode daily --as-of 2026-10-24 --cache fund_cache --out buy
.panda-env/bin/python -B "$S/scripts/run.py" --mode daily --as-of 2026-10-26 --cache fund_cache --out risk
.panda-env/bin/python -B "$S/scripts/run.py" --mode verify --as-of 2026-12-29 --cache fund_cache --out verify
.panda-env/bin/python -B -m unittest discover -s "$S/tests" -v
.panda-env/bin/python -B "$S/scripts/check.py" --out verify --cache fund_cache
```

最后一条用本机原始缓存断网重算，并核验每个信号与交易日、逐笔费用、每日净值、回撤和输出指纹。没有原缓存时省略 --cache 可查导出物的一致性。也可用以下命令生成独立回放文件夹，INPUT_SHA 取初次 meta.json 的 input_sha256。重新在线获取可能遇到供方修订，需以新批次记录。

```bash
.panda-env/bin/python -B "$S/scripts/run.py" --replay verify/sources.json --expected-sha "$INPUT_SHA" --cache fund_cache --out repeat
```

## 策略参数和冻结假设

数据来源为国内 [PandaData SDK](https://pypi.org/project/panda-data/)。用上季场外基金持仓及行业配置划定样本，按股票和股数完全一致合并份额。用报告期末最后一个交易日的近一年夏普、Alpha、最大回撤综合百分位选前四分之一。每个报告日仅累计已披露的持仓。

| 标记 | 当时能做的决策 |
|---|---|
| B 普通新进 | 至少两只组合新进前十且分别占基金净值 3% 以上，含等号 |
| P 绩优新进 | 收紧为至少两只绩优组合达到同一条件 |
| R 拥挤减仓 | 上季至少十只持有，本季至少三只且占上季持有者一成以上，股数降至少 20%、占比降至少 0.5 个百分点。仅复核，另算若仍跟买会怎样 |
| A 主组合 | P 触发时已有 R 就留现金，后到的预警不追溯拦截。每季最早十个名额，不补位 |

每个策略以 20 个子账户轮用两季，初始每个 5%。披露后首个交易日开盘买，经过 10、20、60 个开盘间隔卖。20 日为主检验。买卖成本假设各 10、15 bp，另列双倍费用。状态未知或涨停不追买，跌停或无法卖出顺延。两条同步价格指数只在组合成交时占用同名额，全程持有的指数另报。见[冻结检验](references/freeze.md)、[全池观察](references/supplement.md)、[字段及风险边界](references/data.md)。

## 查结果

| 产物 | 核对内容 |
|---|---|
| report.html、report.md、report.json | 工作台报告、简版、机器可读结论 |
| buy_pool.csv、risk_pool.csv、next_open.csv | 分季全部绩优新进和减仓预警、下次开盘清单。rank 为每季每池首次触发顺序 |
| baseline.csv、contributions.csv、timing.csv、coverage.csv | 普通新进、前十名额的基金贡献、信号与日历、每季样本变化 |
| orders.csv、windows.csv、nav.csv、quarterly.csv | 模拟交易账本、三窗口收益回撤、逐日净值、每季等名额比较。有已到开盘的记录才产生 |
| intervals.csv、checked_intervals.csv、nav_checked.csv | 按季度配对的区间，以及交易状态缺失时的额外核查 |
| change_audit.csv、event_check.csv、event_quarters.csv、event_detail.csv | 股票组合变动事后抽查及全池事件观察。未到半年或年度时抽查表可能为空 |
| research_groups.csv、research_periods.csv、research_spreads.csv | 涨幅和持有覆盖分组、各期表现、同季配对差与去一季敏感性 |
| research_10/20/60/250/next_year.csv、research_wait_5/10.csv | 按观察期、等候期拆开的事件，文件名每次只取一个后缀 |
| delay_compare.csv、delay_quarters.csv | 等待、等长持有与相同到期日，另列两种方法都能成交的事件 |
| decisions.csv、decision_orders.csv、decision_nav.csv、decision_quarters.csv | 有限资金账户的原规则和五项事后操作、逐笔和按季对照 |
| exit_pairs.csv、exit_nav.csv、exit_summary.csv | 入场后预警、提前退出、净值与回撤 |
| sources.json、meta.json | 数据批次、版本、查询时间、缓存、输入及各文件摘要 |

## 限制和风险

范围为季后首月、前十完整、上季境内权益配置达标的场外产品与沪深 A 股。代表份额识别是近似，包含跟踪相似策略的不同产品。日线无法证明每个开盘都可成交，也没有逐日历史数据库版本、入库时刻、冲击容量或整手约束。样本少、时间相关、市场变化均可能影响结果。历史时间留出不能代替未来实盘检验。

许可证 [GPL-3.0-only](LICENSE)。登录脱敏、元数据和工作台验证思路延续同系列 skill-microcap-stampede，筛选和交易计算为本任务编写。工作台本地运行不表示平台认证或官方验收。
