#!/bin/sh
# Start the virtual screen and the audio sinks, then run scribe (or, for the tests, pytest).
set -eu
umask 077
export HOME=/tmp DISPLAY=:99 XDG_RUNTIME_DIR=/tmp/xdg
mkdir -p "$XDG_RUNTIME_DIR" && chmod 700 "$XDG_RUNTIME_DIR"

case "${1:-}" in
  --help|-h|--version) exec python -m scribe "$@" ;;
esac

Xvfb :99 -screen 0 1280x800x24 -nolisten tcp >/dev/null 2>&1 &
i=0
while [ ! -S /tmp/.X11-unix/X99 ] && [ "$i" -lt 50 ]; do sleep 0.1; i=$((i + 1)); done

# Audio over a Unix socket only. 'meet' is what Chrome plays into and what is recorded; 'silence' is the default
# source, so even a microphone that got switched on would send silence.
pulseaudio -n --daemonize=yes --exit-idle-time=-1 --disallow-exit --log-target=stderr \
  -L "module-native-protocol-unix" -L "module-null-sink sink_name=meet" -L "module-null-sink sink_name=silence"
pactl set-default-sink meet
pactl set-default-source silence.monitor

case "${1:-}" in
  scribe) shift ;;
  pytest|python|sh|bash) exec "$@" ;;
esac
exec python -m scribe "$@"
