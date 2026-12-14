#!/bin/sh
# Haelt wireproxy am Laufen, solange die VPN-Datei existiert, und startet ihn neu, wenn sich die Datei aendert.
# Wichtig: In der wireproxy-Konfiguration steht bewusst kein "TunnelDomains". Ohne diese Zeile geht ALLES durch
# WireGuard; mit ihr wuerden andere Ziele direkt verbunden.
VPN_FILE=${VPN_FILE:-/vpn/wg.conf}
BIND=${SOCKS_BIND:-0.0.0.0:1080}
WP_CONF=${WP_CONF:-/tmp/wp.conf}

if [ -n "${UI_FORWARD:-}" ]; then  # die Oberflaeche des App-Containers (er selbst hat keinen Zugang nach aussen)
  socat TCP-LISTEN:8000,fork,reuseaddr TCP:"$UI_FORWARD" &
fi

pid=""
last=""
stop() {
  if [ -n "$pid" ]; then kill "$pid" 2>/dev/null; wait "$pid" 2>/dev/null; fi
  pid=""
}
trap 'stop; exit 0' TERM INT

while true; do
  cur=""
  [ -f "$VPN_FILE" ] && cur=$(sha256sum "$VPN_FILE" | cut -d' ' -f1)
  alive=0
  if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then alive=1; fi
  if [ "$cur" != "$last" ] || { [ -n "$cur" ] && [ "$alive" = 0 ]; }; then
    stop
    if [ -n "$cur" ]; then
      printf 'WGConfig = %s\n\n[Socks5]\nBindAddress = %s\n' "$VPN_FILE" "$BIND" > "$WP_CONF"
      wireproxy -s -c "$WP_CONF" &
      pid=$!
    fi
    last="$cur"
  fi
  sleep 2
done
