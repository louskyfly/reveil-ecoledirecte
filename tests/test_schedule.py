"""Tests du moteur d'emploi du temps (python -m unittest)."""

import unittest
from datetime import datetime

from app.schedule import (
    compute_plan,
    diff_courses,
    normalize_courses,
    parse_datetime,
)

SETTINGS = {
    "prep_minutes": 30,
    "travel_minutes": 15,
    "margin_minutes": 5,
    "mode": "first",
    "custom_time": "07:00",
    "enabled_days": [0, 1, 2, 3, 4],
}


def payload(courses, day="2026-12-02"):
    return [
        {
            "date": day,
            "listeCours": courses,
        }
    ]


def course(cid, start, end, subject="Mathématiques", room="204", cancelled=False):
    item = {
        "id": cid,
        "matiere": {"libelle": subject, "couleur": "#6366f1"},
        "professeurs": [{"nom": "Mme Martin"}],
        "salle": room,
        "startDate": start,
        "endDate": end,
    }
    if cancelled:
        item["annule"] = True
    return item


class ParsingTests(unittest.TestCase):
    def test_datetime_formats(self):
        self.assertEqual(parse_datetime("2026-12-02 08:30"), datetime(2026, 12, 2, 8, 30))
        self.assertEqual(parse_datetime("2026-12-02T08:30:00"), datetime(2026, 12, 2, 8, 30))
        self.assertEqual(parse_datetime("02/12/2026 08:30"), datetime(2026, 12, 2, 8, 30))
        self.assertIsNone(parse_datetime(""))
        self.assertEqual(
            parse_datetime("08:30", day_hint=datetime(2026, 12, 2).date()),
            datetime(2026, 12, 2, 8, 30),
        )

    def test_normalize_payload(self):
        data = payload(
            [
                course(1, "2026-12-02 08:00", "2026-12-02 09:00"),
                course(2, "2026-12-02 09:00", "2026-12-02 10:00", subject="Français", room="112"),
            ]
        )
        courses = normalize_courses(data)
        self.assertEqual(len(courses), 2)
        self.assertEqual(courses[0].subject, "Mathématiques")
        self.assertEqual(courses[0].room, "204")
        self.assertIn("Mme Martin", courses[0].teacher)
        self.assertEqual(courses[0].start, datetime(2026, 12, 2, 8, 0))
        self.assertEqual(courses[0].color, "#6366f1")

    def test_ignores_non_courses(self):
        data = payload(
            [
                {"id": 9, "matiere": "Mathématiques"},
                course(1, "2026-12-02 08:00", "2026-12-02 09:00"),
            ]
        )
        self.assertEqual(len(normalize_courses(data)), 1)

    def test_cancelled_course(self):
        data = payload(
            [course(1, "2026-12-02 08:00", "2026-12-02 09:00", cancelled=True)]
        )
        self.assertTrue(normalize_courses(data)[0].cancelled)

    def test_real_ecoledirecte_shape(self):
        data = [
            {
                "id": 46234,
                "text": "NUMERIQUE SC.INFORM.",
                "matiere": "NUMERIQUE SC.INFORM.",
                "start_date": "2026-12-02 08:00",
                "end_date": "2026-12-02 08:55",
                "color": "#91b2bc",
                "prof": "Mme Martin",
                "salle": "SALLE 11 INFO",
                "typeCours": "COURS",
                "isAnnule": False,
            },
            {
                "id": 78905,
                "text": "ANGLAIS LV1",
                "matiere": "ANGLAIS LV1",
                "start_date": "2026-12-02 10:00",
                "end_date": "2026-12-02 10:55",
                "color": "#ff66cc",
                "prof": "M. Smith",
                "salle": "SALLE 44",
                "isAnnule": True,
            },
        ]
        courses = normalize_courses(data)
        self.assertEqual(len(courses), 2)
        self.assertEqual(courses[0].subject, "NUMERIQUE SC.INFORM.")
        self.assertEqual(courses[0].teacher, "Mme Martin")
        self.assertEqual(courses[0].color, "#91b2bc")
        self.assertFalse(courses[0].cancelled)
        self.assertTrue(courses[1].cancelled)


class WakeTests(unittest.TestCase):
    def test_alarm_before_first_course(self):
        data = payload([course(1, "2026-12-02 08:00", "2026-12-02 09:00")])
        courses = normalize_courses(data)
        plan = compute_plan(courses, SETTINGS, now=datetime(2026, 12, 1, 20, 0))
        alarm = plan["next_alarm"]
        self.assertIsNotNone(alarm)
        self.assertEqual(alarm["alarm_at"], "2026-12-02T07:10:00")
        self.assertEqual(alarm["departure_at"], "2026-12-02T07:40:00")
        self.assertEqual(alarm["course_start"], "2026-12-02T08:00:00")
        self.assertFalse(alarm["late"])

    def test_cancelled_first_course_is_skipped(self):
        data = payload(
            [
                course(1, "2026-12-02 08:00", "2026-12-02 09:00", cancelled=True),
                course(2, "2026-12-02 10:00", "2026-12-02 11:00", subject="Français"),
            ]
        )
        plan = compute_plan(normalize_courses(data), SETTINGS, now=datetime(2026, 12, 1, 20, 0))
        self.assertEqual(plan["next_alarm"]["alarm_at"], "2026-12-02T09:10:00")

    def test_late_alarm_is_flagged(self):
        data = payload([course(1, "2026-12-02 08:00", "2026-12-02 09:00")])
        plan = compute_plan(normalize_courses(data), SETTINGS, now=datetime(2026, 12, 2, 7, 30))
        alarm = plan["next_alarm"]
        self.assertTrue(alarm["late"])
        self.assertEqual(alarm["alarm_at"], "2026-12-02T07:10:00")

    def test_after_course_start_moves_to_next_day(self):
        data = payload(
            [course(1, "2026-12-02 08:00", "2026-12-02 09:00")],
            day="2026-12-02",
        ) + payload(
            [course(2, "2026-12-03 09:00", "2026-12-03 10:00")],
            day="2026-12-03",
        )
        plan = compute_plan(normalize_courses(data), SETTINGS, now=datetime(2026, 12, 2, 8, 30))
        self.assertEqual(plan["next_alarm"]["alarm_at"], "2026-12-03T08:10:00")

    def test_disabled_day_is_skipped(self):
        data = payload([course(1, "2026-12-06 09:00", "2026-12-06 10:00")], day="2026-12-06")
        plan = compute_plan(normalize_courses(data), SETTINGS, now=datetime(2026, 12, 1, 20, 0))
        self.assertIsNone(plan["next_alarm"])

    def test_custom_mode(self):
        settings = dict(SETTINGS, mode="custom", custom_time="06:45")
        plan = compute_plan([], settings, now=datetime(2026, 12, 1, 20, 0))
        self.assertEqual(plan["next_alarm"]["alarm_at"], "2026-12-02T06:45:00")

    def test_no_courses(self):
        plan = compute_plan([], SETTINGS, now=datetime(2026, 12, 1, 20, 0))
        self.assertIsNone(plan["next_alarm"])
        self.assertIn("Aucun cours", plan["reason"])

    def test_days_include_all_courses(self):
        data = payload(
            [
                course(1, "2026-12-02 08:00", "2026-12-02 09:00"),
                course(2, "2026-12-02 10:00", "2026-12-02 11:00", cancelled=True),
            ]
        )
        plan = compute_plan(normalize_courses(data), SETTINGS, now=datetime(2026, 12, 1, 20, 0))
        day = next(entry for entry in plan["days"] if entry["date"] == "2026-12-02")
        self.assertEqual(len(day["courses"]), 2)


class DiffTests(unittest.TestCase):
    def test_detects_moves_and_cancellations(self):
        before = [
            {
                "id": "1",
                "subject": "Maths",
                "start": "2026-12-02T08:00:00",
                "end": "2026-12-02T09:00:00",
                "room": "204",
                "cancelled": False,
            }
        ]
        after = [
            {
                "id": "1",
                "subject": "Maths",
                "start": "2026-12-02T08:30:00",
                "end": "2026-12-02T09:30:00",
                "room": "204",
                "cancelled": True,
            }
        ]
        messages = diff_courses(before, after)
        joined = " | ".join(messages)
        self.assertIn("déplacé", joined)
        self.assertIn("annulé", joined)

    def test_detects_room_change(self):
        before = [{"id": "1", "subject": "SVT", "start": "2026-12-02T08:00:00",
                   "end": "2026-12-02T09:00:00", "room": "Labo 1", "cancelled": False}]
        after = [{"id": "1", "subject": "SVT", "start": "2026-12-02T08:00:00",
                  "end": "2026-12-02T09:00:00", "room": "Labo 2", "cancelled": False}]
        self.assertTrue(any("salle" in message for message in diff_courses(before, after)))


if __name__ == "__main__":
    unittest.main()
