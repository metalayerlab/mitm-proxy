#!/usr/bin/env bash
# Template-owned: template-python. The System packages step of stack-ci.yml's Test and Integration
# jobs: the packages contrib/system-packages.txt (project-owned) lists for the job, by list name
# (`build`, or `build runtime`). None listed: nothing to do, on any runner.
#
# - GitHub-hosted: installs the apt names (`build:`, `runtime:`) with apt-get and sudo; skips where
#   either can't run.
# - Self-hosted (CI_RUNNER, template-base decision 0009): installs nothing, since the runner has no
#   sudo and one job's install must not become another's tool. With apt-get, each apt name must
#   already be installed (by the runner's admin), and the step fails naming the missing ones.
# - Self-hosted without apt-get but with pacman (decision 0009, section 10): each list's pacman
#   names (`pacman-build:`, `pacman-runtime:`) are checked with `pacman -T`, read-only. A list with
#   apt names and no pacman names fails; no name is ever translated.
# - Self-hosted with neither: nothing can show a package is installed, so any listed package fails.
#
# Every failure is one ::error:: line; the step exits 1 if there is any. It never runs a name
# through a shell: names are read with `read -r`, checked against the name rule, and passed after `--`.
#
# Usage: scripts/system-packages.sh build [runtime]
set -euo pipefail
set -f
cd "$(dirname "$0")/.."

file=contrib/system-packages.txt
[ "$#" -gt 0 ] || { echo "usage: scripts/system-packages.sh build [runtime]" >&2; exit 2; }
for list in "$@"; do
    case "$list" in
        "" | *[!abcdefghijklmnopqrstuvwxyz]*) echo "usage: scripts/system-packages.sh build [runtime]" >&2; exit 2 ;;
    esac
done

lists="$*"
pattern="^($(printf '%s' "$lists" | tr ' ' '|')):"
read -r -a packages <<< "$(sed -nE "s/${pattern}//p" "$file" | tr '\n' ' ')"

# The pacman path only (self-hosted, no apt-get): every other path reads only the apt names, as in v2.6.6.
if [ "${RUNNER_ENVIRONMENT:-}" != "github-hosted" ] && ! command -v apt-get > /dev/null; then
    if [ ! -f "$file" ] || [ ! -r "$file" ]; then
        echo "::error::Can't tell which system packages this job needs: $file can't be read."
        exit 1
    fi
    # A GitHub workflow command's message, with the names in it shown literally.
    error() {
        local message=$1
        message=${message//%/%25}
        message=${message//$'\r'/%0D}
        message=${message//$'\n'/%0A}
        printf '::error::%s\n' "$message"
    }
    declare -A apt_of=() pacman_of=()
    pacman_count=0
    for list in "$@"; do
        list_text=$(sed -nE "s/^(${list})://p" "$file")
        apt_of[$list]=${list_text//$'\n'/ }
        pacman_of[$list]=""
    done
    # The pacman keys, line by line: a last line with no newline counts too.
    while IFS= read -r line || [ -n "$line" ]; do
        for list in "$@"; do
            key="pacman-${list}:"
            if [ "${line:0:${#key}}" = "$key" ]; then
                IFS=$' \t' read -r -a words <<< "${line:${#key}}"
                for word in "${words[@]}"; do
                    pacman_of[$list]+="${pacman_of[$list]:+ }$word"
                    pacman_count=$((pacman_count + 1))
                done
            fi
        done
    done < "$file"

    if [ "${#packages[@]}" -eq 0 ] && [ "$pacman_count" -eq 0 ]; then
        echo "system packages: none listed for $lists"
        exit 0
    fi

    failures=()
    if ! command -v pacman > /dev/null; then
        if [ "${#packages[@]}" -gt 0 ]; then
            failures+=("contrib/system-packages.txt lists packages for this job (${packages[*]}), and this self-hosted runner has no apt-get, so nothing can show they are installed. Leave the CI_RUNNER variable unset for this repository, or hold the template update until its runner can provide them.")
        fi
        for list in "$@"; do
            if [ -n "${pacman_of[$list]}" ]; then
                failures+=("contrib/system-packages.txt lists pacman-${list}: packages for this job (${pacman_of[$list]}), and this self-hosted runner has neither apt-get nor pacman, so nothing can show they are installed. Leave the CI_RUNNER variable unset for this repository.")
            fi
        done
    else
        # Every name is checked against the name rule before pacman runs at all.
        name_ok=1
        for list in "$@"; do
            read -r -a names <<< "${pacman_of[$list]}"
            for name in "${names[@]}"; do
                case "$name" in
                    [!ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789@_+]* | \
                        *[!ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789@._+-]*)
                        failures+=("Can't tell for pacman-${list}: the name '${name}' isn't a package name (letters, digits and @ . _ + -, not starting with - or .), so pacman was not run.")
                        name_ok=0
                        ;;
                esac
            done
        done
        for list in "$@"; do
            read -r -a apt_names <<< "${apt_of[$list]}"
            if [ "${#apt_names[@]}" -gt 0 ] && [ -z "${pacman_of[$list]}" ]; then
                failures+=("contrib/system-packages.txt lists ${list}: packages for this job (${apt_names[*]}), and this self-hosted runner has no apt-get, so nothing can show they are installed: its pacman-${list}: key is empty. Add their pacman names under pacman-${list}:, leave the CI_RUNNER variable unset for this repository, or hold the template update until its runner can provide them.")
            fi
        done
        checked=()
        if [ "$name_ok" -eq 1 ]; then
            for list in "$@"; do
                read -r -a names <<< "${pacman_of[$list]}"
                [ "${#names[@]}" -gt 0 ] || continue
                echo "system packages: pacman -T -- ${names[*]}"
                code=0
                output=$(LC_ALL=C timeout 60 pacman -T -- "${names[@]}" < /dev/null) || code=$?
                if [ "$code" -eq 0 ] && [ -z "$output" ]; then
                    checked+=("${names[@]}")
                    continue
                fi
                missing=()
                known=0
                if [ "$code" -eq 127 ] && [ -n "$output" ]; then
                    known=1
                    while IFS= read -r out_line; do
                        found=0
                        for name in "${names[@]}"; do
                            [ "$out_line" = "$name" ] && { found=1; break; }
                        done
                        [ "$found" -eq 1 ] || { known=0; break; }
                        missing+=("$out_line")
                    done <<< "$output"
                fi
                if [ "$known" -eq 1 ]; then
                    failures+=("Not installed on this self-hosted runner (pacman-${list}:): ${missing[*]}. The job installs nothing there (no sudo): the runner's admin installs them, or leave the CI_RUNNER variable unset for this repository.")
                else
                    failures+=("Can't tell whether the pacman-${list}: packages are installed: pacman -T exited ${code} with output '${output}'.")
                fi
            done
        fi
    fi

    if [ "${#failures[@]}" -gt 0 ]; then
        for failure in "${failures[@]}"; do
            error "$failure"
        done
        exit 1
    fi
    echo "system packages: all installed (pacman: ${checked[*]})"
    exit 0
fi

if [ "${#packages[@]}" -eq 0 ]; then
    echo "system packages: none listed for $lists"
    exit 0
fi

if [ "${RUNNER_ENVIRONMENT:-}" = "github-hosted" ]; then
    if command -v apt-get > /dev/null && sudo -n true 2> /dev/null; then
        sudo apt-get update
        sudo apt-get install -y --no-install-recommends "${packages[@]}"
    fi
    exit 0
fi

missing=()
for package in "${packages[@]}"; do
    if [ "$(dpkg-query -W -f='${Status}' "$package" 2> /dev/null || true)" != "install ok installed" ]; then
        missing+=("$package")
    fi
done
if [ "${#missing[@]}" -gt 0 ]; then
    echo "::error::Not installed on this self-hosted runner: ${missing[*]}. The job installs nothing there (no sudo): the runner's admin installs them, or leave the CI_RUNNER variable unset for this repository."
    exit 1
fi
echo "system packages: all installed (${packages[*]})"
