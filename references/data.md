# 数据与复核口径

## 交易状态缺失的单独核实

首次计算后发现前复权日线中部分证券的 trade_status 缺失。主结果 oos 保留首次规则，状态未知时不建仓，不将缺失解读为实际停牌。增加 status_checked 作为看过结果后的核查，仅将缺失的交易状态按代码和交易日连接国内 get_stock_daily，不使用或拼接普通日线价格。重新模拟所有组合，成本、排名和交易日完全不改。核查不会反过来修改主判据。全池事件观察继续保持与主结果相同的缺数处理。重复查询若供方已补齐缺数，主数据无需再做此对照。

## 国内 SDK 和时点

| 接口 | 计算用途 | 使用限制 |
|---|---|---|
| get_fund_holding_detail | E 类股票，report_type 0101 至 0104。date 为报告披露日，info_date 为季末。按 holding_symbol 比较 hold_volume 与 ratio | ratio 为百分点。先核全市场十个持仓，再筛沪深 A 股。只用最早一份相同季报，拒绝数量无效、重复冲突或不满十只的记录 |
| get_fund_industry_allocation | 上季同日、综合投资、证监会口径的行业投资合计，ratio 为小数。排除显示指数投资的产品 | 以 0.50 为门槛，当前季首要行业仅供跟踪，不能解释为个股行业。缺同日行业记录会影响下一期资格 |
| get_fund_performance_metrics | 季末最后交易日近一年 sharpe_1year、alpha_1year、max_drawdown_1year | 回撤为非正值。三项百分位等权，按上季去重代表中本期有完整指标者排序，取人数的四分之一向上取整 |
| get_fund_stock_portfolio_change | 仅核对半年、年度报告期的卖出明细。每期取减仓贡献者中按代码最小的至多 100 只代表，按基金与股票精确匹配 | date 和 info_date 可能同时为报告期末。期间卖出也不等于净减持。日期、匹配与否均不得回填决策，缺交易所后缀不猜代码 |
| get_trade_cal | 沪市交易日历及 next_trade_date。自然日披露后向右寻找严格更晚的第一个交易日 | 节假日、周末不提前，不使用行业变动表里的日期。缺日历暂停 |
| get_stock_daily_pre | 开收盘、当日交易状态、同尺度涨跌停价 | 交易正常为 0，停牌为 1。复权只用于同股比值和同日比较，不用绝对价格排名。股数变化用基金原始持股数，不推断成交价 |
| get_index_daily | 000300.SH 和 000905.SH 的开盘、收盘 | 价格指数不含现金分红，模拟无摩擦，不是 ETF 可实现收益。复权个股与价格指数之间会有分红差异 |

按[证监会披露办法](https://www.csrc.gov.cn/csrc/c106256/c1653985/content.shtml)区分季度截止与报告披露。抽查[华夏成长 2023 年三季报](https://ewealth.abchina.com/fund/Information/fundnews/202310250829194301959.htm)，9 月 30 日为报告期末，10 月 24 日送出。持仓代码 002025 的 3,823,026 股、7.99% 与 SDK 对应行一致，境内股票合计 77.42% 在行业表记为 0.7742。抽查用于核对字段，计算只用国内 SDK。

## 读表

- 信号表按 quarter、kind、stock 唯一。signal 为首次触发日，entry 为披露后的首个开盘。rank 一经触发即固定，按当时对应票数、对应本季持仓占比之和、代码破同分。votes 为触发时票数，new 为所有合格新进数，elite_new 为绩优新进数，cuts 为当时可见的减仓数，previous_holders 为上季持有分母。sample_fund 是一只示例基金。sample_sector 是它披露的首要行业。veto 表示 P 当时已冲突，in_ten 决定是否在模拟名额内。planned_10、planned_20、planned_60 仅在已知日历内填充。
- contributions 只列三池最早十个名额在触发当时的基金贡献，含两季披露日、业绩日、占比及股数变化比例。新进的上期数量变化为空，因前十之外未知。timing 把每个触发日夹在当日或此前的最近交易日和下一个开盘日之间。订单中的交易状态只由开盘时点信息判定；缺收盘时沿用最后可见价并计数。
- 账本 segment 为 dev、oos、tracking 或 status_checked。2023Q4 只保留清单作间隔，单季模式可单独复核。tracking 自本金 1 开始，与主组合分开。base 与 double 为基础和双倍费用，book 为 B、P、A 或 R。相同交易会进入多个比较，不能将账本总行数当独立样本数。净收益按退出价乘 (1−卖出费率) 除以入场价乘 (1+买入费率) 后减一，分母含买入费用。qty 是归一化份额。exit 用实际退出日。open、open_blocked、pending 表示持有、到期受阻、待首开。缺数与受阻原因逐笔保留。
- 单位净值以 1 为起点，回撤是相对含期初的历史最高净值的最低比值减一。net、mdd、excess300 等按小数保存，列名带 pp 的数据按百分点保存。nav 内 net、csi300、csi500 表示净值水平。windows 为累计收益；quarterly 是每季十名额净收益相加除以十，空缺计零。closed 为已结束，wins 为其中扣费后盈利数。未平仓按盯市计算，不能当成已完成收益。
- 公开报告给出按批次的查询时间、参数指纹、行数与输入摘要。私有缓存按内容寻址，保留旧版本以便原时点重算。批次抓取时间是本次研究的获取时间，不能证明历史入库时刻。没有供应商的逐日历史版本时，无法排除事后更正、复权因子或分类回填。股票简称仅作展示。报告披露当日一律不入场。

## v1.1 扩展字段和复算

- observation 为触发日或之前最后一个交易日。prior_date 为 observation 往前第 250 个交易日，period_close 为报告期末最后交易日。past250、since_period 取各自前复权收盘比值减一。prior_funds 为上季代表组合数，breadth 为 previous_holders 除以 prior_funds。high_breadth 为至少 1%。runup 取 double、other 或 unknown。state 将已知涨幅与 high、low 交叉。缺少历史价格时保持 unknown。
- research_10、research_20、research_60、research_250 均取信号后的首个交易日开盘。research_next_year 按披露年、股票去重。research_wait_5、research_wait_10 各有 hold 与 same_exit 两种退出计划。horizon 为对照窗口，实际交易以 entry、planned_exit、exit 为准。status 为 closed 才算完成交易，买入受阻时留现金。unresolved 指无法在观察范围内退出，均值排除未决，不补值。不能忽略不同组的未决比例。
- research_groups、research_periods 按期等权，median 表示期内中位数的均值。各组季度权重相同，季度内的样本数不同，故按总样本数加权各组均值不能还原全池。research_spreads 只用两组都出现的时期，按 left 减 right，excess500 是扣掉各自同时段中证500后的组间差。wins500 为该差严格为正的期数。loo_min500、loo_max500 是每次去掉一期后再平均的最小和最大值。delay_compare 中 all 保留受阻买单，both_filled 仅保留两种计划都成交的事件，均排除任一边未决的配对。delay_quarters 给出各季净差。
- decisions 中 changed 为改变计划的名额数，wins 是按季等名额收益严格改善的季数。selection 取每季“过滤后收益减原季收益乘保留名额比例”的均值。delta 是账户累计收益差。decision_quarters 标出每季跳过的名额。exit_pairs 的 warning 按同股同季首次预警，warning_open 为其后首个交易日，changed 只计实际提前卖出。exit_summary 的回撤为负，mdd_delta 为正表示回撤幅度下降。
- 复核观察到的长持有期未决涉及 601989 和 601028，可对照上交所的[中国重工终止上市公告](https://www.sse.com.cn/disclosure/announcement/listing/stock/c/c_20250829_10790128.shtml)及[玉龙股份进入终止上市程序公告](https://www.sse.com.cn/disclosure/magin/announcement/ssereport/c/c_20250521_10779594.shtml)。公告仅为事后解释。程序不假设换股、现金选择权或退出价，不能将已结算均值当成完整年度组合收益。
