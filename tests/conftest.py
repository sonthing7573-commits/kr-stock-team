import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_dirs(tmp_path, monkeypatch):
    """테스트가 실제 state/, reports/, .env 를 건드리지 않게 경로를 바꿔치기해요."""
    import bot, dashboard, universe, news  # noqa

    st, rp = tmp_path / "state", tmp_path / "reports"
    monkeypatch.setattr(config, "STATE_DIR", st)
    monkeypatch.setattr(config, "REPORTS_DIR", rp)
    monkeypatch.setattr(config, "LOGS_DIR", tmp_path / "logs")
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(config, "DASHBOARD_PATH", tmp_path / "dashboard_kr.html")
    monkeypatch.setattr(config, "NOTIFY", False)
    monkeypatch.setattr(config, "DART_API_KEY", "")
    monkeypatch.setattr(config, "USE_FLOW", False)
    for mod, attrs in {
        bot: {"LAST_RUN": st / "last_run.json", "LEDGER": st / "ledger.json",
              "LATEST": st / "kr_latest.json", "SNAP_DIR": st / "snapshots"},
        dashboard: {"LATEST": st / "kr_latest.json", "LEDGER": st / "ledger.json",
                    "TEAM_MD": rp / "kr_team_latest.md", "BT_SUMMARY": rp / "kr_backtest_summary.json"},
        universe: {"UNIVERSE_CACHE": st / "universe.json", "NAMES_PATH": st / "names.json"},
        news: {"CORP_CODES_PATH": st / "dart_corp_codes.json"},
    }.items():
        for k, v in attrs.items():
            monkeypatch.setattr(mod, k, v)
    return tmp_path


def make_series(kind: str = "golden", days_after: int = 0, n_before: int = 400, seed: int = 0) -> pd.DataFrame:
    """크로스가 마지막 봉에서 days_after일 전에 일어나도록 만든 합성 일봉."""
    rng = np.random.default_rng(seed)
    total = 900
    t = np.arange(total)
    if kind == "golden":   # 하락 후 상승
        base = np.where(t < 450, 100 - t * 0.08, 64 + (t - 450) * 0.15)
    else:                  # 상승 후 하락
        base = np.where(t < 450, 50 + t * 0.08, 86 - (t - 450) * 0.15)
    close = base * (1 + rng.normal(0, 0.002, total))
    idx = pd.bdate_range("2020-01-01", periods=total)
    df = pd.DataFrame({"Open": close * 0.999, "High": close * 1.01, "Low": close * 0.99,
                       "Close": close, "Volume": rng.integers(1e5, 2e5, total)}, index=idx)
    import strategy
    cs = strategy.cross_series(df["Close"])
    target = 1 if kind == "golden" else -1
    pos = np.flatnonzero(cs.values == target)
    assert len(pos), "합성 데이터에 크로스가 없어요"
    cut = pos[-1] + days_after + 1
    return df.iloc[:cut]
