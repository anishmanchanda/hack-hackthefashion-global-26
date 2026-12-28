import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts"), str(ROOT / "tests")]
_tmp = tempfile.mkdtemp(prefix="mirror-test-")
os.environ["MIRROR_DB"] = _tmp + "/runs.db"
os.environ["MIRROR_SAVED_DIR"] = _tmp + "/saved"
os.environ["MIRROR_REQUESTS_PER_MINUTE"] = "0"
for k in [k for k in os.environ if k.startswith("CLOTHSY_")]:   # tests never call the real API
    del os.environ[k]
