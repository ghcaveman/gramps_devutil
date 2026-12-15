#!/usr/bin/env bash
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
# -------------------------------------------------------------------------
#
# setup_msys2_ucrt64.bash
#
# Sets up an existing MSYS2 install for Gramps development in UCRT64, and
# moves a MINGW64-based setup over to UCRT64. Safe to run again: every step
# checks what is already there, and every file it changes is backed up first
# as <file>.<date>-<time>.bak.
#
# Normally started by setup_msys2.ps1, which also installs MSYS2 itself.
# It can be run on its own from any MSYS2 shell.
#
# Usage:
#   setup_msys2_ucrt64.bash [options]
#
#   --step NAME        Run only this step; repeat for several. Steps:
#                        packages  pacman update, Gramps prerequisites (read
#                                  from aio/build.sh), dev tools, MINGW64 ->
#                                  UCRT64 package migration, CA bundle  [admin]
#                        system    /tmp mount in /etc/fstab, TMP/TEMP in
#                                  /etc/profile.d, old bash.bashrc override  [admin]
#                        user      ~/.bashrc, ~/.bash_profile, ~/.gitconfig and
#                                  VS Code user settings (UCRT64 terminal,
#                                  UCRT64 Python) of the CURRENT user
#                        venv      the Python venv aio/build.sh makes
#                                  (<wintemp>\grampspythonenv), plus dev tools
#                      Default: packages system user venv
#   --wintemp PATH     Windows folder mounted at /tmp (e.g. C:\tmp, C:\temp).
#                      Default: $GD_WINTEMP, else C:\tmp or C:\temp if one
#                      exists, else the Windows TEMP.
#   --gramps-src PATH  Gramps checkout whose aio/build.sh lists the packages.
#                      Default: $GD_GRAMPS_SRC, else C:\gramps_dev\goatgramps_core
#   --remove-mingw64   After migrating, uninstall every MINGW64 package.
#   --aio-pins         Also install the older pinned package versions that
#                      aio/build.sh installs (only for building the installer;
#                      build.sh installs them itself). Off by default: they
#                      can break after an MSYS2 update (gspell 1.14.0 needs
#                      ICU 78; Dec 2026 MSYS2 has ICU 79, so Gramps won't start).
#   --yes              Don't ask before removing MINGW64 packages.
#   --git-name NAME    Set git user.name  (only if given)
#   --git-email ADDR   Set git user.email (only if given)
#   --dry-run          Show what would change; change nothing.
#   -h, --help         This text.
#
# Log: <wintemp>\msys2_setup_<date>-<time>.log
#
# -------------------------------------------------------------------------

set -o pipefail

SCRIPT_NAME="setup_msys2_ucrt64.bash"
STAMP="$(date +%Y%m%d-%H%M%S)"
MARK_BEGIN="# >>> gramps_devutil msys2_setup >>>"
MARK_END="# <<< gramps_devutil msys2_setup <<<"
UCRT=/ucrt64
UPFX="mingw-w64-ucrt-x86_64-"
MPFX="mingw-w64-x86_64-"

# Packages on top of what aio/build.sh installs: what environment_create.py
# checks for, the dev tools (gh, black, mypy), and current versions of the
# three packages build.sh pins to older versions. Names without the prefix.
EXTRA_UCRT_PKGS=(
    gtk3 librsvg gettext-tools python-hatchling python-imagesize
    github-cli python-black python-mypy python-orjson
    gspell enchant graphviz
)
EXTRA_MSYS_PKGS=(git wget unzip)

# Used only if aio/build.sh can't be found or parsed. Copied from
# goatgramps_core/aio/build.sh, Dec 2026.
# shellcheck disable=SC2206
FALLBACK_PKGS=(
    base-devel git intltool
    ${UPFX}adwaita-icon-theme ${UPFX}db ${UPFX}geocode-glib ${UPFX}gexiv2
    ${UPFX}ghostscript ${UPFX}goocanvas ${UPFX}hunspell ${UPFX}iso-codes
    ${UPFX}nsis ${UPFX}osm-gps-map ${UPFX}python ${UPFX}python-bsddb3
    ${UPFX}python-build ${UPFX}python-cairo ${UPFX}python-cffi
    ${UPFX}python-cx-freeze ${UPFX}python-distlib ${UPFX}python-gobject
    ${UPFX}python-graphviz ${UPFX}python-icu ${UPFX}python-jsonschema
    ${UPFX}python-lief ${UPFX}python-lxml ${UPFX}python-networkx
    ${UPFX}python-packaging ${UPFX}python-pillow ${UPFX}python-pip
    ${UPFX}python-psycopg2 ${UPFX}python-requests ${UPFX}python-setuptools
    ${UPFX}python-wheel ${UPFX}rust ${UPFX}toolchain
    perl-XML-Parser subversion unzip
)
FALLBACK_PINNED=(
    https://repo.msys2.org/mingw/ucrt64/mingw-w64-ucrt-x86_64-enchant-2.6.7-5-any.pkg.tar.zst
    https://repo.msys2.org/mingw/ucrt64/mingw-w64-ucrt-x86_64-graphviz-12.2.1-4-any.pkg.tar.zst
    https://repo.msys2.org/mingw/ucrt64/mingw-w64-ucrt-x86_64-gspell-1.14.0-4-any.pkg.tar.zst
)
FALLBACK_PIP="orjson==3.11.7 pydot pydotplus pygraphviz requests selenium"
# Extra pip packages for the venv (not in build.sh).
DEV_PIP="types-requests"

# ---- Output helpers ------------------------------------------------------
info() { printf '\033[1;32m==>\033[0m %s\n' "$*"; }
note() { printf '    %s\n' "$*"; }
warn() { printf '\033[1;33mWARNING:\033[0m %s\n' "$*" >&2; WARNINGS+=("$*"); }
die() { printf '\033[1;31mERROR:\033[0m %s\n' "$*" >&2; exit 1; }
WARNINGS=()

usage() {
    sed -n '/^# Usage:/,/^# Log:/p' "$0" | sed -e 's/^# \{0,1\}//'
}

# Run a command, or just print it with --dry-run.
run() {
    if [[ $DRY_RUN ]]; then
        printf '    [dry-run] %s\n' "$*"
        return 0
    fi
    "$@"
}

# Replace FILE with NEWFILE, backing FILE up first. Shows a diff; with
# --dry-run only shows the diff.
replace_file() {
    local file="$1" newfile="$2"
    if [[ -f $file ]] && cmp -s "$file" "$newfile"; then
        note "$file: already up to date"
        rm -f "$newfile"
        return 0
    fi
    diff -u "$file" "$newfile" 2>/dev/null | sed 's/^/    | /'
    [[ -f $file ]] || sed 's/^/    + /' "$newfile"
    if [[ $DRY_RUN ]]; then
        note "[dry-run] would update $file"
        rm -f "$newfile"
        return 0
    fi
    if [[ -f $file ]]; then
        cp -p "$file" "$file.$STAMP.bak" || die "cannot back up $file"
        note "backup: $file.$STAMP.bak"
    fi
    mkdir -p "$(dirname "$file")"
    cat "$newfile" >"$file" || die "cannot write $file"
    rm -f "$newfile"
    note "updated $file"
}

# Print FILE without the managed block (if any), then the new block from
# stdin. Used for ~/.bashrc and the like.
with_managed_block() {
    local file="$1" block
    block="$(cat)"
    if [[ -f $file ]]; then
        awk -v b="$MARK_BEGIN" -v e="$MARK_END" '
            $0 == b {skip = 1; next}
            $0 == e {skip = 0; next}
            !skip {print}' "$file" | sed -e :a -e '/^\n*$/{$d;N;ba' -e '}'
        echo
    fi
    printf '%s\n%s\n%s\n' "$MARK_BEGIN" "$block" "$MARK_END"
}

is_admin_writable() {
    local probe="/etc/.gd_write_test_$$"
    (: >"$probe") 2>/dev/null && rm -f "$probe"
}

# ---- Arguments -----------------------------------------------------------
STEPS=()
DRY_RUN=""
REMOVE_MINGW64=""
AIO_PINS=""
ASSUME_YES=""
GIT_NAME=""
GIT_EMAIL=""
WINTEMP="${GD_WINTEMP:-}"
GRAMPS_SRC="${GD_GRAMPS_SRC:-}"

while [[ $# -gt 0 ]]; do
    case "$1" in
    --step) STEPS+=("$2"); shift 2 ;;
    --wintemp) WINTEMP="$2"; shift 2 ;;
    --gramps-src) GRAMPS_SRC="$2"; shift 2 ;;
    --remove-mingw64) REMOVE_MINGW64=1; shift ;;
    --aio-pins) AIO_PINS=1; shift ;;
    --yes) ASSUME_YES=1; shift ;;
    --git-name) GIT_NAME="$2"; shift 2 ;;
    --git-email) GIT_EMAIL="$2"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h | --help) usage; exit 0 ;;
    *) usage >&2; die "unknown option: $1" ;;
    esac
done
[[ ${#STEPS[@]} -eq 0 ]] && STEPS=(packages system user venv)
for s in "${STEPS[@]}"; do
    case "$s" in packages | system | user | venv) ;; *) die "unknown step: $s" ;; esac
done

[[ $(uname -o 2>/dev/null) == Msys ]] || die "run this from an MSYS2 shell"

# ---- Settings ------------------------------------------------------------
MSYS_ROOT_WIN="$(cygpath -w /)"
MSYS_ROOT_WIN="${MSYS_ROOT_WIN%\\}"

if [[ -z $WINTEMP ]]; then
    if [[ -d /c/tmp || -d "$(cygpath -u 'C:\tmp')" ]]; then
        WINTEMP='C:\tmp'
    elif [[ -d "$(cygpath -u 'C:\temp')" ]]; then
        WINTEMP='C:\temp'
    else
        WINTEMP="$(cygpath -w "${TEMP:-/tmp}")"
    fi
fi
WINTEMP="$(cygpath -w "$WINTEMP")"
WINTEMP="${WINTEMP%\\}"
WINTEMP_U="$(cygpath -u "$WINTEMP")"
GRAMPS_SRC="${GRAMPS_SRC:-C:\\gramps_dev\\goatgramps_core}"
GRAMPS_SRC_U="$(cygpath -u "$GRAMPS_SRC")"
BUILD_SH="$GRAMPS_SRC_U/aio/build.sh"
VENV_U="$WINTEMP_U/grampspythonenv"
VENV_WIN="$WINTEMP\\grampspythonenv"

if [[ -z $DRY_RUN ]]; then
    mkdir -p "$WINTEMP_U" 2>/dev/null
    LOG="$WINTEMP_U/msys2_setup_$STAMP.log"
    if : >>"$LOG" 2>/dev/null; then
        exec > >(tee -a "$LOG") 2>&1
    else
        LOG=""
    fi
fi

info "$SCRIPT_NAME  ($(date))"
note "MSYS2 root : $MSYS_ROOT_WIN"
note "MSYSTEM    : ${MSYSTEM:-unset}"
note "User       : $USER  (home $HOME)"
note "Win temp   : $WINTEMP  (mounted at /tmp)"
note "Gramps src : $GRAMPS_SRC"
note "Steps      : ${STEPS[*]}${DRY_RUN:+  (dry run)}"
[[ ${MSYSTEM:-} == UCRT64 ]] ||
    note "(not a UCRT64 shell; the script calls /ucrt64 tools by full path)"

has_step() {
    local s
    for s in "${STEPS[@]}"; do [[ $s == "$1" ]] && return 0; done
    return 1
}

# Lines of `pacman <mode> ...` continued with backslashes in build.sh.
parse_build_sh() {
    local mode="$1"
    tr -d '\r' <"$BUILD_SH" | awk -v start="pacman $mode" '
        index($0, start) == 1 {f = 1; next}
        f {
            line = $0
            cont = (line ~ /\\[ \t]*$/)
            sub(/\\[ \t]*$/, "", line)
            n = split(line, a, " ")
            for (i = 1; i <= n; i++) print a[i]
            if (!cont) f = 0
        }'
}

# ---- Step: packages ------------------------------------------------------
step_packages() {
    info "Step packages"
    is_admin_writable || [[ $DRY_RUN ]] ||
        die "can't write to $MSYS_ROOT_WIN. Run from an elevated (Run as administrator) shell."

    info "Updating MSYS2 (pacman -Syuu)"
    note "If this window closes, open MSYS2 UCRT64 again and re-run the script."
    run pacman -Syuu --noconfirm || warn "pacman -Syuu failed"
    run pacman -Syuu --noconfirm || warn "second pacman -Syuu failed"

    local avail_ucrt avail_msys
    avail_ucrt="$(mktemp)"
    avail_msys="$(mktemp)"
    pacman -Slq ucrt64 | sort -u >"$avail_ucrt"
    pacman -Slq msys | sort -u >"$avail_msys"

    # Gramps prerequisites, from build.sh when possible
    local pkgs=() pinned=() p
    if [[ -f $BUILD_SH ]]; then
        mapfile -t pkgs < <(parse_build_sh "-S --needed --noconfirm")
        mapfile -t pinned < <(parse_build_sh "-U --needed --noconfirm")
    fi
    if [[ ${#pkgs[@]} -eq 0 ]]; then
        warn "could not read the package list from $BUILD_SH; using the built-in copy"
        pkgs=("${FALLBACK_PKGS[@]}")
        pinned=("${FALLBACK_PINNED[@]}")
    else
        note "${#pkgs[@]} packages and ${#pinned[@]} pinned packages from aio/build.sh"
    fi
    for p in "${EXTRA_UCRT_PKGS[@]}"; do
        if grep -qxF "$UPFX$p" "$avail_ucrt"; then
            pkgs+=("$UPFX$p")
        else
            note "skipping $UPFX$p (not in the ucrt64 repo)"
        fi
    done
    for p in "${EXTRA_MSYS_PKGS[@]}"; do
        grep -qxF "$p" "$avail_msys" && pkgs+=("$p")
    done

    info "Installing Gramps prerequisites and dev tools"
    run pacman -S --needed --noconfirm "${pkgs[@]}" || warn "pacman -S of the prerequisites failed"
    if [[ ${#pinned[@]} -gt 0 && -z $AIO_PINS ]]; then
        note "Not installing build.sh's ${#pinned[@]} pinned older versions (use --aio-pins)"
    elif [[ ${#pinned[@]} -gt 0 ]]; then
        info "Installing the pinned package versions build.sh uses"
        run pacman -U --needed --noconfirm "${pinned[@]}" || warn "pacman -U of the pinned packages failed"
    fi

    # orjson: Gramps needs it to start. environment_create.py runs Gramps on
    # the system UCRT64 Python, so it must be there, not only in the venv.
    if ! $UCRT/bin/python -c 'import orjson' 2>/dev/null; then
        info "Installing orjson into the UCRT64 Python with pip (no pacman package)"
        run $UCRT/bin/python -m pip install --break-system-packages orjson ||
            warn "pip install orjson failed"
    fi

    migrate_mingw64 "$avail_ucrt"
    rm -f "$avail_ucrt" "$avail_msys"
    fix_ca_bundle
}

# Install the UCRT64 twin of every explicitly installed MINGW64 package.
migrate_mingw64() {
    local avail_ucrt="$1" report="$WINTEMP_U/mingw64_migration_$STAMP.txt"
    local m u have=() missing=() all_m=()
    mapfile -t all_m < <(pacman -Qq 2>/dev/null | grep "^$MPFX")
    if [[ ${#all_m[@]} -eq 0 ]]; then
        note "no MINGW64 packages installed; nothing to migrate"
        return 0
    fi
    info "Migrating MINGW64 packages to UCRT64"
    while read -r m; do
        u="$UPFX${m#"$MPFX"}"
        if grep -qxF "$u" "$avail_ucrt"; then
            have+=("$u")
        else
            missing+=("$m")
        fi
    done < <(pacman -Qqe | grep "^$MPFX")
    note "${#have[@]} explicitly installed MINGW64 packages have a UCRT64 twin"
    if [[ ${#have[@]} -gt 0 ]]; then
        run pacman -S --needed --noconfirm "${have[@]}" || warn "installing the UCRT64 twins failed"
    fi
    {
        echo "MINGW64 -> UCRT64 migration report, $(date)"
        echo
        echo "Installed in UCRT64 (twins of explicitly installed MINGW64 packages):"
        printf '  %s\n' "${have[@]}"
        echo
        echo "MINGW64 packages with no UCRT64 package (install another way, or drop):"
        printf '  %s\n' "${missing[@]}"
        echo
        if [[ -x /mingw64/bin/python ]]; then
            echo "pip packages in the MINGW64 Python (pacman-installed ones included)."
            echo "Anything here that isn't a pacman package must be pip-installed again"
            echo "in UCRT64 (or in the venv):"
            /mingw64/bin/python -m pip list --format=freeze 2>/dev/null | sed 's/^/  /'
        fi
    } >"$report" 2>/dev/null && note "report: $(cygpath -w "$report")"
    [[ ${#missing[@]} -gt 0 ]] && warn "no UCRT64 package for: ${missing[*]}"

    if [[ $REMOVE_MINGW64 ]]; then
        info "Removing ${#all_m[@]} MINGW64 packages"
        if [[ -z $ASSUME_YES && -z $DRY_RUN ]]; then
            read -r -p "    Remove all MINGW64 packages now? [y/N] " ans
            [[ $ans == [yY]* ]] || { note "kept MINGW64"; return 0; }
        fi
        run pacman -Rns --noconfirm "${all_m[@]}" || warn "removing MINGW64 packages failed"
    else
        note "MINGW64 packages kept. Re-run with --remove-mingw64 once UCRT64 works."
    fi
}

# update-ca-trust fails when the MSYS2 root has a space in it (Program Files),
# so fall back to running trust extract directly.
fix_ca_bundle() {
    local dest=$UCRT/etc/pki/ca-trust/extracted bundle=$UCRT/etc/ssl/certs/ca-bundle.crt
    info "Checking the UCRT64 CA bundle"
    if [[ -x $UCRT/bin/update-ca-trust ]] && run $UCRT/bin/update-ca-trust 2>/dev/null; then
        note "update-ca-trust ok"
    elif [[ -x $UCRT/bin/trust ]]; then
        note "update-ca-trust failed; running trust extract directly"
        run mkdir -p "$dest/pem" "$(dirname "$bundle")"
        run $UCRT/bin/trust extract --overwrite --format=pem-bundle \
            --filter=ca-anchors --purpose=server-auth "$dest/pem/tls-ca-bundle.pem" &&
            run cp -f "$dest/pem/tls-ca-bundle.pem" "$bundle" ||
            warn "could not rebuild $bundle"
    else
        warn "$UCRT/bin/trust not found; CA bundle not checked"
        return 0
    fi
    if [[ -z $DRY_RUN ]] && ! $UCRT/bin/python -c \
        'import urllib.request; urllib.request.urlopen("https://repo.msys2.org", timeout=15)' 2>/dev/null; then
        warn "UCRT64 Python can't open an https URL; check $bundle"
    fi
}

# ---- Step: system --------------------------------------------------------
step_system() {
    info "Step system"
    is_admin_writable || [[ $DRY_RUN ]] ||
        die "can't write to $MSYS_ROOT_WIN/etc. Run from an elevated (Run as administrator) shell."

    # /tmp -> the machine's temp folder. The MSYS2 tmp under Program Files
    # isn't writable without admin, and build.sh puts its venv in $TMP.
    run mkdir -p "$WINTEMP_U"
    local fstab_path="${WINTEMP//\\//}" new
    fstab_path="${fstab_path// /\\040}"
    new="$(mktemp)"
    if [[ -f /etc/fstab ]]; then
        tr -d '\r' </etc/fstab | awk '$2 != "/tmp" || $1 ~ /^#/'
    fi >"$new"
    sed -i -e :a -e '/^\n*$/{$d;N;ba' -e '}' "$new"
    printf '%s /tmp ntfs override,binary,noacl 0 0\n' "$fstab_path" >>"$new"
    info "/etc/fstab: mount $WINTEMP at /tmp"
    replace_file /etc/fstab "$new"

    new="$(mktemp)"
    cat >"$new" <<'EOF'
# Written by gramps_devutil msys2_setup/setup_msys2_ucrt64.bash.
# /tmp is mounted on the machine's temp folder in /etc/fstab, so point the
# temp variables there too. MSYS2 turns them back into Windows paths for
# Windows programs.
export TMPDIR=/tmp
export TMP=/tmp
export TEMP=/tmp
EOF
    info "/etc/profile.d/windowstmp.sh: TMP/TEMP/TMPDIR -> /tmp"
    replace_file /etc/profile.d/windowstmp.sh "$new"

    # Older setups also had this block at the end of /etc/bash.bashrc.
    if grep -q '^# Force system Windows TEMP path override' /etc/bash.bashrc 2>/dev/null; then
        new="$(mktemp)"
        awk '
            /^# Force system Windows TEMP path override/ {skip = 1; next}
            skip && /^fi[ \t]*$/ {skip = 0; next}
            !skip {print}' /etc/bash.bashrc >"$new"
        info "/etc/bash.bashrc: removing the old TEMP override (now in profile.d)"
        replace_file /etc/bash.bashrc "$new"
    fi
    note "Close every MSYS2 window and VS Code terminal for the /tmp mount to change."
}

# ---- Step: user ----------------------------------------------------------
# Old MINGW64 lines that are turned into no-ops. ':' keeps an if-body valid.
DISABLE_PATTERNS=(
    '^[[:space:]]*export MSYSTEM=MINGW64'
    '^[[:space:]]*export PATH="?/mingw64/bin:'
    '^[[:space:]]*alias gh=/ucrt64/bin/gh'
    '^[[:space:]]*export (TMP|TEMP)=.*USERPROFILE'
)

disable_old_lines() {
    local file="$1" out="$2" pat_all
    pat_all="$(IFS='|'; echo "${DISABLE_PATTERNS[*]}")"
    awk -v pat="$pat_all" -v tag="$SCRIPT_NAME" '
        $0 ~ pat {
            match($0, /^[ \t]*/)
            print substr($0, 1, RLENGTH) ": # disabled by " tag ": " substr($0, RLENGTH + 1)
            next
        }
        {print}' "$file" >"$out"
}

step_user() {
    info "Step user (for $USER)"
    local f new
    for f in "$HOME/.bashrc" "$HOME/.bash_profile"; do
        [[ -f $f ]] || continue
        new="$(mktemp)"
        disable_old_lines "$f" "$new"
        if [[ $f == */.bashrc ]]; then
            local tmp2
            tmp2="$(mktemp)"
            with_managed_block "$new" >"$tmp2" <<'EOF'
# Managed by gramps_devutil msys2_setup; re-running the script replaces it.
# Gramps development uses UCRT64. Start "MSYS2 UCRT64" (or the VS Code
# "MSYS2 UCRT64" terminal); MSYSTEM can't be switched from in here.
if [[ $- == *i* && -n $MSYSTEM && $MSYSTEM != UCRT64 && $MSYSTEM != MSYS ]]; then
    echo "Note: this is a $MSYSTEM shell; Gramps development uses UCRT64." >&2
fi
# Activate the venv aio/build.sh (or the setup script) made.
alias grampsvenv='source /tmp/grampspythonenv/bin/activate'
EOF
            mv "$tmp2" "$new"
        fi
        info "$f"
        replace_file "$f" "$new"
    done
    if [[ ! -f $HOME/.bashrc ]]; then
        note "$HOME/.bashrc doesn't exist yet; open a UCRT64 shell once and re-run"
    fi

    info "git settings (global, for $USER)"
    run git config --global core.autocrlf true
    run git config --global pull.rebase true
    run git config --global pull.ff only
    [[ $GIT_NAME ]] && run git config --global user.name "$GIT_NAME"
    [[ $GIT_EMAIL ]] && run git config --global user.email "$GIT_EMAIL"
    git config --global user.name >/dev/null ||
        warn "git user.name is not set (use --git-name)"
    local gh=$UCRT/bin/gh
    if [[ -x $gh ]]; then
        if "$gh" auth status >/dev/null 2>&1; then
            # Rewrites the credential helper with this machine's gh path.
            run "$gh" auth setup-git
        else
            note "gh is not logged in. Run:  gh auth login  &&  gh auth setup-git"
        fi
    fi
    if git config --global --get-all credential.https://github.com.helper 2>/dev/null | grep -qi mingw64; then
        warn "a git credential helper still points at mingw64; run gh auth setup-git"
    fi

    update_vscode_settings
}

update_vscode_settings() {
    local appdata settings
    appdata="$(cygpath -u "${APPDATA:-}" 2>/dev/null)"
    settings="$appdata/Code/User/settings.json"
    info "VS Code user settings"
    if [[ -z ${APPDATA:-} || ! -d "$appdata/Code/User" ]]; then
        note "VS Code user folder not found under $APPDATA; skipped"
        return 0
    fi
    local py=$UCRT/bin/python
    [[ -x $py ]] || { warn "no $py yet (run the packages step); VS Code skipped"; return 0; }
    GD_SETTINGS="$(cygpath -w "$settings")" \
        GD_BASH="$(cygpath -w /usr/bin/bash.exe)" \
        GD_PY="$(cygpath -w $UCRT/bin/python.exe)" \
        GD_REMOVE_MINGW64="$REMOVE_MINGW64" \
        GD_DRY_RUN="$DRY_RUN" \
        GD_STAMP="$STAMP" \
        "$py" - <<'PYEOF'
import json, os, shutil, sys

path = os.environ["GD_SETTINGS"]
dry = bool(os.environ.get("GD_DRY_RUN"))


def strip_jsonc(text):
    out, i, n, in_str = [], 0, len(text), False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j == -1 else j
            continue
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j == -1 else j + 2
            continue
        elif c in "}]":
            j = len(out) - 1
            while j >= 0 and out[j].isspace():
                j -= 1
            if j >= 0 and out[j] == ",":
                del out[j]
        out.append(c)
        i += 1
    return "".join(out)


profile_name = "MSYS2 UCRT64"
profile = {
    "path": os.environ["GD_BASH"],
    "args": ["--login", "-i"],
    "env": {"MSYSTEM": "UCRT64", "CHERE_INVOKING": "1"},
}
raw = ""
data = {}
lossy = False
if os.path.exists(path):
    raw = open(path, encoding="utf-8-sig").read()
    if raw.strip():
        try:
            data = json.loads(raw)
        except ValueError:
            try:
                data, lossy = json.loads(strip_jsonc(raw)), True
            except ValueError as exc:
                print("    could not parse %s (%s); add this yourself:" % (path, exc))
                print(json.dumps({"terminal.integrated.profiles.windows": {profile_name: profile}}, indent=4))
                sys.exit(0)
before = json.dumps(data, sort_keys=True)

profiles = data.setdefault("terminal.integrated.profiles.windows", {})
old = [k for k, v in profiles.items()
       if isinstance(v, dict) and (v.get("env") or {}).get("MSYSTEM", "").upper() == "MINGW64"]
profiles[profile_name] = profile
if old and os.environ.get("GD_REMOVE_MINGW64"):
    for k in old:
        del profiles[k]
        print("    removed terminal profile %r" % k)
elif old:
    print("    kept MINGW64 terminal profile(s) %s; --remove-mingw64 drops them" % old)
data["terminal.integrated.defaultProfile.windows"] = profile_name
# The UCRT64 Python, the same one F5 uses (environment_create.py). Not the
# venv: the Python extensions would then "activate" it in every new terminal
# with a Windows-path `source` command, which MSYS2 bash can't run. Terminal
# activation is off for the same reason; use the grampsvenv alias instead.
data["python.defaultInterpreterPath"] = os.environ["GD_PY"]
data["python.terminal.activateEnvironment"] = False
data["python-envs.terminal.autoActivationType"] = "off"

if json.dumps(data, sort_keys=True) == before:
    print("    %s: already up to date" % path)
    sys.exit(0)
if dry:
    print("    [dry-run] would set the %r terminal profile (default)," % profile_name)
    print("              python.defaultInterpreterPath = %s" % os.environ["GD_PY"])
    print("              terminal auto-activation off")
    sys.exit(0)
if raw:
    bak = "%s.%s.bak" % (path, os.environ["GD_STAMP"])
    shutil.copy2(path, bak)
    print("    backup: %s" % bak)
    if lossy:
        print("    note: comments/trailing commas were not kept; they are in the backup")
with open(path, "w", encoding="utf-8") as fh:
    json.dump(data, fh, indent=4)
    fh.write("\n")
print("    updated %s" % path)
PYEOF
}

# ---- Step: venv ----------------------------------------------------------
# The same venv aio/build.sh makes ($TMP/grampspythonenv), so you can debug
# without building the installer first. build.sh deletes and remakes it.
step_venv() {
    info "Step venv: $VENV_WIN"
    local py=$UCRT/bin/python pip_pkgs=""
    [[ -x $py ]] || die "no $py; run the packages step first"
    if [[ -f $BUILD_SH ]]; then
        pip_pkgs="$(tr -d '\r' <"$BUILD_SH" | sed -n 's/^pip install --upgrade //p' | head -1)"
    fi
    pip_pkgs="${pip_pkgs:-$FALLBACK_PIP}"
    if [[ -x $VENV_U/bin/python ]]; then
        note "venv exists; updating its packages"
    else
        run mkdir -p "$WINTEMP_U"
        run "$py" -m venv "$VENV_U" --system-site-packages || die "venv creation failed"
    fi
    # shellcheck disable=SC2086
    run "$VENV_U/bin/python" -m pip install --upgrade pip &&
        run "$VENV_U/bin/python" -m pip install --upgrade $pip_pkgs $DEV_PIP ||
        warn "pip install into the venv failed"
    note "Activate it with:  grampsvenv   (or source /tmp/grampspythonenv/bin/activate)"
}

# ---- Main ----------------------------------------------------------------
has_step packages && step_packages
has_step system && step_system
has_step user && step_user
has_step venv && step_venv

echo
if [[ ${#WARNINGS[@]} -gt 0 ]]; then
    info "Done, with ${#WARNINGS[@]} warning(s):"
    printf '    - %s\n' "${WARNINGS[@]}"
else
    info "Done."
fi
[[ $LOG ]] && note "Log: $(cygpath -w "$LOG")"
exit 0
