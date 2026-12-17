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

import argparse
import re
import sys
from pathlib import Path

ITEM_RE = re.compile(r"^(\s*)(?:(\d+)\.|[-*])\s+(.*)$")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")


def convert_inline(text: str) -> str:
    """Convert the images, links, emphasis and code in one line of text."""
    # Convert Images: ![Caption](images/foo.png) -> [[File:foo.png|thumb|Caption]]
    text = re.sub(
        r"!\[([^\]]*)\]\((?:[^)/]+/)*([^)]+)\)",
        r"[[File:\2|thumb|\1]]",
        text,
    )

    # Convert Links: [Text](https://url) -> [https://url Text]
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"[\2 \1]", text)

    # Convert Bold (**text**) and Italic (*text*)
    text = re.sub(r"\*\*(.+?)\*\*", r"'''\1'''", text)
    text = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"''\1''", text)

    # Convert Inline Code (`code`)
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", text)


def steps_go_on(lines: list[str], start: int, number: int) -> bool:
    """
    Return True when the numbered list interrupted at lines[start] goes on
    below, in the same section, with the step after number.
    """
    in_code_block = False
    for line in lines[start:]:
        if line.strip().startswith("```"):
            in_code_block = not in_code_block
        if in_code_block:
            continue
        if HEADING_RE.match(line):
            return False
        item = ITEM_RE.match(line)
        if item and item.group(2) and not item.group(1):
            return int(item.group(2)) == number + 1
    return False


def md_to_mediawiki(md_text: str) -> str:
    """
    Convert Markdown to MediaWiki markup.

    MediaWiki ends a list, and starts numbering again at 1, at a blank line or
    at any line without the list's own prefix. So blank lines between items
    are dropped, nested items get the prefix of the items above them ("#*"),
    and other text inside an item becomes an indented line ("#:").
    """
    lines = md_text.splitlines()
    out: list[str] = []
    in_code_block = False
    code_indent = 0
    # The open list items, outermost first: indentation and "#" or "*".
    stack: list[tuple[int, str]] = []
    step = 0  # number of the last outermost numbered item
    blank = False  # a blank line was held back inside a list
    can_join = False  # the last line written is text a wrapped line belongs to

    def prefix() -> str:
        """Return the wiki prefix of the innermost open item."""
        return "".join(marker for _indent, marker in stack)

    for index, raw_line in enumerate(lines):
        is_fence = raw_line.strip().startswith("```")
        if in_code_block:
            if is_fence:
                in_code_block = False
                out.append("</syntaxhighlight>")
            else:
                lead = len(raw_line) - len(raw_line.lstrip(" "))
                out.append(raw_line[min(lead, code_indent) :])
            continue

        line = raw_line.expandtabs(4)
        text = line.strip()
        indent = len(line) - len(line.lstrip())

        if not text:
            if stack:
                blank = True
            else:
                out.append("")
            can_join = False
            continue

        heading = HEADING_RE.match(line)
        item = None if heading or is_fence else ITEM_RE.match(line)
        in_steps = bool(stack) and stack[0][1] == "#"

        if item:
            marker = "#" if item.group(2) else "*"
            if (
                marker == "*"
                and in_steps
                and indent <= stack[0][0]
                and steps_go_on(lines, index, step)
            ):
                # Bullets under a step that were not indented.
                indent = stack[0][0] + 1
            outer = stack[0] if stack else None
            while stack and stack[-1][0] >= indent:
                stack.pop()
            if outer and not stack and outer[1] != marker:
                out.append("")  # a different list starts here
            stack.append((indent, marker))
            if len(stack) == 1 and item.group(2):
                step = int(item.group(2))
            out.append(f"{prefix()} {convert_inline(item.group(3).strip())}")
            blank = False
            can_join = True
            continue

        if stack and not heading:
            if can_join and not is_fence and not text.startswith(("|", "<")):
                # The rest of an item that is wrapped over several lines.
                out[-1] += " " + convert_inline(text)
                continue
            inside = indent > stack[0][0]
            if inside or (in_steps and steps_go_on(lines, index, step)):
                while len(stack) > 1 and stack[-1][0] >= indent:
                    stack.pop()
                lead_in = prefix() + ": "
                blank = False
            else:
                lead_in = ""
        else:
            lead_in = ""

        if not lead_in and stack:
            stack.clear()
            if blank:
                out.append("")
            blank = False

        if is_fence:
            lang = text.lstrip("`").strip()
            in_code_block = True
            code_indent = indent
            out.append(f'{lead_in}<syntaxhighlight lang="{lang or "text"}">')
            can_join = False
        elif heading:
            # Convert Headings (# -> =, ## -> ==, etc.)
            level = "=" * len(heading.group(1))
            out.append(f"{level} {heading.group(2).strip()} {level}")
            can_join = False
        else:
            out.append(lead_in + convert_inline(text if lead_in else line))
            can_join = bool(lead_in)

    return "\n".join(out)


def print_screenshot_checklist(mediawiki_text: str, image_dir: Path) -> int:
    # Matches [[File:filename.png|opt1|opt2|Caption text]]
    file_tags = re.findall(r"\[\[File:([^|\]]+)(?:\|([^\]]*))?\]\]", mediawiki_text)

    if not file_tags:
        print("\nScreenshot Checklist: No [[File:...]] tags found.")
        return 0

    # Deduplicate while preserving order
    seen = set()
    unique_files = []
    for filename, params in file_tags:
        clean_name = filename.strip()
        if clean_name in seen:
            continue
        seen.add(clean_name)

        # Extract the caption (usually the last non-keyword pipe-separated parameter)
        caption = "(No caption provided)"
        if params:
            parts = [p.strip() for p in params.split("|") if p.strip()]
            keywords = {
                "thumb",
                "thumbnail",
                "frame",
                "frameless",
                "border",
                "right",
                "left",
                "center",
                "none",
                "baseline",
                "middle",
                "sub",
                "super",
                "text-top",
                "text-bottom",
                "top",
                "bottom",
            }
            caption_parts = [
                p
                for p in parts
                if p.lower() not in keywords and not re.match(r"^\d+px$", p.lower())
            ]
            if caption_parts:
                caption = caption_parts[-1]

        unique_files.append((clean_name, caption))

    missing_count = 0
    print(
        f"\nScreenshot Checklist ({len(unique_files)} image(s) referenced in {image_dir}):"
    )
    print("-" * 65)
    for fname, caption in unique_files:
        exists = (image_dir / fname).is_file()
        if exists:
            status = "[EXISTS] "
        else:
            status = "[MISSING]"
            missing_count += 1
        print(f"  {status} {fname}")
        print(f"             Capture: {caption}")
    print("-" * 65)
    return missing_count


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Convert Gramps feature Markdown docs to MediaWiki and audit screenshots."
    )
    parser.add_argument(
        "input_file",
        type=Path,
        help="Path to input .md file (or existing .mediawiki file when using --check-only)",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Audit an existing .mediawiki file for missing screenshots without writing changes",
    )
    parser.add_argument(
        "--header",
        type=Path,
        help="Optional MediaWiki header template file to prepend",
    )
    parser.add_argument(
        "--footer",
        type=Path,
        help="Optional MediaWiki footer template file to append",
    )
    parser.add_argument(
        "--images-dir",
        type=Path,
        help="Directory containing local screenshots (defaults to <input_dir>/images)",
    )

    args = parser.parse_args()

    if not args.input_file.is_file():
        print(f"Error: File not found: {args.input_file}", file=sys.stderr)
        sys.exit(1)

    image_dir = (
        args.images_dir if args.images_dir else (args.input_file.parent / "images")
    )

    if args.check_only:
        mediawiki_text = args.input_file.read_text(encoding="utf-8")
        missing = print_screenshot_checklist(mediawiki_text, image_dir)
        sys.exit(1 if missing > 0 else 0)

    header = args.header.read_text(encoding="utf-8") + "\n" if args.header else ""
    footer = "\n" + args.footer.read_text(encoding="utf-8") if args.footer else ""

    converted = md_to_mediawiki(args.input_file.read_text(encoding="utf-8"))
    final_mediawiki = header + converted + footer

    out_path = args.input_file.with_suffix(".mediawiki")
    out_path.write_text(final_mediawiki, encoding="utf-8")
    print(f"Generated: {out_path}")

    print_screenshot_checklist(final_mediawiki, image_dir)


if __name__ == "__main__":
    main()
