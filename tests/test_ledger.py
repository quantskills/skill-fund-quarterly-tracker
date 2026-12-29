from pathlib import Path
import sys
from types import SimpleNamespace as Row
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ledger import leg, gate, Market, drawdown, intervals
from inputs import complete_quarters
from panda_cn import INDICES, QualityError, Source, datestr, digest

D = [f"202404{i:02}" for i in range(1, 23)]
T = "600999.SH"


def make_order(q="2024Q1", start=0, rank=1, veto=False):
    return Row(
        kind="P",
        quarter=q,
        rank=rank,
        signal=D[start - 1] if start else "20240331",
        entry=D[start],
        stock=T,
        name="样例",
        veto=veto,
    )


def market():
    data = pd.DataFrame(
        dict(
            symbol=T,
            date=D,
            open=np.arange(100.0, 122.0),
            close=np.arange(99.0, 121.0),
            limit_up=200.0,
            limit_down=10.0,
            trade_status=0,
        )
    )
    indices = pd.concat(
        [
            pd.DataFrame(
                dict(symbol=s, date=D, open=np.arange(b, b + 22), close=np.arange(b + 1, b + 23))
            )
            for s, b in zip(INDICES, [200.0, 400.0])
        ]
    )
    return Market(data, indices)


def simulate(m=None, orders=None, book="A", cost="base", calendar=D):
    orders = orders or [make_order()]
    return leg(
        m or market(), calendar, orders, book, 10, cost, "oos", sorted({x.quarter for x in orders})
    )


class Ledger(unittest.TestCase):
    def test_cost_cash_and_alignment(self):
        summary, orders, nav, qr = simulate()
        r = orders[0]
        self.assertEqual(r["exit"], D[10])
        expected = (110 / 100) * 0.9985 / 1.001 - 1
        self.assertAlmostEqual(r["net"], expected)
        self.assertAlmostEqual(r["fees"], r["qty"] * (100 * 0.001 + 110 * 0.0015))
        self.assertAlmostEqual(summary["net"], expected / 20)
        self.assertAlmostEqual(summary["csi300"], 0.05 / 20)
        self.assertAlmostEqual(summary["csi500"], 0.025 / 20)
        self.assertAlmostEqual(nav.net.iloc[0], 0.95 + 0.05 * 0.99 / 1.001)
        self.assertAlmostEqual(qr[0]["net"], expected / 10)
        self.assertAlmostEqual(nav.cash.iloc[10], nav.net.iloc[10])
        self.assertAlmostEqual(summary["mdd"], nav.net.iloc[0] - 1)

    def test_missing_entry(self):
        m = market()
        m.quote.pop((T, D[0]))
        x, orders, n, _ = simulate(m)
        self.assertEqual(orders[0]["status"], "missing_open")
        self.assertEqual(x["filled"], 0)
        self.assertAlmostEqual(n.net.iloc[-1], 1.0)

    def test_first_open_no_chasing(self):
        m = market()
        m.quote[T, D[0]] = m.quote[T, D[0]]._replace(limit_up=100.0)
        s, t, _, _ = simulate(m)
        self.assertEqual(t[0]["status"], "limit_up")
        self.assertEqual(s["blocked"], 1)
        self.assertAlmostEqual(s["csi500"], 0.0)

    def test_halt_and_limit(self):
        m = market()
        row = m.quote[T, D[0]]
        self.assertEqual(gate(row._replace(trade_status=1), "buy"), "halt")
        self.assertEqual(gate(row._replace(limit_down=np.nan), "sell"), "missing_limit")
        self.assertEqual(gate(row._replace(close=np.nan), "buy"), "")

    def test_delayed_sell_synchronizes_indexes(self):
        m = market()
        m.quote[T, D[10]] = m.quote[T, D[10]]._replace(limit_down=110.0)
        del m.quote[T, D[11]]
        s, tx, _, _ = simulate(m)
        self.assertEqual(s["delayed"], 1)
        self.assertEqual(tx[0]["exit"], D[12])
        self.assertEqual(tx[0]["blocked_exit_days"], 2)
        self.assertEqual(s["stale_closes"], 1)
        self.assertAlmostEqual(tx[0]["csi300"], 12.0 / 200)
        self.assertAlmostEqual(tx[0]["csi500"], 12.0 / 400)

    def test_pending_no_invented_exit(self):
        s, t, _, _ = simulate(calendar=D[:8])
        self.assertEqual(t[0]["status"], "open")
        self.assertEqual(t[0]["exit"], "")
        self.assertAlmostEqual(t[0]["net"], 106 / 100 / 1.001 - 1)
        self.assertEqual(s["open"], 1)
        self.assertEqual(
            simulate(orders=[make_order(start=10)], calendar=D[:8])[1][0]["status"], "pending"
        )

    def test_blocked_exit_remains_marked(self):
        m = market()
        m.quote[T, D[10]] = m.quote[T, D[10]]._replace(trade_status=1)
        summary, tx, _, _ = simulate(m, calendar=D[:11])
        self.assertEqual(tx[0]["status"], "open_blocked")
        self.assertEqual(summary["closed"], 0)

    def test_two_sleeves_and_no_reuse(self):
        tx = [make_order(), make_order("2024Q2", 1), make_order("2024Q3", 2)]
        s, t, _, _ = simulate(orders=tx)
        self.assertEqual(t[-1]["status"], "slot_busy")
        self.assertEqual(s["max_positions"], 2)
        tx = [make_order(), make_order("2024Q3", 11)]
        _, t, _, _ = simulate(orders=tx)
        self.assertAlmostEqual(t[1]["cash_before"], t[0]["value_after"])

    def test_veto_keeps_cash(self):
        tx = [make_order(veto=True)]
        self.assertEqual(simulate(orders=tx)[0]["veto"], 1)
        self.assertEqual(simulate(orders=tx, book="P")[0]["filled"], 1)

    def test_cost_sensitivity(self):
        self.assertLess(simulate(cost="double")[0]["net"], simulate()[0]["net"])
        self.assertAlmostEqual(drawdown([0.9, 1.0, 0.8]), -0.2)

    def test_asof_no_future(self):
        m = market()
        before = simulate(m, calendar=D[:10])[2]
        m.quote[T, D[10]] = m.quote[T, D[10]]._replace(open=150)
        later = simulate(m)[2]
        pd.testing.assert_frame_equal(before, later.iloc[:10])

    def test_full_common_horizon(self):
        d = pd.bdate_range("20260401", "20261229").strftime("%Y%m%d").tolist()
        self.assertEqual(complete_quarters(d, ["2026Q2", "2026Q3"], d[-1]), ["2026Q2"])
        with self.assertRaises(QualityError):
            datestr("29991231")

    def test_ci_deterministic(self):
        q = pd.DataFrame(
            [
                dict(
                    segment="oos",
                    window=20,
                    cost="base",
                    book=b,
                    quarter=str(i),
                    net=float(b == "A") * 0.02,
                    csi300=0.0,
                    csi500=0.0,
                )
                for b in "ABPR"
                for i in range(10)
            ]
        )
        pd.testing.assert_frame_equal(intervals(q), intervals(q))
        self.assertAlmostEqual(intervals(q).iloc[0].lower, 0.02)

    def test_replay_refuses_tampered_request(self):
        s = Source(".", dict(sdk="1.0.7", calls=[dict(request=digest("fake"))]))
        with self.assertRaises(QualityError):
            s.get("get_trade_cal", "20260101", "20260102")
