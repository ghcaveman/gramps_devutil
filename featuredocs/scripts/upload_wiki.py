#!/usr/bin/env python3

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

"""
upload_wiki.py - Compare a feature's wiki page and screenshots with the live
Gramps wiki, and upload what changed.

Lives in: featuredocs/scripts/upload_wiki.py

Usage, from the feature repo's root:

  1. See what would change. Reads the wiki only; needs no login:
       python featuredocs/scripts/upload_wiki.py my_feature

  2. When someone else has edited the page, save their version, and merge the
     edits you want to keep into README_<feature>.md (or the templates):
       python featuredocs/scripts/upload_wiki.py my_feature --pull

  3. Upload the page and the new or changed screenshots, after a summary and
     a question:
       python featuredocs/scripts/upload_wiki.py my_feature --upload

  4. When the wiki blocks scripts (HTTP 403), do the same through your own
     browser, signed in to the wiki as usual:
       python featuredocs/scripts/upload_wiki.py my_feature --manual
     It opens the upload form for each new or changed screenshot and the edit
     page, and copies what to paste. You do the saving. It cannot read the
     wiki: save the text of the live page's edit box as
     featuredocs/<feature>_live.mediawiki first, to see what would change.
     Add --no-browser when this runs as another Windows user than your browser
     does: it then copies each address for you to paste into your browser.

The page is the one the tool's Help button opens: help_url in the repo's
addon_package*.toml whose branch is <feature> (or give --page). The last
revision you pulled or uploaded is kept in
featuredocs/<feature>_wiki_state.json. An upload stops when the live page has a
newer revision than that, so nobody's edit is overwritten unseen. Screenshots
someone else uploaded last are only replaced with --replace-images.

Login
-----
Make a bot password on the wiki's Special:BotPasswords page (signed in as
yourself), with the rights "Edit existing pages", "Create, edit, and move
pages" and "Upload, replace, and move files". The script asks for its name
("User@botname") and password each time, or reads them from the environment
variables GRAMPS_WIKI_USER and GRAMPS_WIKI_PASSWORD. They are never saved.
"""

from __future__ import annotations

import argparse
import difflib
import getpass
import hashlib
import http.client
import http.cookiejar
import json
import mimetypes
import os
import re
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Any

FEATUREDOCS_DIR = Path(__file__).resolve().parent.parent
DEFAULT_API = "https://gramps-project.org/wiki/api.php"
USER_AGENT = "GrampsFeatureDocs/1.0 (upload_wiki.py; manual use)"
LOCAL_HOSTS = ("localhost", "127.0.0.1")
# Seconds to wait when the wiki says uploads are coming too fast.
RATE_LIMIT_WAIT = 65
RATE_LIMIT_TRIES = 3

# HTML and wiki tags that may appear in a page; any other <...> is a
# placeholder nobody filled in.
KNOWN_TAGS = {
    "abbr", "b", "big", "blockquote", "br", "center", "cite", "code", "dd",
    "del", "div", "dl", "dt", "em", "font", "gallery", "h2", "h3", "h4", "hr",
    "i", "includeonly", "ins", "kbd", "li", "noinclude", "nowiki", "ol",
    "onlyinclude", "p", "pre", "ref", "references", "s", "small", "source",
    "span", "strike", "strong", "sub", "sup", "syntaxhighlight", "table", "td",
    "th", "tr", "tt", "u", "ul", "var",
}  # fmt: skip


class WikiError(RuntimeError):
    """A problem to show the user without a traceback."""


# ------------------------------------------------------------
#
# The wiki's API
#
# ------------------------------------------------------------
class _SameHostRedirects(urllib.request.HTTPRedirectHandler):
    """Refuse redirects to another site, so a login is never sent there."""

    def redirect_request(  # type: ignore[no-untyped-def]
        self, req, fp, code, msg, headers, newurl
    ):
        """Follow a redirect only within the same https site."""
        old, new = urllib.parse.urlsplit(req.full_url), urllib.parse.urlsplit(newurl)
        if (old.scheme, old.netloc) != (new.scheme, new.netloc):
            raise WikiError(f"The wiki redirected to another address: {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


@dataclass
class LivePage:
    """The page as it is on the wiki now (revid 0: it does not exist)."""

    title: str
    revid: int = 0
    timestamp: str = ""
    user: str = ""
    comment: str = ""
    text: str = ""
    fetched_at: str = ""


@dataclass
class LiveImage:
    """The current version of a file on the wiki."""

    sha1: str
    user: str


class Wiki:
    """A small MediaWiki API client."""

    def __init__(self, api: str) -> None:
        """Set up the session for an api.php address."""
        parts = urllib.parse.urlsplit(api)
        if parts.scheme != "https" and parts.hostname not in LOCAL_HOSTS:
            raise WikiError("The API address must start with https://")
        self.api = api
        self.user = ""
        self._token = ""
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
            _SameHostRedirects(),
        )

    def call(
        self,
        params: dict[str, Any],
        post: bool = False,
        file: tuple[str, bytes] | None = None,
    ) -> dict[str, Any]:
        """Send one API request and return its answer; raise on an error."""
        fields = {"format": "json", "formatversion": "2", **params}
        url, data, headers = self.api, None, {"User-Agent": USER_AGENT}
        if file is not None:
            data, headers["Content-Type"] = _multipart(fields, file)
        elif post:
            data = urllib.parse.urlencode(fields).encode("utf-8")
        else:
            url += "?" + urllib.parse.urlencode(fields)
        request = urllib.request.Request(url, data=data, headers=headers)
        try:
            with self._opener.open(request, timeout=120) as response:
                raw = response.read()
        except urllib.error.HTTPError as err:
            if err.code == 403 and _is_bot_check(err):
                raise WikiError(
                    "The wiki's bot protection (Cloudflare) blocks scripts, so it "
                    "refused this one (HTTP 403). Use --manual to upload through "
                    "your own browser, or ask the wiki's webmaster to exempt "
                    f"{self.api}."
                ) from err
            raise WikiError(
                f"The wiki answered HTTP {err.code} ({err.reason})."
            ) from err
        except (OSError, http.client.HTTPException) as err:
            raise WikiError(f"Could not reach the wiki: {err}") from err
        try:
            answer = json.loads(raw)
        except ValueError as err:
            raise WikiError(
                f"{self.api} did not answer as a MediaWiki API. The address may be "
                "different (see --api), or the site may block scripts."
            ) from err
        if "error" in answer:
            error = answer["error"]
            raise ApiError(error.get("code", "?"), error.get("info", ""))
        return dict(answer)

    def login(self, user: str, password: str) -> None:
        """Sign in with a bot password."""
        token = self.call({"action": "query", "meta": "tokens", "type": "login"})
        result = self.call(
            {
                "action": "login",
                "lgname": user,
                "lgpassword": password,
                "lgtoken": token["query"]["tokens"]["logintoken"],
            },
            post=True,
        )["login"]
        if result.get("result") != "Success":
            raise WikiError(
                f"Login failed: {result.get('reason') or result.get('result')}"
            )
        self.user = str(result.get("lgusername") or user.split("@")[0])
        answer = self.call({"action": "query", "meta": "tokens", "type": "csrf"})
        self._token = answer["query"]["tokens"]["csrftoken"]

    def page(self, title: str) -> LivePage:
        """Read the current revision of a page."""
        answer = self.call(
            {
                "action": "query",
                "prop": "revisions",
                "titles": title,
                "rvprop": "ids|timestamp|user|comment|content",
                "rvslots": "main",
                "curtimestamp": "1",
            }
        )
        found = answer["query"]["pages"][0]
        if found.get("invalid"):
            raise WikiError(f"'{title}' is not a valid page name.")
        live = LivePage(found["title"], fetched_at=answer.get("curtimestamp", ""))
        if not found.get("missing"):
            revision = found["revisions"][0]
            # Wikis before 1.32 have no slots.
            slot = revision.get("slots", {}).get("main", revision)
            live.revid = int(revision["revid"])
            live.timestamp = revision["timestamp"]
            live.user = revision.get("user", "(hidden)")
            live.comment = revision.get("comment", "")
            live.text = slot.get("content", "")
        return live

    def image(self, name: str) -> LiveImage | None:
        """Return the current version of a file, or None when there is none."""
        answer = self.call(
            {
                "action": "query",
                "prop": "imageinfo",
                "titles": "File:" + name,
                "iiprop": "sha1|user",
            }
        )
        info = answer["query"]["pages"][0].get("imageinfo")
        if not info:
            return None
        return LiveImage(info[0].get("sha1", ""), info[0].get("user", "(hidden)"))

    def save_page(self, live: LivePage, text: str, summary: str) -> int:
        """
        Save the page over the revision in ``live`` and return the new
        revision. The wiki refuses it if someone saved in between.
        """
        params: dict[str, Any] = {
            "action": "edit",
            "title": live.title,
            "text": text,
            "summary": summary,
            "starttimestamp": live.fetched_at,
            "assert": "user",
            "token": self._token,
        }
        if live.revid:
            params.update(
                basetimestamp=live.timestamp, baserevid=live.revid, nocreate="1"
            )
        else:
            params["createonly"] = "1"
        result = self.call(params, post=True)["edit"]
        if result.get("result") != "Success":
            if "captcha" in result:
                raise WikiError(
                    "The wiki wants a CAPTCHA for this edit (usual for new accounts "
                    "adding links). Paste the .mediawiki text in your browser this time."
                )
            raise WikiError(f"The wiki did not save the page: {result}")
        return int(result.get("newrevid") or live.revid)

    def upload(self, path: Path, description: str, comment: str, replace: bool) -> None:
        """Upload one file, waiting when the wiki asks to slow down."""
        params = {
            "action": "upload",
            "filename": path.name,
            "comment": comment,
            "text": description,
            "assert": "user",
            "token": self._token,
        }
        if replace:
            params["ignorewarnings"] = "1"
        for attempt in range(1, RATE_LIMIT_TRIES + 1):
            try:
                result = self.call(params, file=(path.name, path.read_bytes()))
                break
            except ApiError as err:
                if err.code != "ratelimited" or attempt == RATE_LIMIT_TRIES:
                    raise
                print(f"  The wiki asks to slow down; waiting {RATE_LIMIT_WAIT} s...")
                time.sleep(RATE_LIMIT_WAIT)
        upload = result["upload"]
        if upload.get("result") != "Success":
            why = ", ".join(upload.get("warnings", {})) or upload.get("result")
            raise WikiError(f"{path.name} was not uploaded: {why}")


class ApiError(WikiError):
    """An error the wiki's API reported."""

    EXPLAINED = {
        "editconflict": "Someone saved the page just now. Run --pull and look again.",
        "articleexists": "The page was created meanwhile. Run --pull and look again.",
        "protectedpage": "The page is protected; ask a wiki administrator.",
        "readonly": "The wiki is read-only at the moment; try again later.",
        "permissiondenied": "The bot password lacks a right this needs (see --help).",
        "blocked": "This account is blocked from editing.",
    }

    def __init__(self, code: str, info: str) -> None:
        """Keep the code, and explain the usual ones."""
        self.code = code
        super().__init__(self.EXPLAINED.get(code) or f"The wiki said: {info} ({code})")


def _is_bot_check(err: urllib.error.HTTPError) -> bool:
    """Return True when Cloudflare refused the request, not the wiki itself."""
    if err.headers.get("cf-mitigated"):
        return True
    try:
        body = err.read(100_000)
    except (OSError, http.client.HTTPException):
        return False
    return b"Just a moment..." in body or b"challenge-platform" in body


def _multipart(fields: dict[str, Any], file: tuple[str, bytes]) -> tuple[bytes, str]:
    """Return a multipart/form-data body with a file, and its content type."""
    boundary = uuid.uuid4().hex
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
        f"{value}\r\n".encode("utf-8")
        for name, value in fields.items()
    ]
    name, content = file
    kind = mimetypes.guess_type(name)[0] or "application/octet-stream"
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
        f'filename="{name}"\r\nContent-Type: {kind}\r\n\r\n'.encode("utf-8")
        + content
        + f"\r\n--{boundary}--\r\n".encode("ascii")
    )
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


# ------------------------------------------------------------
#
# The local page
#
# ------------------------------------------------------------
def page_images(text: str) -> list[str]:
    """Return the image file names a page shows, each once."""
    names = re.findall(r"\[\[(?:File|Image):([^|\]]+)", text, flags=re.IGNORECASE)
    return list(dict.fromkeys(name.strip().replace(" ", "_") for name in names))


def page_problems(text: str) -> list[str]:
    """Return what is unfinished in a page: it should not be uploaded yet."""
    problems = []
    visible = re.sub(
        r"<(nowiki|pre|source|syntaxhighlight)\b[^>]*>.*?</\1>|<!--.*?-->",
        "",
        text,
        flags=re.DOTALL | re.IGNORECASE,
    )
    for number, line in enumerate(visible.split("\n"), 1):
        for match in re.finditer(r"<(/?)([A-Za-z][^<>]*)>", line):
            tag = re.split(r"[\s/]", match.group(2))[0].lower()
            if tag not in KNOWN_TAGS:
                problems.append(f"placeholder or stray brackets: {match.group(0)}")
        if "Caption describing what to capture" in line:
            problems.append("a screenshot still has the example caption")
        if "[VERIFY" in line:
            problems.append(f"still to verify: {line.strip()[:70]}")
        if "Copyright (C)" in line or "Free Software Foundation" in line:
            problems.append("the source file's license header is in the page")
    return list(dict.fromkeys(problems))


def addon_config(feature: str) -> dict[str, Any]:
    """
    Return the addon package config (addon_package*.toml) of the feature's
    branch, or {} when there is none.
    """
    for path in sorted(FEATUREDOCS_DIR.parent.glob("addon_package*.toml")):
        if path.name.endswith(".example.toml"):
            continue
        try:
            config = tomllib.loads(path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as err:
            raise WikiError(f"Could not read {path.name}: {err}") from err
        branches = config.get("branch")
        if feature in (branches if isinstance(branches, list) else [branches]):
            return config
    return {}


def help_page(feature: str) -> str:
    """
    Return the wiki page the feature's Help button opens, from help_url in
    the addon package config of this branch ('' when there is none).
    """
    registration = addon_config(feature).get("registration", {})
    url = urllib.parse.urlsplit(registration.get("help_url", ""))
    title = urllib.parse.parse_qs(url.query).get("title", [""])[0]
    if not title and "/index.php/" in url.path:
        title = urllib.parse.unquote(url.path.split("/index.php/", 1)[1])
    return str(title).replace("_", " ")


def load_state(path: Path) -> dict[str, Any]:
    """Return the remembered page name and revision."""
    if not path.is_file():
        return {}
    return dict(json.loads(path.read_text(encoding="utf-8")))


def save_state(path: Path, page: str, **changes: Any) -> None:
    """Remember the page name and, for example, the last revision seen."""
    state = load_state(path)
    if state.get("page") != page:
        state = {}
    state.update(page=page, **changes)
    path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def normalize(text: str) -> str:
    """Return page text as the wiki stores it: LF, no trailing space at the end."""
    return text.replace("\r\n", "\n").rstrip()


# ------------------------------------------------------------
#
# The steps
#
# ------------------------------------------------------------
@dataclass
class ImagePlan:
    """What to do with one screenshot."""

    path: Path
    action: str  # "upload", "replace", "same", "theirs" or "missing"
    user: str = ""


def plan_images(
    wiki: Wiki, names: list[str], images_dir: Path, replace: bool, me: str
) -> list[ImagePlan]:
    """Compare the page's screenshots with the files on the wiki."""
    plans = []
    for name in names:
        path = images_dir / name
        live = wiki.image(name)
        if not path.is_file():
            # An image that is only on the wiki is fine to show.
            plans.append(ImagePlan(path, "same" if live else "missing"))
        elif live is None:
            plans.append(ImagePlan(path, "upload"))
        elif live.sha1 == hashlib.sha1(path.read_bytes()).hexdigest():
            plans.append(ImagePlan(path, "same"))
        elif replace or (me and live.user == me):
            plans.append(ImagePlan(path, "replace", live.user))
        else:
            plans.append(ImagePlan(path, "theirs", live.user))
    return plans


IMAGE_TEXT = {
    "upload": "new, will be uploaded",
    "replace": "changed, will replace the version by {user}",
    "same": "already on the wiki",
    "theirs": "differs from the version by {user}; kept unless it is yours "
    "(checked after login) or you add --replace-images",
    "missing": "MISSING here and on the wiki",
}


def show_diff(live_text: str, live_name: str, text: str, limit: int) -> None:
    """Print the changes the upload would make to the live page."""
    lines = list(
        difflib.unified_diff(
            normalize(live_text).split("\n"),
            normalize(text).split("\n"),
            live_name,
            "yours",
            lineterm="",
            n=1,
        )
    )
    for line in lines[:limit]:
        print("  " + line)
    if len(lines) > limit:
        print(f"  ... {len(lines) - limit} more lines (see them all with --full-diff)")


def read_page(feature: str) -> tuple[str, list[str]]:
    """Return the built page's text, and what is unfinished in it."""
    page_file = FEATUREDOCS_DIR / f"{feature}.mediawiki"
    readme = FEATUREDOCS_DIR / f"README_{feature}.md"
    if not page_file.is_file():
        raise WikiError(f"{page_file} not found; build it first (--build).")
    text = page_file.read_text(encoding="utf-8")
    problems = page_problems(text)
    if readme.is_file() and readme.stat().st_mtime > page_file.stat().st_mtime + 1:
        problems.insert(0, f"{readme.name} is newer than the page; build it again")
    return text, problems


def show_problems(problems: list[str]) -> None:
    """Print why the page cannot be uploaded yet."""
    print("\nNot ready to upload:")
    for problem in problems:
        print(f"  - {problem}")


# ------------------------------------------------------------
#
# Uploading by hand, through the user's own browser
#
# ------------------------------------------------------------
def copy_to_clipboard(text: str) -> bool:
    """Put text on the clipboard. Return False when that is not possible."""
    if os.name == "nt":
        # clip.exe garbles accents and symbols, so PowerShell reads a file.
        shell = Path(
            os.environ.get("SystemRoot", r"C:\Windows"),
            "System32/WindowsPowerShell/v1.0/powershell.exe",
        )
        command = [
            str(shell),
            "-NoProfile",
            "-Command",
            "Set-Clipboard -Value (Get-Content -Raw -Encoding UTF8 "
            "-LiteralPath $env:WIKI_CLIP_FILE)",
        ]
    elif sys.platform == "darwin":
        command = ["pbcopy"]
    elif os.environ.get("WAYLAND_DISPLAY"):
        command = ["wl-copy"]
    else:
        command = ["xclip", "-selection", "clipboard"]
    data = text.encode("utf-8")
    with tempfile.TemporaryDirectory() as folder:
        clip_file = Path(folder, "clip.txt")
        clip_file.write_bytes(data)
        try:
            done = subprocess.run(
                command,
                input=None if os.name == "nt" else data,
                env={**os.environ, "WIKI_CLIP_FILE": str(clip_file)},
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return False
    return done.returncode == 0


def open_form(args: argparse.Namespace, **params: str) -> None:
    """
    Open one of the wiki's pages in the browser, and print its address. With
    --no-browser, wait while the user opens it: the clipboard is needed again.
    """
    base = args.api.removesuffix("api.php") + "index.php?"
    url = base + urllib.parse.urlencode(params)
    if not args.no_browser:
        print(f"  {url}")
        webbrowser.open(url)
        return
    copied = copy_to_clipboard(url)
    hint = " (it is on the clipboard)" if copied else ""
    print(f"  Open this address in your browser{hint}:")
    print(f"  {url}")
    input("  Press Enter when the page is open. ")


def ask(question: str) -> bool:
    """Ask a yes/no question; Enter means no."""
    return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")


def upload_images_by_hand(
    args: argparse.Namespace, title: str, names: list[str], state_file: Path
) -> None:
    """Open the upload form for each screenshot not sent this way before."""
    sent = dict(load_state(state_file).get("manual_images", {}))
    for name in names:
        path = (args.images_dir / name).resolve()
        if not path.is_file():
            continue  # run_by_hand has already said so
        sha1 = hashlib.sha1(path.read_bytes()).hexdigest()
        if sent.get(name) == sha1:
            print(f"\n{name}: not changed since you uploaded it.")
            continue
        if not ask(f"\n{name}: upload it now?"):
            continue
        where = str(path).replace("/", "\\") if os.name == "nt" else str(path)
        open_form(
            args,
            title="Special:Upload",
            wpDestFile=name,
            wpUploadDescription=f"Screenshot for [[{title}]].",
        )
        copied = copy_to_clipboard(where)
        print("  Choose this file, then press the wiki's upload button:")
        print(f"  {where}")
        if copied:
            print("  (The path is on the clipboard: paste it in the file window.)")
        if ask("  Is it uploaded?"):
            sent[name] = sha1
            save_state(state_file, title, manual_images=sent)


def run_by_hand(args: argparse.Namespace, title: str, state_file: Path) -> int:
    """Walk the user through the upload in their browser. Return the exit code."""
    page_file = FEATUREDOCS_DIR / f"{args.feature}.mediawiki"
    live_file = FEATUREDOCS_DIR / f"{args.feature}_live.mediawiki"
    text, problems = read_page(args.feature)
    names = page_images(text)
    for name in names:
        if not (args.images_dir / name).is_file():
            print(f"{name}: not in {args.images_dir}; fine if it is on the wiki.")
    if problems:
        show_problems(problems)
        return 1

    changed = True
    if live_file.is_file():
        live_text = live_file.read_text(encoding="utf-8-sig")
        changed = normalize(live_text) != normalize(text)
        if changed:
            print(f"Changes to the page, compared with {live_file.name}:")
            show_diff(live_text, "wiki", text, 10**9 if args.full_diff else 60)
        else:
            print("The page text is the same as in your copy of the live page.")
    else:
        print(
            f"There is no copy of the live page, so edits by others would be lost "
            f"unseen. On {title}'s edit page, copy all of the text and save it "
            f"as\n  {live_file}\nthen run this again."
        )
        open_form(args, title=title, action="edit")
        if not ask("Or is the page still empty on the wiki?"):
            return 1

    upload_images_by_hand(args, title, names, state_file)

    if not changed or not ask(f"\n{title}: replace its text now?"):
        return 0
    open_form(args, title=title, action="edit", summary=args.summary)
    if copy_to_clipboard(normalize(text) + "\n"):
        print("  Your page is on the clipboard.")
    else:
        print(f"  Could not use the clipboard. Copy all of {page_file} yourself.")
    print("  1. If the page has changed since you copied it, stop here.")
    print("  2. Click in the edit box, press Ctrl+A, then Ctrl+V.")
    print("  3. Press Show preview, look it over, and save.")
    if ask("  Is it saved?"):
        live_file.write_text(normalize(text) + "\n", encoding="utf-8", newline="\n")
        save_state(state_file, title)
    return 0


def run(args: argparse.Namespace) -> int:
    """Compare, pull or upload. Return the exit code."""
    live_file = FEATUREDOCS_DIR / f"{args.feature}_live.mediawiki"
    state_file = FEATUREDOCS_DIR / f"{args.feature}_wiki_state.json"
    state = load_state(state_file)
    title = args.page or help_page(args.feature) or state.get("page")
    if not title:
        raise WikiError(
            "No help_url found for this feature in addon_package*.toml; name the "
            'page with --page "Addon:MyFeature_Tool".'
        )

    wiki = Wiki(args.api)
    if args.manual:
        return run_by_hand(args, str(title), state_file)
    live = wiki.page(title)
    seen = int(state.get("revid", 0)) if state.get("page") == live.title else 0
    if live.revid:
        print(f"{live.title}: last edited {live.timestamp} by {live.user}")
        if live.comment:
            print(f"  Edit summary: {live.comment}")
    else:
        print(f"{live.title}: not on the wiki yet")

    if args.pull:
        if not live.revid:
            print("Nothing to pull.")
            return 0
        live_file.write_text(live.text + "\n", encoding="utf-8", newline="\n")
        save_state(state_file, live.title, revid=live.revid)
        print(f"Saved the live page to {live_file}")
        print(
            "Merge what you want to keep into your README or templates and rebuild. "
            "The next --upload replaces this revision with your page."
        )
        return 0

    text, problems = read_page(args.feature)
    changed = normalize(live.text) != normalize(text)
    unseen = bool(live.revid) and live.revid != seen and changed
    if changed and live.revid:
        print("\nChanges to the page:")
        show_diff(
            live.text,
            f"wiki (revision {live.revid})",
            text,
            10**9 if args.full_diff else 60,
        )
    elif not changed:
        print("\nThe page text is the same.")

    if args.upload and not problems and not unseen:
        user = os.environ.get("GRAMPS_WIKI_USER") or input("Bot password name: ")
        password = os.environ.get("GRAMPS_WIKI_PASSWORD") or getpass.getpass()
        wiki.login(user.strip(), password)

    plans = plan_images(
        wiki, page_images(text), args.images_dir, args.replace_images, wiki.user
    )
    print("\nScreenshots:")
    for plan in plans:
        print(f"  {plan.path.name}: {IMAGE_TEXT[plan.action].format(user=plan.user)}")
        if plan.action == "missing":
            problems.append(f"{plan.path.name} does not exist")

    if problems:
        show_problems(problems)
    if unseen:
        print(
            f"\nYou have not looked at the live revision by {live.user} yet. Run "
            "--pull, and merge what you want to keep."
        )
    if problems or unseen:
        return 1

    to_send = [plan for plan in plans if plan.action in ("upload", "replace")]
    if not changed and not to_send:
        print("\nNothing to upload.")
        if args.upload:
            save_state(state_file, live.title, revid=live.revid)
        return 0
    if not args.upload:
        print("\nReady. Run again with --upload to do this.")
        return 0

    what = [f"{len(to_send)} screenshots"] if to_send else []
    what += ["the page"] if changed else []
    answer = input(f"\nUpload {' and '.join(what)} as {wiki.user}? Type yes: ")
    if answer.strip().lower() != "yes":
        print("Nothing was uploaded.")
        return 1
    # Screenshots first, so the page never shows a missing one.
    for plan in to_send:
        wiki.upload(
            plan.path,
            f"Screenshot for [[{live.title}]].",
            args.summary,
            plan.action == "replace",
        )
        print(f"  Uploaded {plan.path.name}")
    revid = live.revid
    if changed:
        revid = wiki.save_page(live, normalize(text), args.summary)
        print(f"  Saved {live.title} (revision {revid})")
    save_state(state_file, live.title, revid=revid)
    return 0


def main() -> int:
    """Read the command line and run."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("feature", help="Feature slug, e.g. gwizard_filemerge")
    parser.add_argument("--page", help="Wiki page name, when help_url is not it")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--pull", action="store_true", help="Save the live page here")
    action.add_argument("--upload", action="store_true", help="Upload what changed")
    action.add_argument(
        "--manual",
        action="store_true",
        help="Upload through your browser, when the wiki blocks scripts",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="With --manual: copy each address instead of opening it",
    )
    parser.add_argument(
        "--replace-images",
        action="store_true",
        help="Also replace changed screenshots someone else uploaded",
    )
    parser.add_argument("--full-diff", action="store_true", help="Show every change")
    parser.add_argument("--summary", default="Update documentation and screenshots")
    parser.add_argument("--images-dir", type=Path, default=FEATUREDOCS_DIR / "images")
    parser.add_argument("--api", default=DEFAULT_API, help=f"Default: {DEFAULT_API}")
    args = parser.parse_args()
    # Page text may hold characters a Windows console cannot show.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    try:
        return run(args)
    except WikiError as err:
        print(f"Error: {err}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
