import os
import sys

if sys.argv[1:2] != ["update"]:  # a download started inside delta inherits this, and its log would then hold no progress
    os.environ.pop("TQDM_DISABLE", None)

from .cli import main  # noqa: E402

main()
