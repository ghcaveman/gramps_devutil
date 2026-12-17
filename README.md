# gramps_devutil

Shared development tooling for Kevin White's Gramps feature work. The Gramps
fork is split into many feature repos (buttonswap, gwizard file merge, media
fix, citation fix, ...), and they all use the same helper scripts, templates
and test data. Those shared files live here, in one repo, so a fix is made
once and checked in once.

## How this repo is used

1. **The master copy lives here.** Every shared script, template and test
   file is edited and committed in `C:\gramps_dev\gramps_devutil`.
2. **Feature repos get copies.** The files are copied into each feature repo
   (for example `C:\gramps_dev\gramps_gwizard_mediafix_plugin`). There the
   copies are gitignored, so they never end up in a feature branch or a pull
   request to Gramps.
3. **Fixes flow back here.** If you change a copy inside a feature repo, the
   change is not under source control there. Move it back into
   gramps_devutil, commit it, and recopy it to the other feature repos.

Copy layout in a feature repo:

| From gramps_devutil       | To the feature repo         |
|---------------------------|-----------------------------|
| `package_addon.py`        | repo root                   |
| `check_banner.bash`       | repo root                   |
| `banner_template.txt`     | repo root                   |
| `environment_create.py`   | repo root (or run from here with `--target`) |
| `msys2_setup/`            | master copy only; excluded if present in feature repos |
| `featuredocs/`            | `featuredocs/`              |
| `test_images/`            | `test_images/` (gwizard repos) |
| `gwizard_*.ged`, test-data README and image script | repo root (gwizard repos) |

## Contents

```
gramps_devutil/
├── README.md                        this file
├── package_addon.py                 builds an addon zip from a feature branch
├── addon_package.example.toml       annotated config for package_addon.py
├── check_banner.bash                checks GPL banners on changed .py files
├── banner_template.txt              the banner check_banner.bash expects
├── environment_create.py            sets up VS Code F5 debugging of Gramps
├── msys2_setup/                     installs/updates MSYS2 for Gramps (not copied)
│   ├── setup_msys2.ps1              Windows side: installs MSYS2, runs the steps
│   ├── setup_msys2_ucrt64.bash      MSYS2 side: packages, tweaks, VS Code, venv
│   └── fix_vscode_python_interpreters.py  VS Code's remembered interpreters -> UCRT64
├── crib_notes.md                    git commands for the fork/branch workflow
├── final_checklist.txt              what to check before a feature is done
├── todo_list.txt                    running to-do list
├── gwizard_data_base.ged            gwizard test tree (import first)
├── gwizard_mergefrom.ged            gwizard test tree (merged into the base)
├── gwizard_testdata_README.txt      how to load and use the gwizard test data
├── make_gwizard_testdata_images.py  regenerates the test images (Pillow)
├── test_images/                     gwizard test media
│   ├── .gitignore
│   ├── FamilyTree/                  media base path for the test trees
│   └── Downloads/                   media outside the base path
└── featuredocs/                     wiki documentation pipeline
    ├── .gitignore
    ├── build_feature_docs.py        prepare AI prompt / build .mediawiki
    ├── create_example_wiki.bash     template per-feature driver script
    ├── scripts/
    │   ├── md_to_mediawiki.py       Markdown -> MediaWiki converter
    │   ├── check_missing_images.py  audits screenshot references
    │   └── upload_wiki.py           compares with / uploads to the Gramps wiki
    ├── templates/
    │   ├── header.mediawiki         addon infobox and intro
    │   └── footer.mediawiki         prerequisites, issues, categories
    └── devnotes/                    design notes and AI prompts
        ├── AdaptCodeForCorrectButtonSwap.md
        ├── GenerateFeatureWikiEntry.md
        ├── buttonswap/              button/dialog placement data and test plans
        └── funbase/                 AI prompts for branch syncing
```

## Requirements

- Windows with **MSYS2**, UCRT64 environment, for the bash scripts and the
  Gramps build. See [Setting up MSYS2](#setting-up-msys2) below.
  `environment_create.py` looks in `C:\Program Files\Msys64` first, then
  `C:\msys64`.
- **Python 3.11 or later** for `package_addon.py` (it uses `tomllib`).
- **git**, and a feature repo whose `origin` has the parent branch fetched.
- **xgettext** (GNU gettext) on `PATH` to build `po/template.pot`, or pass
  `--skip-pot`.
- **Pillow** (`pip install pillow`) only to regenerate the test images.

### Setting up MSYS2

**Scripted setup (both machines).** `msys2_setup\setup_msys2.ps1` does
everything below, plus the local tweaks, and moves a MINGW64 setup over to
UCRT64. Every run checks what is already there, so it is safe to repeat,
and every file it changes is backed up first as `<file>.<date>-<time>.bak`.
Add `-DryRun` to see what it would change without changing anything.

| Machine | MSYS2 root                  | Temp folder (mounted at `/tmp`) | Dev user        |
|---------|-----------------------------|---------------------------------|-----------------|
| `home`  | `C:\Program Files\msys64` | `C:\tmp`                       | `gramps`        |
| `work`  | `C:\msys64`                | `C:\temp`                      | your login user |

```powershell
# Elevated PowerShell (Run as administrator): the machine-wide steps
powershell -ExecutionPolicy Bypass -File C:\gramps_dev\gramps_devutil\msys2_setup\setup_msys2.ps1 -Machine home -Steps install,packages,system
# Then logged in as the user you develop as (home: gramps):
powershell -ExecutionPolicy Bypass -File C:\gramps_dev\gramps_devutil\msys2_setup\setup_msys2.ps1 -Machine home -Steps user,venv
# Work laptop, where you develop as the login user (elevated shell):
powershell -ExecutionPolicy Bypass -File C:\gramps_dev\gramps_devutil\msys2_setup\setup_msys2.ps1 -Machine work
```

The steps:

- **install**: downloads the MSYS2 installer into the temp folder and
  installs to the MSYS2 root. Skipped if MSYS2 is already there.
- **packages**: `pacman -Syuu` until up to date, then the package list in
  `goatgramps_core\aio\build.sh` (read from the file, so it stays in step;
  `-GrampsSrc` points elsewhere), and `gtk3`, `librsvg`, `gettext-tools`,
  `python-hatchling` for `environment_create.py`. It installs the current
  `gspell`, `enchant` and `graphviz`, not the older versions build.sh pins:
  those can break after an MSYS2 update (in Dec 2026 the pinned gspell 1.14.0
  needed ICU 78 while MSYS2 had moved to ICU 79, so Gramps wouldn't start).
  `-AioPins` installs the pinned ones anyway; build.sh installs them itself
  when you build the installer. Also installs `gh`, `black` and `mypy`, and
  `orjson` (pip) into the UCRT64 Python. Installs the UCRT64 twin of every
  MINGW64 package you installed yourself, and writes a report
  (`<temp>\mingw64_migration_<date>.txt`) of anything with no twin and of the
  pip packages in the MINGW64 Python. Rebuilds the UCRT64 CA bundle with
  `trust extract` when `update-ca-trust` fails (it does under Program Files).
- **system**: mounts the temp folder at `/tmp` in `/etc/fstab`, points
  `TMP`/`TEMP`/`TMPDIR` at `/tmp` in `/etc/profile.d/windowstmp.sh`, and
  removes the older copy of that override from `/etc/bash.bashrc`. Close
  every MSYS2 window and VS Code terminal afterwards so the mount changes.
- **user** (the Windows user running it): in `~/.bashrc` and
  `~/.bash_profile` turns the old `MSYSTEM=MINGW64`, `/mingw64/bin` PATH,
  `TMP`/`TEMP` and `gh` alias lines into no-ops, and adds a marked block (a
  note when a shell isn't UCRT64, and a `grampsvenv` alias). Sets git
  `core.autocrlf`, `pull.rebase` and `pull.ff`, runs `gh auth setup-git` if
  gh is logged in, and in the VS Code user `settings.json` adds an
  **MSYS2 UCRT64** terminal profile (made the default) and points
  `python.defaultInterpreterPath` at the UCRT64 Python (the one F5 uses). It
  turns off the Python extensions' terminal auto-activation, which types a
  Windows-path `source` command that MSYS2 bash can't run; use `grampsvenv`.
- **venv**: `<temp>\grampspythonenv`, made the way `aio/build.sh` makes it
  (`--system-site-packages`, same pip packages, plus `types-requests`), so
  you can debug without building the installer. `build.sh` remakes it.

VS Code's Python extensions also remember an interpreter for every
workspace, in VS Code's own storage rather than in `.vscode`, so
environment_create.py (which fixes F5) doesn't reach them; they drive the
Testing panel, IntelliSense and "Run Python File". With every VS Code window
closed, run this from PowerShell or an MSYS2 window as the user you develop
as; `--dry-run` reports first, and each changed database is backed up:

```bash
python C:/gramps_dev/gramps_devutil/msys2_setup/fix_vscode_python_interpreters.py --dry-run
python C:/gramps_dev/gramps_devutil/msys2_setup/fix_vscode_python_interpreters.py
```

MINGW64 is kept until you add `-RemoveMingw64`, which uninstalls every
MINGW64 package and drops MINGW64 terminal profiles from VS Code. Do that
once Gramps runs from UCRT64 (`python environment_create.py --check`). The
bash script also runs on its own from any MSYS2 shell:
`msys2_setup/setup_msys2_ucrt64.bash --help`.

**By hand:**

Gramps on Windows runs on MSYS2's Python and GTK, not on a python.org
install. MSYS2 has several environments; use **UCRT64**. MSYS2 recommends
it, it is what the Gramps Windows installer is built with, and MSYS2 is
phasing out MINGW64. It no longer adds packages to MINGW64, and it has
stopped building some existing ones there, including `osm-gps-map` (the
Geography view) and `gexiv2`.

1. Install MSYS2 from <https://www.msys2.org/>. The default folder is
   `C:\msys64`; `environment_create.py` also checks
   `C:\Program Files\Msys64`.
2. Open the **MSYS2 UCRT64** shell and update until nothing is left. If it
   asks you to close the window, close it, reopen the UCRT64 shell and run
   it again:

   ```bash
   pacman -Syu
   ```

3. Install Gramps' prerequisites:

   ```bash
   pacman -S --needed git \
       mingw-w64-ucrt-x86_64-python \
       mingw-w64-ucrt-x86_64-python-pip \
       mingw-w64-ucrt-x86_64-python-setuptools \
       mingw-w64-ucrt-x86_64-python-wheel \
       mingw-w64-ucrt-x86_64-adwaita-icon-theme \
       mingw-w64-ucrt-x86_64-rust \
       mingw-w64-ucrt-x86_64-python-gobject \
       mingw-w64-ucrt-x86_64-gtk3 \
       mingw-w64-ucrt-x86_64-python-cairo \
       mingw-w64-ucrt-x86_64-librsvg \
       mingw-w64-ucrt-x86_64-python-build \
       mingw-w64-ucrt-x86_64-python-hatchling \
       mingw-w64-ucrt-x86_64-gettext-tools \
       mingw-w64-ucrt-x86_64-osm-gps-map \
       mingw-w64-ucrt-x86_64-python-icu \
       mingw-w64-ucrt-x86_64-python-imagesize \
       mingw-w64-ucrt-x86_64-graphviz \
       mingw-w64-ucrt-x86_64-ghostscript \
       mingw-w64-ucrt-x86_64-gexiv2 \
       mingw-w64-ucrt-x86_64-geocode-glib \
       mingw-w64-ucrt-x86_64-gspell \
       mingw-w64-ucrt-x86_64-python-pillow
   ```

4. Install `orjson`, which Gramps needs to start. MSYS2 has no package for
   it, so pip builds it from source (that is what `rust` above is for).
   MSYS2 marks its Python as externally managed, hence the flag:

   ```bash
   /ucrt64/bin/python -m pip install --break-system-packages orjson
   ```

5. Check the result. This changes nothing; it lists what is present and
   missing and prints the `pacman` command for anything missing:

   ```bash
   python environment_create.py --check
   ```

Everything from the top of that list down to `gettext-tools`, plus
`orjson`, is needed to build and start Gramps. The rest add features (maps,
sorting, graphs, image metadata, spell checking), and `--check` lists them
as recommended or optional.

**Moving from MINGW64.** The two environments are separate trees, so
install the packages above in UCRT64 and run `environment_create.py`
again. With both installed it picks UCRT64 first, as long as UCRT64 passes
the check, and rewrites the F5 configuration to match. `--env mingw64`
keeps the old one.

---

## package_addon.py: build a Gramps addon zip

Gramps features are developed inside the core Gramps tree, with modules spread
over `gramps/gen`, `gramps/gui` and `gramps/plugins`. An addon has to be one
flat folder. `package_addon.py` turns a feature branch into an installable
addon zip:

- Copies the addon's modules into one flat `<package>/` folder.
- Rewrites imports to suit the flat layout. For example,
  `from gramps.gui.gwizard.gwizardcompare import X` becomes
  `from gwizardcompare import X`. The rules come from each file's own path,
  so the config needs no regexes.
- Bundles unit tests, test helpers and optional test data into
  `<package>/tests/`, along with a `tests/__init__.py` that makes the flat
  modules importable.
- Generates `<package>/<package>.gpr.py` from the `[registration]` section.
- Generates `<package>/po/template.pot` with xgettext, the same way
  addons-source `make.py init` does.
- Normalizes newlines to LF, so the zip comes out identical whatever the
  checkout's line-ending setting.
- Warns about:
  - lines that still point into the core tree after rewriting;
  - files changed on the branch that no config bundles, provides, excludes
    or ignores.

### Setup

1. Copy `package_addon.py` into the feature repo root, unchanged. Nothing
   project-specific goes in it.
2. Copy `addon_package.example.toml` there as `addon_package_<name>.toml`
   (for example `addon_package_mediafix.toml`), then fill it in, including
   `branch`, the branch it is built from. Give every repo its own name: a
   child branch then carries its parents' configs unchanged, so merges never
   conflict on them, and the changed-files check counts the parents' files
   as accounted for.

   Without `--config`, the script uses the only `addon_package*.toml` in the
   repo root, or, when there are several, the one whose `branch` names the
   checked-out branch. `--which` prints the one it would use.

Key config sections (all are documented in the example file):

| Section             | Purpose |
|---------------------|---------|
| `package`, `zip_name` | Folder name in the zip and the output file name (`{package}_v{version}.zip` by default) |
| `branch`            | The branch (or list of branches) the config is built from; picks the config when the repo holds several |
| `[registration]`    | Fields for the generated `.gpr.py`: id, name, description, fname, toolclass, authors, Gramps version range, ... |
| `[files]`           | `modules`, `tests`, `test_helpers`, `exclude`, `keep_unrewritten`, and an optional `[files.test_data]` tree |
| `[[dependencies]]`  | Other addons this one needs at run time. Their modules are flattened but not bundled |
| `[check]`           | `base` branch to compare against (detected if unset) and `ignore` globs for the changed-files check |
| `[translations]`    | xgettext keywords |

Globs: `*` and `?` match within one folder, and `**` spans folders.
`__init__.py` files are never bundled.

### Usage

```bash
python package_addon.py 0.1.0                       # build with version 0.1.0
python package_addon.py --version 0.1.0             # same
python package_addon.py --config addon_package_mediafix.toml 0.1.0
python package_addon.py --which                     # print the config it would use
python package_addon.py --check                     # report only, write no zip
python package_addon.py 0.1.0 --skip-pot            # no po/template.pot
python package_addon.py 0.1.0 -o dist/MyAddon.zip   # custom output path
python package_addon.py 0.1.0 --log package_output.txt -v
```

The default version is `0.0.1`. By default the zip is written to the repo
root.

---

## featuredocs/: Gramps wiki pages for a feature

A two-stage pipeline that produces a Gramps Wiki addon page for a feature
branch. It documents only what the branch itself adds. See
`featuredocs/devnotes/GenerateFeatureWikiEntry.md` for the reasoning.

### Stage 1: prepare (`--prepare`)

Reads `changed_files.txt` and the isolated `git diff <parent>...HEAD` for
those files, plus any `.gpr.py` registration file, and writes:

- `featuredocs/<feature>_prompt.txt`: a ready-to-paste prompt for an AI
  assistant (Cline, ChatGPT, Claude). It includes the documentation rules,
  the screenshot naming convention and the screenshots already in
  `featuredocs/images/`.
- `featuredocs/README_<feature>.md`: a starter README, created only if one
  doesn't exist yet.

Paste the prompt into the AI assistant and have it fill in
`README_<feature>.md`. If the output is wrong, fix the automation (the
prompt builder or the templates), not just the generated README.

### Stage 2: build (`--build`)

- Converts `README_<feature>.md` to MediaWiki markup with
  `scripts/md_to_mediawiki.py`.
- Wraps it with `templates/header.mediawiki` and
  `templates/footer.mediawiki`. The display name comes from the driver
  script; the addon ID, type, folder, wiki page, Gramps versions and required
  Python modules come from the branch's `addon_package*.toml`, and the
  one-sentence summary from `summary` in its `[wiki]` table. A value that is missing is reported
  and its placeholder stays in the page.
- Writes `featuredocs/<feature>.mediawiki`.
- Runs `scripts/check_missing_images.py` against `featuredocs/images/`,
  prints the audit and saves it to `featuredocs/<feature>_image_audit.txt`.
  The exit code is 0 only when every referenced screenshot exists.

### Usage

The simplest way is a per-feature driver script.
`featuredocs/create_example_wiki.bash` is a template for one: it generates
`changed_files.txt` from `origin/<parent>...HEAD`, runs both stages, and
deletes `changed_files.txt` afterwards if it created it.

To set one up for a feature, in the feature repo:

1. Copy the template, replacing `example` with the feature's slug:

   ```bash
   cp featuredocs/create_example_wiki.bash featuredocs/create_my_feature_wiki.bash
   ```

2. Edit the three values at the top of the copy:

   ```bash
   FEATURE="my_feature"                 # slug used in every generated file name
   PLUGIN_DISPLAY_NAME="My Feature"     # name shown on the wiki page
   PARENT_BRANCH="functionality_base"   # branch the feature started from
   ```

3. Commit the copy in the feature repo. Only the template is gitignored
   there, so each feature keeps its own script.
4. Run it from the repo root:

   ```bash
   ./featuredocs/create_my_feature_wiki.bash
   ```

5. Paste `featuredocs/my_feature_prompt.txt` into your AI assistant, save
   its answer as `featuredocs/README_my_feature.md`, take the screenshots it
   asks for, and run the script again to rebuild the `.mediawiki` page.

To run the stages directly instead:

```bash
git diff --name-only origin/functionality_base...HEAD > changed_files.txt
python featuredocs/build_feature_docs.py my_feature \
    --parent functionality_base --filelist changed_files.txt --prepare
python featuredocs/build_feature_docs.py my_feature \
    --plugin-display-name "My Feature" --build
```

`--parent` defaults to `functionality_base`, and `--filelist` defaults to
`./changed_files.txt`.

The helper scripts also work on their own:

```bash
python featuredocs/scripts/md_to_mediawiki.py featuredocs/README_X.md \
    --header featuredocs/templates/header.mediawiki \
    --footer featuredocs/templates/footer.mediawiki
python featuredocs/scripts/md_to_mediawiki.py featuredocs/X.mediawiki --check-only
python featuredocs/scripts/check_missing_images.py featuredocs/X.mediawiki \
    --images-dir featuredocs/images
```

### Screenshots

Screenshots go in `featuredocs/images/` in the feature repo and are named
`<feature>-<short-name>.png`. The header template always shows
`<feature>-main.png`, the main window as it first opens. Reference each
image once in the README as
`![Caption](images/<feature>-<short-name>.png)`.

### Uploading to the wiki

`scripts/upload_wiki.py` uploads `<feature>.mediawiki` and its screenshots to
the page the tool's Help button opens (`help_url` in the branch's
`addon_package*.toml`). Run it from the feature repo's root:

```bash
python featuredocs/scripts/upload_wiki.py my_feature            # compare only
python featuredocs/scripts/upload_wiki.py my_feature --pull     # save the live page
python featuredocs/scripts/upload_wiki.py my_feature --upload   # asks before uploading
python featuredocs/scripts/upload_wiki.py my_feature --manual   # through your browser
```

It needs a bot password from the wiki's Special:BotPasswords page; see the top
of the script. It does not upload a page with unfilled placeholders, or over an
edit you have not pulled. Commit `<feature>_wiki_state.json`, which records the
last revision seen; `<feature>_live.mediawiki` is ignored.

The wiki's bot protection can refuse scripts (HTTP 403). `--manual` works then:
it opens the upload form for each new or changed screenshot and the edit page in
your own browser, and copies the text to paste. Save the live page's text as
`featuredocs/<feature>_live.mediawiki` first, so you can see what would change.
Add `--no-browser` when you work as a different Windows user than the one your
browser is signed in as: it copies each address for you to paste instead.

### featuredocs/devnotes/

- `AdaptCodeForCorrectButtonSwap.md`: an AI prompt for platform-native
  dialog button order (Windows `OK / Cancel` vs. GTK `Cancel / OK`).
- `GenerateFeatureWikiEntry.md`: the design behind the wiki pipeline.
- `buttonswap/`: button and dialog placement CSVs for each buttonswap commit
  (Linux and Windows), the scripts that generate them, the test plan and
  verification instructions.
- `funbase/`: AI prompts for syncing the fork with upstream, bringing in a
  lesser branch, and updating a branch from its parent.

---

## check_banner.bash: GPL banner check

Checks that every `.py` file changed on the branch starts with the Gramps
GPL v2+ banner in `banner_template.txt`.

- The copyright line in the template is a placeholder. A file passes with
  any copyright line there, one or more of them, including indented
  continuation lines, so files by other authors and upstream files with
  several contributors pass. Every other line must match the template.
- A leading `#!` line or coding line is allowed, and CRLF and LF files both
  pass.
- A failure names the file and the first line that differs.

```bash
./check_banner.bash                    # compare against origin/functionality_base
./check_banner.bash gramps60           # another base branch (origin/gramps60 if it exists)
./check_banner.bash upstream/master    # any ref
BASE_BRANCH=gramps60 ./check_banner.bash
CHANGED_FILE=my_list.txt ./check_banner.bash   # use a different list file
```

- It builds the list from `git diff --name-only --diff-filter=ACMR
  <base>...HEAD`, keeping only `.py` files. Deleted files are skipped.
- It names untracked `.py` files but doesn't check them.
- It deletes the list file afterwards if it created it.
- It looks for `banner_template.txt` next to the script first, then in the
  current folder. `BANNER_FILE=...` overrides both.
- Exit code: 0 if every banner matches, 1 if any is missing or different,
  2 for a usage error such as an unknown base branch.

Run it from the repo root.

---

## environment_create.py: VS Code debugging of Gramps from source

Sets up a Gramps checkout so you can press F5 in VS Code:

- Finds an MSYS2 Python: UCRT64 first, then MINGW64, under
  `C:\Program Files\Msys64` and then `C:\msys64`.
- **Checks it before anything is written.** The chosen Python must load
  GTK 3, Pango, PangoCairo, pycairo, librsvg and orjson, plus `build`,
  `hatchling` and `msgfmt` when `build/share` has to be built. If none of
  the Pythons found pass, the script stops with a report and the `pacman`
  command that fills the gaps, instead of leaving you a confusing F5 error.
  It never falls back to the Python that is running the script.
- **Merges** a "Debug Gramps outside MSYS2" configuration into
  `.vscode/launch.json`, replacing only the configuration of that name, and
  merges the unittest settings into `.vscode/settings.json`. Test discovery
  uses `*_test.py`, the same pattern as Gramps CI, so "passes in VS Code"
  and "passes in CI" mean the same thing. Other
  configurations and settings are kept. Before changing either file it
  saves the old one as `<file>.<date>-<time>.bak`. VS Code allows comments
  in these files; they don't survive the merge, but they are in the
  backup. A file it can't parse is left alone, and the configuration to add
  is printed instead.
- Puts **one** MSYS2 toolchain on the debug `PATH`: the `bin` folder of the
  environment it picked, plus `usr\bin`. Having both `mingw64\bin` and
  `ucrt64\bin` there lets a DLL from the wrong tree load, which crashes in
  ways that are very hard to trace.
- Lists the files copied in from gramps_devutil in the repo's
  `.git/info/exclude` (see [.gitignore files](#gitignore-files)).
- If `build/share/gramps/authors.xml` is missing, builds the resources with
  `python -m build --wheel --no-isolation`, using the same toolchain.

```bash
python environment_create.py --check             # report only; changes nothing
python environment_create.py                     # current folder, auto-pick UCRT64/MINGW64
python environment_create.py work                # only look in C:\msys64 (work machine)
python environment_create.py --env ucrt64        # use this environment, or fail
python environment_create.py --msys-root D:\msys64
python environment_create.py --target C:\gramps_dev\gramps_buttonswap
python environment_create.py --no-build          # only write .vscode
python environment_create.py --no-check          # skip the GTK check (not recommended)
```

`--check` exits with 0 if at least one environment can run Gramps, and 1
otherwise.

---

## GWizard test data

A pair of GEDCOM trees and matching media, made to exercise the GWizard
tools (File Merge, Media Fix, Citation Fix). They cover name variants
(Mac/Mc, von prefixes, Schmid/Schmidt), date quality, duplicate GEDCOM IDs,
missing files, an unused file and a deliberately corrupt image.

- `gwizard_data_base.ged`: the tree you import first.
- `gwizard_mergefrom.ged`: the tree you merge into it.
- `test_images/FamilyTree/`: the media base path. Set it in Gramps before
  importing.
- `test_images/Downloads/`: media referenced by absolute path, outside the
  base path.
- `make_gwizard_testdata_images.py [IMAGES_DIR]`: regenerates both image
  folders. It defaults to
  `C:\gramps_dev\gramps_gwizard_mediafix_plugin\test_images`, the folder
  the absolute paths in the GEDCOMs point at.

`gwizard_testdata_README.txt` has the full loading steps and the expected
match results, person by person.

---

## .gitignore files

The `.gitignore` files in `featuredocs/` and `test_images/` are written for the
**feature repos**. Each one lists the shared files by name, including itself,
so the copies stay out of feature-branch history. In gramps_devutil those
files are already tracked, so the lists have no effect here. A new file added
here can be committed with a plain `git add`.

`featuredocs/.gitignore` also ignores the pipeline's generated working files
(`*_prompt.txt`, `*_image_audit.txt`, `changed_files.txt`) and Python
bytecode. It does **not** ignore `<feature>.mediawiki` (the published wiki
page, kept in git on purpose), `README_<feature>.md`,
`featuredocs/images/`, `create_<feature>_wiki.bash` or
`featuredocs/devnotes/<feature>/`, because those belong to the feature and are
committed in its repo. Only the shared devnotes (the two top-level `.md` files,
`buttonswap/` and `funbase/`) are ignored, so a new feature devnote shows up as
untracked instead of being hidden.

The files copied into a feature repo's **root** (`package_addon.py`,
`crib_notes.md`, the gwizard test data and so on) can't be listed in the
repo's own `.gitignore`, which belongs to Gramps. `environment_create.py`
lists them in the repo's `.git/info/exclude` instead, along with the
`*_v*.zip` files `package_addon.py` builds. That file works like a
`.gitignore` but is never committed or merged. The list lives in
`DEVUTIL_EXCLUDES` in `environment_create.py`; keep it in step with the copy
table at the top of this README. Re-running the script replaces its block in
the file and leaves any lines of your own alone.

Feature repos never commit `featuredocs/.gitignore` itself: it is copied in
from here like the other shared files, so every repo gets the same rules. If a
repo is tracking it, untrack it with `git rm --cached featuredocs/.gitignore`.

**When you add a shared file to `featuredocs/` or `test_images/`, add its name to
that folder's `.gitignore` too.** Otherwise it will show up as untracked in
every feature repo it's copied into.

---

## Workflow notes

- **Branches:** feature branches start from `functionality_base` in the fork.
  Finished features are squashed and merged into the GoatGramps integration
  branch, `goatgramps/core`. `crib_notes.md` has the git commands: syncing
  with upstream, rebasing a feature onto `functionality_base`, squashing,
  checking for conflicts, renaming branches and fixing line endings.
- **Before calling a feature done:** work through `final_checklist.txt`:
  - `black .`
  - file banners (`check_banner.bash`)
  - `gw_` naming for gwizard functions
  - tests
  - buttonswap compliance
  - `.gitattributes` conformance
  - up to date with upstream
  - each feature has its own notes, package config and
    `featuredocs/README_<feature>.md` with screenshots
- **Diff base:** `check_banner.bash`, the driver script and
  `build_feature_docs.py` all compare against `functionality_base` by
  default. For a feature started from another branch, pass the branch to
  `check_banner.bash`, pass `--parent` to `build_feature_docs.py`, or set
  `PARENT_BRANCH` in the driver script.

## License

The scripts carry the Gramps GPL banner: GNU General Public License,
version 2 or later. Copyright (C) 2026 Kevin White.
