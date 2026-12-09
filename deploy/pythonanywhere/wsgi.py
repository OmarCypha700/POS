"""PythonAnywhere: the demo on SQLite (docs/10-DEMO-HOSTING.md §8 and §9).

Copy this whole file over the WSGI configuration file that PythonAnywhere's Web tab links
to (/var/www/<you>_pythonanywhere_com_wsgi.py). It changes nothing in this repository.

It reads the settings from ~/acpos-demo.env (see acpos-demo.env.example beside this file),
so no host name or secret is written here. With FRONTEND_DIST empty it serves the API only
(the web app is on Vercel); pointed at the built app, it serves both.
"""

import os
import sys
from pathlib import Path

HOME = Path.home()
# Where you cloned the repository, and the settings file. Change only if yours differ.
BACKEND = Path(os.environ.get("ACPOS_BACKEND", HOME / "POS" / "backend"))
ENV_FILE = Path(os.environ.get("ACPOS_ENV_FILE", HOME / "acpos-demo.env"))


def read_env_file(path):
    """KEY=value lines; blank lines and # comments are skipped. Set values win."""
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


read_env_file(ENV_FILE)
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.demo")

from django.core.wsgi import get_wsgi_application  # noqa: E402

application = get_wsgi_application()
