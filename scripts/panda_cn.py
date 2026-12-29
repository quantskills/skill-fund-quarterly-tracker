"""国内 PandaData 适配。登录及脱敏调用改编自同系列 skill-microcap-stampede。"""

from __future__ import annotations
import contextlib
import gzip
import hashlib
import io
import json
import logging
import os
import re
import signal
import threading
import time
import uuid
from datetime import datetime, timezone, timedelta
from importlib.metadata import version
from pathlib import Path

import pandas as pd

CN = timezone(timedelta(hours=8))


class QualityError(ValueError):
    pass


def stamp():
    return datetime.now(CN).isoformat(timespec="seconds")


def sha(data):
    return hashlib.sha256(data).hexdigest()


class _SlowBatch(BaseException):
    """中断 SDK 内部的长时间读取和内层重试。"""


@contextlib.contextmanager
def deadline():
    if (
        not hasattr(signal, "SIGALRM")
        or threading.current_thread() is not threading.main_thread()
        or signal.getitimer(signal.ITIMER_REAL)[0]
    ):
        yield
        return

    def abort(*_):
        raise _SlowBatch

    old = signal.signal(signal.SIGALRM, abort)
    try:
        signal.alarm(120)
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)


def safe_call(fun, **params):
    # SDK 的异常及原始日志可能带请求信息，只公开接口名与状态码。
    level = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        for attempt in range(3):
            try:
                with (
                    deadline(),
                    contextlib.redirect_stdout(io.StringIO()),
                    contextlib.redirect_stderr(io.StringIO()),
                ):
                    return fun(**params)
            except _SlowBatch:
                # 瞬时超时重试一次，失败才交给外层分块或停止。禁止拿旧日历顶替。
                if attempt == 0 and fun.__name__ != "init_token":
                    time.sleep(2)
                    continue
                raise QualityError(f"{fun.__name__} [SLOW] 单批超时") from None
            except Exception as exc:
                code = re.search(r"\b[1-6]\d{5}\b", str(exc))
                kind = code.group() if code else type(exc).__name__
                hint = {
                    "500009": "当日流量不足，保留缓存，额度恢复后续跑",
                    "600003": "查询结果过大或当前套餐受限",
                    "PermissionError": "请将独立 Python 虚拟环境建在会话工作区内，确保 SDK 的登录缓存可写",
                    "100008": "日期范围不支持",
                    "100002": "参数或字段不支持",
                }.get(kind, "请检查 SDK、网络或登录权限")
                if code or attempt == 2 or fun.__name__ == "init_token":
                    raise QualityError(f"{fun.__name__} [{kind}] {hint}") from None
                time.sleep(2**attempt)
    finally:
        logging.disable(level)


def connect():
    import panda_data as api

    ver = version("panda-data")
    if tuple(int(x) for x in re.findall(r"\d+", ver)[:3]) < (1, 0, 7):
        raise QualityError("需要国内 panda-data >= 1.0.7")
    path = Path(os.getenv("PANDA_CREDENTIAL_FILE", "~/.pandadata/pandadata.env")).expanduser()
    conf = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            k, _, v = line.strip().partition("=")
            if k in ("DEFAULT_USERNAME", "DEFAULT_PASSWORD"):
                conf[k] = v.strip().strip('"').strip("'")
    user = os.getenv("PANDA_USERNAME") or conf.get("DEFAULT_USERNAME")
    password = os.getenv("PANDA_PASSWORD") or conf.get("DEFAULT_PASSWORD")
    if not (user and password):
        raise QualityError(
            "请在运行环境配置 PandaData 双变量，或提供只读的 pandadata.env 路径。切勿把凭证填入会话。"
        )
    safe_call(api.init_token, username=user, password=password)
    return api, ver


def require(ok, msg):
    if not ok:
        raise QualityError(msg)


def atomic(path, data):
    tmp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


INDICES = ["000300.SH", "000905.SH"]
FMT = "%Y%m%d"
HOLD = [
    "date",
    "symbol",
    "holding_symbol",
    "holding_name",
    "hold_volume",
    "ratio",
    "info_date",
    "report_type",
    "market_value",
]
SECTOR = ["symbol", "date", "info_date", "industry_name", "industry_standard", "ratio", "invest_type"]
QUALITY = ["date", "symbol", "sharpe_1year", "max_drawdown_1year", "alpha_1year"]
CHANGE = ["symbol", "date", "info_date", "stock_symbol", "change_type", "ratio"]
QUOTE = ["date", "symbol", "open", "close", "trade_status", "limit_up", "limit_down"]
INDEX = ["date", "symbol", "open", "close"]


def digest(obj):
    return sha(json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())


def datestr(value=None):
    now = datetime.now(CN)
    latest = (now.date() if now.hour >= 18 else now.date() - timedelta(days=1)).strftime(FMT)
    if not value:
        return latest
    require(re.fullmatch(r"(?:\d{8}|\d{4}-\d{2}-\d{2})", value), "截至日请用 YYYY-MM-DD 或 YYYYMMDD")
    try:
        day = datetime.strptime(value.replace("-", ""), FMT).strftime(FMT)
    except ValueError:
        raise QualityError("截至日请用 YYYY-MM-DD 或 YYYYMMDD") from None
    require(
        "20230401" <= day <= latest,
        "截至日须在 2023-04-01 至北京时间最近已结束的自然日（18 点后含当日）",
    )
    return day


def quarter_end(q):
    return q.end_time.strftime(FMT)


def month(q, end):
    start = (q + 1).start_time
    return start.strftime(FMT), min(end, (start + pd.offsets.MonthEnd(0)).strftime(FMT))


class Source:
    """按实参存储私有 CSV 块。离线重放必须核对逐块摘要与请求顺序。"""

    def __init__(self, root, replay=None):
        self.root = Path(root).expanduser().resolve() / "cn-v1"
        self.calls = []
        self.replay = replay
        self.api = None
        if replay is None:
            self.root.mkdir(parents=True, exist_ok=True)
            self.api, self.sdk = connect()
        else:
            self.sdk = replay["sdk"]

    def get(self, fn, lo, hi, *, refresh=False, **kwargs):
        args = dict(start_date=lo, end_date=hi, **kwargs)
        key = digest([self.sdk, fn, args])
        label = f"{fn}-{lo}-{hi}-{key[:14]}"
        meta = self.root / (label + ".json")
        hit = meta.exists() and not refresh
        if self.replay is not None:
            i = len(self.calls)
            require(i < len(self.replay["calls"]), "回放缺请求")
            record = self.replay["calls"][i]
            require(record["request"] == key, "快照与本次请求参数不一致")
            hit = True
        elif hit:
            record = json.loads(meta.read_text())
            require(record["request"] == key, "缓存请求指纹不符")
        else:
            print("PandaData", fn, lo, hi, flush=True)
            raw = safe_call(getattr(self.api, fn), **args)
            require(isinstance(raw, pd.DataFrame), f"{fn} 无数据表")
            columns = kwargs.get("fields") or ["nature_date", "next_trade_date", "is_trade"]
            if raw.empty:
                raw = pd.DataFrame(columns=columns)
            require(set(columns) <= set(raw.columns), f"{fn} 缺少必需字段")
            raw = raw[columns].copy()
            for col in set(columns) & {
                "date",
                "info_date",
                "symbol",
                "holding_symbol",
                "report_type",
                "nature_date",
                "next_trade_date",
                "stock_symbol",
            }:
                raw[col] = raw[col].fillna("").astype(str)
            data = gzip.compress(
                raw.to_csv(index=False, lineterminator="\n").encode(), compresslevel=3, mtime=0
            )
            record = dict(
                request=key,
                fn=fn,
                lo=lo,
                hi=hi,
                fields=columns,
                rows=len(raw),
                sha256=sha(data),
                fetched_at=stamp(),
                symbol_count=len(kwargs.get("symbol", [])),
                filters={k: v for k, v in kwargs.items() if k not in ("symbol", "fields")},
            )
            atomic(self.root / (record["sha256"] + ".csv.gz"), data)
            atomic(meta, json.dumps(record, ensure_ascii=False).encode())
        fingerprint = record["sha256"]
        require(re.fullmatch("[0-9a-f]{64}", fingerprint), "非法缓存指纹")
        blob = (self.root / (fingerprint + ".csv.gz")).read_bytes()
        require(sha(blob) == fingerprint, "缓存损坏，请更换缓存目录")
        df = pd.read_csv(io.BytesIO(blob), compression="gzip", dtype=str, keep_default_na=False)
        field = "nature_date" if fn == "get_trade_cal" else "date"
        require(len(df) == record["rows"] and df[field].between(lo, hi).all(), f"{fn} 数量或日期越界")
        if "symbol" in kwargs:
            require(df.symbol.isin(kwargs["symbol"]).all(), f"{fn} 代码越界")
        self.calls.append(dict(record, cache_hit=hit))
        return df

    def calendar(self, start, end):
        first = start
        parts = []
        while start <= end:
            high = min(end, str(int(start[:4]) + 3) + "1231")
            parts.append(
                self.get("get_trade_cal", start, high, exchange="SH", is_trading_day=1, refresh=True)
            )
            start = str(int(start[:4]) + 4) + "0101"
        cal = pd.concat(parts).set_index("nature_date").sort_index()
        require(
            not cal.empty and cal.index.is_unique and cal.is_trade.astype(int).eq(1).all(),
            "日历为空或重复",
        )
        days = cal.index.tolist()
        nxt = cal.next_trade_date.tolist()
        require(
            nxt[:-1] == days[1:]
            and nxt[-1] > end
            and (pd.Timestamp(days[0]) - pd.Timestamp(first)).days < 15,
            "日历存在断档或未更新到指定日期",
        )
        require(
            all(re.fullmatch(r"\d{8}", d) for d in days + nxt)
            and pd.to_datetime(days + nxt, format=FMT, errors="coerce").notna().all(),
            "日历格式不正确",
        )
        return days, nxt[-1]

    def reports(self, q, end):
        lo, hi = month(q, end)
        fresh = hi == end and (datetime.now(CN).date() - pd.Timestamp(hi).date()).days <= 3
        h = self.get(
            "get_fund_holding_detail",
            lo,
            hi,
            holding_type="E",
            report_type=f"010{q.quarter}",
            fields=HOLD,
            refresh=fresh,
        )
        s = self.get("get_fund_industry_allocation", lo, hi, exchange="OF", fields=SECTOR, refresh=fresh)
        if hi == ((q + 1).start_time + pd.offsets.MonthEnd(0)).strftime(FMT):
            require(len(h) > 0 and len(s) > 0, f"{q} 季报持仓或行业数据整月为空")
        return h, s

    def metrics(self, q, days):
        day = max(d for d in days if d <= quarter_end(q))
        m = self.get("get_fund_performance_metrics", day, day, fields=QUALITY)
        require(0 <= (pd.Timestamp(quarter_end(q)) - pd.Timestamp(day)).days < 15, "缺少季末日历")
        require(len(m) > 0 and m.date.eq(day).all(), f"{q} 无有效业绩截面")
        return m
