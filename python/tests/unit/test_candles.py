"""Candle loading and data-quality tests.

The leakage tests here matter most. A backtest that can see a bar's close before
the bar has closed produces excellent results and no profit, and the failure is
invisible unless it is tested for directly.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from goldai.core.candles import (
    TIMEFRAME_SECONDS,
    load_manifest,
    load_series,
)

# Exness servers typically run GMT+2 in winter, GMT+3 in summer.
SERVER_OFFSET = 2 * 3600
SERVER_TZ = timezone(timedelta(seconds=SERVER_OFFSET))

_HEADER = "time,open,high,low,close,tick_volume,spread,real_volume"


def write_csv(path: Path, rows: list[str]) -> Path:
    path.write_text("\n".join([_HEADER, *rows]) + "\n", encoding="utf-8")
    return path


def bar(ts: str, o: float = 100.0, h: float = 101.0, lo: float = 99.0, c: float = 100.5,
        vol: int = 10, spread: int = 25) -> str:
    return f"{ts},{o},{h},{lo},{c},{vol},{spread},0"


class TestTimezoneHandling:
    def test_server_time_is_converted_to_utc(self, tmp_path: Path) -> None:
        """Broker server time must become UTC on load, not later (risk P-5)."""
        csv_path = write_csv(tmp_path / "XAUUSD_M1.csv", [bar("2026.12.09 14:00:00")])
        series = load_series(csv_path, "XAUUSD", "M1", SERVER_OFFSET)

        assert len(series) == 1
        got = series.candles[0].open_time
        assert got.tzinfo is UTC
        # 14:00 at GMT+2 is 12:00 UTC.
        assert got == datetime(2026, 12, 9, 12, 0, tzinfo=UTC)

    def test_handles_mql5_omitting_seconds(self, tmp_path: Path) -> None:
        """MQL5's TimeToString drops ':SS' when seconds are zero."""
        csv_path = write_csv(tmp_path / "XAUUSD_M1.csv", [bar("2026.12.09 14:00")])
        series = load_series(csv_path, "XAUUSD", "M1", SERVER_OFFSET)
        assert series.candles[0].open_time == datetime(2026, 12, 9, 12, 0, tzinfo=UTC)

    def test_dst_shift_is_respected_per_export(self, tmp_path: Path) -> None:
        """A summer export (GMT+3) must not be read with the winter offset.

        The offset comes from the manifest of each export rather than being
        assumed once, which is why two exports can disagree and both be right.
        """
        csv_path = write_csv(tmp_path / "XAUUSD_M1.csv", [bar("2026.07.09 14:00:00")])
        summer = load_series(csv_path, "XAUUSD", "M1", 3 * 3600)
        winter = load_series(csv_path, "XAUUSD", "M1", 2 * 3600)
        assert summer.candles[0].open_time == datetime(2026, 7, 9, 11, 0, tzinfo=UTC)
        assert winter.candles[0].open_time == datetime(2026, 7, 9, 12, 0, tzinfo=UTC)
        assert summer.candles[0].open_time != winter.candles[0].open_time


class TestLookAheadGuard:
    """The single most consequential property in the data layer (risk S-2)."""

    def test_available_at_is_bar_close_not_bar_open(self, tmp_path: Path) -> None:
        csv_path = write_csv(tmp_path / "XAUUSD_M1.csv", [bar("2026.12.09 14:00:00")])
        candle = load_series(csv_path, "XAUUSD", "M1", SERVER_OFFSET).candles[0]
        assert candle.available_at == candle.open_time + timedelta(minutes=1)

    @pytest.mark.parametrize("timeframe", ["M1", "M5", "M15", "H1", "H4", "D1"])
    def test_available_at_matches_timeframe_duration(
        self, tmp_path: Path, timeframe: str
    ) -> None:
        csv_path = write_csv(tmp_path / f"XAUUSD_{timeframe}.csv", [bar("2026.12.09 00:00:00")])
        candle = load_series(csv_path, "XAUUSD", timeframe, SERVER_OFFSET).candles[0]
        expected = timedelta(seconds=TIMEFRAME_SECONDS[timeframe])
        assert candle.available_at - candle.open_time == expected

    def test_visible_at_excludes_the_still_open_bar(self, tmp_path: Path) -> None:
        """At a bar's open time, that bar's close is NOT yet knowable."""
        csv_path = write_csv(
            tmp_path / "XAUUSD_M1.csv",
            [bar("2026.12.09 14:00:00"), bar("2026.12.09 14:01:00"), bar("2026.12.09 14:02:00")],
        )
        series = load_series(csv_path, "XAUUSD", "M1", SERVER_OFFSET)

        # 12:01 UTC = the open of bar 2. Only bar 1 has closed.
        decision_time = datetime(2026, 12, 9, 12, 1, tzinfo=UTC)
        visible = series.visible_at(decision_time)
        assert len(visible) == 1
        assert visible[0].open_time == datetime(2026, 12, 9, 12, 0, tzinfo=UTC)

    def test_visible_at_includes_a_bar_exactly_on_its_close(self, tmp_path: Path) -> None:
        csv_path = write_csv(
            tmp_path / "XAUUSD_M1.csv", [bar("2026.12.09 14:00:00"), bar("2026.12.09 14:01:00")]
        )
        series = load_series(csv_path, "XAUUSD", "M1", SERVER_OFFSET)
        at_close = datetime(2026, 12, 9, 12, 1, tzinfo=UTC)
        assert len(series.visible_at(at_close)) == 1

    def test_visible_at_is_monotonic(self, tmp_path: Path) -> None:
        """Later decision times can never see fewer bars."""
        rows = [bar(f"2026.12.09 14:{m:02d}:00") for m in range(10)]
        series = load_series(write_csv(tmp_path / "X_M1.csv", rows), "X", "M1", SERVER_OFFSET)
        counts = [
            len(series.visible_at(datetime(2026, 12, 9, 12, m, tzinfo=UTC)))
            for m in range(12)
        ]
        assert counts == sorted(counts)


class TestQualityDetection:
    def test_detects_duplicate_timestamps(self, tmp_path: Path) -> None:
        csv_path = write_csv(
            tmp_path / "X_M1.csv",
            [bar("2026.12.09 14:00:00"), bar("2026.12.09 14:00:00"), bar("2026.12.09 14:01:00")],
        )
        report = load_series(csv_path, "X", "M1", SERVER_OFFSET).quality
        assert report.duplicates == 1
        assert report.bars == 2
        assert not report.ok
        assert "duplicate" in report.blocking_issues[0]

    def test_detects_out_of_order_timestamps(self, tmp_path: Path) -> None:
        csv_path = write_csv(
            tmp_path / "X_M1.csv",
            [bar("2026.12.09 14:00:00"), bar("2026.12.09 14:05:00"), bar("2026.12.09 14:02:00")],
        )
        report = load_series(csv_path, "X", "M1", SERVER_OFFSET).quality
        assert report.out_of_order == 1
        assert not report.ok

    def test_detects_impossible_ohlc(self, tmp_path: Path) -> None:
        """high < low is a corrupt bar, not a market event."""
        csv_path = write_csv(
            tmp_path / "X_M1.csv",
            [bar("2026.12.09 14:00:00", o=100, h=98, lo=99, c=100)],
        )
        report = load_series(csv_path, "X", "M1", SERVER_OFFSET).quality
        assert report.invalid_ohlc == 1
        assert not report.ok

    def test_detects_gaps_and_ranks_them(self, tmp_path: Path) -> None:
        csv_path = write_csv(
            tmp_path / "X_M1.csv",
            [
                bar("2026.12.09 14:00:00"),
                bar("2026.12.09 14:01:00"),
                bar("2026.12.09 14:11:00"),  # 9 missing
                bar("2026.12.09 14:14:00"),  # 2 missing
            ],
        )
        report = load_series(csv_path, "X", "M1", SERVER_OFFSET).quality
        assert len(report.gaps) == 2
        assert report.gaps[0][2] == 9  # largest first
        assert report.gaps[1][2] == 2
        # Gaps alone are not blocking — weekends are gaps.
        assert report.ok

    def test_gaps_are_not_blocking(self, tmp_path: Path) -> None:
        """Weekend and session closures are normal and must not block a series."""
        csv_path = write_csv(
            tmp_path / "X_M1.csv",
            [bar("2026.12.11 22:00:00"), bar("2026.12.14 01:00:00")],  # a weekend
        )
        report = load_series(csv_path, "X", "M1", SERVER_OFFSET).quality
        assert report.gaps
        assert report.ok
        assert report.coverage_pct < 1.0

    def test_contiguous_series_is_full_coverage(self, tmp_path: Path) -> None:
        rows = [bar(f"2026.12.09 14:{m:02d}:00") for m in range(60)]
        csv_path = write_csv(tmp_path / "X_M1.csv", rows)
        report = load_series(csv_path, "X", "M1", SERVER_OFFSET).quality
        assert report.bars == 60
        assert report.coverage_pct == pytest.approx(100.0)
        assert report.gaps == []
        assert report.ok

    def test_empty_series_is_blocking(self, tmp_path: Path) -> None:
        report = load_series(write_csv(tmp_path / "X_M1.csv", []), "X", "M1", SERVER_OFFSET).quality
        assert report.bars == 0
        assert not report.ok
        assert "no bars" in report.blocking_issues

    def test_counts_zero_volume_bars(self, tmp_path: Path) -> None:
        """Zero tick volume is suspicious but not corrupt, so it is counted only."""
        csv_path = write_csv(
            tmp_path / "X_M1.csv", [bar("2026.12.09 14:00:00", vol=0), bar("2026.12.09 14:01:00")]
        )
        report = load_series(csv_path, "X", "M1", SERVER_OFFSET).quality
        assert report.zero_volume == 1
        assert report.ok

    def test_preserves_spread_for_the_cost_model(self, tmp_path: Path) -> None:
        """Measured spread is what the backtest cost model needs (risk F-3)."""
        csv_path = write_csv(tmp_path / "X_M1.csv", [bar("2026.12.09 14:00:00", spread=37)])
        assert load_series(csv_path, "X", "M1", SERVER_OFFSET).candles[0].spread == 37

    def test_rejects_unknown_timeframe(self, tmp_path: Path) -> None:
        csv_path = write_csv(tmp_path / "X_M1.csv", [bar("2026.12.09 14:00:00")])
        with pytest.raises(ValueError, match="unknown timeframe"):
            load_series(csv_path, "X", "M7", SERVER_OFFSET)


class TestManifest:
    def test_loads_resolved_and_unresolved_symbols(self, tmp_path: Path) -> None:
        manifest_path = tmp_path / "manifest.json"
        manifest_path.write_text(
            json.dumps(
                {
                    "server_gmt_offset_sec": 7200,
                    "broker": "Exness Technologies Ltd",
                    "server": "Exness-MT5Trial",
                    "symbols": [
                        {
                            "pattern": "XAUUSD",
                            "resolved": True,
                            "symbol": "XAUUSDm",
                            "digits": 2,
                            "series": [
                                {"timeframe": "M1", "file": "XAUUSDm_M1.csv", "bars": 100},
                                {"timeframe": "H1", "file": "XAUUSDm_H1.csv", "bars": 50},
                            ],
                        },
                        {"pattern": "USOIL", "resolved": False, "series": []},
                    ],
                }
            ),
            encoding="utf-8",
        )
        manifest = load_manifest(manifest_path)
        assert manifest.server_gmt_offset_sec == 7200
        assert manifest.server_tz.utcoffset(None) == timedelta(hours=2)
        assert "XAUUSDm" in manifest.symbols
        assert manifest.series_for("XAUUSDm") == ["M1", "H1"]
        assert manifest.unresolved == ("USOIL",)
