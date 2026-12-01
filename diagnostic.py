"""Diagnostic pas à pas de la connexion EcoleDirecte.

Rien n'est enregistré : les identifiants servent uniquement à ce test.
Lance ce script si la connexion depuis l'application échoue.
"""

from __future__ import annotations

import getpass
import sys
from datetime import date, timedelta

from app.ecoledirecte import EcoleDirecte, EDError, TwoFactorRequired
from app.schedule import normalize_courses


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    print()
    print("  Diagnostic EcoleDirecte")
    print("  Rien n'est enregistré sur le disque.")
    print()
    identifiant = input("  Identifiant (ou e-mail) : ").strip()
    if sys.stdin.isatty():
        password = getpass.getpass("  Mot de passe (invisible) : ")
    else:
        password = input("  Mot de passe : ").strip()
    if not identifiant or not password:
        print("  Identifiant ou mot de passe vide.")
        return 1

    client = EcoleDirecte()

    print("\n  1. Jeton GTK (obligatoire depuis 2026)…", end=" ", flush=True)
    gtk = client.fetch_gtk()
    print("OK" if gtk else "ÉCHEC (réseau ?)")
    if not gtk:
        print("     Impossible de récupérer le jeton : vérifie la connexion Internet.")
        return 1

    try:
        print("  2. Connexion…", end=" ", flush=True)
        response = client.login(identifiant, password)
        print("OK")
    except TwoFactorRequired as exc:
        print("double authentification demandée")
        questions = exc.challenge.get("questions") or []
        if not questions:
            print("     Question illisible. Réessaie depuis l'application.")
            return 1
        question = questions[0]
        print("\n     " + question.get("question", ""))
        for index, proposition in enumerate(question.get("propositions") or [], 1):
            print(f"       {index}. {proposition.get('label')}")
        try:
            choice = int(input("\n     Ta réponse (numéro) : "))
            selected = question["propositions"][choice - 1]
        except (ValueError, IndexError):
            print("     Choix invalide.")
            return 1
        try:
            if exc.mode == "new":
                credentials = client.submit_two_factor(selected["label"])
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
            else:
                response = client.login(
                    identifiant,
                    password,
                    qcm=[
                        {
                            "id": question.get("id"),
                            "idQuestion": question.get("id"),
                            "idReponse": selected.get("id"),
                            "nbReponses": 1,
                        }
                    ],
                )
            print("     Connexion après QCM : OK")
        except EDError as error:
            print(f"     ÉCHEC : {error} (code {error.code})")
            return 1
    except EDError as error:
        print("ÉCHEC")
        print(f"\n     Message : {error}")
        print(f"     Code EcoleDirecte : {error.code}")
        print("\n     Pistes :")
        print("     - vérifie les codes sur https://www.ecoledirecte.com/login ;")
        print("     - certains comptes se connectent avec l'adresse e-mail ;")
        print("     - un captcha ou un compte bloqué doit être débloqué sur le site ;")
        print("     - un établissement en ENT peut refuser la connexion directe.")
        return 1

    accounts = client.accounts(response)
    print(f"  3. Comptes reçus : {len(accounts)}")
    account, student = client.select_student(response)
    if not account:
        print("     Aucun compte élève sur ce profil.")
        return 1
    name, classe = client.student_identity(account, student)
    account_id = student.get("id") or account.get("id")
    print(f"     Élève : {name or '?'} {f'({classe})' if classe else ''} — id {account_id}")

    try:
        data = client.timetable(
            account_id,
            date.today() - timedelta(days=1),
            date.today() + timedelta(days=14),
        )
    except EDError as error:
        print(f"  4. Emploi du temps : ÉCHEC — {error} (code {error.code})")
        return 1

    courses = normalize_courses(data)
    print(f"  4. Emploi du temps : {len(courses)} cours reçus")
    for course in courses[:6]:
        where = f" — {course.room}" if course.room else ""
        print(f"     {course.start:%d/%m %H:%M}  {course.subject}{where}")
    print("\n  Tout fonctionne. Tu peux te connecter dans l'application.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
