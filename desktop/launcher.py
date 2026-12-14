"""Start one GPUQ service per local profile. Closing the window leaves the queue alive."""
import argparse
import ctypes
import json
import logging
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
import time
import urllib.request

HOME = Path(os.environ["LOCALAPPDATA"]) / "GPUQ"
HOSTS = HOME / "ssh-hosts.txt"


def notice(message, error=False):
    if sys.stderr is not None:
        print(message, file=sys.stderr)
    else:
        ctypes.windll.user32.MessageBoxW(None, str(message), "GPUQ", 16 if error else 64)


def open_window(url):
    # Edge app mode gives the dashboard a separate taskbar window.
    for base in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        if base not in os.environ:
            continue
        edge = Path(os.environ[base]) / "Microsoft/Edge/Application/msedge.exe"
        if edge.is_file():
            subprocess.Popen([str(edge), "--app=" + url, "--no-first-run",
                              "--user-data-dir=" + str(HOME / "browser")])
            return
    os.startfile(url)


def allowlist():
    if not HOSTS.exists():
        HOSTS.write_text("# Add one SSH endpoint per line, including any jump host. Save and reopen GPUQ SSH.\n"
                         "# gpu-a.example.org:22\n", encoding="utf-8")
    return [v for line in HOSTS.read_text(encoding="utf-8-sig").splitlines()
            if (v := line.strip()) and not v.startswith("#")]


class Desktop:
    def __init__(self, profile, url, headless):
        self.profile = profile
        self.url = url
        self.headless = headless
        self.token = secrets.token_hex(16)

    def bind(self, app):
        from werkzeug.serving import make_server
        app.add_url_rule("/api/desktop/instance", "desktop", lambda: {"id": self.token})
        try:
            self.server = make_server("127.0.0.1", app.config["API_PORT"], app, threaded=True)
        except SystemExit as exc:
            raise RuntimeError(f"Port busy at {self.url}. Close the other service and retry.") from exc

    def serve(self):
        token = self.profile / "instance"
        stop = self.profile / "stop"
        token.write_text(self.token, encoding="ascii")

        def watch():
            while True:
                time.sleep(.5)
                if stop.is_file() and stop.read_text(encoding="ascii") == self.token:
                    self.server.shutdown()
                    return

        threading.Thread(target=watch, daemon=True).start()
        try:
            if not self.headless:
                open_window(self.url)
            self.server.serve_forever()
        finally:
            self.server.server_close()
            token.unlink(missing_ok=True)
            stop.unlink(missing_ok=True)


def reopen(profile, url, headless):
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for _ in range(40):
        try:
            token = (profile / "instance").read_text(encoding="ascii")
            with client.open(url + "/api/desktop/instance", timeout=1) as r:
                if json.load(r).get("id") == token:
                    if not headless:
                        open_window(url)
                    return
        except (OSError, ValueError):
            pass
        time.sleep(.4)
    raise RuntimeError("GPUQ is starting or unavailable. Check the log in " + str(profile))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--ssh", action="store_true")
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--configure", action="store_true")
    args = parser.parse_args()
    HOME.mkdir(exist_ok=True)
    if args.stop:
        for mode in ("sandbox", "ssh"):
            token = HOME / mode / "instance"
            if token.is_file():
                (token.parent / "stop").write_bytes(token.read_bytes())
        return
    mode = "ssh" if args.ssh else "sandbox"
    port = 5184 if args.ssh else 5182
    profile = HOME / mode
    profile.mkdir(exist_ok=True)
    if args.ssh or args.configure:
        hosts = allowlist()
        if not hosts or args.configure:
            if not args.configure:
                notice("Add your SSH hosts to ssh-hosts.txt, save it, then open GPUQ SSH again.")
            os.startfile(HOSTS)
            return
        os.environ["GPUQ_V2_SSH_HOSTS"] = ",".join(hosts)
    os.environ.pop("GPUQ_V2_DB_PATH", None)
    os.environ.update(GPUQ_V2_MODE=mode, GPUQ_V2_STATE=str(HOME), GPUQ_V2_PORT=str(port))
    url = f"http://127.0.0.1:{port}"
    if sys.stderr is None:
        sys.stdout = sys.stderr = (profile / "desktop.log").open("a", encoding="utf-8", buffering=1)
        logging.getLogger("werkzeug").setLevel(logging.WARNING)
    from app import lock_writer, run_service
    with (profile / "scheduler.lock").open("a+b") as writer:
        try:
            lock_writer(writer)
        except OSError:
            return reopen(profile, url, args.headless)
        run_service(Desktop(profile, url, args.headless))


if __name__ == "__main__":
    windowed = sys.stderr is None
    try:
        main()
    except Exception as exc:
        logging.exception("GPUQ startup failed")
        if windowed:
            ctypes.windll.user32.MessageBoxW(None, str(exc), "GPUQ", 16)
        sys.exit(1)
