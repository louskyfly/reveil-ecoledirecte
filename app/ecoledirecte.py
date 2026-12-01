"""Client minimal de l'API EcoleDirecte (non officielle).

Aucune dépendance : urllib uniquement. Gère le flux de connexion actuel
(jeton GTK + double authentification base64) et la récupération de l'emploi
du temps.
"""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar

API = "https://api.ecoledirecte.com/v3"
VERSION = "4.101.4"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8",
    "Content-Type": "application/x-www-form-urlencoded",
    "Origin": "https://www.ecoledirecte.com",
    "Referer": "https://www.ecoledirecte.com/",
    "X-Requested-With": "XMLHttpRequest",
}


class EDError(Exception):
    def __init__(self, message: str, code: int | None = None):
        super().__init__(message)
        self.code = code


class TwoFactorRequired(Exception):
    def __init__(self, challenge: dict, mode: str = "new"):
        super().__init__("Double authentification requise")
        self.challenge = challenge
        self.mode = mode


def _decode_b64(value) -> str:
    if not isinstance(value, str) or not value:
        return ""
    try:
        return base64.b64decode(value).decode("utf-8", "replace").strip()
    except (ValueError, TypeError):
        return value.strip()


class EcoleDirecte:
    def __init__(self) -> None:
        self.jar = CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar)
        )
        self.token: str | None = None
        self.gtk: str | None = None
        self.twofa_token: str = ""
        self.auth_token: str = ""
        self.last_headers: dict[str, str] = {}

    # -- transport ---------------------------------------------------------

    def _request(
        self,
        url: str,
        body: str | None = None,
        token: str | None = None,
        method: str | None = None,
        extra_headers: dict | None = None,
        allow_empty: bool = False,
    ) -> dict:
        headers = dict(HEADERS)
        headers["Accept-Encoding"] = "identity"
        if token:
            headers["X-Token"] = token
        if extra_headers:
            headers.update({k: v for k, v in extra_headers.items() if v is not None})
        data = body.encode("utf-8") if body is not None else None
        request = urllib.request.Request(
            url, data=data, headers=headers, method=method or ("POST" if data else "GET")
        )
        try:
            with self.opener.open(request, timeout=20) as response:
                raw = response.read()
                self.last_headers = {
                    key.lower(): value for key, value in response.headers.items()
                }
        except urllib.error.HTTPError as exc:
            detail = exc.read()[:300].decode("utf-8", "replace")
            raise EDError(f"EcoleDirecte a répondu {exc.code}. {detail}", code=exc.code) from exc
        except urllib.error.URLError as exc:
            raise EDError(
                f"Impossible de joindre EcoleDirecte ({exc.reason}). "
                "Vérifie la connexion Internet."
            ) from exc
        except (ConnectionResetError, TimeoutError) as exc:
            raise EDError(
                "La connexion à EcoleDirecte a été interrompue. "
                "Le réseau (Wi-Fi, établissement ou opérateur) bloque peut-être l'API. "
                "Réessaie depuis un autre réseau."
            ) from exc

        text = raw.decode("utf-8", "replace").strip()
        if not text:
            if allow_empty:
                return {}
            raise EDError("Réponse vide d'EcoleDirecte.")
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            snippet = " ".join(text.split())[:160]
            raise EDError(f"Réponse inattendue d'EcoleDirecte : {snippet}") from exc
        if not isinstance(payload, dict):
            raise EDError("Réponse inattendue d'EcoleDirecte.")
        return payload

    def _cookie(self, name: str) -> str | None:
        for cookie in self.jar:
            if cookie.name == name:
                return cookie.value
        return None

    # -- authentification --------------------------------------------------

    def fetch_gtk(self) -> str | None:
        """Récupère le cookie GTK exigé par le login (X-GTK)."""
        try:
            self._request(
                f"{API}/login.awp?gtk=1&v={VERSION}", allow_empty=True
            )
        except EDError:
            return None
        self.gtk = self._cookie("GTK") or self.gtk
        return self.gtk

    def login(
        self,
        identifiant: str,
        password: str,
        qcm: list | None = None,
        fa: list | None = None,
        cn: str | None = None,
        cv: str | None = None,
    ) -> dict:
        payload: dict = {
            "identifiant": identifiant,
            "motdepasse": password,
            "isRelogin": False,
            "uuid": "",
            "fa": fa or [],
        }
        if cn:
            payload["cn"] = cn
        if cv:
            payload["cv"] = cv
        if qcm:
            payload["qcm"] = qcm

        if not self.gtk:
            self.fetch_gtk()

        body = urllib.parse.urlencode(
            {"data": json.dumps(payload, ensure_ascii=False), "verbe": "login"}
        )
        login_headers = {"X-GTK": self.gtk}
        if self.twofa_token:
            login_headers["2fa-Token"] = self.twofa_token
        if self.auth_token:
            login_headers["X-Token"] = self.auth_token
        response = self._request(
            f"{API}/login.awp?verbe=login&v={VERSION}",
            body,
            extra_headers=login_headers,
        )
        code = response.get("code")
        if code == 250:
            self.twofa_token = self.last_headers.get("2fa-token") or ""
            self.auth_token = (
                self.last_headers.get("x-token") or response.get("token") or ""
            )
            data = response.get("data") or {}
            if data.get("qcm"):
                raise TwoFactorRequired(self._legacy_challenge(data), mode="legacy")
            challenge = self._challenge_from_data(data)
            if challenge is None:
                challenge = self._new_challenge()
            raise TwoFactorRequired(challenge, mode="new")
        if code != 200:
            message = response.get("message") or "Identifiants refusés."
            raise EDError(message, code=code)

        token = response.get("token") or (response.get("data") or {}).get("token")
        if not token:
            raise EDError("Connexion acceptée mais aucun jeton reçu.")
        self.token = token
        return response

    @staticmethod
    def _legacy_challenge(data: dict) -> dict:
        questions = []
        for question in data.get("qcm") or []:
            if not isinstance(question, dict):
                continue
            propositions = []
            for proposition in question.get("propositions") or []:
                if isinstance(proposition, dict):
                    propositions.append(
                        {
                            "id": proposition.get("id") or proposition.get("idReponse"),
                            "label": proposition.get("reponse")
                            or proposition.get("libelle")
                            or "?",
                        }
                    )
            questions.append(
                {
                    "id": question.get("id") or question.get("idQuestion"),
                    "question": question.get("question")
                    or question.get("libelle")
                    or "Question de sécurité",
                    "propositions": propositions,
                }
            )
        if not questions:
            raise EDError("Double authentification demandée mais question illisible.")
        return {"questions": questions, "mode": "legacy"}

    def _new_challenge(self) -> dict:
        """Nouveau QCM : question et propositions encodées en base64."""
        headers = {
            "2fa-Token": self.twofa_token,
            "X-Token": self.auth_token,
        }
        body = urllib.parse.urlencode({"data": json.dumps({})})
        response = self._request(
            f"{API}/connexion/doubleauth.awp?verbe=get&v={VERSION}",
            body,
            method="POST",
            extra_headers=headers,
        )
        if response.get("code") != 200:
            raise EDError(
                response.get("message")
                or "Impossible de récupérer la question de double authentification.",
                code=response.get("code"),
            )
        self.twofa_token = self.last_headers.get("2fa-token") or self.twofa_token
        challenge = self._challenge_from_data(response.get("data") or {})
        if challenge is None:
            raise EDError(
                "Double authentification demandée mais EcoleDirecte n'a pas "
                "renvoyé de question. Réessaie dans un instant."
            )
        return challenge

    @staticmethod
    def _challenge_from_data(data: dict) -> dict | None:
        question = _decode_b64(data.get("question"))
        propositions = []
        for proposition in data.get("propositions") or []:
            if isinstance(proposition, dict):
                label = _decode_b64(
                    proposition.get("libelle")
                    or proposition.get("reponse")
                    or proposition.get("label")
                    or ""
                )
            else:
                label = _decode_b64(proposition)
            if label:
                propositions.append({"id": label, "label": label})
        if not question or not propositions:
            return None
        return {
            "questions": [
                {"id": "qcm", "question": question, "propositions": propositions}
            ],
            "mode": "new",
        }

    def submit_two_factor(self, answer: str) -> dict:
        """Envoie la réponse au QCM et retourne les jetons cn/cv."""
        encoded = base64.b64encode(answer.encode("utf-8")).decode("ascii")
        body = urllib.parse.urlencode({"data": json.dumps({"choix": encoded})})
        response = self._request(
            f"{API}/connexion/doubleauth.awp?verbe=post&v={VERSION}",
            body,
            method="POST",
            extra_headers={
                "2fa-Token": self.twofa_token,
                "X-Token": self.auth_token,
            },
        )
        if response.get("code") != 200:
            raise EDError(
                response.get("message") or "Réponse de double authentification refusée.",
                code=response.get("code"),
            )
        self.twofa_token = self.last_headers.get("2fa-token") or self.twofa_token
        data = response.get("data") or {}
        if not data.get("cn") or not data.get("cv"):
            raise EDError("Réponse de double authentification incomplète.")
        return {"cn": data["cn"], "cv": data["cv"]}

    def accounts(self, response: dict) -> list[dict]:
        data = response.get("data") or {}
        accounts = data.get("accounts") or []
        return [a for a in accounts if isinstance(a, dict)]

    @staticmethod
    def select_student(response: dict):
        """Retourne (compte, élève) en gérant les comptes parent (profile.eleves)."""
        data = response.get("data") or {}
        accounts = [a for a in (data.get("accounts") or []) if isinstance(a, dict)]
        for account in accounts:
            candidates: list[dict] = []
            if isinstance(account.get("eleve"), dict):
                candidates.append(account["eleve"])
            profile = account.get("profile") or {}
            for eleve in profile.get("eleves") or []:
                if isinstance(eleve, dict):
                    candidates.append(eleve)
            for student in candidates:
                if student.get("id"):
                    return account, student
        if accounts:
            return accounts[0], {}
        return None, None

    @staticmethod
    def student_identity(account: dict, student: dict) -> tuple[str, str]:
        name = " ".join(
            part for part in (student.get("prenom"), student.get("nom")) if part
        ).strip()
        if not name:
            name = str(student.get("name") or "").strip()
        if not name:
            name = " ".join(
                part for part in (account.get("prenom"), account.get("nom")) if part
            ).strip()
        classe = student.get("classe")
        label = ""
        if isinstance(classe, dict):
            label = str(classe.get("libelle") or "")
        if not label:
            label = str(
                student.get("className") or student.get("libelleClasse") or ""
            )
        return name, label

    # -- emploi du temps ---------------------------------------------------

    def timetable(self, account_id: int | str, start, end) -> dict:
        if not self.token:
            raise EDError("Non connecté.")
        payload = json.dumps(
            {
                "dateDebut": start.strftime("%Y-%m-%d"),
                "dateFin": end.strftime("%Y-%m-%d"),
                "avecTrous": False,
            },
            ensure_ascii=False,
        )
        query = urllib.parse.urlencode({"verbe": "get", "v": VERSION, "data": payload})
        body = urllib.parse.urlencode({"data": payload, "verbe": "get"})
        legacy = urllib.parse.urlencode({"verbe": "get", "v": "4.1.0", "data": payload})

        attempts = [
            ("POST", f"{API}/E/{account_id}/emploidutemps.awp?verbe=get&v={VERSION}", body),
            ("GET", f"{API}/E/{account_id}/emploidutemps.awp?{query}", None),
            ("GET", f"{API}/ELEVE/emploiDuTemps.awp?{legacy}", None),
            ("GET", f"{API}/eleves/{account_id}/emploiDuTemps.awp?{legacy}", None),
        ]
        errors: list[str] = []
        last_code: int | None = None
        for method, url, request_body in attempts:
            try:
                response = self._request(
                    url, body=request_body, token=self.token, method=method
                )
            except EDError as exc:
                errors.append(str(exc))
                last_code = exc.code
                continue
            if response.get("code") == 200:
                return response.get("data") or {}
            last_code = response.get("code")
            errors.append(str(response.get("message") or "Erreur inconnue"))
        raise EDError(
            "Emploi du temps inaccessible. " + (errors[0] if errors else "Réponse vide."),
            code=last_code,
        )
