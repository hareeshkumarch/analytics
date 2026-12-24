import os
import sys

os.environ.setdefault("TESTING", "1")
os.environ.setdefault("WORKSPACE_DAILY_RUN_LIMIT", "off")

from app.evaluation import faults, suite  # noqa: E402

COMMANDS = {"faults": faults.main}

arguments = sys.argv[1:]
sys.exit(COMMANDS[arguments[0]](arguments[1:]) if arguments[:1] and arguments[0] in COMMANDS else suite.main(arguments))
