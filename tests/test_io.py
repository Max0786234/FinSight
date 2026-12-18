from datetime import date
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest

from finsight import io as finsight_io
from finsight.io import atomic_write_csv, atomic_write_text, file_sha256


def _awkward_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "cik": pd.array(["0001045810", None, "320193"], dtype="string"),
            "value": [Decimal("134941333333.33333"), Decimal("-1E+3"), None],
            "ratio": [1 / 3, np.nan, 2.5],
            "count": pd.array([1, None, 3], dtype="Int64"),
            "period_end": [date(2024, 1, 31), date(2024, 4, 28), None],
            "label": ["Q4, FY2024", 'quote "x"', "naïve"],
        }
    )


def test_atomic_csv_bytes_equal_plain_to_csv(tmp_path):
    frame = _awkward_frame()
    frame.to_csv(tmp_path / "plain.csv", index=False, lineterminator="\n")
    atomic_write_csv(frame, tmp_path / "atomic.csv")
    assert (tmp_path / "plain.csv").read_bytes() == (tmp_path / "atomic.csv").read_bytes()
    assert file_sha256(tmp_path / "plain.csv") == file_sha256(tmp_path / "atomic.csv")


def test_line_endings_do_not_depend_on_the_operating_system(tmp_path):
    atomic_write_csv(pd.DataFrame({"a": [1, 2]}), tmp_path / "x.csv")
    assert (tmp_path / "x.csv").read_bytes() == b"a\n1\n2\n"


def test_failed_write_keeps_previous_file_and_leaves_no_temp(tmp_path, monkeypatch):
    target = tmp_path / "out.csv"
    atomic_write_text("previous,content\n", target)

    def explode(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(finsight_io.os, "replace", explode)
    with pytest.raises(OSError, match="disk full"):
        atomic_write_csv(_awkward_frame(), target)
    assert target.read_text(encoding="utf-8") == "previous,content\n"
    assert [path.name for path in tmp_path.iterdir()] == ["out.csv"]
