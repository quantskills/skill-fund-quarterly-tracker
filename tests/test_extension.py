from pathlib import Path
from unittest.mock import patch
import sys
import unittest
import pandas as pd
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from disclosure import (
    tag,
    classify,
    calendar_years,
    trade,
    compare_groups,
    compare_wait,
    difference,
    boundaries,
)
from test_ledger import market, make_order, D, T
from ledger import leg
from panda_cn import QualityError


class DisclosureTests(unittest.TestCase):
    def test_boundaries(self):
        self.assertEqual(classify(1.0, True), ("double", "double_high"))
        self.assertEqual(classify(0.9999, False), ("other", "other_low"))
        self.assertEqual(classify(np.nan, True), ("unknown", "unknown"))

    def test_weekend_label_excludes_monday_and_has_known_denominator(self):
        days = pd.bdate_range("2023-01-01", "2024-04-22").strftime("%Y%m%d").tolist()
        e = pd.DataFrame(
            [
                dict(
                    signal="20240420",
                    entry="20240422",
                    quarter="2024Q1",
                    kind="P",
                    stock=T,
                    previous_holders=2,
                )
            ]
        )
        counts = pd.DataFrame([dict(quarter="2024Q1", prior_unique=200)])

        def fetch(_src, _stocks, a, b, cal):
            self.assertLess(cal[b], "20240422")
            return pd.DataFrame(
                [dict(date=d, symbol=T, close=20 if d == "20240419" else 10) for d in cal[a : b + 1]]
            )

        with patch("disclosure.prices_for", fetch):
            x = tag(None, e, counts, days).iloc[0]
        self.assertEqual(x.observation, "20240419")
        self.assertEqual(x.state, "double_high")
        self.assertAlmostEqual(x.since_period, 1.0)
        self.assertEqual(x.prior_date, days[-252])

    def test_missing_prior_close_is_unknown(self):
        days = pd.bdate_range("2023-01-01", "2024-04-22").strftime("%Y%m%d").tolist()
        e = pd.DataFrame(
            [
                dict(
                    signal="20240420",
                    entry="20240422",
                    quarter="2024Q1",
                    kind="P",
                    stock=T,
                    previous_holders=1,
                )
            ]
        )
        counts = pd.DataFrame([dict(quarter="2024Q1", prior_unique=1000)])
        with patch(
            "disclosure.prices_for", return_value=pd.DataFrame(columns=["date", "symbol", "close"])
        ):
            x = tag(None, e, counts, days).iloc[0]
        self.assertTrue(pd.isna(x.past250))
        self.assertEqual(x.runup, "unknown")

    def test_calendar_year_is_by_signal_and_deduplicated(self):
        df = pd.DataFrame(dict(stock=[T, T, T], signal=["20240712", "20240420", "20250120"]))
        cal = ["20241231", "20250102", "20251231", "20260105"]
        a = list(calendar_years(df, cal))
        self.assertEqual(len(a), 1)
        year, g, i, j = a[0]
        self.assertEqual(year, "2024")
        self.assertEqual(g.signal.tolist(), ["20240420"])
        self.assertEqual((cal[i], cal[j]), ("20250102", "20260105"))
        self.assertFalse(list(calendar_years(df, cal[:-1])))

    def test_250_requires_all_same_quarter_signals(self):
        days = pd.bdate_range("2024-04-01", periods=251).strftime("%Y%m%d").tolist()
        g = pd.DataFrame(
            dict(quarter=["2024Q1"] * 2, stock=["a", "b"], entry=days[:2], signal=["20240331"] * 2)
        )
        self.assertFalse(list(boundaries(None, g, days)))
        with patch("disclosure.prices_for", return_value=pd.DataFrame()):
            self.assertEqual(len(list(boundaries(None, g.head(1), days))), 1)

    def test_wait_has_distinct_price_and_equal_exit_control(self):
        m = market()
        x = make_order()
        p = trade(x, m, D, 5, 20, "20", 5, "same_exit")
        self.assertEqual((p["entry"], p["exit"]), (D[5], D[20]))
        self.assertAlmostEqual(p["net"], 120 * 0.9985 / (105 * 1.001) - 1)
        self.assertAlmostEqual(p["csi500"], 420 / 405 - 1)
        with self.assertRaises(QualityError):
            trade(x, m, D, 5, 22, "20")

    def test_wait_blocked_buys_keep_cash(self):
        m = market()
        m.quote[T, D[5]] = m.quote[T, D[5]]._replace(limit_up=105)
        p = trade(make_order(), m, D, 5, 20, "20", 5)
        self.assertEqual((p["status"], p["net"], p["csi300"]), ("limit_up", 0, 0))

    def test_unresolved_never_counts_as_flat(self):
        m = market()
        del m.quote[T, D[-1]]
        result = trade(make_order(), m, D, 0, len(D) - 1, "20")
        self.assertEqual(result["status"], "unresolved")
        self.assertTrue(np.isnan(result["net"]))

    def test_alarm_on_purchase_date_waits_a_day(self):
        x = make_order()
        m = market()
        alerts = {(x.quarter, T): (D[0], D[1])}
        m.quote[T, D[1]] = m.quote[T, D[1]]._replace(limit_down=101.0)
        _, tx, _, _ = leg(m, D, [x], "A", 20, "base", "oos", [x.quarter], alarms=alerts)
        self.assertEqual(tx[0]["exit"], D[2])
        _, tx, _, _ = leg(m, D, [x], "A", 20, "base", "oos", [x.quarter])
        self.assertEqual(tx[0]["exit"], D[20])

    def test_paired_groups_use_only_common_quarters(self):
        a = pd.DataFrame(
            dict(
                horizon=["20"] * 3,
                period=["1", "1", "2"],
                status=["closed"] * 3,
                runup=["double", "other", "other"],
                state=["double_high", "other_low", "other_low"],
                high_breadth=[True, False, False],
                net=[0.2, 0.1, 0.8],
                excess300=[0.1, 0, 0.7],
                excess500=[0.1, 0, 0.7],
            )
        )
        _, g, c = compare_groups(a)
        r = c[c.left.eq("double")].iloc[0]
        self.assertEqual(r.periods, 1)
        self.assertAlmostEqual(r.excess500, 0.1)
        self.assertTrue(pd.isna(r.loo_min500))
        self.assertAlmostEqual(g[g.group.eq("all")].net.item(), (0.15 + 0.8) / 2)

    def test_wait_selection_is_explicit(self):
        d = pd.DataFrame(
            dict(
                quarter=["2024Q1"] * 4,
                stock=["a", "b"] * 2,
                delay=[0, 0, 5, 5],
                rule=["hold"] * 4,
                status=["closed", "closed", "closed", "halt"],
                net=[0.01, 0.03, 0.02, 0],
                excess300=[0.01, 0.03, 0.02, 0],
                excess500=[0.01, 0.03, 0.02, 0],
            )
        )
        total, _ = compare_wait(d)
        self.assertEqual(total.n.tolist(), [2, 1])
        self.assertAlmostEqual(total.net.iloc[0], -0.01)
        self.assertAlmostEqual(total.net.iloc[1], 0.01)
        with self.assertRaises(QualityError):
            compare_wait(d.head(3))

    def test_leave_one_out_is_not_point_estimate(self):
        g = pd.DataFrame(dict(net=[0.01, 0.07, 0.01], excess300=[0] * 3, excess500=[0.02, -0.01, 0.11]))
        d = difference(g)
        self.assertAlmostEqual(d["loo_min500"], 0.005)
        self.assertAlmostEqual(d["loo_max500"], 0.065)

    def test_context_keeps_the_frozen_actions(self):
        from test_signals import fixture, DAYS
        from run import prepare_lists
        from reading import context

        e, t, c = fixture()
        original = prepare_lists(e, t, DAYS[:3], "20240422")
        for kind in ("buy_pool", "risk_pool", "next_open"):
            g = original[kind]
            g["state"] = "double_high"
            g["runup"] = "double"
            g["high_breadth"] = True
            g["observation"] = "20240419"
            g["past250"] = 1.1
            g["since_period"] = -0.08
            g["breadth"] = 0.10
        html, notes = context(*(original[k] for k in ("buy_pool", "risk_pool", "next_open")))
        self.assertIn("110.00%", html)
        self.assertIn("已翻倍 1 只", notes[0])
        self.assertEqual(original["buy_pool"].action.item(), "冲突留现金")

    def test_skip_is_cash_and_wait_changes_both_dates(self):
        from disclosure import scenarios
        import numpy as np

        days = pd.bdate_range("2024-04-01", periods=42).strftime("%Y%m%d").tolist()
        p = pd.DataFrame(
            dict(
                symbol=T,
                date=days,
                open=100 + np.arange(len(days)),
                close=101 + np.arange(len(days)),
                limit_up=200,
                limit_down=50,
                trade_status=0,
            )
        )
        from panda_cn import INDICES
        from ledger import Market

        idx = pd.concat(
            [pd.DataFrame(dict(symbol=s, date=days, open=100.0, close=100.0)) for s in INDICES]
        )
        x = make_order()
        m, tx, nav, q = leg(Market(p, idx), days, [x], "A", 20, "base", "oos", [x.quarter])
        pick = pd.DataFrame([dict(**vars(x), in_ten=True, runup="double", high_breadth=True)])
        out = scenarios(p, idx, dict(nav=nav, quarterly=pd.DataFrame(q), buy_pool=pick))
        summary = out["decisions"].set_index("scenario")
        self.assertEqual(summary.loc["skip_both", "filled"], 0)
        self.assertEqual(summary.loc["skip_double", "changed"], 1)
        self.assertAlmostEqual(summary.loc["skip_double", "net"], 0)
        self.assertAlmostEqual(summary.loc["original", "net"], m["net"])
        lag = out["decision_orders"].query('scenario=="wait_10"').iloc[0]
        self.assertEqual((lag.entry, lag.exit), (days[10], days[30]))

    def test_parallel_periods_are_years_only_for_calendar_test(self):
        from disclosure import calendar_years

        g = pd.DataFrame(dict(stock=[T, T], signal=["20240415", "20250401"]))
        years = list(calendar_years(g, ["20250102", "20260105", "20270104"]))
        self.assertEqual([x[0] for x in years], ["2024", "2025"])
