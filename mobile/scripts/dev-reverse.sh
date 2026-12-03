#!/usr/bin/env bash
# Keeps the USB port forwards the dev app relies on (Metro 8081, backend 8000) in place.
#
#   scripts/dev-reverse.sh          apply once and exit
#   scripts/dev-reverse.sh --watch  re-apply whenever they drop (checks every 3s; Ctrl-C to stop)
#
# The forwards are lost whenever the cable or adb resets, which shows up in the app as
# "cannot reach the server". Set ANDROID_SERIAL to target one device if several are plugged in.
set -u

ADB="${ADB:-$HOME/Library/Android/sdk/platform-tools/adb}"
PORTS=(8081 8000)
INTERVAL=3

apply() {
  local reverse port
  reverse="$("$ADB" reverse --list 2>/dev/null)"
  for port in "${PORTS[@]}"; do
    if ! grep -q "tcp:$port tcp:$port" <<<"$reverse"; then
      if "$ADB" reverse "tcp:$port" "tcp:$port" >/dev/null 2>&1; then
        echo "$(date +%T) forwarded tcp:$port"
      else
        return 1
      fi
    fi
  done
}

if [[ "${1:-}" != "--watch" ]]; then
  if apply; then
    "$ADB" reverse --list
  else
    echo "No device found. Plug the phone in and check 'adb devices'." >&2
    exit 1
  fi
  exit 0
fi

echo "Watching port forwards for ${PORTS[*]} (Ctrl-C to stop)"
waiting=0
while true; do
  if apply; then
    waiting=0
  elif [[ $waiting -eq 0 ]]; then
    echo "$(date +%T) no device, waiting..."
    waiting=1
  fi
  sleep "$INTERVAL"
done
