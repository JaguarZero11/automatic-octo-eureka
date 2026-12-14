#!/bin/sh
# Nach `docker compose up` ausfuehren. Beweist, dass der App-Container nicht am Tunnel vorbei ins Netz kommt.
# Erwartet: alle drei "direkt"-Versuche scheitern, der Weg ueber den Proxy ist erreichbar.
set -u
docker compose exec -T app python - <<'PY'
import socket, sys
ok = True
def must_fail(name, fn):
    global ok
    try:
        fn()
    except OSError as e:
        print(f"OK     {name}: gescheitert ({type(e).__name__})")
    else:
        print(f"LECK   {name}: HAT FUNKTIONIERT"); ok = False
must_fail("direkt 1.1.1.1:443", lambda: socket.create_connection(("1.1.1.1", 443), 4))
must_fail("direkt 9.9.9.9:53", lambda: socket.create_connection(("9.9.9.9", 53), 4))
must_fail("DNS example.com", lambda: socket.getaddrinfo("example.com", 443))
try:
    socket.create_connection(("tunnel", 1080), 4); print("OK     Proxy tunnel:1080 erreichbar")
except OSError as e:
    print(f"FEHLER Proxy tunnel:1080 nicht erreichbar: {e}"); ok = False
sys.exit(0 if ok else 1)
PY
