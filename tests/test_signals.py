from pathlib import Path
import sys
import unittest

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from panda_cn import HOLD, SECTOR, QualityError
from signals import first_report, representatives, quality, signals
from run import prepare_lists

Q = pd.Period("2024Q1")
DAYS = ["20240329", "20240418", "20240419", "20240422", "20240423"]
F = [f"{i:06}.OF" for i in range(1, 17)]
TICKER = "600000.SH"


def frames(previous):
    holds, ind = [], []
    for i, f in enumerate(F):
        date = "20240119" if previous else ("20240419" if i != 1 else "20240420")
        period = "20231231" if previous else "20240331"
        ind.append([f, date, period, "行业投资合计", "证监会行业2012", ".7", "综合投资"])
        for j in range(10):
            stock = TICKER if j == 0 and (not previous or i >= 6) else f"{600100+10*i+j:06}.SH"
            shr = 80 if i in [6, 7, 8] and j == 0 and not previous else 100
            ratio = 3.5 if previous else 3.0
            holds.append(
                [date, f, stock, "名称", shr, ratio, period, "0104" if previous else "0101", 5000.0]
            )
    return pd.DataFrame(holds, columns=HOLD), pd.DataFrame(ind, columns=SECTOR)


def metric():
    return pd.DataFrame(
        dict(
            date="20240329",
            symbol=F,
            sharpe_1year=range(16, 0, -1),
            alpha_1year=range(16, 0, -1),
            max_drawdown_1year=range(-1, -17, -1),
        )
    )


def fixture(h=None, cut="20240423", prev=None, metrics=None):
    cur, s = frames(False)
    old = first_report(Q - 1, *(prev if prev is not None else frames(True)), cut)
    now = first_report(Q, h if h is not None else cur, s, cut)
    days = [d for d in DAYS if d <= cut]
    nxt = next((d for d in DAYS if d > cut), "20240424")
    return signals(Q, old, now, metric() if metrics is None else metrics, days, nxt)


class Signals(unittest.TestCase):
    def test_weekend(self):
        e, t, s = fixture()
        self.assertTrue((e.entry == "20240422").all())
        self.assertTrue((t.filed <= t.signal).all())
        self.assertTrue((t.prior_filed < t.metric_date).all())
        self.assertEqual(s["elite_funds"], 4)

    def test_independent_of_later_report(self):
        a, _, _ = fixture(cut="20240419")
        b, _, _ = fixture()
        pd.testing.assert_frame_equal(a.reset_index(drop=True), b.reset_index(drop=True))
        self.assertEqual(a[a.kind == "P"].votes.item(), 3)

    def test_weekend_second_vote(self):
        h, _ = frames(False)
        h.loc[h.symbol.isin(F[2:4]) & h.holding_symbol.eq(TICKER), "ratio"] = 2.99
        a, _, _ = fixture(h, "20240419")
        b, t, _ = fixture(h)
        self.assertFalse(a.kind.eq("P").any())
        self.assertEqual(b[b.kind == "P"].signal.item(), "20240420")
        self.assertEqual(b[b.kind == "P"].entry.item(), "20240422")
        self.assertEqual(len(t[t.kind == "P"]), 2)

    def test_same_day_risk_priority(self):
        e, t, _ = fixture()
        self.assertTrue(e.loc[e.kind == "P", "veto"].item())
        self.assertEqual(len(t[t.kind == "R"]), 3)
        self.assertAlmostEqual(e.loc[e.kind == "R", "cut_share"].item(), 0.3)
        a = prepare_lists(e, t, DAYS[:3], "20240422")
        self.assertEqual(a["buy_pool"].action.item(), "冲突留现金")

    def test_later_cut_cannot_revoke_entry(self):
        h, _ = frames(False)
        h.loc[h.symbol == F[6], "date"] = "20240423"
        e, _, _ = fixture(h)
        self.assertTrue(e.kind.eq("R").any())
        self.assertFalse(e.loc[e.kind == "P", "veto"].item())

    def test_missing_is_not_sale(self):
        h, _ = frames(False)
        h.loc[(h.symbol == F[6]) & (h.holding_symbol == TICKER), "holding_symbol"] = "600988.SH"
        self.assertFalse(fixture(h)[0].kind.eq("R").any())

    def test_share_and_weight(self):
        for col, val in [("hold_volume", 81.0), ("ratio", 3.01)]:
            h, _ = frames(False)
            h.loc[(h.symbol == F[7]) & (h.holding_symbol == TICKER), col] = val
            self.assertFalse(fixture(h)[0].kind.eq("R").any())

    def test_no_semiannual_or_wrong_period(self):
        for col, val in [("info_date", "20240330"), ("report_type", "0105"), ("date", "20240331")]:
            h, s = frames(False)
            h[col] = val
            self.assertTrue(first_report(Q, h, s, "20240423").positions.empty)

    def test_duplicate_share_class(self):
        h, i = frames(True)
        h.loc[h.symbol == F[1], "holding_symbol"] = h.loc[h.symbol == F[0], "holding_symbol"].values
        x, _ = representatives(first_report(Q - 1, h, i, "20240423"))
        self.assertTrue(F[0] in x.fund.values and F[1] not in x.fund.values)

    def test_prior_sector_gate(self):
        h, i = frames(True)
        i.loc[1, "ratio"] = "0.49"
        i.loc[2, "invest_type"] = "指数投资"
        i.loc[3, "date"] = "20240120"
        self.assertEqual(fixture(prev=(h, i))[2]["prior_unique"], 13)

    def test_earliest_version(self):
        h, s = frames(False)
        late = h.copy()
        late.date = "20240423"
        late.ratio = 0.0
        self.assertEqual(fixture(pd.concat([late, h]))[0].shape, fixture()[0].shape)

    def test_incomplete_or_ambiguous(self):
        h, s = frames(False)
        h.loc[0, "market_value"] = 0.0
        h.loc[11, "holding_symbol"] = h.loc[10, "holding_symbol"]
        self.assertEqual(first_report(Q, h, s, "20240423").stats["complete_ten"], 14)

    def test_future_metrics_rejected(self):
        m = metric()
        m.date = "20240401"
        with self.assertRaises(QualityError):
            fixture(metrics=m)

    def test_perf_universe_fixed(self):
        h, _ = frames(False)
        self.assertEqual(fixture(h[h.symbol.isin(F[:6])])[2]["scored"], 16)
        m = metric()
        m.loc[0, "alpha_1year"] = None
        self.assertNotIn(F[0], quality(F, m, Q).index)

    def test_waiting(self):
        e, t, _ = fixture(cut="20240418")
        self.assertTrue(e.empty and t.empty)
        self.assertTrue(prepare_lists(e, t, DAYS[:2], "20240419")["next_open"].empty)
