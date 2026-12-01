"""Cœur de l'application : état, rafraîchissement périodique, connexion EcoleDirecte."""

from __future__ import annotations

import queue
import threading
import time
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

from . import demo
from .ecoledirecte import EcoleDirecte, EDError, TwoFactorRequired
from .schedule import Course, compute_plan, diff_courses, iso, normalize_courses
from .store import MUSIC_DIR, Store

MUSIC_PRESETS = [
    {"id": "harpe", "name": "Harpe douce", "kind": "preset"},
    {"id": "cloche", "name": "Cloche cristal", "kind": "preset"},
    {"id": "aube", "name": "Aube (nappe douce)", "kind": "preset"},
    {"id": "reveil", "name": "Réveil énergique", "kind": "preset"},
]
AUDIO_EXTENSIONS = {".mp3", ".wav", ".ogg", ".m4a", ".aac", ".flac", ".webm"}


def courses_from_dicts(items: list[dict]) -> list[Course]:
    courses = []
    for item in items:
        try:
            courses.append(
                Course(
                    id=str(item["id"]),
                    subject=item["subject"],
                    start=datetime.fromisoformat(item["start"]),
                    end=datetime.fromisoformat(item["end"]),
                    room=item.get("room", ""),
                    teacher=item.get("teacher", ""),
                    cancelled=bool(item.get("cancelled")),
                    color=item.get("color", ""),
                    group=item.get("group", ""),
                )
            )
        except (KeyError, ValueError, TypeError):
            continue
    return sorted(courses, key=lambda c: c.start)


class Service:
    def __init__(self) -> None:
        self.store = Store()
        self.lock = threading.RLock()
        self.refresh_lock = threading.Lock()
        self.subscribers: set[queue.Queue] = set()
        self.wake = threading.Event()
        self.stopping = threading.Event()
        self.changes: list[dict] = list(self.store.cache.get("changes") or [])[:40]
        self.last_refresh: datetime | None = None
        self.last_error: str | None = None
        self.version = 0
        self.thread: threading.Thread | None = None
        self.pending_2fa: dict | None = None
        self.auth_blocked = False

    # -- cycle de vie ------------------------------------------------------

    def start(self) -> None:
        self.thread = threading.Thread(target=self._loop, name="refresh", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.stopping.set()
        self.wake.set()

    def _loop(self) -> None:
        # Premier chargement immédiat, puis rafraîchissement périodique.
        self.refresh(force=True)
        while not self.stopping.is_set():
            delay = max(15, int(self.store.get("refresh_seconds", 60)))
            self.wake.wait(timeout=delay)
            self.wake.clear()
            if self.stopping.is_set():
                break
            self.refresh()

    # -- abonnements (SSE) -------------------------------------------------

    def subscribe(self) -> queue.Queue:
        channel: queue.Queue = queue.Queue(maxsize=8)
        with self.lock:
            self.subscribers.add(channel)
        return channel

    def unsubscribe(self, channel: queue.Queue) -> None:
        with self.lock:
            self.subscribers.discard(channel)

    def broadcast(self) -> None:
        state = self.state()
        with self.lock:
            subscribers = list(self.subscribers)
        for channel in subscribers:
            try:
                channel.put_nowait(state)
            except queue.Full:
                try:
                    channel.get_nowait()
                    channel.put_nowait(state)
                except (queue.Empty, queue.Full):
                    pass

    # -- données -----------------------------------------------------------

    def _cached_courses(self) -> list[Course]:
        return courses_from_dicts(self.store.cache.get("courses") or [])

    def music_options(self) -> list[dict]:
        options = list(MUSIC_PRESETS)
        try:
            files = sorted(MUSIC_DIR.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            files = []
        for path in files:
            if path.is_file() and path.suffix.lower() in AUDIO_EXTENSIONS:
                options.append(
                    {
                        "id": f"file:{path.name}",
                        "name": path.stem.replace("_", " "),
                        "kind": "file",
                        "url": f"/music/{path.name}",
                    }
                )
        return options

    def state(self) -> dict:
        with self.lock:
            settings = self.store.public_settings()
            provider = settings.get("provider", "demo")
            courses = self._cached_courses()
            plan = compute_plan(courses, settings)
            now = datetime.now()
            age = self.store.last_cache_age()
            return {
                "now": iso(now),
                "provider": provider,
                "settings": settings,
                "account": (
                    {
                        "name": settings.get("account_name")
                        or settings.get("identifiant")
                        or "",
                        "class": settings.get("account_class") or "",
                    }
                    if provider == "ecoledirecte"
                    else {"name": "Mode démo", "class": "3e B"}
                ),
                "next_alarm": plan["next_alarm"],
                "reason": plan["reason"],
                "days": plan["days"],
                "changes": self.changes[:20],
                "last_refresh": iso(self.last_refresh),
                "cache_age_seconds": int(age) if age is not None else None,
                "last_error": self.last_error,
                "auth_blocked": self.auth_blocked,
                "stale": bool(
                    provider == "ecoledirecte"
                    and self.last_error
                    and courses
                ),
                "music": self.music_options(),
                "version": self.version,
            }

    def _record_changes(self, messages: list[str]) -> None:
        if not messages:
            return
        stamp = iso(datetime.now())
        for message in messages[:20]:
            self.changes.insert(0, {"at": stamp, "text": message})
        del self.changes[40:]

    def _apply_courses(
        self, courses: list[Course], note: str | None = None, reset: bool = False
    ) -> None:
        with self.lock:
            previous = [] if reset else (self.store.cache.get("courses") or [])
            new = [c.to_dict() for c in courses]
            horizon = datetime.now() + timedelta(days=5)
            previous = [
                c for c in previous
                if datetime.fromisoformat(c["start"]) < horizon
            ]
            new = [c for c in new if datetime.fromisoformat(c["start"]) < horizon]
            messages = diff_courses(previous, new) if previous else []
            if note:
                messages.append(note)
            self._record_changes(messages)
            self.store.cache["courses"] = [c.to_dict() for c in courses]
            self.store.cache["saved_at"] = iso(datetime.now())
            self.store.cache["changes"] = self.changes[:40]
            self.last_refresh = datetime.now()
            self.last_error = None
            self.version += 1
            self.store.save_cache()

    # -- rafraîchissement --------------------------------------------------

    def refresh(self, force: bool = False) -> dict:
        if not self.refresh_lock.acquire(blocking=force):
            return self.state()
        try:
            provider = self.store.get("provider", "demo")
            if provider == "demo":
                courses = demo.demo_courses()
                self._apply_courses(courses)
            else:
                self._refresh_ecoledirecte()
        except TwoFactorRequired:
            with self.lock:
                self.last_error = (
                    "EcoleDirecte demande une double authentification : "
                    "reconnecte-toi depuis les réglages."
                )
        except EDError as exc:
            with self.lock:
                self.last_error = str(exc)
            if force:
                # Conserve l'emploi du temps en cache : un réveil ne doit jamais sauter.
                with self.lock:
                    if self._cached_courses():
                        self.last_error = (
                            f"{exc} — emploi du temps en cache utilisé."
                        )
        except Exception as exc:  # noqa: BLE001 - on ne veut jamais tuer le serveur
            with self.lock:
                self.last_error = f"Erreur inattendue : {exc}"
        finally:
            self.refresh_lock.release()
        self.broadcast()
        return self.state()

    def _refresh_ecoledirecte(self) -> None:
        if self.auth_blocked:
            raise EDError(
                "La connexion EcoleDirecte doit être renouvelée : "
                "reconnecte-toi depuis les réglages."
            )
        account_id = self.store.get("account_id")
        if not account_id:
            raise EDError("Aucun compte EcoleDirecte connecté.")
        token = self.store.get("token")
        client = EcoleDirecte()
        client.token = token
        today = date.today()
        start = today - timedelta(days=1)
        end = today + timedelta(days=14)
        try:
            if not token:
                raise EDError("Session expirée.", code=520)
            data = client.timetable(account_id, start, end)
        except EDError as exc:
            # On ne retente une connexion que si le jeton est en cause.
            if token and exc.code not in (401, 403, 520, 525):
                raise
            password = self.store.get("password")
            identifiant = self.store.get("identifiant")
            if not (password and identifiant):
                self.auth_blocked = True
                raise EDError(
                    "Session EcoleDirecte expirée : reconnecte-toi depuis les réglages.",
                    code=520,
                )
            client = EcoleDirecte()
            try:
                client.login(
                    identifiant, password, fa=self.store.get("fa") or None
                )
            except TwoFactorRequired as exc:
                self.auth_blocked = True
                raise EDError(
                    "EcoleDirecte demande une double authentification : "
                    "reconnecte-toi depuis les réglages."
                ) from exc
            except EDError as exc:
                if exc.code == 505:
                    # Évite de marteler le login (et de bloquer le compte).
                    self.auth_blocked = True
                raise
            self.store.set_secrets(token=client.token or "")
            self.store.save_settings()
            data = client.timetable(account_id, start, end)

        courses = normalize_courses(data)
        if not courses and self._cached_courses():
            raise EDError("EcoleDirecte n'a renvoyé aucun cours (réponse inattendue).")
        self._apply_courses(courses)

    # -- actions -----------------------------------------------------------

    def set_settings(self, changes: dict) -> dict:
        previous_provider = self.store.get("provider", "demo")
        cleaned = self.store.update(changes)
        self.store.save_settings()
        with self.lock:
            self.version += 1
        if cleaned.get("provider") == "demo" and previous_provider != "demo":
            self._apply_courses(demo.demo_courses(), reset=True)
        if "provider" in cleaned or "identifiant" in cleaned:
            self.wake.set()
        if "refresh_seconds" in cleaned:
            self.wake.set()
        state = self.state()
        self.broadcast()
        return state

    def _remember_2fa(self, client: EcoleDirecte, identifiant: str, password: str,
                      exc: TwoFactorRequired) -> str:
        pending_id = uuid.uuid4().hex[:12]
        self.pending_2fa = {
            "id": pending_id,
            "client": client,
            "identifiant": identifiant,
            "password": password,
            "mode": exc.mode,
            "expires": time.time() + 15 * 60,
        }
        return pending_id

    def login(
        self,
        identifiant: str,
        password: str | None = None,
        answers: list[dict] | None = None,
        challenge_id: str | None = None,
    ) -> dict:
        if answers is not None:
            return self._finish_login(answers, challenge_id)

        identifiant = (identifiant or "").strip()
        password = password if password is not None else self.store.get("password")
        if not identifiant:
            return {"ok": False, "error": "Identifiant manquant."}
        if not password:
            return {"ok": False, "error": "Mot de passe manquant."}

        self.pending_2fa = None
        client = EcoleDirecte()
        trusted = None
        if (self.store.get("identifiant") or "").strip().lower() == identifiant.lower():
            trusted = self.store.get("fa") or None
        try:
            response = client.login(identifiant, password, fa=trusted)
        except TwoFactorRequired as exc:
            return {
                "ok": False,
                "two_factor": exc.challenge,
                "challenge_id": self._remember_2fa(
                    client, identifiant, password, exc
                ),
            }
        except EDError as exc:
            return {"ok": False, "error": str(exc), "code": exc.code}

        return self._complete_login(client, identifiant, password, response)

    def _finish_login(self, answers: list[dict], challenge_id: str | None) -> dict:
        pending = self.pending_2fa
        if not pending:
            return {
                "ok": False,
                "error": "La vérification a expiré. Recommence la connexion.",
            }
        if pending["expires"] < time.time():
            self.pending_2fa = None
            return {
                "ok": False,
                "error": "La vérification a expiré. Recommence la connexion.",
            }
        if challenge_id and challenge_id != pending["id"]:
            return {
                "ok": False,
                "error": "Cette vérification ne correspond plus. Recommence la connexion.",
            }

        client: EcoleDirecte = pending["client"]
        identifiant = pending["identifiant"]
        password = pending["password"]
        try:
            if pending["mode"] == "legacy":
                qcm = [
                    {
                        "id": answer.get("question"),
                        "idQuestion": answer.get("question"),
                        "idReponse": answer.get("answer"),
                        "nbReponses": 1,
                    }
                    for answer in answers
                    if answer.get("answer") is not None
                ]
                response = client.login(identifiant, password, qcm=qcm)
            else:
                answer = ""
                for item in answers:
                    if item.get("answer"):
                        answer = str(item["answer"])
                        break
                if not answer:
                    return {"ok": False, "error": "Choisis une réponse au QCM."}
                credentials = client.submit_two_factor(answer)
                self.store.update(
                    {
                        "fa": [
                            {
                                "cn": credentials["cn"],
                                "cv": credentials["cv"],
                                "uniq": "false",
                            }
                        ]
                    }
                )
                self.store.save_settings()
                client.fetch_gtk()
                response = client.login(
                    identifiant,
                    password,
                    fa=[
                        {
                            "cn": credentials["cn"],
                            "cv": credentials["cv"],
                            "uniq": "false",
                        }
                    ],
                    cn=credentials["cn"],
                    cv=credentials["cv"],
                )
        except TwoFactorRequired as exc:
            return {
                "ok": False,
                "two_factor": exc.challenge,
                "challenge_id": self._remember_2fa(
                    client, identifiant, password, exc
                ),
            }
        except EDError as exc:
            self.pending_2fa = None
            return {"ok": False, "error": str(exc), "code": exc.code}

        self.pending_2fa = None
        return self._complete_login(client, identifiant, password, response)

    def _complete_login(
        self, client: EcoleDirecte, identifiant: str, password: str, response: dict
    ) -> dict:
        account, student = client.select_student(response)
        if not account:
            return {"ok": False, "error": "Aucun compte élève sur ce profil."}
        account_id = student.get("id") or account.get("id")
        if not account_id:
            return {"ok": False, "error": "Identifiant de compte introuvable."}
        try:
            data = client.timetable(
                account_id,
                date.today() - timedelta(days=1),
                date.today() + timedelta(days=14),
            )
        except EDError as exc:
            return {"ok": False, "error": str(exc), "code": exc.code}

        courses = normalize_courses(data)
        name, class_label = client.student_identity(account, student)
        name = name or identifiant

        self.store.update(
            {
                "provider": "ecoledirecte",
                "identifiant": identifiant,
                "account_name": name,
                "account_class": class_label,
            }
        )
        with self.lock:
            self.store.settings["account_id"] = account_id
        self.store.set_secrets(password=password, token=client.token or "")
        self.store.save_settings()
        self.auth_blocked = False
        self._apply_courses(
            courses, note=f"Connexion à EcoleDirecte ({name}).", reset=True
        )
        state = self.state()
        self.broadcast()
        return {"ok": True, "state": state}

    def logout(self) -> dict:
        self.store.update({"provider": "demo", "fa": []})
        with self.lock:
            self.store.settings["account_id"] = None
            self.store.settings["account_name"] = ""
            self.store.settings["account_class"] = ""
        self.store.set_secrets(password="", token="")
        self.store.save_settings()
        self.pending_2fa = None
        self.auth_blocked = False
        self.last_error = None
        self._apply_courses(demo.demo_courses(), reset=True)
        with self.lock:
            self.version += 1
        self.wake.set()
        state = self.state()
        self.broadcast()
        return state

    def simulate_change(self) -> dict:
        message = demo.perturb()
        self.refresh(force=True)
        return {"message": message, "state": self.state()}

    def file_for_music(self, name: str) -> Path | None:
        candidate = (MUSIC_DIR / name).resolve()
        try:
            candidate.relative_to(MUSIC_DIR.resolve())
        except ValueError:
            return None
        if candidate.is_file() and candidate.suffix.lower() in AUDIO_EXTENSIONS:
            return candidate
        return None
