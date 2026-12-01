"""Emploi du temps : modèle, normalisation des données EcoleDirecte, calcul du réveil."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

# --- Dates -----------------------------------------------------------------

DATE_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M",
    "%d/%m/%Y %H:%M:%S",
    "%d/%m/%Y %H:%M",
    "%d-%m-%Y %H:%M",
    "%Y-%m-%d",
    "%d/%m/%Y",
)


def parse_datetime(value, day_hint: date | None = None) -> datetime | None:
    """Convertit les nombreux formats rencontrés dans l'API en datetime naive locale."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None) if value.tzinfo else value
    if isinstance(value, date):
        return datetime.combine(value, time(0, 0))
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value)
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    if not text:
        return None
    # Retire un éventuel suffixe de fuseau ("2026-12-01T08:30:00+01:00")
    text = re.sub(r"(Z|[+-]\d{2}:?\d{2})$", "", text).strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            pass
    # "08:30" ou "8h30" avec une date connue
    match = re.fullmatch(r"(\d{1,2})[:hH](\d{2})", text)
    if match and day_hint:
        return datetime.combine(
            day_hint, time(int(match.group(1)), int(match.group(2)))
        )
    if day_hint:
        for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
            try:
                d = datetime.strptime(text, fmt).date()
                return datetime.combine(d, time(0, 0))
            except ValueError:
                pass
    return None


def iso(dt: datetime | None) -> str | None:
    return dt.replace(microsecond=0).isoformat() if dt else None


# --- Modèle ----------------------------------------------------------------


@dataclass
class Course:
    id: str
    subject: str
    start: datetime
    end: datetime
    room: str = ""
    teacher: str = ""
    cancelled: bool = False
    color: str = ""
    group: str = ""
    raw: dict = field(default_factory=dict, repr=False)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "subject": self.subject,
            "start": iso(self.start),
            "end": iso(self.end),
            "room": self.room,
            "teacher": self.teacher,
            "cancelled": self.cancelled,
            "color": self.color,
            "group": self.group,
        }


def _first(node: dict, keys: tuple[str, ...]):
    for key in keys:
        if key in node and node[key] not in (None, ""):
            return node[key]
    return None


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, dict):
        return _text(
            _first(value, ("libelle", "nom", "reponse", "label", "name", "salle"))
        )
    if isinstance(value, list):
        parts = [_text(v) for v in value]
        return " / ".join(p for p in parts if p)
    return ""


START_KEYS = (
    "startDate",
    "start_date",
    "dateDebut",
    "heureDebut",
    "debut",
    "start",
    "startTime",
    "dtstart",
)
END_KEYS = (
    "endDate",
    "end_date",
    "dateFin",
    "heureFin",
    "fin",
    "end",
    "endTime",
    "dtend",
)
CANCEL_KEYS = ("annule", "isAnnule", "annulation", "dispense", "isCancelled", "cancelled")


def _course_from(node: dict, day_hint: date | None) -> Course | None:
    start_raw = _first(node, START_KEYS)
    end_raw = _first(node, END_KEYS)
    if not start_raw or not end_raw:
        return None
    start = parse_datetime(start_raw, day_hint)
    end = parse_datetime(end_raw, day_hint)
    if not start or not end or end <= start:
        return None
    if end - start > timedelta(hours=14):
        return None

    subject = _text(
        _first(
            node,
            (
                "matiere",
                "matiereLibelle",
                "libelle",
                "discipline",
                "subject",
                "cours",
                "text",
                "nom",
            ),
        )
    )
    # Un dictionnaire date/heure sans matière est probablement un conteneur.
    if not subject:
        return None
    if subject.lower() in ("emploi du temps", "journee", "journée"):
        return None

    room = _text(_first(node, ("salle", "salleLibelle", "lieu", "room", "local")))
    teacher = _text(
        _first(
            node,
            (
                "professeurs",
                "professeur",
                "prof",
                "teacher",
                "enseignant",
                "intervenants",
            ),
        )
    )
    color = _text(_first(node, ("couleur", "color")))
    if not color and isinstance(node.get("matiere"), dict):
        color = _text(node["matiere"].get("couleur"))

    cancelled = False
    for key in CANCEL_KEYS:
        value = node.get(key)
        if isinstance(value, bool) and value:
            cancelled = True
        elif isinstance(value, str) and value.strip() and value.strip().lower() not in (
            "false",
            "0",
            "non",
        ):
            cancelled = True
    status = _text(_first(node, ("statut", "status"))).lower()
    if "annul" in status or "supprim" in status:
        cancelled = True
    dispense = node.get("dispense")
    if dispense in (1, True, "1"):
        cancelled = True

    raw_id = _first(node, ("id", "idCours", "courseId"))
    if raw_id in (None, ""):
        raw_id = hashlib.sha1(
            f"{start.isoformat()}|{subject}|{room}".encode("utf-8")
        ).hexdigest()[:12]
    group = _text(_first(node, ("groupe", "group", "classe")))

    return Course(
        id=str(raw_id),
        subject=subject,
        start=start,
        end=end,
        room=room,
        teacher=teacher,
        cancelled=cancelled,
        color=color,
        group=group,
        raw=node,
    )


def normalize_courses(payload) -> list[Course]:
    """Extrait les cours d'une réponse EcoleDirecte quelle que soit sa forme."""
    found: dict[str, Course] = {}

    def walk(node, day_hint: date | None = None, depth: int = 0):
        if depth > 8:
            return
        if isinstance(node, list):
            for item in node:
                walk(item, day_hint, depth + 1)
            return
        if not isinstance(node, dict):
            return
        parsed_hint = parse_datetime(node.get("date")) if node.get("date") else None
        hint = parsed_hint.date() if parsed_hint else day_hint
        course = _course_from(node, hint)
        if course is not None:
            key = course.id or f"{course.start}|{course.subject}"
            existing = found.get(key)
            if existing is None or len(course.raw) > len(existing.raw):
                found[key] = course
            return
        for value in node.values():
            if isinstance(value, (dict, list)):
                walk(value, hint, depth + 1)

    walk(payload)

    courses = sorted(found.values(), key=lambda c: c.start)
    # Doublons stricts (même créneau, même matière) : on garde le plus détaillé.
    deduped: list[Course] = []
    for course in courses:
        if deduped:
            prev = deduped[-1]
            if (
                prev.start == course.start
                and prev.end == course.end
                and prev.subject == course.subject
                and prev.room == course.room
            ):
                continue
        deduped.append(course)
    return deduped


# --- Réveil ----------------------------------------------------------------


def _parse_hhmm(value: str, fallback: time = time(7, 0)) -> time:
    match = re.fullmatch(r"(\d{1,2})[:hH](\d{2})", str(value or "").strip())
    if not match:
        return fallback
    hour, minute = int(match.group(1)), int(match.group(2))
    if 0 <= hour < 24 and 0 <= minute < 60:
        return time(hour, minute)
    return fallback


def compute_plan(courses: list[Course], settings: dict, now: datetime | None = None) -> dict:
    """Calcule le prochain réveil et le planning des jours à venir."""
    now = now or datetime.now()
    prep = max(0, int(settings.get("prep_minutes", 30)))
    travel = max(0, int(settings.get("travel_minutes", 15)))
    margin = max(0, int(settings.get("margin_minutes", 5)))
    mode = settings.get("mode", "first")
    enabled = set(int(d) for d in settings.get("enabled_days", [0, 1, 2, 3, 4]))
    custom_at = _parse_hhmm(settings.get("custom_time", "07:00"))

    days: list[dict] = []
    next_alarm: dict | None = None

    for offset in range(0, 15):
        day = (now + timedelta(days=offset)).date()
        all_today = sorted(
            [c for c in courses if c.start.date() == day], key=lambda c: c.start
        )
        day_courses = [
            c for c in all_today if not c.cancelled and c.end > now
        ]
        entry = {
            "date": day.isoformat(),
            "enabled": day.weekday() in enabled,
            "courses": [c.to_dict() for c in all_today],
            "alarm_at": None,
            "departure_at": None,
            "course_start": None,
            "late": False,
        }
        if day.weekday() not in enabled:
            days.append(entry)
            continue

        if mode == "custom":
            candidate = datetime.combine(day, custom_at)
            if candidate <= now:
                days.append(entry)
                continue
            entry.update(
                alarm_at=iso(candidate),
                departure_at=None,
                course_start=None,
            )
        else:
            if not day_courses:
                days.append(entry)
                continue
            first = day_courses[0]
            candidate = first.start - timedelta(minutes=prep + travel + margin)
            entry["departure_at"] = iso(
                first.start - timedelta(minutes=travel + margin)
            )
            entry["course_start"] = iso(first.start)
            entry["late"] = candidate <= now < first.start
            if candidate <= now and now >= first.start:
                days.append(entry)
                continue
            entry["alarm_at"] = iso(candidate)

        days.append(entry)
        if next_alarm is None:
            first = day_courses[0] if (day_courses and mode != "custom") else None
            next_alarm = {
                "alarm_at": entry["alarm_at"],
                "departure_at": entry["departure_at"],
                "course_start": entry["course_start"],
                "late": entry["late"],
                "mode": mode,
                "prep_minutes": prep,
                "travel_minutes": travel,
                "margin_minutes": margin,
                "first_course": first.to_dict() if first else None,
                "day": day.isoformat(),
            }

    if next_alarm is None:
        reason = "Aucun cours à venir sur les 15 prochains jours."
    elif next_alarm["first_course"] is None:
        reason = f"Réveil à heure fixe ({settings.get('custom_time', '07:00')})."
    else:
        reason = (
            f"{next_alarm['first_course']['subject']} à "
            f"{datetime.fromisoformat(next_alarm['course_start']).strftime('%H:%M')}"
        )

    return {"next_alarm": next_alarm, "days": days, "reason": reason}


def diff_courses(old: list[dict], new: list[dict]) -> list[str]:
    """Compare deux listes de cours sérialisés et décrit les changements."""
    old_map = {c["id"]: c for c in old}
    new_map = {c["id"]: c for c in new}
    messages: list[str] = []

    def describe(c: dict) -> str:
        start = datetime.fromisoformat(c["start"])
        when = start.strftime("%d/%m à %H:%M")
        return f"{c['subject']} ({when})"

    for cid, course in old_map.items():
        if cid not in new_map:
            messages.append(f"Cours supprimé : {describe(course)}")
    for cid, course in new_map.items():
        if cid not in old_map:
            messages.append(f"Nouveau cours : {describe(course)}")
            continue
        before = old_map[cid]
        if before["start"] != course["start"]:
            h1 = datetime.fromisoformat(before["start"]).strftime("%H:%M")
            h2 = datetime.fromisoformat(course["start"]).strftime("%H:%M")
            messages.append(f"Cours déplacé : {course['subject']} {h1} → {h2}")
        if before["end"] != course["end"]:
            h1 = datetime.fromisoformat(before["end"]).strftime("%H:%M")
            h2 = datetime.fromisoformat(course["end"]).strftime("%H:%M")
            messages.append(f"Horaire modifié : {course['subject']} fin {h1} → {h2}")
        if (before.get("room") or "") != (course.get("room") or ""):
            messages.append(
                f"Changement de salle : {course['subject']} "
                f"{before.get('room') or '?'} → {course.get('room') or '?'}"
            )
        if not before.get("cancelled") and course.get("cancelled"):
            messages.append(f"Cours annulé : {describe(course)}")
        if before.get("cancelled") and not course.get("cancelled"):
            messages.append(f"Cours rétabli : {describe(course)}")
    return messages
