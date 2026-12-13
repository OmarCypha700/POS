"""--report and --explanations, shared by the commands that reconcile a package."""

import os
from pathlib import Path

from django.core.management.base import CommandError

from apps.migration import report


def add_arguments(parser, *, explanations=True):
    parser.add_argument(
        "--report",
        metavar="FILE.json",
        help="write the reconciliation report here, and a page to print beside it",
    )
    if explanations:
        parser.add_argument(
            "--explanations",
            metavar="FILE.json",
            help="why each difference that isn't money is all right, and who approved it",
        )


def check(path):
    """Before any work: a report that couldn't be written afterwards is refused now."""
    if not path:
        return
    target = Path(path)
    folder = target.parent
    if target.suffix.lower() != ".json" or not folder.is_dir() or not os.access(folder, os.W_OK):
        raise CommandError(
            "--report needs a .json file in a folder this command can write to (on the shared "
            "cloud: /srv/acpos/moves)."
        )


def explanations(path):
    try:
        return report.read_explanations(path)
    except ValueError as exc:
        raise CommandError(str(exc)) from exc


def write(command, data, path):
    if not (path and data):
        return
    try:
        report.write(data, path)
    except OSError as exc:
        # The work is already done or already refused: say so, don't replace that news.
        command.stdout.write(
            f"The report could not be written ({exc}). What the command did stands. Write a "
            f"kept report again with: move_report {data['tenant_id']} FILE.json"
        )
        return
    command.stdout.write(f"Report written to {path}, with a page to print beside it.")
