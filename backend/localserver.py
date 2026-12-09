#!/usr/bin/env python
r"""Local multi-till server entry point (PostgreSQL, one business). See docs/17-LOCAL-SERVER.md.

python localserver.py setup --business "..." --owner "..." --email ... [--licence FILE]
    (setup takes --plan instead of --licence while licences are off; docs/17-LOCAL-SERVER.md)
python localserver.py serve [--host 0.0.0.0] [--port 8000]
python localserver.py backup [--dir D:\POS-backups] [--keep 14]
python localserver.py restore <file.dump> [--yes]
python localserver.py status
python localserver.py check-in                 (daily: health out, licence in; also a task)
python localserver.py certificates --name pos.local --ip 192.168.1.10 [--new-authority]
python localserver.py install [--dry-run] [--backup-at 02:00]   (as administrator)
python localserver.py start | stop                               (as administrator)
python localserver.py update [--dry-run]                          (as administrator)
python localserver.py uninstall [--dry-run]                       (as administrator; data kept)
python localserver.py manage verify_audit <audit-export.zip>          (check an audit export)
python localserver.py manage reset_two_step <email or phone>  (two-step sign-in, paused for now)
python localserver.py manage <any manage.py command>
"""

import os
import sys

COMMANDS = {
    "setup": "setup_local",
    "serve": "serve_local",
    "backup": "backup_local",
    "restore": "restore_local",
    "status": "local_status",
    "check-in": "check_in",
    "certificates": "certificates_local",
    "install": "install_local",
    "uninstall": "uninstall_local",
    "update": "update_local",
}
SERVICE_ACTIONS = ("start", "stop")


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.local")
    sys.stdout.reconfigure(line_buffering=True)
    sys.stderr.reconfigure(line_buffering=True)
    if len(sys.argv) < 2 or sys.argv[1] not in (*COMMANDS, *SERVICE_ACTIONS, "manage"):
        print(__doc__)
        sys.exit(2)
    from django.core.management import execute_from_command_line

    if sys.argv[1] in SERVICE_ACTIONS:
        execute_from_command_line([sys.argv[0], "service_local", *sys.argv[1:]])
    elif sys.argv[1] == "manage":
        execute_from_command_line([sys.argv[0], *sys.argv[2:]])
    else:
        execute_from_command_line([sys.argv[0], COMMANDS[sys.argv[1]], *sys.argv[2:]])


if __name__ == "__main__":
    main()
