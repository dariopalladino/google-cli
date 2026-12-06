#!/bin/sh
set -eu

usage() {
    printf '%s\n' 'Usage: install.sh [--install-dir DIR]' \
        'Install google-cli from GitHub (default: ~/.local/bin).'
}

fail() {
    printf 'install.sh: %s\n' "$*" >&2
    exit 1
}

main() {
    install_dir=''
    while [ "$#" -gt 0 ]; do
        case "$1" in
            --install-dir)
                case "${2:-}" in
                    ''|-*) fail '--install-dir requires a directory' ;;
                esac
                install_dir=$2
                shift 2
                ;;
            -h|--help)
                usage
                return
                ;;
            *) fail "unknown argument: $1 (see --help)" ;;
        esac
    done
    install_dir=${install_dir:-"$HOME/.local/bin"}

    if command -v uv >/dev/null 2>&1; then
        uv_bin=uv
    else
        command -v curl >/dev/null 2>&1 || fail 'curl is required to download uv'
        bootstrap_dir=$(mktemp -d "${TMPDIR:-/tmp}/google-cli-install.XXXXXXXX")
        trap 'rm -rf -- "$bootstrap_dir"' EXIT
        trap 'exit 1' HUP INT TERM
        curl -fsSL https://astral.sh/uv/install.sh -o "$bootstrap_dir/install.sh"
        UV_UNMANAGED_INSTALL="$bootstrap_dir/bin" sh "$bootstrap_dir/install.sh"
        uv_bin="$bootstrap_dir/bin/uv"
    fi

    UV_TOOL_BIN_DIR="$install_dir" "$uv_bin" tool install --upgrade --python '>=3.12' \
        'google-cli @ https://github.com/dariopalladino/google-cli/archive/refs/heads/main.tar.gz'
}

main "$@"
