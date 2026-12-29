from pathlib import Path
import sys
import tempfile
import unittest
import json
import pandas as pd
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from inputs import status_check
from ledger import review
from run import prepare_lists, esc_cell
from report import render
from test_signals import fixture, DAYS
from panda_cn import datestr, QualityError


class LocalReview(unittest.TestCase):
    def test_status_uses_no_unadjusted_prices(self):
        class Mock:
            def get(inner, fn, lo, hi, **kw):
                self.assertEqual(fn, "get_stock_daily")
                self.assertEqual(kw["fields"], ["date", "symbol", "trade_status"])
                return pd.DataFrame([dict(date="20240102", symbol="600000.SH", trade_status="0")])

        df = pd.DataFrame(
            dict(
                symbol=["600000.SH"] * 2,
                date=["20240102", "20240103"],
                open=[8.0, 9.0],
                trade_status=[np.nan, 1.0],
            )
        )
        z, count = status_check(Mock(), df)
        self.assertEqual(z.trade_status.tolist(), [0, 1])
        self.assertEqual(z.open.tolist(), [8.0, 9.0])
        self.assertEqual(count["recovered"], 1)
        self.assertTrue(pd.isna(df.trade_status.iloc[0]))

    def test_empty_day_report(self):
        e, t, c = fixture(cut="20240418")
        tables = prepare_lists(e, t, DAYS[:2], "20240419")
        tables["coverage"] = pd.DataFrame([c])
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            render(
                dict(
                    quarter="2024Q1",
                    as_of="20240418",
                    next_open="20240419",
                    mode="daily",
                    input_sha256="test",
                    version="test",
                ),
                tables,
                dict(windows=[]),
                dest,
            )
            self.assertIn("等待披露", json.loads((dest / "report.json").read_text())["headline"])

    def test_unsafe_csv_text(self):
        self.assertTrue(esc_cell("  =sum(1)").startswith("'"))
        self.assertEqual(esc_cell(-1.2), -1.2)

    def test_no_decision_without_ten_quarters(self):
        df = pd.DataFrame(
            [
                dict(
                    segment="oos",
                    book=b,
                    cost=c,
                    window=h,
                    net=float(b == "A"),
                    mdd=-0.1,
                    excess300=0.1,
                    excess500=0.1,
                    quarters=9,
                    pending=0,
                    open=0,
                    veto=0,
                    wins=1,
                    closed=1,
                )
                for b in "ABPR"
                for c in ("base", "double")
                for h in [10, 20, 60]
            ]
        )
        bands = pd.DataFrame(
            [dict(window=h, pair=s, lower=0.1) for h in [10, 20, 60] for s in ["A-B", "A-300", "A-500"]]
        )
        self.assertFalse(review(df, bands)["pass"])
        df.quarters = 10
        self.assertTrue(review(df, bands)["pass"])
        bands.loc[bands.window.eq(20), "lower"] = -0.1
        self.assertFalse(review(df, bands)["pass"])

    def test_bad_date(self):
        for day in ["20261321", "2024-21-03", "2024041", "20-24-04-18"]:
            with self.assertRaises(QualityError):
                datestr(day)
