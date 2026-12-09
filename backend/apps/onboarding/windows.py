"""Installing a local server on Windows (step 4B.3, decision D-B1, doc 17).

Only Windows' own tools are used, so nothing else has to be downloaded:

- **Task Scheduler** runs the app server and the HTTPS front (Caddy) at start-up, before
  anyone signs in, restarts them within a minute if they stop, and runs the nightly backup.
- They run as **LOCAL SERVICE**, a built-in account with few rights, not as an
  administrator: it may read the program, and write only the logs and backups folders.
- **Windows Firewall** lets tills reach the HTTPS front on the shop's own network only
  (private networks, local subnet). **powercfg** stops the PC sleeping while plugged in.

Everything here builds the steps as data, so `--dry-run` shows exactly what would be done and
the tests can check it on any PC. Running the steps needs an administrator.
"""

import datetime
import os
import subprocess  # noqa: S404  (runs Windows' own tools, with fixed arguments)
import sys
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

TASK_FOLDER = "AlfaCalixPOS"
APP_TASK, HTTPS_TASK, BACKUP_TASK, CHECK_IN_TASK = "App", "HTTPS", "Backup", "CheckIn"
SERVICE_TASKS = (APP_TASK, HTTPS_TASK)
DAILY_TASKS = (BACKUP_TASK, CHECK_IN_TASK)
FIREWALL_RULE = "Alfa Calix POS (tills, HTTPS)"
LOCAL_SERVICE = "S-1-5-19"  # NT AUTHORITY\LOCAL SERVICE, the same on every Windows


class InstallError(Exception):
    pass


@dataclass
class Layout:
    """Where everything is on the server PC."""

    python: Path  # the venv's python.exe
    backend: Path  # backend folder (localserver.py)
    caddy: Path
    tls_dir: Path
    log_dir: Path
    backup_dir: Path
    app_port: int = 8000
    backup_at: str = "02:00"
    # Daytime, when the shop's internet is most likely on (step 8.4).
    check_in_at: str = "10:00"

    @property
    def program_dir(self):
        return self.backend.parent

    @property
    def caddyfile(self):
        return self.tls_dir / "Caddyfile"


@dataclass
class Step:
    what: str
    argv: list = field(default_factory=list)
    files: dict = field(default_factory=dict)  # path -> text written before argv runs
    may_fail: bool = False


def task_name(name):
    return f"\\{TASK_FOLDER}\\{name}"


def _boot_trigger():
    # A short delay lets PostgreSQL's service start first.
    return "<BootTrigger><Enabled>true</Enabled><Delay>PT30S</Delay></BootTrigger>"


def _daily_trigger(at):
    hours, minutes = (int(x) for x in at.split(":"))
    start = datetime.datetime(2026, 1, 1, hours, minutes).isoformat()
    return (
        f"<CalendarTrigger><StartBoundary>{start}</StartBoundary><Enabled>true</Enabled>"
        "<ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay></CalendarTrigger>"
    )


def task_xml(*, description, command, arguments, workdir, trigger, keep_running):
    """A Task Scheduler task run as LOCAL SERVICE. `keep_running` tasks have no time limit and
    restart every minute after a failure (up to 999 times); others stop after 2 hours."""
    limit = "PT0S" if keep_running else "PT2H"
    restart = (
        "<RestartOnFailure><Interval>PT1M</Interval><Count>999</Count></RestartOnFailure>"
        if keep_running
        else ""
    )
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>{escape(description)}</Description></RegistrationInfo>
  <Triggers>{trigger}</Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{LOCAL_SERVICE}</UserId>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings><StopOnIdleEnd>false</StopOnIdleEnd><RestartOnIdle>false</RestartOnIdle></IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>{limit}</ExecutionTimeLimit>
    <Priority>5</Priority>
    {restart}
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(str(command))}</Command>
      <Arguments>{escape(arguments)}</Arguments>
      <WorkingDirectory>{escape(str(workdir))}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def tasks(layout):
    """name -> task XML for the app, the HTTPS front, the nightly backup and the daily
    check-in with the control centre."""
    py, backend = layout.python, layout.backend
    backup_log = layout.log_dir / "backup-last.log"
    check_in_log = layout.log_dir / "check-in-last.log"
    cmd = Path(os.environ.get("ComSpec", r"C:\Windows\System32\cmd.exe"))
    return {
        APP_TASK: task_xml(
            description="Alfa Calix POS: the shop's local server (app and API).",
            command=py,
            arguments=f"localserver.py serve --port {layout.app_port}",
            workdir=backend,
            trigger=_boot_trigger(),
            keep_running=True,
        ),
        HTTPS_TASK: task_xml(
            description="Alfa Calix POS: HTTPS for the tills (Caddy).",
            command=layout.caddy,
            arguments=f'run --config "{layout.caddyfile}" --adapter caddyfile',
            workdir=layout.tls_dir,
            trigger=_boot_trigger(),
            keep_running=True,
        ),
        BACKUP_TASK: task_xml(
            description="Alfa Calix POS: nightly backup (doc 17 §5).",
            command=cmd,
            arguments=f'/c ""{py}" localserver.py backup > "{backup_log}" 2>&1"',
            workdir=backend,
            trigger=_daily_trigger(layout.backup_at),
            keep_running=False,
        ),
        CHECK_IN_TASK: task_xml(
            description="Alfa Calix POS: daily check-in (health out, licence in; step 8.4).",
            command=cmd,
            arguments=f'/c ""{py}" localserver.py check-in > "{check_in_log}" 2>&1"',
            workdir=backend,
            trigger=_daily_trigger(layout.check_in_at),
            keep_running=False,
        ),
    }


def _grant(path, rights):
    # (OI)(CI): the folder and everything in it, now and later (Windows passes the grant
    # down). *SID: works in any Windows language.
    return ["icacls", str(path), "/grant", f"*{LOCAL_SERVICE}:(OI)(CI){rights}", "/Q"]


def _power(what):
    return ["powercfg", "/change", f"{what}-timeout-ac", "0"]


def install_steps(layout, *, extra_read=()):
    """The install, in order. `extra_read`: more folders LOCAL SERVICE must read (a Python
    installed in a user's profile)."""
    steps = [
        Step(
            "Let LOCAL SERVICE read the program",
            _grant(layout.program_dir, "RX"),
        ),
        *(Step(f"Let LOCAL SERVICE read {p}", _grant(p, "RX")) for p in extra_read),
        Step("Let LOCAL SERVICE write the logs", _grant(layout.log_dir, "M")),
        Step("Let LOCAL SERVICE write the backups", _grant(layout.backup_dir, "M")),
        Step("Let LOCAL SERVICE read the certificates", _grant(layout.tls_dir, "RX")),
    ]
    for name, xml in tasks(layout).items():
        xml_file = layout.log_dir / f"task-{name}.xml"
        steps.append(
            Step(
                f"Register the {name} task",
                ["schtasks", "/Create", "/TN", task_name(name), "/XML", str(xml_file), "/F"],
                {xml_file: xml},
            )
        )
    steps += [
        Step(
            "Remove an older firewall rule, if any",
            ["netsh", "advfirewall", "firewall", "delete", "rule", f"name={FIREWALL_RULE}"],
            may_fail=True,
        ),
        Step(
            "Let tills on the shop's network reach HTTPS (private networks only)",
            [
                "netsh",
                "advfirewall",
                "firewall",
                "add",
                "rule",
                f"name={FIREWALL_RULE}",
                "dir=in",
                "action=allow",
                "protocol=TCP",
                "localport=80,443",
                f"program={layout.caddy}",
                "profile=private",
                "remoteip=localsubnet",
            ],
        ),
        Step("Never sleep when plugged in", _power("standby")),
        Step("Never hibernate when plugged in", _power("hibernate")),
        *(
            Step(f"Start the {name} task", ["schtasks", "/Run", "/TN", task_name(name)])
            for name in SERVICE_TASKS
        ),
    ]
    return steps


def uninstall_steps():
    """Remove the tasks and the firewall rule. Data, backups, certificates, the program and
    power settings are kept."""
    steps = [
        Step(f"Stop the {n} task", ["schtasks", "/End", "/TN", task_name(n)], may_fail=True)
        for n in SERVICE_TASKS
    ]
    steps += [
        Step(
            f"Remove the {n} task",
            ["schtasks", "/Delete", "/TN", task_name(n), "/F"],
            may_fail=True,
        )
        for n in (*SERVICE_TASKS, *DAILY_TASKS)
    ]
    steps.append(
        Step(
            "Remove the firewall rule",
            ["netsh", "advfirewall", "firewall", "delete", "rule", f"name={FIREWALL_RULE}"],
            may_fail=True,
        )
    )
    return steps


def stop_steps():
    return [
        Step(f"Stop the {n} task", ["schtasks", "/End", "/TN", task_name(n)], may_fail=True)
        for n in SERVICE_TASKS
    ]


def start_steps():
    return [
        Step(f"Start the {n} task", ["schtasks", "/Run", "/TN", task_name(n)])
        for n in SERVICE_TASKS
    ]


def in_user_profile(path):
    """True for a folder under C:\\Users: LOCAL SERVICE cannot read it unless allowed."""
    users = Path(os.environ.get("SystemDrive", "C:") + "\\", "Users").resolve()
    try:
        Path(path).resolve().relative_to(users)
    except ValueError:
        return False
    return True


def is_admin():
    if sys.platform != "win32":
        return False
    import ctypes

    return bool(ctypes.windll.shell32.IsUserAnAdmin())


def run(steps, *, write, dry_run):
    """Run steps in order; stop at the first that fails (unless it may). `write(line)`."""
    for step in steps:
        write(f"- {step.what}")
        if dry_run:
            for path in step.files:
                write(f"    write {path}")
            if step.argv:
                write("    " + subprocess.list2cmdline(step.argv))
            continue
        for path, text in step.files.items():
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text(text, encoding="utf-16")
        if not step.argv:
            continue
        result = subprocess.run(  # noqa: S603  (fixed Windows tools, arguments built above)
            step.argv, capture_output=True, text=True, check=False
        )
        if result.returncode != 0 and not step.may_fail:
            detail = (result.stderr or result.stdout).strip()
            raise InstallError(f"{step.what} failed: {detail}")


def task_states():
    """name -> Task Scheduler status ("Running", "Ready"…), or None if not installed."""
    states = {}
    for name in (*SERVICE_TASKS, *DAILY_TASKS):
        result = subprocess.run(  # noqa: S603
            ["schtasks", "/Query", "/TN", task_name(name), "/FO", "CSV", "/NH"],  # noqa: S607
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            states[name] = None
            continue
        fields = [f.strip('"') for f in result.stdout.strip().splitlines()[-1].split('","')]
        states[name] = fields[-1].strip('"') if fields else "?"
    return states


def network_report():
    """Lines about the PC's network for the installer to show (fixed address, private
    network, PostgreSQL start-up). Information only; nothing is changed."""
    script = (
        "Get-NetIPAddress -AddressFamily IPv4 -PrefixOrigin Dhcp,Manual -ErrorAction "
        "SilentlyContinue | Where-Object { $_.IPAddress -notlike '169.254*' } | ForEach-Object "
        "{ $a = Get-NetAdapter -InterfaceIndex $_.InterfaceIndex; $p = Get-NetConnectionProfile "
        "-InterfaceIndex $_.InterfaceIndex -ErrorAction SilentlyContinue; "
        "'{0}|{1}|{2}|{3}|{4}' -f $_.IPAddress, $a.Name, $a.MacAddress, $_.PrefixOrigin, "
        "$p.NetworkCategory }; Get-Service postgresql* | ForEach-Object "
        "{ 'pg|{0}|{1}' -f $_.Name, $_.StartType }"
    )
    result = subprocess.run(  # noqa: S603
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )
    return parse_network_report(result.stdout)


def parse_network_report(text):
    lines, warnings = [], []
    for raw in text.splitlines():
        parts = raw.strip().split("|")
        if parts[0] == "pg" and len(parts) == 3:
            lines.append(f"PostgreSQL service {parts[1]}: starts {parts[2]}")
            if parts[2] != "Automatic":
                warnings.append(
                    f"Set the {parts[1]} service to start Automatically (services.msc), or the "
                    "server cannot start after a restart."
                )
        elif len(parts) == 5:
            ip, adapter, mac, origin, category = parts
            lines.append(f"{adapter}: {ip} (MAC {mac}, {origin}, {category or '?'} network)")
            if origin == "Dhcp":
                warnings.append(
                    f"Reserve {ip} for MAC {mac} in the router (DHCP reservation), so the "
                    "address in the certificate never changes."
                )
            if category == "Public":
                warnings.append(
                    f"Windows treats the {adapter} network as Public, so tills are blocked. "
                    "Set it to Private (Settings → Network → Properties)."
                )
    return lines, warnings
