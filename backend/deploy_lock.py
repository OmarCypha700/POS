"""Write requirements.lock: the exact packages, with checksums, that the Linux server image
installs (step 8.1, ADR-055).

    python deploy_lock.py            rewrite requirements.lock
    python deploy_lock.py --check    exit 1 if requirements.lock is out of date

The versions are the ones installed in this environment (the ones the tests ran on), so the
image runs what was tested. Packages only Linux needs (gunicorn) are resolved for Linux by
uv, which runs here on Windows without needing Docker.
"""

import subprocess
import sys
import tempfile
from importlib import metadata
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOCK = HERE / "requirements.lock"
PLATFORM = "x86_64-manylinux_2_28"  # python:3.12-slim (Debian) on x86-64 VPSes
PYTHON = "3.12"


def tested_versions():
    """name==version for everything installed here, used as constraints."""
    pins = {}
    for dist in metadata.distributions():
        name = dist.metadata["Name"]
        if name:
            pins[name.lower()] = f"{name}=={dist.version}"
    return "\n".join(sorted(pins.values())) + "\n"


def compile_lock():
    uv = Path(sys.executable).parent / ("uv.exe" if sys.platform == "win32" else "uv")
    with tempfile.TemporaryDirectory() as tmp:
        constraints = Path(tmp) / "tested.txt"
        constraints.write_text(tested_versions(), encoding="utf-8")
        out = Path(tmp) / "requirements.lock"
        subprocess.run(  # noqa: S603  fixed arguments: uv from this environment
            [
                str(uv),
                "pip",
                "compile",
                "requirements.txt",
                "--constraint",
                str(constraints),
                "--python-platform",
                PLATFORM,
                "--python-version",
                PYTHON,
                "--generate-hashes",
                "--no-header",
                "--no-annotate",
                "--quiet",
                "--output-file",
                str(out),
            ],
            cwd=HERE,
            check=True,
        )
        body = out.read_text(encoding="utf-8")
    return (
        "# Made by `python deploy_lock.py` from requirements.txt and the versions the tests\n"
        f"# ran on, for Python {PYTHON} on Linux ({PLATFORM}). Do not edit by hand.\n" + body
    )


def main(argv):
    text = compile_lock()
    if "--check" in argv:
        current = LOCK.read_text(encoding="utf-8") if LOCK.exists() else ""
        if current != text:
            print("requirements.lock is out of date: run `python deploy_lock.py`.")
            return 1
        print("requirements.lock is up to date.")
        return 0
    LOCK.write_text(text, encoding="utf-8", newline="\n")
    print(f"Wrote {LOCK.name}: {text.count('==')} packages.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
