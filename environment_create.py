#
# Gramps - a GTK+/GNOME based genealogy program
#
# Copyright (C) 2026  Kevin White
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License along
# with this program; if not, write to the Free Software Foundation, Inc.,
# 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301 USA.
#

"""Set up a Gramps-from-source debug env. Run: python environment_create.py.

Finds an MSYS2 Python (UCRT64 or MINGW64), checks that it can load GTK 3
and the other Gramps prerequisites, merges an F5 configuration into
``.vscode/launch.json`` and ``.vscode/settings.json``, builds
``build/share`` if it is missing, and lists the files copied in from
gramps_devutil in the repo's .git/info/exclude so they stay out of git status
(and out of the feature branch). ``--check`` only reports what is missing.
"""

# -------------------------------------------------------------------------
#
# Standard Python modules
#
# -------------------------------------------------------------------------
from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

LOG = logging.getLogger(__name__)

# MSYS2 locations used on the two machines.
DEFAULT_MSYS_ROOT = Path(r"C:\Program Files\Msys64")
WORK_MSYS_ROOT = Path(r"C:\msys64")

# MSYS2 environments this script can use, with their pacman package prefix.
# UCRT64 comes first: MSYS2 recommends it and is phasing MINGW64 out.
ENV_PREFIXES = {
    "ucrt64": "mingw-w64-ucrt-x86_64-",
    "mingw64": "mingw-w64-x86_64-",
}
AUTO_ORDER = ("ucrt64", "mingw64")

LAUNCH_NAME = "Debug Gramps outside MSYS2"

SETTINGS_JSON = {
    # Same pattern as Gramps CI (python3 -m unittest discover -p "*_test.py").
    "python.testing.unittestArgs": ["-v", "-s", ".", "-p", "*_test.py"],
    "python.testing.pytestEnabled": False,
    "python.testing.unittestEnabled": True,
}

# Files copied from gramps_devutil into a feature repo's root, plus the addon
# zips package_addon.py writes there. They are local tooling, not part of the
# feature, so they go in .git/info/exclude: that file is never committed or
# merged, unlike the repo's own .gitignore (which belongs to Gramps). Keep this
# in step with the copy table in README.md. featuredocs/ and test_images/ have
# their own copied .gitignore files.
DEVUTIL_EXCLUDES = [
    "/addon_package.example.toml",
    "/banner_template.txt",
    "/check_banner.bash",
    "/crib_notes.md",
    "/environment_create.py",
    "/final_checklist.txt",
    "/gwizard_data_base.ged",
    "/gwizard_mergefrom.ged",
    "/gwizard_testdata_README.txt",
    "/make_gwizard_testdata_images.py",
    "/msys2_setup/",
    "/msys2_setup/setup_msys2.ps1",
    "/msys2_setup/setup_msys2_ucrt64.bash",
    "/package_addon.py",
    "/todo_list.txt",
    "/*_v*.zip",
]
EXCLUDE_BEGIN = "# BEGIN gramps_devutil (written by environment_create.py)"
EXCLUDE_END = "# END gramps_devutil"

REQUIRED = "required"
BUILD = "needed to build build/share"
RECOMMENDED = "recommended"
OPTIONAL = "optional"
LEVEL_ORDER = (REQUIRED, BUILD, RECOMMENDED, OPTIONAL)


class SetupError(Exception):
    """A problem the user has to fix before F5 can work."""


# ------------------------------------------------------------
#
# Prerequisites
#
# ------------------------------------------------------------
@dataclass(frozen=True)
class Requirement:
    """One thing Gramps needs, and how to get it in MSYS2.

    ``kind`` is ``module`` (a Python import), ``gi`` (a GObject
    introspection namespace) or ``exe`` (a program in the environment's bin
    folder). ``packages`` are pacman names without the environment prefix.
    """

    key: str
    label: str
    kind: str
    names: tuple[str, ...]
    level: str
    packages: tuple[str, ...] = ()
    version: str = ""
    pip: str = ""
    ucrt_only: bool = False


# Taken from the Gramps 6.1 README and the packages the Gramps Windows
# installer build (aio/build.sh) installs.
REQUIREMENTS = (
    Requirement(
        "gi", "PyGObject (gi)", "module", ("gi",), REQUIRED, ("python-gobject",)
    ),
    Requirement("gtk", "GTK 3", "gi", ("Gtk",), REQUIRED, ("gtk3",), "3.0"),
    Requirement("pango", "Pango", "gi", ("Pango",), REQUIRED, ("gtk3",), "1.0"),
    Requirement(
        "pangocairo", "PangoCairo", "gi", ("PangoCairo",), REQUIRED, ("gtk3",), "1.0"
    ),
    Requirement("cairo", "pycairo", "module", ("cairo",), REQUIRED, ("python-cairo",)),
    Requirement("rsvg", "librsvg", "gi", ("Rsvg",), REQUIRED, ("librsvg",), "2.0"),
    Requirement("orjson", "orjson", "module", ("orjson",), REQUIRED, pip="orjson"),
    # certifi provides a curated bundle of CA certificates used by many
    # networking libraries (e.g., urllib3, requests). It is imported by the
    # filesystem session module, so Gramps cannot start without it.
    Requirement("certifi", "certifi", "module", ("certifi",), REQUIRED, pip="certifi"),
    # requests is used for HTTP communication in the FS sync code. It is a
    # pure‑Python package that depends on certifi, urllib3, etc., so we list it
    # explicitly to ensure the environment includes it.
    Requirement(
        "requests", "requests", "module", ("requests",), REQUIRED, pip="requests"
    ),
    Requirement(
        "build", "build module", "module", ("build",), BUILD, ("python-build",)
    ),
    Requirement(
        "hatchling", "hatchling", "module", ("hatchling",), BUILD, ("python-hatchling",)
    ),
    Requirement(
        "msgfmt", "msgfmt (gettext)", "exe", ("msgfmt",), BUILD, ("gettext-tools",)
    ),
    Requirement(
        "osmgpsmap",
        "OsmGpsMap (Geography view)",
        "gi",
        ("OsmGpsMap",),
        RECOMMENDED,
        ("osm-gps-map",),
        "1.0",
        ucrt_only=True,
    ),
    Requirement(
        "icu", "PyICU (sorting)", "module", ("icu",), RECOMMENDED, ("python-icu",)
    ),
    Requirement(
        "imagesize",
        "imagesize",
        "module",
        ("imagesize",),
        RECOMMENDED,
        ("python-imagesize",),
    ),
    Requirement(
        "graphviz", "Graphviz (dot)", "exe", ("dot",), RECOMMENDED, ("graphviz",)
    ),
    Requirement(
        "ghostscript",
        "Ghostscript",
        "exe",
        ("gswin64c", "gsc", "gs"),
        RECOMMENDED,
        ("ghostscript",),
    ),
    Requirement(
        "gexiv2",
        "GExiv2 (image metadata)",
        "gi",
        ("GExiv2",),
        OPTIONAL,
        ("gexiv2",),
        ucrt_only=True,
    ),
    Requirement(
        "geocode",
        "GeocodeGlib",
        "gi",
        ("GeocodeGlib",),
        OPTIONAL,
        ("geocode-glib",),
        "1.0",
    ),
    Requirement(
        "gspell", "Gspell (spell check)", "gi", ("Gspell",), OPTIONAL, ("gspell",), "1"
    ),
    Requirement("pillow", "Pillow", "module", ("PIL",), OPTIONAL, ("python-pillow",)),
)

# Packages that are always worth having, but that nothing above probes for.
BASE_PACKAGES = (
    "python",
    "python-pip",
    "python-setuptools",
    "python-wheel",
    "adwaita-icon-theme",
    "rust",  # pip builds orjson from source, which needs Rust
)

MIN_PYTHON = (3, 10)

# Runs inside the MSYS2 Python. Reads the checks as JSON on stdin and prints
# one result line, so stray GTK warnings on stdout don't break parsing.
_PROBE = r"""
import importlib, json, sys
checks = json.loads(sys.stdin.read())
results = {}
try:
    import gi
    gi_error = ""
except Exception as exc:
    gi_error = "%s: %s" % (type(exc).__name__, exc)
for check in checks:
    try:
        if check["kind"] == "module":
            importlib.import_module(check["name"])
        elif gi_error:
            raise ImportError("needs PyGObject")
        else:
            version = check["version"]
            if not version:
                versions = gi.Repository.get_default().enumerate_versions(check["name"])
                if not versions:
                    raise ImportError("no typelib for %s" % check["name"])
                version = versions[-1]
            gi.require_version(check["name"], version)
            importlib.import_module("gi.repository." + check["name"])
        results[check["key"]] = [True, ""]
    except Exception as exc:
        results[check["key"]] = [False, "%s: %s" % (type(exc).__name__, exc)]
print("PROBE_RESULT:" + json.dumps({"python": list(sys.version_info[:3]), "results": results}))
"""


# ------------------------------------------------------------
#
# MSYS2 toolchains
#
# ------------------------------------------------------------
@dataclass
class Toolchain:
    """One MSYS2 environment (UCRT64 or MINGW64) under one MSYS2 root."""

    root: Path
    env: str

    @property
    def bin(self) -> Path:
        return self.root / self.env / "bin"

    @property
    def prefix(self) -> str:
        return ENV_PREFIXES[self.env]

    @property
    def python(self) -> Path | None:
        for name in ("python.exe", "python3.exe"):
            candidate = self.bin / name
            if candidate.is_file():
                return candidate
        return None

    @property
    def path_entries(self) -> list[str]:
        """Only this environment's bin folder, plus the MSYS tools.

        Never both mingw64 and ucrt64: a DLL from the other tree can load
        and crash Gramps in ways that are very hard to trace.
        """
        return [str(self.bin), str(self.root / "usr" / "bin")]

    def run_env(self) -> dict[str, str]:
        env = os.environ.copy()
        env["PATH"] = os.pathsep.join(self.path_entries + [env.get("PATH", "")])
        return env

    def describe(self) -> str:
        return "%s (%s)" % (self.env.upper(), self.python or self.bin)


@dataclass
class Report:
    """What a toolchain has and lacks."""

    toolchain: Toolchain
    python_version: tuple[int, ...] = ()
    results: dict[str, tuple[bool, str]] = field(default_factory=dict)
    probe_error: str = ""

    def missing(self, levels: tuple[str, ...]) -> list[Requirement]:
        return [
            req
            for req in REQUIREMENTS
            if req.level in levels and not self.results.get(req.key, (False, ""))[0]
        ]

    def python_ok(self) -> bool:
        return bool(self.python_version) and self.python_version[:2] >= MIN_PYTHON

    def usable(self, need_build: bool) -> bool:
        levels = (REQUIRED, BUILD) if need_build else (REQUIRED,)
        return not self.probe_error and self.python_ok() and not self.missing(levels)


def candidate_roots(msys_root: Path | None, work: bool) -> tuple[Path, ...]:
    if msys_root is not None:
        return (Path(os.path.abspath(msys_root)),)
    if work:
        return (WORK_MSYS_ROOT,)
    return (DEFAULT_MSYS_ROOT, WORK_MSYS_ROOT)


def find_toolchains(roots: tuple[Path, ...], envs: tuple[str, ...]) -> list[Toolchain]:
    """Every root/env pair that has a Python, in preference order."""
    found = []
    for root in roots:
        for env in envs:
            toolchain = Toolchain(root, env)
            if toolchain.python is not None:
                found.append(toolchain)
            elif toolchain.bin.is_dir():
                LOG.info(
                    "%s is installed under %s but has no Python; skipping it.",
                    env.upper(),
                    root,
                )
    return found


def probe(toolchain: Toolchain) -> Report:
    """Ask the toolchain's Python which prerequisites it can load."""
    report = Report(toolchain)
    checks = []
    for req in REQUIREMENTS:
        if req.kind == "exe":
            ok = any((toolchain.bin / (n + ".exe")).is_file() for n in req.names)
            report.results[req.key] = (ok, "" if ok else "not in %s" % toolchain.bin)
        else:
            checks.append(
                {
                    "key": req.key,
                    "kind": req.kind,
                    "name": req.names[0],
                    "version": req.version,
                }
            )
    try:
        proc = subprocess.run(
            [str(toolchain.python), "-c", _PROBE],
            input=json.dumps(checks),
            env=toolchain.run_env(),
            capture_output=True,
            text=True,
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        report.probe_error = "could not run %s: %s" % (toolchain.python, exc)
        return report
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("PROBE_RESULT:")]
    if not lines:
        detail = (proc.stderr or proc.stdout).strip().splitlines()[-5:]
        report.probe_error = "%s exited with code %s without a result. %s" % (
            toolchain.python,
            proc.returncode,
            " | ".join(detail),
        )
        return report
    data = json.loads(lines[-1][len("PROBE_RESULT:") :])
    report.python_version = tuple(data["python"])
    for key, (ok, why) in data["results"].items():
        report.results[key] = (ok, why)
    return report


def install_hint(report: Report, levels: tuple[str, ...]) -> list[str]:
    """The pacman (and pip) commands that fill the gaps at these levels."""
    toolchain = report.toolchain
    missing = report.missing(levels)
    lines = []
    packages: list[str] = []
    if not report.python_ok():
        packages.append(toolchain.prefix + "python")
    for req in missing:
        for pkg in req.packages:
            name = toolchain.prefix + pkg
            if name not in packages:
                packages.append(name)
    pip_names = [req.pip for req in missing if req.pip]
    if pip_names:
        rust = toolchain.prefix + "rust"
        if rust not in packages:
            packages.append(rust)
    if packages:
        lines.append("  In an MSYS2 shell:")
        lines.append("    pacman -S --needed " + " ".join(packages))
    if pip_names:
        lines.append(
            "    /%s/bin/python -m pip install --break-system-packages %s"
            % (toolchain.env, " ".join(pip_names))
        )
    if toolchain.env == "mingw64" and any(req.ucrt_only for req in missing):
        lines.append(
            "  MSYS2 no longer builds %s for MINGW64. Use UCRT64 instead (see README)."
            % ", ".join(p for r in missing if r.ucrt_only for p in r.packages)
        )
    return lines


def format_report(report: Report, need_build: bool = True) -> str:
    toolchain = report.toolchain
    out = ["MSYS2 %s" % toolchain.describe()]
    if report.probe_error:
        out.append("  [FAILED]  %s" % report.probe_error)
        out.append(
            "  The Python could not run the check at all; the environment may be"
            " broken or only partly installed."
        )
        return "\n".join(out)
    version = ".".join(str(v) for v in report.python_version)
    if report.python_ok():
        out.append("  [ok]      Python %s" % version)
    else:
        out.append(
            "  [MISSING] Python %s or later (found %s)"
            % (".".join(map(str, MIN_PYTHON)), version)
        )
    for level in LEVEL_ORDER:
        if level == BUILD and not need_build:
            continue
        out.append("  %s:" % level.capitalize())
        for req in REQUIREMENTS:
            if req.level != level:
                continue
            ok, why = report.results.get(req.key, (False, "not checked"))
            if ok:
                out.append("    [ok]      %s" % req.label)
            else:
                if len(why) > 90:
                    why = why[:87] + "..."
                out.append("    [MISSING] %s  (%s)" % (req.label, why))
    levels = (REQUIRED, BUILD) if need_build else (REQUIRED,)
    if not report.usable(need_build):
        out.append("  Gramps cannot run from this environment yet.")
        out.extend(install_hint(report, levels))
    elif report.missing((RECOMMENDED, OPTIONAL)):
        out.append("  Gramps will run. To add the missing extras:")
        out.extend(install_hint(report, (RECOMMENDED, OPTIONAL)))
    return "\n".join(out)


def full_install_command(env: str = "ucrt64") -> str:
    """Every package this script knows about, for a fresh MSYS2."""
    prefix = ENV_PREFIXES[env]
    names: list[str] = []
    for pkg in BASE_PACKAGES + tuple(p for r in REQUIREMENTS for p in r.packages):
        if prefix + pkg not in names:
            names.append(prefix + pkg)
    pip_names = " ".join(r.pip for r in REQUIREMENTS if r.pip)
    return (
        "    pacman -S --needed %s\n    /%s/bin/python -m pip install --break-system-packages %s"
        % (
            " ".join(names),
            env,
            pip_names,
        )
    )


def no_msys_message(roots: tuple[Path, ...], envs: tuple[str, ...]) -> str:
    looked = ", ".join(str(r / e / "bin" / "python.exe") for r in roots for e in envs)
    return (
        "No MSYS2 Python found. Looked for: %s\n"
        "Install MSYS2 from https://www.msys2.org/, then in its UCRT64 shell run:\n%s\n"
        "If MSYS2 is installed somewhere else, pass --msys-root."
        % (looked, full_install_command("ucrt64"))
    )


def select_toolchain(
    roots: tuple[Path, ...],
    envs: tuple[str, ...],
    need_build: bool,
    run_check: bool = True,
) -> Toolchain:
    """Pick the first toolchain whose Python can actually run Gramps."""
    toolchains = find_toolchains(roots, envs)
    if not toolchains:
        raise SetupError(no_msys_message(roots, envs))
    if not run_check:
        LOG.warning("Skipping the prerequisite check (--no-check).")
        return toolchains[0]
    reports = []
    for toolchain in toolchains:
        LOG.info("Checking %s ...", toolchain.describe())
        report = probe(toolchain)
        reports.append(report)
        if report.usable(need_build):
            if report.missing((RECOMMENDED, OPTIONAL)):
                LOG.info("%s", format_report(report, need_build))
            return toolchain
    raise SetupError(
        "No MSYS2 Python here can run Gramps yet. Fix the gaps below, then run"
        " this again (or use --check to see the report alone).\n\n"
        + "\n\n".join(format_report(r, need_build) for r in reports)
    )


# ------------------------------------------------------------
#
# .vscode files
#
# ------------------------------------------------------------
def build_launch_config(toolchain: Toolchain) -> dict:
    """The F5 configuration for this toolchain."""
    return {
        "name": LAUNCH_NAME,
        "type": "debugpy",
        "request": "launch",
        "python": str(toolchain.python),
        "program": "${workspaceFolder}/Gramps.py",
        "cwd": "${workspaceFolder}",
        "console": "integratedTerminal",
        "env": {
            "GIO_USE_VFS": "local",
            "GRAMPS_RESOURCES": "${workspaceFolder}/build/share",
            "PATH": ";".join(toolchain.path_entries + ["${env:PATH}"]),
        },
    }


def strip_jsonc(text: str) -> str:
    """Remove // and /* */ comments and trailing commas, as VS Code allows."""
    out: list[str] = []
    i, n = 0, len(text)
    in_string = False
    while i < n:
        char = text[i]
        if in_string:
            out.append(char)
            if char == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if char == '"':
                in_string = False
            i += 1
            continue
        if char == '"':
            in_string = True
        elif text.startswith("//", i):
            end = text.find("\n", i)
            i = n if end == -1 else end
            continue
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end == -1 else end + 2
            continue
        elif char in "}]":
            j = len(out) - 1
            while j >= 0 and out[j].isspace():
                j -= 1
            if j >= 0 and out[j] == ",":
                del out[j]
        out.append(char)
        i += 1
    return "".join(out)


def load_jsonc(text: str) -> tuple[dict, bool]:
    """Parse a VS Code JSON file. Returns (data, had_comments_or_commas)."""
    try:
        data, lossy = json.loads(text), False
    except ValueError:
        data, lossy = json.loads(strip_jsonc(text)), True
    if not isinstance(data, dict):
        raise ValueError("top level is not a JSON object")
    return data, lossy


def merge_launch(existing: dict, config: dict) -> dict:
    """Replace the configuration with our name, or add it; keep the rest."""
    merged = dict(existing)
    merged.setdefault("version", "0.2.0")
    configs = list(merged.get("configurations") or [])
    for index, item in enumerate(configs):
        if isinstance(item, dict) and item.get("name") == config["name"]:
            configs[index] = config
            break
    else:
        configs.append(config)
    merged["configurations"] = configs
    return merged


def merge_settings(existing: dict, settings: dict) -> dict:
    merged = dict(existing)
    merged.update(settings)
    return merged


def update_json_file(path: Path, merge, fresh: dict) -> None:
    """Merge our keys into a VS Code JSON file, backing up the old one.

    An unreadable file is left untouched; the snippet to add is logged.
    """
    if not path.exists():
        path.write_text(json.dumps(fresh, indent=4) + "\n", encoding="utf-8")
        LOG.info("Wrote %s", path)
        return
    raw = path.read_bytes()
    try:
        existing, lossy = load_jsonc(raw.decode("utf-8-sig"))
    except ValueError as exc:
        LOG.warning(
            "Could not parse %s (%s); left it unchanged. Add this yourself:\n%s",
            path,
            exc,
            json.dumps(fresh, indent=4),
        )
        return
    merged = merge(existing, fresh)
    if merged == existing:
        LOG.info("%s is already up to date.", path)
        return
    backup = path.with_name("%s.%s.bak" % (path.name, time.strftime("%Y%m%d-%H%M%S")))
    backup.write_bytes(raw)
    path.write_text(json.dumps(merged, indent=4) + "\n", encoding="utf-8")
    LOG.info("Updated %s (previous version saved as %s)", path, backup.name)
    if lossy:
        LOG.warning(
            "%s had comments or trailing commas, which are not kept. They are in %s.",
            path.name,
            backup.name,
        )


def write_vscode(target: Path, toolchain: Toolchain) -> None:
    """Merge the F5 configuration into .vscode, keeping what is already there."""
    vscode = target / ".vscode"
    vscode.mkdir(exist_ok=True)
    config = build_launch_config(toolchain)
    update_json_file(
        vscode / "launch.json",
        lambda existing, fresh: merge_launch(existing, config),
        {"version": "0.2.0", "configurations": [config]},
    )
    update_json_file(vscode / "settings.json", merge_settings, SETTINGS_JSON)


# ------------------------------------------------------------
#
# .git/info/exclude
#
# ------------------------------------------------------------
def git_dir(target: Path) -> Path | None:
    """Return the repo's git directory, following a worktree's .git file."""
    dot_git = target / ".git"
    if dot_git.is_dir():
        return dot_git
    if dot_git.is_file():
        text = dot_git.read_text(encoding="utf-8").strip()
        if text.startswith("gitdir:"):
            path = Path(text[len("gitdir:") :].strip())
            return path if path.is_absolute() else (target / path).resolve()
    return None


def write_git_exclude(target: Path) -> None:
    """
    List the gramps_devutil copies in .git/info/exclude.

    The block between EXCLUDE_BEGIN and EXCLUDE_END is replaced on every run,
    so re-running picks up changes to DEVUTIL_EXCLUDES; anything else in the
    file is left as it is.
    """
    gitdir = git_dir(target)
    if gitdir is None:
        LOG.warning("%s is not a git repo; skipping .git/info/exclude.", target)
        return
    exclude = gitdir / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    lines = (
        exclude.read_text(encoding="utf-8").splitlines() if exclude.is_file() else []
    )
    if EXCLUDE_BEGIN in lines and EXCLUDE_END in lines:
        start = lines.index(EXCLUDE_BEGIN)
        end = lines.index(EXCLUDE_END, start)
        del lines[start : end + 1]
    while lines and not lines[-1].strip():
        lines.pop()
    block = [EXCLUDE_BEGIN, *DEVUTIL_EXCLUDES, EXCLUDE_END]
    lines += ([""] if lines else []) + block
    exclude.write_text("\n".join(lines) + "\n", encoding="utf-8")
    LOG.info("Wrote %d gramps_devutil entries to %s", len(DEVUTIL_EXCLUDES), exclude)


# ------------------------------------------------------------
#
# Build
#
# ------------------------------------------------------------
def is_gramps_checkout(target: Path) -> bool:
    """A Gramps source tree: Gramps.py beside the gramps package and pyproject.

    Gramps.py alone isn't enough: GoatGramps' mac/ folder has its own
    Gramps.py launcher, and must not get a .vscode folder.
    """
    return (
        (target / "Gramps.py").is_file()
        and (target / "gramps" / "__init__.py").is_file()
        and (target / "pyproject.toml").is_file()
    )


def resources_ok(target: Path) -> bool:
    """Check build/share satisfies resourcepath.py."""
    return (target / "build" / "share" / "gramps" / "authors.xml").is_file()


def build_resources(target: Path, toolchain: Toolchain) -> None:
    """Build build/share with the wheel build, using the chosen toolchain."""
    cmd = [str(toolchain.python), "-m", "build", "--wheel", "--no-isolation"]
    LOG.info("Building resources in %s ...", target)
    subprocess.run(cmd, cwd=str(target), env=toolchain.run_env(), check=True)
    # After the wheel build the static data (icons, images, etc.) are placed
    # under ``build/share``.  Some installations (or a previous ``--no-build``
    # run) may have omitted the ``images`` directory, which causes the GUI
    # to crash when it tries to load ``gramps.png``.  Ensure the image folder
    # exists and copy the source icons if they are missing.
    # Ensure the static image assets are present.  Some installations (or a prior
    # ``--no-build`` run) may have a ``build/share`` tree without the ``images``
    # subdirectory, which causes the GUI to crash when it tries to load the
    # application icon.  We copy the source ``images`` directory into the build
    # location if it is missing.
    images_src = target / "images"
    images_dst = target / "build" / "share" / "gramps" / "images"
    if images_src.is_dir():
        images_dst.mkdir(parents=True, exist_ok=True)
        for src_file in images_src.iterdir():
            dst_file = images_dst / src_file.name
            if not dst_file.is_file():
                LOG.info("Copying %s -> %s", src_file, dst_file)
                dst_file.write_bytes(src_file.read_bytes())


# ------------------------------------------------------------
#
# Entry points
#
# ------------------------------------------------------------
def check_only(roots: tuple[Path, ...], envs: tuple[str, ...]) -> int:
    """Report on every toolchain found. 0 if at least one can run Gramps."""
    toolchains = find_toolchains(roots, envs)
    if not toolchains:
        print(no_msys_message(roots, envs))
        return 1
    usable = False
    for toolchain in toolchains:
        report = probe(toolchain)
        print(format_report(report))
        print()
        usable = usable or report.usable(need_build=True)
    print("Result: %s" % ("ready" if usable else "not ready"))
    return 0 if usable else 1


def create_environment(
    target: Path,
    no_build: bool = False,
    roots: tuple[Path, ...] = (DEFAULT_MSYS_ROOT, WORK_MSYS_ROOT),
    envs: tuple[str, ...] = AUTO_ORDER,
    run_check: bool = True,
) -> None:
    """Create everything needed for F5 in a Gramps checkout."""
    target = target.resolve()
    if not is_gramps_checkout(target):
        raise SetupError("Not a Gramps checkout: %s" % target)
    need_build = not no_build and not resources_ok(target)
    toolchain = select_toolchain(roots, envs, need_build, run_check)
    LOG.info("Using MSYS2 %s", toolchain.describe())
    # ---------------------------------------------------------------------
    # Ensure the MSYS2 Python interpreter is the first one on PATH.
    #
    # The AIO build script (aio/build.sh) creates a virtual environment using the
    # interpreter that is found first on the PATH.  When the developer runs the
    # script from a Windows terminal the Windows‑store Python can appear before
    # the MSYS2 interpreter, causing the installer to embed the wrong binary.
    #
    # By prepending the MSYS2 ``/usr/bin`` directory (which contains a symlink
    # to the correct ``python`` executable) we guarantee that any subsequent
    # ``python -m venv`` or ``pip`` invocation uses the MSYS2 interpreter, without
    # hard‑coding an absolute Windows path.  This works regardless of where the
    # MSYS2 root lives because the path is resolved inside the MSYS2 environment.
    # ---------------------------------------------------------------------
    msys_python_dir = str(Path("/usr/bin"))
    existing_path = os.environ.get("PATH", "")
    os.environ["PATH"] = os.pathsep.join([msys_python_dir, existing_path])
    if toolchain.env == "mingw64":
        LOG.warning(
            "MSYS2 is deprecating MINGW64 and has started dropping packages from"
            " it. Consider moving to UCRT64 (see README)."
        )
    LOG.info("Target: %s", target)
    write_vscode(target, toolchain)
    write_git_exclude(target)
    if resources_ok(target):
        LOG.info("build/share present, skipping build.")
    elif no_build:
        LOG.warning("build/share missing; re-run without --no-build.")
    else:
        build_resources(target, toolchain)
        if not resources_ok(target):
            raise SetupError("build/share/gramps/authors.xml still missing.")
    LOG.info("Done. Press F5 in VS Code.")


def main(argv: list[str] | None = None) -> int:
    """Parse args and create the debug environment."""
    parser = argparse.ArgumentParser(description="Set up Gramps F5 debug env.")
    parser.add_argument("--target", default=".", help="Gramps checkout dir.")
    parser.add_argument(
        "--no-build",
        action="store_true",
        help="Only write .vscode and .git/info/exclude.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Only report which prerequisites are missing; change nothing.",
    )
    parser.add_argument(
        "--env",
        choices=["auto"] + list(ENV_PREFIXES),
        default="auto",
        help="MSYS2 environment to use. auto (default) tries ucrt64, then mingw64,"
        " and takes the first that can run Gramps.",
    )
    parser.add_argument(
        "--msys-root",
        type=Path,
        help="MSYS2 install folder, if not C:\\Program Files\\Msys64 or C:\\msys64.",
    )
    parser.add_argument(
        "--no-check",
        action="store_true",
        help="Skip the GTK/prerequisite check (not recommended).",
    )
    parser.add_argument(
        "mode",
        nargs="?",
        choices=["w", "work"],
        help="If supplied (w or work), use the alternate MSYS2 root C:\\msys64.",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    roots = candidate_roots(args.msys_root, bool(args.mode))
    envs = AUTO_ORDER if args.env == "auto" else (args.env,)
    if args.check:
        return check_only(roots, envs)
    try:
        create_environment(
            Path(args.target),
            no_build=args.no_build,
            roots=roots,
            envs=envs,
            run_check=not args.no_check,
        )
    except (SetupError, subprocess.CalledProcessError, OSError) as exc:
        LOG.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
