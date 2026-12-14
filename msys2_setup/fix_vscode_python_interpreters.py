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

"""Point VS Code's remembered Python interpreters at UCRT64 instead of MINGW64.

The Python extensions (ms-python.python and ms-python.vscode-python-envs)
remember the interpreter picked for each workspace in VS Code's own storage,
not in .vscode. environment_create.py fixes launch.json (F5), but not this, so
the Testing panel, IntelliSense and "Run Python File" keep using MINGW64.

This rewrites ...\\Msys64\\mingw64\\... to ...\\Msys64\\ucrt64\\... in those two
extensions' entries, in every workspace's state.vscdb and in the global one,
for the Windows user running it. Nothing else in the databases is touched.
Each changed database is backed up first as state.vscdb.<date>-<time>.bak.

VS Code must be closed: it keeps these databases open and writes them back
when it exits, which would undo the change.

    python fix_vscode_python_interpreters.py --dry-run   # report only
    python fix_vscode_python_interpreters.py
    python fix_vscode_python_interpreters.py --from mingw64 --to ucrt64
"""

# -------------------------------------------------------------------------
#
# Standard Python modules
#
# -------------------------------------------------------------------------
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

KEYS = ("ms-python.python", "ms-python.vscode-python-envs")


def default_user_dir() -> Path:
    appdata = os.environ.get("APPDATA", "")
    if appdata.startswith("/"):  # an MSYS2 shell may hand over a POSIX path
        appdata = subprocess.run(
            ["cygpath", "-w", appdata], capture_output=True, text=True
        ).stdout.strip()
    return Path(appdata) / "Code" / "User"


def vscode_running() -> bool:
    """True if a VS Code process (Code.exe) is running for any user."""
    if os.name != "nt":
        return False
    out = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq Code.exe", "/NH"],
        capture_output=True,
        text=True,
    ).stdout
    return "code.exe" in out.lower()


def make_replacer(old: str, new: str):
    # ...\Msys64\mingw64 followed by a separator or the end; any case, and
    # with single or doubled backslashes or forward slashes.
    pattern = re.compile(r"(?i)(msys64(?:\\\\|\\|/))" + re.escape(old) + r"(?=\\|/|$)")

    def fix(text: str) -> str:
        return pattern.sub(lambda m: m.group(1) + new, text)

    return fix


def rewrite(value, fix):
    """Apply fix to every string in a JSON value; return (value, changes)."""
    if isinstance(value, str):
        fixed = fix(value)
        return fixed, int(fixed != value)
    if isinstance(value, list):
        total = 0
        items = []
        for item in value:
            item, n = rewrite(item, fix)
            items.append(item)
            total += n
        return items, total
    if isinstance(value, dict):
        total = 0
        out = {}
        for key, item in value.items():
            item, n = rewrite(item, fix)
            out[key] = item
            total += n
        return out, total
    return value, 0


def process_db(db: Path, fix, dry_run: bool, stamp: str) -> int:
    """Rewrite the ms-python entries in one state.vscdb; return the count."""
    con = sqlite3.connect(str(db))
    try:
        updates = []
        changes = 0
        for key in KEYS:
            row = con.execute(
                "SELECT value FROM ItemTable WHERE key = ?", (key,)
            ).fetchone()
            if not row or row[0] is None:
                continue
            raw = row[0]
            text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
            try:
                data = json.loads(text)
            except ValueError:
                print("  skipped %s in %s: not JSON" % (key, db))
                continue
            data, n = rewrite(data, fix)
            if n:
                updates.append((json.dumps(data, separators=(",", ":")), key))
                changes += n
        if changes and not dry_run:
            con.close()
            shutil.copy2(db, db.with_name("%s.%s.bak" % (db.name, stamp)))
            con = sqlite3.connect(str(db))
            with con:
                con.executemany("UPDATE ItemTable SET value = ? WHERE key = ?", updates)
        return changes
    finally:
        con.close()


def workspace_name(db: Path) -> str:
    """The folder a workspaceStorage entry belongs to, for the report."""
    info = db.parent / "workspace.json"
    try:
        data = json.loads(info.read_text(encoding="utf-8"))
        return data.get("folder") or data.get("workspace") or db.parent.name
    except (OSError, ValueError):
        return db.parent.name if db.parent.name != "globalStorage" else "(global)"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Point VS Code's remembered Python interpreters at UCRT64."
    )
    parser.add_argument("--from", dest="old", default="mingw64")
    parser.add_argument("--to", dest="new", default="ucrt64")
    parser.add_argument(
        "--user-dir",
        type=Path,
        help="VS Code user folder (default: %%APPDATA%%\\Code\\User).",
    )
    parser.add_argument("--dry-run", action="store_true", help="Report only.")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Run even if VS Code seems to be running (it will undo the change).",
    )
    args = parser.parse_args(argv)

    user_dir = args.user_dir or default_user_dir()
    if not user_dir.is_dir():
        print("VS Code user folder not found: %s" % user_dir)
        return 1
    if not args.dry_run and not args.force and vscode_running():
        print(
            "VS Code is running. Close every VS Code window (and VS Code for"
            " other users), then run this again from PowerShell or an MSYS2"
            " window, not from a VS Code terminal."
        )
        return 1

    fix = make_replacer(args.old, args.new)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dbs = sorted((user_dir / "workspaceStorage").glob("*/state.vscdb"))
    global_db = user_dir / "globalStorage" / "state.vscdb"
    if global_db.is_file():
        dbs.append(global_db)

    changed = 0
    for db in dbs:
        try:
            n = process_db(db, fix, args.dry_run, stamp)
        except sqlite3.Error as exc:
            print("  could not update %s: %s" % (db, exc))
            continue
        if n:
            changed += 1
            print(
                "%s %3d path(s)  %s"
                % ("would fix" if args.dry_run else "fixed", n, workspace_name(db))
            )
    print(
        "\n%d of %d databases %s %s -> %s%s"
        % (
            changed,
            len(dbs),
            "would change" if args.dry_run else "changed",
            args.old,
            args.new,
            (
                ""
                if args.dry_run or not changed
                else " (backups: state.vscdb.%s.bak)" % stamp
            ),
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
