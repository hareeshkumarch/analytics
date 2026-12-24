import os
import sys

os.environ.setdefault("TESTING", "1")
os.environ.setdefault("WORKSPACE_DAILY_RUN_LIMIT", "off")

from app.evaluation.suite import main  # noqa: E402

sys.exit(main())
