import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "merchant-dashboard" / "tests" / "product-form.test.mjs"


def test_saving_the_product_form_unchanged_loses_nothing():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is not installed")
    r = subprocess.run([node, str(SCRIPT)], capture_output=True, encoding="utf-8", timeout=60)
    if r.returncode == 77:
        pytest.skip(r.stdout.strip())
    assert r.returncode == 0, r.stdout + r.stderr
