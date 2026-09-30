from pathlib import Path

import pytest

from finsight.standardization.dataset import build_financial_dataset


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def financial_dataset():
    return build_financial_dataset(ROOT)