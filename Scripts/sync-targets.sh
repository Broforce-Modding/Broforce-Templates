#!/usr/bin/env bash
#
# sync-targets.sh - propagate canonical build files from Broforce-Templates
# to the synced repos that carry copies of them.
#
# Usage: sync-targets.sh [-n|--dry-run] [--check] [-f|--force] [-r|--repo NAME]...
#                        [-p|--repo-path NAME=PATH]... [-h|--help]
#
#   -n, --dry-run     Report what would change and print a unified diff for each
#                     differing file. Writes nothing. Always exits 0.
#       --check       Like --dry-run but without diffs; exits 1 if any existing
#                     copy differs from the canonical file. For scripting/CI.
#   -f, --force       Write into a checkout the guard below would refuse.
#   -r, --repo NAME   Restrict the sync to synced repo NAME. Repeatable. NAME must
#                     be one of the synced repos listed in this script.
#   -p, --repo-path NAME=PATH
#                     Sync repo NAME at directory PATH instead of its usual
#                     location, and select NAME as if --repo NAME were given.
#                     Repeatable, at most one override per repo. Use it to
#                     sync into a git worktree of a synced repo whose shared
#                     checkout is on another branch.
#   -h, --help        Show this help and exit.
#
# Synced files, each checked at a fixed location inside every synced repo.
# Canonical copies live in this directory, except .editorconfig, whose canonical
# copy is at the Broforce-Templates root:
#   Scripts/BroforceModBuild.targets
#   LocalBroforcePath.example.props
#   Scripts/Makefile.common
#   Scripts/BroforceMods.DotSettings
#   .editorconfig
#
# A file that does not exist in a synced repo is reported as "missing" and is never
# created - copy it in by hand if that repo should carry it. A synced repo that is
# not checked out on this machine is reported as "absent" and skipped.
#
# Guard: a git checkout is refused, and nothing is written to it, when a file the
# sync would overwrite has uncommitted changes, or when it is the repo's shared
# checkout (no --repo-path) and is on a branch other than origin/HEAD's. A refused
# repo makes the run exit 1; --dry-run and --check report "would refuse".
# The repo's other git worktrees are never written; those whose copies differ from
# canonical are listed. Neither affects the --check exit status.

set -euo pipefail

# Authoritative list of repos that carry synced copies of the build files;
# adding a synced repo means adding its directory name here.
SYNCED_REPOS=(
    BroforceMods
    Bro-Maker
    RocketLib
    Rogueforce
    Mods-Broforce
    VojkanBroforceMods
    CustomBros
)

# Fixed location of each synced file inside a synced repo; canonical_for maps
# each one to its canonical copy.
SYNC_PATHS=(
    "Scripts/BroforceModBuild.targets"
    "LocalBroforcePath.example.props"
    "Scripts/Makefile.common"
    "Scripts/BroforceMods.DotSettings"
    ".editorconfig"
)

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TEMPLATES_ROOT="$(dirname "$SCRIPT_DIR")"
REPOS_DIR="$(dirname "$(dirname "$SCRIPT_DIR")")"
# When run from a worktree (<repo>/.worktrees/<name>/Scripts) the grandparent is
# the .worktrees directory; walk out to the real repos root.
if [[ "$(basename "$REPOS_DIR")" == ".worktrees" ]]; then
    REPOS_DIR="$(dirname "$(dirname "$REPOS_DIR")")"
fi

# Canonical copy of a synced file: the same basename in this directory, except
# the root .editorconfig, which is canonical at the Broforce-Templates root.
canonical_for() {
    case "$1" in
        .editorconfig) printf '%s\n' "$TEMPLATES_ROOT/$1" ;;
        *)             printf '%s\n' "$SCRIPT_DIR/$(basename "$1")" ;;
    esac
}

usage() {
    awk 'NR > 2 { if ($0 !~ /^#/) exit; sub(/^# ?/, ""); print }' "${BASH_SOURCE[0]}"
}

die() {
    echo "error: $*" >&2
    exit 1
}

is_synced_repo() {
    local candidate="$1" repo
    for repo in "${SYNCED_REPOS[@]}"; do
        [[ "$repo" == "$candidate" ]] && return 0
    done
    return 1
}

require_synced_repo() {
    is_synced_repo "$1" && return 0
    echo "error: unknown repo: $1" >&2
    echo "known synced repos: ${SYNCED_REPOS[*]}" >&2
    exit 1
}

DRY_RUN=0
SHOW_DIFF=0
CHECK=0
FORCE=0
SELECTED_REPOS=()
declare -A REPO_PATH_OVERRIDES=()

select_repo() {
    local repo="$1" selected
    for selected in ${SELECTED_REPOS[@]+"${SELECTED_REPOS[@]}"}; do
        [[ "$selected" == "$repo" ]] && return 0
    done
    SELECTED_REPOS+=("$repo")
}

add_repo_path() {
    local spec="$1" repo path
    [[ "$spec" == *=* ]] || die "--repo-path expects NAME=PATH, got: $spec"
    repo="${spec%%=*}"
    path="${spec#*=}"
    [[ -n "$repo" && -n "$path" ]] || die "--repo-path expects NAME=PATH, got: $spec"
    require_synced_repo "$repo"
    [[ -z "${REPO_PATH_OVERRIDES[$repo]:-}" ]] || die "--repo-path given twice for $repo"
    [[ -d "$path" ]] || die "--repo-path directory does not exist: $path"
    REPO_PATH_OVERRIDES[$repo]="$path"
    select_repo "$repo"
}

is_git_checkout() {
    git -C "$1" rev-parse --is-inside-work-tree >/dev/null 2>&1
}

guard_refusal() {
    local repo="$1" dir="$2" branch default dirty reasons=()
    shift 2
    dirty="$(git -C "$dir" status --porcelain -- "$@" | cut -c4- | tr '\n' ' ')"
    if [[ -n "$dirty" ]]; then
        reasons+=("uncommitted changes to ${dirty% }")
    fi
    if [[ -z "${REPO_PATH_OVERRIDES[$repo]:-}" ]]; then
        default="$(git -C "$dir" symbolic-ref -q --short refs/remotes/origin/HEAD || true)"
        default="${default#origin/}"
        branch="$(git -C "$dir" symbolic-ref -q --short HEAD || echo "a detached HEAD")"
        if [[ -n "$default" && "$branch" != "$default" ]]; then
            reasons+=("on $branch, not the default branch $default (sync a worktree cut from $default with --repo-path)")
        fi
    fi
    local reason out=""
    for reason in ${reasons[@]+"${reasons[@]}"}; do
        out+="${out:+; }$reason"
    done
    printf '%s' "$out"
}

report_other_worktrees() {
    local self wt rel stale
    self="$(cd "$1" && pwd -P)"
    while IFS= read -r wt; do
        [[ -d "$wt" ]] || continue
        [[ "$(cd "$wt" && pwd -P)" == "$self" ]] && continue
        stale=()
        for rel in "${SYNC_PATHS[@]}"; do
            if [[ -f "$wt/$rel" ]] && ! cmp -s "$(canonical_for "$rel")" "$wt/$rel"; then
                stale+=("$rel")
            fi
        done
        if [[ ${#stale[@]} -gt 0 ]]; then
            echo "  worktree      $wt differs: ${stale[*]} (not synced)"
            STALE_WORKTREES=$(( STALE_WORKTREES + 1 ))
        fi
    done < <(git -C "$1" worktree list --porcelain | sed -n 's/^worktree //p')
}

repo_dir_for() {
    printf '%s\n' "${REPO_PATH_OVERRIDES[$1]:-$REPOS_DIR/$1}"
}

# Repo name for output, with the override path appended when one is in effect.
repo_label_for() {
    if [[ -n "${REPO_PATH_OVERRIDES[$1]:-}" ]]; then
        printf '%s (%s)\n' "$1" "${REPO_PATH_OVERRIDES[$1]}"
    else
        printf '%s\n' "$1"
    fi
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        -n|--dry-run)
            DRY_RUN=1
            SHOW_DIFF=1
            ;;
        --check)
            DRY_RUN=1
            CHECK=1
            ;;
        -f|--force)
            FORCE=1
            ;;
        -r|--repo)
            [[ $# -ge 2 ]] || die "$1 requires a repository name"
            select_repo "$2"
            shift
            ;;
        -r=*|--repo=*)
            select_repo "${1#*=}"
            ;;
        -p|--repo-path)
            [[ $# -ge 2 ]] || die "$1 requires NAME=PATH"
            add_repo_path "$2"
            shift
            ;;
        -p=*|--repo-path=*)
            add_repo_path "${1#*=}"
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "error: unknown option: $1" >&2
            echo "" >&2
            usage >&2
            exit 2
            ;;
    esac
    shift
done

if [[ $CHECK -eq 1 ]]; then
    SHOW_DIFF=0
fi

for repo in ${SELECTED_REPOS[@]+"${SELECTED_REPOS[@]}"}; do
    require_synced_repo "$repo"
done

if [[ ${#SELECTED_REPOS[@]} -gt 0 ]]; then
    TARGET_REPOS=("${SELECTED_REPOS[@]}")
else
    TARGET_REPOS=("${SYNCED_REPOS[@]}")
fi

for rel_path in "${SYNC_PATHS[@]}"; do
    canonical="$(canonical_for "$rel_path")"
    [[ -f "$canonical" ]] || die "canonical file missing: $canonical"
done

echo "Syncing build files from Broforce-Templates..."
echo "  canonical: $SCRIPT_DIR"
echo "  repos:     $REPOS_DIR"
if [[ ${#SELECTED_REPOS[@]} -gt 0 ]]; then
    echo "  limited to: ${SELECTED_REPOS[*]}"
fi
for repo in "${TARGET_REPOS[@]}"; do
    if [[ -n "${REPO_PATH_OVERRIDES[$repo]:-}" ]]; then
        echo "  path override: $repo -> ${REPO_PATH_OVERRIDES[$repo]}"
    fi
done
if [[ $CHECK -eq 1 ]]; then
    echo "  (check mode - nothing will be written)"
elif [[ $DRY_RUN -eq 1 ]]; then
    echo "  (dry run - nothing will be written)"
fi
echo ""

declare -A UPDATED_COUNT=()
declare -A UNCHANGED_COUNT=()
declare -A MISSING_COUNT=()
declare -A UPDATED_PATHS=()
ABSENT_REPOS=()
PRESENT_REPOS=()
REFUSED_REPOS=()
STALE_WORKTREES=0
DIFFERENCES=0

for repo in "${TARGET_REPOS[@]}"; do
    repo_dir="$(repo_dir_for "$repo")"
    repo_label="$(repo_label_for "$repo")"

    if [[ ! -d "$repo_dir" ]]; then
        echo "$repo_label"
        echo "  absent        no such directory: $repo_dir"
        echo ""
        ABSENT_REPOS+=("$repo")
        continue
    fi

    echo "$repo_label"
    PRESENT_REPOS+=("$repo")
    UPDATED_COUNT[$repo]=0
    UNCHANGED_COUNT[$repo]=0
    MISSING_COUNT[$repo]=0
    UPDATED_PATHS[$repo]=""

    differing=()
    for rel_path in "${SYNC_PATHS[@]}"; do
        canonical="$(canonical_for "$rel_path")"
        copy="$repo_dir/$rel_path"
        if [[ -f "$copy" ]] && ! cmp -s "$canonical" "$copy"; then
            differing+=("$rel_path")
        fi
    done

    refusal=""
    if [[ ${#differing[@]} -gt 0 ]] && is_git_checkout "$repo_dir"; then
        refusal="$(guard_refusal "$repo" "$repo_dir" "${differing[@]}")"
    fi
    if [[ -n "$refusal" ]]; then
        if [[ $FORCE -eq 1 ]]; then
            echo "  forced        $refusal"
            refusal=""
        elif [[ $DRY_RUN -eq 1 ]]; then
            echo "  would refuse  $refusal"
            REFUSED_REPOS+=("$repo")
        else
            echo "  refused       $refusal; nothing written (--force overrides)"
            REFUSED_REPOS+=("$repo")
        fi
    fi

    for rel_path in "${SYNC_PATHS[@]}"; do
        canonical="$(canonical_for "$rel_path")"
        copy="$repo_dir/$rel_path"

        if [[ ! -f "$copy" ]]; then
            MISSING_COUNT[$repo]=$(( MISSING_COUNT[$repo] + 1 ))
            echo "  missing       $rel_path"
            continue
        fi

        if cmp -s "$canonical" "$copy"; then
            UNCHANGED_COUNT[$repo]=$(( UNCHANGED_COUNT[$repo] + 1 ))
            echo "  unchanged     $rel_path"
            continue
        fi

        DIFFERENCES=1

        if [[ $DRY_RUN -eq 1 ]]; then
            if [[ -n "$refusal" ]]; then
                echo "  differs       $rel_path"
            else
                UPDATED_COUNT[$repo]=$(( UPDATED_COUNT[$repo] + 1 ))
                echo "  would update  $rel_path"
            fi
            if [[ $SHOW_DIFF -eq 1 ]]; then
                diff -u "$copy" "$canonical" || true
            fi
        elif [[ -n "$refusal" ]]; then
            echo "  differs       $rel_path"
        else
            if ! cp "$canonical" "$copy"; then
                die "failed to copy $canonical -> $copy"
            fi
            UPDATED_COUNT[$repo]=$(( UPDATED_COUNT[$repo] + 1 ))
            UPDATED_PATHS[$repo]+="${rel_path}"$'\n'
            echo "  updated       $rel_path"
        fi
    done

    if is_git_checkout "$repo_dir"; then
        report_other_worktrees "$repo_dir"
    fi
    echo ""
done

echo "Summary:"
for repo in ${PRESENT_REPOS[@]+"${PRESENT_REPOS[@]}"}; do
    updated="${UPDATED_COUNT[$repo]}"
    unchanged="${UNCHANGED_COUNT[$repo]}"
    missing="${MISSING_COUNT[$repo]}"
    repo_label="$(repo_label_for "$repo")"
    if [[ $DRY_RUN -eq 1 ]]; then
        line="  $repo_label: $updated would update, $unchanged unchanged"
    else
        line="  $repo_label: $updated updated, $unchanged unchanged"
    fi
    if [[ $missing -gt 0 ]]; then
        line="$line, $missing missing"
    fi
    echo "$line"

    if [[ $DRY_RUN -eq 0 && $updated -gt 0 ]]; then
        repo_dir="$(repo_dir_for "$repo")"
        if git -C "$repo_dir" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
            mapfile -t paths <<< "${UPDATED_PATHS[$repo]%$'\n'}"
            status_out="$(git -C "$repo_dir" status --short -- "${paths[@]}" || true)"
            if [[ -n "$status_out" ]]; then
                echo "$status_out" | sed 's/^/    /'
            else
                echo "    (git reports no changes)"
            fi
        else
            echo "    (not a git repository)"
        fi
    fi
done
for repo in ${ABSENT_REPOS[@]+"${ABSENT_REPOS[@]}"}; do
    echo "  $repo: absent"
done
for repo in ${REFUSED_REPOS[@]+"${REFUSED_REPOS[@]}"}; do
    if [[ $DRY_RUN -eq 1 ]]; then
        echo "  $(repo_label_for "$repo"): would refuse, nothing written"
    else
        echo "  $(repo_label_for "$repo"): refused, nothing written"
    fi
done
if [[ $STALE_WORKTREES -gt 0 ]]; then
    echo "  $STALE_WORKTREES other worktree(s) differ from canonical (listed above, not synced)"
fi

echo ""
if [[ $DRY_RUN -eq 0 && ${#REFUSED_REPOS[@]} -gt 0 ]]; then
    echo "Sync incomplete: ${#REFUSED_REPOS[@]} repo(s) refused."
    exit 1
fi
if [[ $CHECK -eq 1 ]]; then
    if [[ $DIFFERENCES -eq 1 ]]; then
        echo "Check failed: copies differ from canonical."
        exit 1
    fi
    echo "Check passed: all existing copies match canonical."
    exit 0
fi

echo "Done."
