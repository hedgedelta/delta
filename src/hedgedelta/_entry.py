"""The commands `delta`, `delta-admin` and `hedgedelta` that pip installs.

delta reads and writes UTF-8 everywhere; on Windows Python only does that in its UTF-8 mode, so the command starts Python again in that
mode when it is off, as the delta.bat of the source copy does with PYTHONUTF8=1."""
from __future__ import annotations

import os
import subprocess
import sys


def _again(module: str) -> int | None:
    if sys.flags.utf8_mode:
        return None
    env = {**os.environ, "PYTHONUTF8": "1"}
    try:
        return subprocess.call([sys.executable, "-X", "utf8", "-P", "-m", module, *sys.argv[1:]], env=env)
    except KeyboardInterrupt:
        return 130


def delta() -> None:
    code = _again("hedgedelta.app")
    if code is not None:
        sys.exit(code)
    from hedgedelta import app

    sys.exit(app.main())


def admin() -> None:
    code = _again("hedgedelta.admin")
    if code is not None:
        sys.exit(code)
    from hedgedelta import admin as a

    sys.exit(a.main(sys.argv[1:]))
