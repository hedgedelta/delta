"""Runs a whole model from the Lab: python model_run.py MODEL.py DATA_FOLDER. `import hd` is there for it."""
import runpy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hd  # noqa: E402

hd.ROOT = Path(sys.argv[2])
sys.argv = [sys.argv[1]]
runpy.run_path(sys.argv[0], run_name="__main__")
if not hd._shown and hd._last is not None:  # it tested but did not call show: show the test
    hd.show()
