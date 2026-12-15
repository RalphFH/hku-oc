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
printf '%s\n' "$HKU_OC_KEEPALIVE" > "$PREFIX/keepalive"
if [[ -n ${HKU_OC_PROXY:-} ]]; then
    [[ "$HKU_OC_TUNNEL" -ef "$PREFIX/libexec/hku-oc/tunnel" && -x "$HKU_OC_TUNNEL" ]] || exit 1
    [[ "$HKU_OC_PROXY" == "$(type -P ocproxy)" ]] || exit 1
fi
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
grep -qx 1 "$PREFIX/keepalive"
cat > "$PREFIX/expected" <<'EOF'
--timestamp
--protocol=anyconnect
--no-proxy
--no-dtls
--script-tun
--script=exec "$HKU_OC_TUNNEL" "$HKU_OC_PROXY"
vpn2fa.hku.hk
EOF
diff -u "$PREFIX/expected" "$PREFIX/args"
"$run" --manual --no-keepalive
grep -qx 0 "$PREFIX/keepalive"
diff -u "$PREFIX/expected" "$PREFIX/args"
if "$run" --no-keepalive --setup 2>/dev/null; then exit 1; fi
mkdir -p "$PREFIX/libexec/hku-oc"
cp "$stubs/openconnect" "$PREFIX/libexec/hku-oc/login"
export TEST_OS=Darwin
TEST_PORT_STATUS=0 "$run" --setup
grep -qx -- '--setup' "$PREFIX/args"
"$run" --forget
grep -qx -- '--forget' "$PREFIX/args"
"$run"
[[ -z "$(cat "$PREFIX/args")" ]]
grep -qx 1 "$PREFIX/keepalive"
"$run" --no-keepalive
grep -qx 0 "$PREFIX/keepalive"
[[ -z "$(cat "$PREFIX/args")" ]]
"$run" --manual
grep -qx 1 "$PREFIX/keepalive"
diff -u "$PREFIX/expected" "$PREFIX/args"
echo 'PASS offline launcher checks'
