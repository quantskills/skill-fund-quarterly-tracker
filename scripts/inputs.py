"""连接数据批次。先定名单再取行情，股票组合变动只进旁证表。"""

from bisect import bisect_right
import pandas as pd

from panda_cn import quarter_end, INDICES, INDEX, QUOTE, CHANGE, QualityError, require
from signals import first_report, signals, numeric

FROZEN = "20261229"
OOS = [str(q) for q in pd.period_range("2024Q1", "2026Q2", freq="Q")]
DEV = ["2023Q1", "2023Q2", "2023Q3"]


def batches(src, mode, end):
    last = pd.Period(pd.Timestamp(end), freq="Q") - 1
    first = last if mode == "daily" else pd.Period("2023Q1")
    start = (first - 4).asfreq("M", "end").start_time.strftime("%Y%m%d")
    days, nxt = src.calendar(start, end)
    result, trace, stats = [], [], []
    previous = first_report(first - 1, *src.reports(first - 1, end), end)
    for q in pd.period_range(first, last, freq="Q"):
        h, s = src.reports(q, end)
        current = first_report(q, h, s, end)
        events, contributions, counts = signals(q, previous, current, src.metrics(q, days), days, nxt)
        counts["industry_rows"] = len(s)
        counts["previous_complete"] = previous.stats["complete_ten"]
        result.append(events)
        trace.append(contributions)
        stats.append(counts)
        previous = current
    return (
        days,
        nxt,
        pd.concat(result, ignore_index=True),
        pd.concat(trace, ignore_index=True),
        pd.DataFrame(stats),
    )


def stock_audit(src, trace):
    # This table is NEVER joined to the selection, schedule, pricing or ranking.
    summary = []
    for quarter, part in trace[trace.kind.eq("R")].groupby("quarter"):
        q = pd.Period(quarter)
        if q.quarter not in (2, 4):
            continue
        d = quarter_end(q)
        funds = sorted(part.fund.unique())[:100]
        pairs = part.loc[part.fund.isin(funds), ["fund", "stock"]].drop_duplicates()
        res = src.get(
            "get_fund_stock_portfolio_change", d, d, symbol=funds, change_type=2, fields=CHANGE
        )
        sells = res[(res.info_date == d) & numeric(res.change_type).eq(2)]
        check = set(zip(sells.symbol, sells.stock_symbol))
        summary.append(
            dict(
                quarter=quarter,
                sampled_funds=len(funds),
                reported_sales=len(sells),
                reduced_pairs=len(pairs),
                exact_matches=sum(p in check for p in pairs.itertuples(index=False, name=None)),
                same_date_info=int(res.date.eq(res.info_date).sum()),
                used_for_signal=False,
            )
        )
    return pd.DataFrame(
        summary,
        columns=[
            "quarter",
            "sampled_funds",
            "reported_sales",
            "reduced_pairs",
            "exact_matches",
            "same_date_info",
            "used_for_signal",
        ],
    )


def quote_block(src, lo, hi, stocks):
    # A replay may have been divided into smaller requests after a live size/timeout error.
    if src.replay is not None and len(src.calls) < len(src.replay["calls"]):
        record = src.replay["calls"][len(src.calls)]
        if record["fn"] == "get_stock_daily_pre" and 0 < record["symbol_count"] < len(stocks):
            k = len(stocks) // 2
            return quote_block(src, lo, hi, stocks[:k]) + quote_block(src, lo, hi, stocks[k:])
    try:
        return [src.get("get_stock_daily_pre", lo, hi, symbol=stocks, st=True, fields=QUOTE)]
    except QualityError as e:
        if len(stocks) < 2 or not any(code in str(e) for code in ("600003", "[SLOW]")):
            raise
        k = len(stocks) // 2
        return quote_block(src, lo, hi, stocks[:k]) + quote_block(src, lo, hi, stocks[k:])


def fetch_market(src, events, days, end):
    picks = events[events.in_ten & events.entry.le(days[-1])]
    if picks.empty:
        return pd.DataFrame(columns=QUOTE), pd.DataFrame(columns=INDEX)
    start = picks.entry.min()
    idx = src.get("get_index_daily", start, days[-1], symbol=INDICES, fields=INDEX, refresh=True)
    blocks = []
    stocks = sorted(picks.stock.unique())
    for i in range(0, len(stocks), 75):
        blocks += quote_block(src, start, days[-1], stocks[i : i + 75])
    prices = pd.concat(blocks, ignore_index=True)
    for df, cols in [(idx, INDEX), (prices, QUOTE)]:
        require(not df.duplicated(["symbol", "date"]).any(), "行情出现重复证券日")
        require(df.date.isin(days).all(), "行情日期不在交易日历")
        for c in cols[2:]:
            df[c] = numeric(df[c])
    require(
        len(idx) == 2 * sum(day >= start for day in days) and idx[["open", "close"]].gt(0).all().all(),
        "沪深300或中证500缺失交易日或开收盘报价，暂停验证",
    )
    require(len(prices) > 0, "无前复权报价，暂停验证")
    return prices, idx


def complete_quarters(days, quarters, end):
    # Entire disclosure month plus 60 trading intervals even for a last-day trigger.
    through = min(end, FROZEN)
    cut = bisect_right(days, through)
    return [
        q
        for q in quarters
        if bisect_right(days, (pd.Period(q) + 1).asfreq("M", "start").end_time.strftime("%Y%m%d")) + 60
        < cut
    ]


def snapshot(src, mode, end):
    import platform
    from panda_cn import digest

    body = dict(
        provider="PandaData CN",
        sdk=src.sdk,
        mode=mode,
        as_of=end,
        python=platform.python_version(),
        pandas=pd.__version__,
        calls=src.calls,
    )
    body["input_sha256"] = digest([mode, end, src.sdk, [(c["request"], c["sha256"]) for c in src.calls]])
    if src.replay is not None:
        require(
            len(src.calls) == len(src.replay["calls"])
            and body["input_sha256"] == src.replay["input_sha256"],
            "回放输入与来源不符",
        )
    return body


def status_check(src, prices):
    """Post-inspection sensitivity. Read only the missing day/security status, never mix prices."""
    missing = prices[prices.trade_status.isna()]
    if missing.empty:
        return prices.copy(), dict(missing=0, recovered=0)
    cols = ["date", "symbol", "trade_status"]
    symbols = sorted(missing.symbol.unique())
    raw = src.get(
        "get_stock_daily", missing.date.min(), missing.date.max(), symbol=symbols, st=True, fields=cols
    )
    require(not raw.duplicated(["symbol", "date"]).any(), "普通日线交易状态重复")
    status = numeric(raw.set_index(["symbol", "date"]).trade_status)
    checked = prices.set_index(["symbol", "date"]).copy()
    checked["trade_status"] = checked.trade_status.fillna(status[status.isin([0, 1])])
    return checked.reset_index(), dict(
        missing=len(missing), recovered=len(missing) - int(checked.trade_status.isna().sum())
    )
