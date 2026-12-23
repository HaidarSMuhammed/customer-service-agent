import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from shop.generate import generate  # noqa: E402


@pytest.fixture
def db(tmp_path):
    return generate(tmp_path / "shop.db")
