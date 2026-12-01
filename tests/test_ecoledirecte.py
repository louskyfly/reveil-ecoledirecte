"""Tests du client EcoleDirecte (sans réseau)."""

import base64
import unittest

from app.ecoledirecte import EcoleDirecte, EDError, _decode_b64


class DecodeTests(unittest.TestCase):
    def test_base64_question(self):
        text = "Quelle est votre ville de résidence ?"
        encoded = base64.b64encode(text.encode("utf-8")).decode("ascii")
        self.assertEqual(_decode_b64(encoded), text)

    def test_empty(self):
        self.assertEqual(_decode_b64(""), "")
        self.assertEqual(_decode_b64(None), "")


class LegacyChallengeTests(unittest.TestCase):
    def test_normalizes_qcm(self):
        data = {
            "qcm": [
                {
                    "id": 7,
                    "question": "Ville ?",
                    "propositions": [
                        {"id": 1, "reponse": "Paris"},
                        {"id": 2, "reponse": "Lyon"},
                    ],
                }
            ]
        }
        challenge = EcoleDirecte._legacy_challenge(data)
        self.assertEqual(challenge["mode"], "legacy")
        question = challenge["questions"][0]
        self.assertEqual(question["question"], "Ville ?")
        self.assertEqual(question["propositions"][0]["id"], 1)
        self.assertEqual(question["propositions"][1]["label"], "Lyon")

    def test_empty_challenge_is_an_error(self):
        with self.assertRaises(EDError):
            EcoleDirecte._legacy_challenge({})


def b64(text):
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


class NewChallengeTests(unittest.TestCase):
    def test_decodes_base64_question(self):
        data = {
            "question": b64("Quelle est ta ville ?"),
            "propositions": [b64("Paris"), b64("Lyon")],
        }
        challenge = EcoleDirecte._challenge_from_data(data)
        self.assertEqual(challenge["mode"], "new")
        question = challenge["questions"][0]
        self.assertEqual(question["question"], "Quelle est ta ville ?")
        self.assertEqual(question["propositions"][0]["id"], "Paris")
        self.assertEqual(question["propositions"][1]["label"], "Lyon")

    def test_incomplete_data(self):
        self.assertIsNone(EcoleDirecte._challenge_from_data({}))
        self.assertIsNone(
            EcoleDirecte._challenge_from_data({"question": b64("Ville ?")})
        )

    def test_new_challenge_calls_doubleauth(self):
        client = EcoleDirecte()
        client.twofa_token = "2fa-token"
        client.auth_token = "auth-token"
        seen = {}

        def fake_request(url, body=None, token=None, method=None,
                         extra_headers=None, allow_empty=False):
            seen["url"] = url
            seen["headers"] = extra_headers
            seen["body"] = body
            return {
                "code": 200,
                "data": {
                    "question": b64("Ville ?"),
                    "propositions": [b64("Paris"), b64("Lyon")],
                },
            }

        client._request = fake_request
        challenge = client._new_challenge()
        self.assertIn("doubleauth.awp", seen["url"])
        self.assertIn("verbe=get", seen["url"])
        self.assertEqual(seen["headers"]["2fa-Token"], "2fa-token")
        self.assertEqual(challenge["questions"][0]["propositions"][0]["id"], "Paris")


class StudentSelectionTests(unittest.TestCase):
    def test_parent_account_profile(self):
        response = {
            "data": {
                "accounts": [
                    {
                        "id": 42,
                        "prenom": "Parent",
                        "nom": "Doe",
                        "profile": {
                            "eleves": [
                                {
                                    "id": 999,
                                    "name": "Jane Doe",
                                    "className": "3B",
                                }
                            ]
                        },
                    }
                ]
            }
        }
        account, student = EcoleDirecte.select_student(response)
        self.assertEqual(student["id"], 999)
        name, classe = EcoleDirecte.student_identity(account, student)
        self.assertEqual(name, "Jane Doe")
        self.assertEqual(classe, "3B")

    def test_classic_eleve_account(self):
        response = {
            "data": {
                "accounts": [
                    {
                        "id": 1,
                        "eleve": {
                            "id": 2,
                            "prenom": "Lucas",
                            "nom": "Martin",
                            "classe": {"libelle": "Terminale"},
                        },
                    }
                ]
            }
        }
        account, student = EcoleDirecte.select_student(response)
        self.assertEqual(student["id"], 2)
        name, classe = EcoleDirecte.student_identity(account, student)
        self.assertEqual(name, "Lucas Martin")
        self.assertEqual(classe, "Terminale")


if __name__ == "__main__":
    unittest.main()
