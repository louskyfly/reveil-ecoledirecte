"""Serveur HTTP local (bibliothèque standard uniquement)."""

from __future__ import annotations

import argparse
import json
import os
import queue
import sys
import threading
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import __version__
from .service import Service
from .store import MUSIC_DIR

STATIC_DIR = Path(__file__).resolve().parent / "static"

MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".webmanifest": "application/manifest+json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".flac": "audio/flac",
    ".webm": "audio/webm",
}


def make_handler(service: Service):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"
        server_version = "ReveilED/1.0"

        # -- utilitaires ---------------------------------------------------

        def log_message(self, fmt, *args):  # silence les logs par requête
            pass

        def _send(self, status: int, body: bytes, content_type: str, extra: dict | None = None):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            for key, value in (extra or {}).items():
                self.send_header(key, value)
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _json(self, payload, status: int = 200):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send(status, body, "application/json; charset=utf-8")

        def _read_json(self) -> dict:
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            if length <= 0 or length > 1_000_000:
                return {}
            raw = self.rfile.read(length)
            try:
                data = json.loads(raw.decode("utf-8"))
                return data if isinstance(data, dict) else {}
            except (json.JSONDecodeError, UnicodeDecodeError):
                return {}

        def _static(self, relative: str, root: Path):
            path = (root / relative).resolve()
            try:
                path.relative_to(root.resolve())
            except ValueError:
                return self._json({"error": "Chemin invalide"}, 403)
            if not path.is_file():
                return self._json({"error": "Fichier introuvable"}, 404)
            data = path.read_bytes()
            self._send(200, data, MIME.get(path.suffix.lower(), "application/octet-stream"))

        # -- routes --------------------------------------------------------

        def do_GET(self):
            try:
                self._get()
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as exc:  # noqa: BLE001
                try:
                    self._json({"error": f"Erreur serveur : {exc}"}, 500)
                except Exception:  # noqa: BLE001
                    pass

        def _get(self):
            parsed = urllib.parse.urlparse(self.path)
            path = urllib.parse.unquote(parsed.path)

            if path in ("/", "/index.html"):
                return self._static("index.html", STATIC_DIR)
            if path == "/sw.js":
                return self._static("sw.js", STATIC_DIR)
            if path == "/api/state":
                return self._json(service.state())
            if path == "/api/events":
                return self._sse()
            if path == "/api/music":
                return self._json(service.music_options())
            if path == "/api/health":
                return self._json(
                    {
                        "ok": True,
                        "app": "reveil-ecoledirecte",
                        "version": __version__,
                    }
                )
            if path.startswith("/static/"):
                return self._static(path[len("/static/"):], STATIC_DIR)
            if path.startswith("/music/"):
                name = path[len("/music/"):]
                target = service.file_for_music(name)
                if target is None:
                    return self._json({"error": "Musique introuvable"}, 404)
                return self._static(str(target), MUSIC_DIR)
            return self._json({"error": "Page introuvable"}, 404)

        def do_POST(self):
            try:
                self._post()
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as exc:  # noqa: BLE001
                try:
                    self._json({"error": f"Erreur serveur : {exc}"}, 500)
                except Exception:  # noqa: BLE001
                    pass

        def _post(self):
            path = urllib.parse.urlparse(self.path).path
            body = self._read_json()

            if path == "/api/settings":
                return self._json(service.set_settings(body))
            if path == "/api/refresh":
                return self._json(service.refresh(force=True))
            if path == "/api/login":
                result = service.login(
                    body.get("identifiant", ""),
                    body.get("password"),
                    body.get("answers"),
                    body.get("challenge_id"),
                )
                return self._json(result)
            if path == "/api/logout":
                return self._json(service.logout())
            if path == "/api/demo/perturb":
                if service.store.get("provider") != "demo":
                    return self._json({"error": "Disponible en mode démo uniquement."}, 409)
                return self._json(service.simulate_change())
            return self._json({"error": "Route inconnue"}, 404)

        # -- SSE -----------------------------------------------------------

        def _sse(self):
            channel = service.subscribe()
            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache, no-transform")
                self.send_header("Connection", "keep-alive")
                self.send_header("X-Accel-Buffering", "no")
                self.end_headers()
                self.wfile.write(b"retry: 3000\n\n")
                self._sse_event(service.state())
                while True:
                    try:
                        state = channel.get(timeout=15)
                    except queue.Empty:
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                        continue
                    self._sse_event(state)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                service.unsubscribe(channel)

        def _sse_event(self, state: dict):
            payload = json.dumps(state, ensure_ascii=False)
            self.wfile.write(f"event: state\ndata: {payload}\n\n".encode("utf-8"))
            self.wfile.flush()

    return Handler


def keep_awake() -> bool:
    """Empêche Windows de mettre le PC en veille pendant que le serveur tourne."""
    if os.name != "nt":
        return False
    try:
        import ctypes

        ES_CONTINUOUS = 0x80000000
        ES_SYSTEM_REQUIRED = 0x00000001
        result = ctypes.windll.kernel32.SetThreadExecutionState(
            ES_CONTINUOUS | ES_SYSTEM_REQUIRED
        )
        return bool(result)
    except Exception:  # noqa: BLE001 - purement best-effort
        return False


def release_awake() -> None:
    if os.name != "nt":
        return
    try:
        import ctypes

        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
    except Exception:  # noqa: BLE001
        pass


def find_running_instance(port: int, span: int = 12) -> int | None:
    """Détecte une instance de l'application déjà lancée sur les ports voisins."""
    for candidate in range(port, port + span):
        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{candidate}/api/health", timeout=0.4
            ) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except Exception:  # noqa: BLE001 - port libre, autre serveur, etc.
            continue
        if isinstance(payload, dict) and payload.get("app") == "reveil-ecoledirecte":
            return candidate
    return None


def build_server(host: str, port: int, service: Service) -> ThreadingHTTPServer:
    handler = make_handler(service)
    last_error: Exception | None = None
    for candidate in range(port, port + 12):
        try:
            return ThreadingHTTPServer((host, candidate), handler)
        except OSError as exc:
            last_error = exc
            continue
    raise RuntimeError(
        f"Aucun port libre entre {port} et {port + 11}. Dernier erreur : {last_error}"
    )


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)

    parser = argparse.ArgumentParser(description="Réveil EcoleDirecte")
    parser.add_argument("--host", default="127.0.0.1", help="Adresse d'écoute (127.0.0.1 par défaut)")
    parser.add_argument("--port", type=int, default=8765, help="Port (8765 par défaut)")
    parser.add_argument("--no-browser", action="store_true", help="Ne pas ouvrir le navigateur")
    parser.add_argument(
        "--no-reuse",
        action="store_true",
        help="Démarrer une nouvelle instance même si l'application tourne déjà",
    )
    parser.add_argument(
        "--allow-sleep",
        action="store_true",
        help="Autoriser la mise en veille du PC (déconseillé : le réveil ne sonnerait pas)",
    )
    args = parser.parse_args(argv)

    if not args.no_reuse:
        existing = find_running_instance(args.port)
        if existing:
            url = f"http://127.0.0.1:{existing}/"
            print()
            print("  Réveil EcoleDirecte tourne déjà.")
            print(f"  -> {url}")
            print()
            if not args.no_browser:
                webbrowser.open(url)
            return 0

    service = Service()
    service.start()
    try:
        server = build_server(args.host, args.port, service)
    except RuntimeError as exc:
        service.stop()
        print()
        print("  Impossible de démarrer le serveur.")
        print(f"  {exc}")
        print("  Ferme les autres fenêtres Réveil EcoleDirecte, puis réessaie.")
        print()
        return 1
    host, port = server.server_address[0], server.server_address[1]
    url = f"http://{'127.0.0.1' if host in ('0.0.0.0', '') else host}:{port}/"

    awake = False if args.allow_sleep else keep_awake()

    MUSIC_DIR.mkdir(parents=True, exist_ok=True)
    print()
    print("  Réveil EcoleDirecte")
    print(f"  -> {url}")
    print(f"  Musiques personnelles : {MUSIC_DIR}")
    if host in ("0.0.0.0", "::"):
        print("  Accessible depuis le téléphone sur le même Wi-Fi.")
    if awake:
        print("  Mise en veille du PC bloquée pendant l'exécution.")
    print("  Ctrl+C pour arrêter.")
    print()

    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nArrêt…")
    finally:
        service.stop()
        server.server_close()
        release_awake()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
