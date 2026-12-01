"""Test du parcours de connexion complet (GTK -> QCM -> jeton), sans réseau."""

import base64
import json
import unittest
import urllib.parse

from app.ecoledirecte import EcoleDirecte, TwoFactorRequired


def b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def body_data(body: str) -> dict:
    values = urllib.parse.parse_qs(body or "")
    return json.loads(values["data"][0])


class FakeClient(EcoleDirecte):
    def __init__(self):
        super().__init__()
        self.gtk = "GTK-TEST"
        self.login_calls = 0
        self.calls = []

    def _request(self, url, body=None, token=None, method=None,
                 extra_headers=None, allow_empty=False):
        self.calls.append(
            {
                "url": url,
                "body": body,
                "headers": extra_headers or {},
                "method": method,
            }
        )
        if "login.awp" in url and "gtk=1" in url:
            return {}
        if "doubleauth.awp?verbe=get" in url:
            self.last_headers = {"2fa-token": "2FA-1"}
            return {
                "code": 200,
                "data": {
                    "question": b64("Quelle est ta ville ?"),
                    "propositions": [b64("Paris"), b64("Lyon")],
                },
            }
        if "doubleauth.awp?verbe=post" in url:
            self.last_headers = {"2fa-token": "2FA-2"}
            return {"code": 200, "data": {"cn": "CN-VALUE", "cv": "CV-VALUE"}}
        if "login.awp?verbe=login" in url:
            self.login_calls += 1
            if self.login_calls == 1:
                self.last_headers = {"2fa-token": "2FA-0", "x-token": "X-0"}
                return {"code": 250, "data": {}}
            return {"code": 200, "token": "TOKEN-FINAL", "data": {"accounts": []}}
        return {}

    def timetable(self, account_id, start, end):
        return []

    def select_student(self, response):
        return {"id": 1, "nom": "Test"}, {"id": 2}

    def student_identity(self, account, student):
        return "Élève Test", "3B"


class LoginFlowTests(unittest.TestCase):
    def test_full_two_factor_flow(self):
        client = FakeClient()

        with self.assertRaises(TwoFactorRequired) as raised:
            client.login("identifiant", "motdepasse")

        challenge = raised.exception.challenge
        self.assertEqual(raised.exception.mode, "new")
        self.assertEqual(
            challenge["questions"][0]["question"], "Quelle est ta ville ?"
        )
        self.assertEqual(
            [p["label"] for p in challenge["questions"][0]["propositions"]],
            ["Paris", "Lyon"],
        )

        credentials = client.submit_two_factor("Paris")
        self.assertEqual(credentials, {"cn": "CN-VALUE", "cv": "CV-VALUE"})

        client.fetch_gtk()
        response = client.login(
            "identifiant",
            "motdepasse",
            fa=[{**credentials, "uniq": "false"}],
            cn=credentials["cn"],
            cv=credentials["cv"],
        )
        self.assertEqual(response["token"], "TOKEN-FINAL")
        self.assertEqual(client.token, "TOKEN-FINAL")

        # Le dernier POST de login doit contenir le jeton GTK, le cookie via
        # l'opener, et les jetons de double authentification.
        login_posts = [
            call for call in client.calls
            if call["url"].startswith("https://api.ecoledirecte.com/v3/login.awp?verbe=login")
        ]
        final = login_posts[-1]
        self.assertEqual(final["headers"]["X-GTK"], "GTK-TEST")
        self.assertEqual(final["headers"]["2fa-Token"], "2FA-2")
        self.assertEqual(final["headers"]["X-Token"], "X-0")

        payload = body_data(final["body"])
        self.assertFalse(payload["isRelogin"])
        self.assertIn("uuid", payload)
        self.assertEqual(payload["fa"][0]["cn"], "CN-VALUE")
        self.assertEqual(payload["fa"][0]["cv"], "CV-VALUE")
        self.assertEqual(payload["cn"], "CN-VALUE")

        # La réponse au QCM est bien encodée en base64.
        answer_post = next(
            call for call in client.calls if "doubleauth.awp?verbe=post" in call["url"]
        )
        self.assertEqual(
            body_data(answer_post["body"])["choix"], b64("Paris")
        )


class NoTwoFactorTests(unittest.TestCase):
    def test_direct_login_uses_gtk(self):
        class DirectClient(FakeClient):
            def _request(self, url, body=None, token=None, method=None,
                         extra_headers=None, allow_empty=False):
                self.calls.append(
                    {
                        "url": url,
                        "body": body,
                        "headers": extra_headers or {},
                        "method": method,
                    }
                )
                if "gtk=1" in url:
                    return {}
                return {"code": 200, "token": "TOKEN", "data": {"accounts": []}}

        client = DirectClient()
        response = client.login("identifiant", "motdepasse")
        self.assertEqual(response["token"], "TOKEN")
        login_call = next(
            call for call in client.calls if "login.awp?verbe=login" in call["url"]
        )
        self.assertEqual(login_call["headers"]["X-GTK"], "GTK-TEST")
        payload = body_data(login_call["body"])
        self.assertEqual(payload["fa"], [])
        self.assertFalse(payload["isRelogin"])


if __name__ == "__main__":
    unittest.main()
