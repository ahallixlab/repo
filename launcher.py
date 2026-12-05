"""Lanceur DeepTradeSim : démarre le dashboard Streamlit en local et ouvre le navigateur.
Usage : python launcher.py [--port 8501] [--no-browser]"""
import argparse, socket, subprocess, sys, threading, time, webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def free_port(p):
    while True:
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return p
        p += 1


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--port", type=int, default=8501)
    a.add_argument("--no-browser", action="store_true")
    o = a.parse_args()
    port = free_port(o.port)
    url = f"http://localhost:{port}"
    if not o.no_browser:
        threading.Timer(4, lambda: webbrowser.open(url)).start()
    print(f"DeepTradeSim — dashboard sur {url} (Ctrl+C pour arrêter)")
    cmd = [sys.executable, "-m", "streamlit", "run", str(ROOT / "dashboard" / "app.py"), "--server.port", str(port),
           "--server.headless", "true", "--browser.gatherUsageStats", "false"]
    try:
        subprocess.run(cmd, cwd=ROOT)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
