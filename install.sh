#!/bin/bash
# SPDX-License-Identifier: MIT
set -eu
umask 077
cd "$(dirname "$0")"
prefix=${PREFIX:-"$HOME/.local"}
[[ "$prefix" == /* ]] || { echo 'PREFIX must be an absolute path.' >&2; exit 2; }
if (( $# )); then echo 'Usage: [PREFIX=/absolute/path] ./install.sh' >&2; exit 2; fi

case "$(uname -s)" in
    Darwin)
        # Compile in the Homebrew paths. The Keychain helper never resolves
        # either executable from a potentially changed PATH at login time.
        bindir=''
        for dir in /opt/homebrew/bin /usr/local/bin; do
            if [[ -x "$dir/openconnect" && -x "$dir/ocproxy" ]]; then
                bindir=$dir
                break
            fi
        done
        if [[ -z "$bindir" ]]; then
            echo 'Install both dependencies using brew install openconnect ocproxy.' >&2
            exit 1
        fi
        build=$(mktemp -d)
        trap 'rm -f "$build/login"; rmdir "$build"' EXIT
        /usr/bin/clang -fobjc-arc -O2 -Wall -Wextra \
            "-DOC_CLIENT=\"$bindir/openconnect\"" "-DOC_PROXY=\"$bindir/ocproxy\"" \
            -framework Foundation -framework Security src/login.m -o "$build/login"
        /usr/bin/codesign --force --sign - --identifier hk.hku.vpn2fa.hku-oc \
            --options runtime "$build/login"
        /usr/bin/codesign --verify --strict "$build/login"
        mkdir -p "$prefix/libexec/hku-oc"
        install -m 700 "$build/login" "$prefix/libexec/hku-oc/login"
        ;;
    Linux)
        PATH="$PATH:/usr/sbin"
        if ! type -P openconnect >/dev/null || ! type -P ocproxy >/dev/null; then
            echo 'Install openconnect and ocproxy with your package manager first.' >&2
            exit 1
        fi
        ;;
    *) echo 'Supported systems: macOS and Linux.' >&2; exit 1 ;;
esac

mkdir -p "$prefix/bin" "$prefix/libexec/hku-oc"
install -m 755 libexec/hku-oc/tunnel "$prefix/libexec/hku-oc/tunnel"
install -m 755 bin/hku-oc "$prefix/bin/hku-oc"
printf 'Installed %s/bin/hku-oc\n' "$prefix"
