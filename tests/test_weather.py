import numpy as np
import pandas as pd
import pytest

import paper_tracker
from brain import weather as W


def test_edges_match_kalshi_settlement():
    sure = lambda kind, high: W.prob(kind, 60.0, 60.0 if kind == "less" else 61.0, high, 0.01) > 0.5
    assert not sure("greater", 60) and sure("greater", 61)
    assert not sure("less", 60) and sure("less", 59)
    assert sure("between", 60) and sure("between", 61) and not sure("between", 62) and not sure("between", 59)


def test_a_full_set_of_contracts_adds_to_one():
    p = [W.prob("less", np.nan, 60, 62, 3), W.prob("between", 60, 61, 62, 3), W.prob("between", 62, 63, 62, 3), W.prob("greater", 63, np.nan, 62, 3)]
    assert sum(p) == pytest.approx(1)


def errors(size=3.0, days=40):
    d = pd.date_range("2026-11-01", periods=days).strftime("%Y-%m-%d")
    return pd.DataFrame([(s, x, size + (-1) ** i) for i, x in enumerate(d) for s in ("A", "B")], columns=["series", "target_date", "error"])


def test_correction_removes_a_steady_bias_and_learns_the_spread():
    bias, sigma = W.fit(errors(), "2026-12-15")
    assert bias["A"] == pytest.approx(3, abs=0.1) and 0.95 < sigma < 1.15


def test_correction_never_uses_the_day_itself_or_later():
    e = errors()
    cheat = pd.concat([e, pd.DataFrame([("A", "2026-12-15", 50.0), ("A", "2026-12-20", 50.0)], columns=e.columns)])
    assert W.fit(cheat, "2026-12-15") == W.fit(e, "2026-12-15")


def test_too_little_history_gives_no_opinion():
    bias, sigma = W.fit(errors(days=5), "2026-12-15")
    assert bias == {} and np.isnan(sigma) and np.isnan(W.prob("greater", 60, np.nan, 61, sigma))


def test_morning_snapshot_does_not_know_yesterdays_high():
    s = pd.DataFrame({"snapshot_utc": ["2026-12-15T14:00:00Z", "2026-12-15T23:00:00Z"]})  # 9 AM and 6 PM Eastern
    assert list(W.known_day(s)) == ["2026-12-14", "2026-12-15"]


def test_old_bets_are_frozen(tmp_path, monkeypatch):
    f = tmp_path / "t.csv"
    pd.DataFrame({"target_date": ["2026-12-22", "2026-12-23"], "won": [1, 1], "pnl": [0.5, 0.5]}).to_csv(f, index=False)
    monkeypatch.setattr(paper_tracker, "TRADES_CSV", str(f))
    assert list(paper_tracker.old_trades().target_date) == ["2026-12-22"]
