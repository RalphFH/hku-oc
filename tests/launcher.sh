#!/bin/bash
# Offline checks of the Linux installer and both platform dispatch paths.
set -eu
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
export PREFIX="$tmp/local prefix"
stubs="$tmp/test bin"
mkdir -p "$stubs"
cat >"$stubs/uname" <<'EOF'
#!/bin/bash
echo "${TEST_OS:-Linux}"
EOF
cat >"$stubs/nc" <<'EOF'
#!/bin/bash
exit "${TEST_PORT_STATUS:-1}"
EOF
cat >"$stubs/openconnect" <<'EOF'
#!/bin/bash
printf '%s\n' "$@" > "$PREFIX/args"
EOF
cp "$stubs/openconnect" "$stubs/ocproxy"
chmod +x "$stubs"/*
export PATH="$stubs:/usr/bin:/bin"
./install.sh
run="$PREFIX/bin/hku-oc"
"$run" --help | grep -q 'manual'
"$run" --version | grep -q 'hku-oc'
if "$run" --setup 2>/dev/null; then exit 1; fi
if "$run" --unknown 2>/dev/null; then exit 1; fi
if "$run" --manual --setup 2>/dev/null; then exit 1; fi
if TEST_PORT_STATUS=0 "$run" 2>/dev/null; then exit 1; fi
[[ ! -e "$PREFIX/args" ]]
"$run"
cat > "$PREFIX/expected" <<EOF
--timestamp
--protocol=anyconnect
--no-proxy
--no-dtls
--script-tun
--script=exec '$stubs/ocproxy' -D 11080 -k 60
vpn2fa.hku.hk
EOF
diff -u "$PREFIX/expected" "$PREFIX/args"
mkdir -p "$PREFIX/libexec/hku-oc"
cp "$stubs/openconnect" "$PREFIX/libexec/hku-oc/login"
export TEST_OS=Darwin
TEST_PORT_STATUS=0 "$run" --setup
grep -qx -- '--setup' "$PREFIX/args"
"$run" --forget
grep -qx -- '--forget' "$PREFIX/args"
"$run"
[[ -z "$(cat "$PREFIX/args")" ]]
"$run" --manual
diff -u "$PREFIX/expected" "$PREFIX/args"
echo 'PASS offline launcher checks'
