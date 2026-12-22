#!/usr/bin/env python3
"""Keeps the lines the console sends to HOOKSHOT_PS5_LOG_UDP (send_next.py --log-udp <this PC's address>:9148).
Run on the PC that is on the console's network:   python udp-log.py [port] [file]
Every line goes to the screen and to the file (flushed per line). Stop with Ctrl+C."""
import socket, sys, time, os
port = int(sys.argv[1]) if len(sys.argv) > 1 else 9148
path = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "work", "udp-log-%s.txt" % time.strftime("%Y%m%d-%H%M%S"))
os.makedirs(os.path.dirname(path), exist_ok=True)
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8 << 20)
s.bind(("0.0.0.0", port))
sys.stdout.reconfigure(errors="replace")   # (a character the screen has none for ended the listener in the middle of a run, 22/12/2026)
print("listening on UDP %d, keeping %s" % (port, path))
n = 0
with open(path, "w", encoding="utf-8", errors="replace") as f:
    while True:
        d, a = s.recvfrom(2048)
        t = d.decode("utf-8", "replace").rstrip("\n")
        f.write(t + "\n"); f.flush(); n += 1
        if n <= 40 or n % 200 == 0: print(t[:200])
