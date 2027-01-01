#!/bin/sh
# Fail-closed edge checks for netjail/egress_proxy. Usage: sh failclosed_checks.sh <new-empty-dir>
set -u
L=$1
mkdir "$L" || exit 2
HERE=$(cd "$(dirname "$0")/../.." && pwd)
PY=/usr/bin/python3

# 1) Without the capability to unshare (plain unprivileged uid) the jail refuses
#    and never starts the application.
$PY -I "$HERE/assets/egress/netjail.py" --listen 127.0.0.1:0 --app-port 3900 \
  --proxy-socket /nonexistent -- /usr/bin/touch "$L/APP_STARTED" >"$L/nocap.log" 2>&1
echo "nocap exit=$? app_started=$(test -e "$L/APP_STARTED" && echo YES || echo no)"
cat "$L/nocap.log"

# 2) An inbound source VoiceStudio treats as local is refused.
$PY -I "$HERE/assets/egress/netjail.py" --listen 127.0.0.1:0 --app-port 3900 \
  --app-source 127.0.0.1 --proxy-socket /x -- /usr/bin/true >"$L/src.log" 2>&1
echo "loopback-source exit=$? $(tail -1 "$L/src.log")"

# 3) The primary subcontainer mounts the socket directory read-only: connect
#    still works, replacing the socket does not.
mkdir "$L/rw" "$L/ro"
$PY -I "$HERE/assets/egress/egress_proxy.py" --socket "$L/rw/proxy.sock" >"$L/proxy.log" 2>&1 &
PP=$!
sleep 1
unshare -Urm sh -c '
  mount --bind "$1/rw" "$1/ro" && mount -o remount,bind,ro "$1/ro" &&
  /usr/bin/python3 -I -c "
import os, socket, sys
p = sys.argv[1] + \"/ro/proxy.sock\"
s = socket.socket(socket.AF_UNIX); s.connect(p)
s.sendall(b\"CONNECT hf-mirror.com:443 HTTP/1.1\r\n\r\n\")
print(\"ro-connect reply:\", s.recv(24))
try:
    os.unlink(p); print(\"unlink: ALLOWED\")
except OSError as e:
    print(\"unlink refused:\", e.strerror)
" "$1"' sh "$L"
kill $PP
cat "$L/proxy.log" | cut -c1-160
