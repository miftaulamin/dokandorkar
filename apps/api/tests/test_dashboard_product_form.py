import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "merchant-dashboard" / "tests"


@pytest.mark.parametrize("script", ["product-form.test.mjs", "shop-settings.test.mjs", "delivery.test.mjs", "login.test.mjs", "banners.test.mjs"])
def test_dashboard_page_in_chrome(script):
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is not installed")
    r = subprocess.run([node, str(SCRIPTS / script)], capture_output=True, encoding="utf-8", timeout=60)
    if r.returncode == 77:
        pytest.skip(r.stdout.strip())
    assert r.returncode == 0, r.stdout + r.stderr
