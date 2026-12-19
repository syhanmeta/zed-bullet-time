import gc
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, ".deps")):
    if p not in sys.path:
        sys.path.insert(0, p)


@pytest.fixture
def tk_cleanup():
    """Finalize destroyed Tk widget cycles on the GUI thread, before HTTP worker tests."""
    yield
    gc.collect()
