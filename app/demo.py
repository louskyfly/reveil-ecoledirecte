"""Emploi du temps de démonstration, pour essayer l'application sans compte."""

from __future__ import annotations

import random
from datetime import date, datetime, timedelta

from .schedule import Course

# (matière, professeur, salle, heure, minute, durée en minutes)
WEEK: dict[int, list[tuple[str, str, str, int, int, int]]] = {
    0: [
        ("Mathématiques", "Mme Martin", "204", 8, 0, 60),
        ("Français", "M. Dubois", "112", 9, 0, 60),
        ("Histoire-Géo", "Mme Leroy", "305", 10, 15, 60),
        ("Anglais", "Mme Smith", "210", 11, 15, 60),
        ("SVT", "M. Bernard", "Labo 2", 13, 30, 60),
        ("EPS", "M. Petit", "Gymnase", 14, 30, 90),
    ],
    1: [
        ("Espagnol", "Mme Gomez", "208", 8, 30, 60),
        ("Mathématiques", "Mme Martin", "204", 9, 30, 60),
        ("Physique-Chimie", "M. Roche", "Labo 1", 10, 45, 60),
        ("Français", "M. Dubois", "112", 11, 45, 60),
        ("Technologie", "M. Faure", "B12", 14, 0, 60),
        ("Anglais", "Mme Smith", "210", 15, 0, 60),
    ],
    2: [
        ("Mathématiques", "Mme Martin", "204", 8, 0, 60),
        ("Histoire-Géo", "Mme Leroy", "305", 9, 0, 60),
        ("Musique", "Mme Colin", "Salle musique", 10, 15, 60),
        ("EPS", "M. Petit", "Gymnase", 11, 15, 60),
    ],
    3: [
        ("Français", "M. Dubois", "112", 9, 0, 60),
        ("Anglais", "Mme Smith", "210", 10, 0, 60),
        ("Mathématiques", "Mme Martin", "204", 11, 0, 60),
        ("SVT", "M. Bernard", "Labo 2", 14, 0, 60),
        ("Physique-Chimie", "M. Roche", "Labo 1", 15, 0, 60),
    ],
    4: [
        ("Histoire-Géo", "Mme Leroy", "305", 8, 0, 60),
        ("Espagnol", "Mme Gomez", "208", 9, 0, 60),
        ("Français", "M. Dubois", "112", 10, 15, 60),
        ("Mathématiques", "Mme Martin", "204", 11, 15, 60),
        ("Arts plastiques", "Mme Vidal", "A3", 13, 30, 90),
    ],
}

COLORS = {
    "Mathématiques": "#6366f1",
    "Français": "#f59e0b",
    "Histoire-Géo": "#b45309",
    "Anglais": "#0ea5e9",
    "Espagnol": "#f97316",
    "SVT": "#22c55e",
    "Physique-Chimie": "#14b8a6",
    "EPS": "#ef4444",
    "Technologie": "#8b5cf6",
    "Musique": "#ec4899",
    "Arts plastiques": "#d946ef",
}

# Perturbations appliquées au prochain rafraîchissement (bouton « Simuler »).
PERTURB: dict = {"shifts": {}, "cancelled": set(), "log": []}


def demo_courses(now: datetime | None = None, days: int = 10) -> list[Course]:
    now = now or datetime.now()
    today = now.date()
    courses: list[Course] = []
    for offset in range(days):
        day = today + timedelta(days=offset)
        plan = WEEK.get(day.weekday())
        if not plan:
            continue
        shift = PERTURB["shifts"].get(day.isoformat(), 0)
        for index, (subject, teacher, room, hour, minute, duration) in enumerate(plan):
            start = datetime.combine(day, datetime.min.time()).replace(
                hour=hour, minute=minute
            ) + timedelta(minutes=shift)
            course_id = f"demo-{day.isoformat()}-{index}"
            if course_id in PERTURB["cancelled"]:
                continue
            courses.append(
                Course(
                    id=course_id,
                    subject=subject,
                    start=start,
                    end=start + timedelta(minutes=duration),
                    room=room,
                    teacher=teacher,
                    color=COLORS.get(subject, "#64748b"),
                )
            )
    return sorted(courses, key=lambda c: c.start)


def perturb(now: datetime | None = None) -> str:
    """Simule un imprévu (cours décalé ou annulé) pour tester la mise à jour live."""
    now = now or datetime.now()
    tomorrow = (now + timedelta(days=1)).date()
    rng = random.Random(now.isoformat())
    action = rng.choice(("shift", "cancel"))

    # Trouve le prochain jour ouvré avec des cours.
    target = tomorrow
    for _ in range(8):
        if WEEK.get(target.weekday()):
            break
        target += timedelta(days=1)

    key = target.isoformat()
    if action == "cancel":
        plan = WEEK.get(target.weekday(), [])
        index = rng.randrange(len(plan))
        course_id = f"demo-{key}-{index}"
        PERTURB["cancelled"].add(course_id)
        message = f"Démo : le cours de {plan[index][0]} du {target.strftime('%d/%m')} est annulé."
    else:
        shift = rng.choice((-15, 15, 30))
        PERTURB["shifts"][key] = PERTURB["shifts"].get(key, 0) + shift
        message = (
            f"Démo : les cours du {target.strftime('%d/%m')} sont décalés "
            f"de {shift:+d} minutes."
        )
    PERTURB["log"].append(message)
    return message
