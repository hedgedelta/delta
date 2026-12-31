"""A scheduled update on Windows, where no window is open: `pythonw -m hedgedelta.job update --quick --out ...`. The output goes to logs/update.log."""
import os
import sys

from .update import PROJECT

if __name__ == "__main__":
    (PROJECT / "logs").mkdir(exist_ok=True)
    sys.stdout = sys.stderr = (PROJECT / "logs" / "update.log").open("a", encoding="utf-8", buffering=1)
    os.environ["TQDM_DISABLE"] = "1"
    from . import cli, system

    system.stay_awake()
    cli.main(sys.argv[1:])
