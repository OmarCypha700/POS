#!/usr/bin/env python
"""Demo hosting entry point (SQLite, no Docker). See docs/10-DEMO-HOSTING.md.

python demo.py serve [--seed] [--host 0.0.0.0] [--port 8000]
python demo.py seed  [--password ...]
python demo.py reset --yes [--password ...]
python demo.py manage <any manage.py command>
"""

import os
import sys

COMMANDS = {"serve": "rundemo", "seed": "seed_demo", "reset": "reset_demo"}


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.demo")
    # Flush each line even when output goes to a pipe or a hosting provider's log
    # collector, so the start-up message and the generated demo password appear at once.
    sys.stdout.reconfigure(line_buffering=True)
    sys.stderr.reconfigure(line_buffering=True)
    if len(sys.argv) < 2 or sys.argv[1] not in (*COMMANDS, "manage"):
        print(__doc__)
        sys.exit(2)
    from django.core.management import execute_from_command_line

    if sys.argv[1] == "manage":
        execute_from_command_line([sys.argv[0], *sys.argv[2:]])
    else:
        execute_from_command_line([sys.argv[0], COMMANDS[sys.argv[1]], *sys.argv[2:]])


if __name__ == "__main__":
    main()
