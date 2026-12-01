"""Persistance locale : réglages, identifiants et dernier emploi du temps connu."""

from __future__ import annotations

import json
import os
import tempfile
import threading
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("REVEIL_DATA", BASE_DIR / "data"))
CONFIG_PATH = DATA_DIR / "config.json"
CACHE_PATH = DATA_DIR / "cache.json"
MUSIC_DIR = DATA_DIR / "music"

SECRET_KEYS = ("password", "token")
HIDDEN_KEYS = ("password", "token", "fa")

DEFAULTS: dict = {
    "provider": "demo",
    "prep_minutes": 30,
    "travel_minutes": 15,
    "margin_minutes": 5,
    "mode": "first",
    "custom_time": "07:00",
    "snooze_minutes": 5,
    "music": "harpe",
    "volume": 0.7,
    "refresh_seconds": 60,
    "enabled_days": [0, 1, 2, 3, 4],
    "wake_lock": True,
    "notifications": False,
    "identifiant": "",
    "password": "",
    "token": "",
    "account_id": None,
    "account_name": "",
    "account_class": "",
    "fa": [],
}


def _atomic_write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


class Store:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.settings: dict = dict(DEFAULTS)
        self.cache: dict = {}
        self._load()

    # -- fichiers ----------------------------------------------------------

    def _load(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        MUSIC_DIR.mkdir(parents=True, exist_ok=True)
        if CONFIG_PATH.exists():
            try:
                saved = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
                if isinstance(saved, dict):
                    self.settings.update(
                        {k: v for k, v in saved.items() if k in DEFAULTS}
                    )
            except (OSError, json.JSONDecodeError):
                pass
        if CACHE_PATH.exists():
            try:
                cache = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
                if isinstance(cache, dict):
                    self.cache = cache
            except (OSError, json.JSONDecodeError):
                pass

    def save_settings(self) -> None:
        with self.lock:
            _atomic_write(CONFIG_PATH, self.settings)

    def save_cache(self) -> None:
        with self.lock:
            _atomic_write(CACHE_PATH, self.cache)

    # -- accès -------------------------------------------------------------

    def get(self, key: str, default=None):
        with self.lock:
            return self.settings.get(key, default)

    def public_settings(self) -> dict:
        with self.lock:
            data = {k: v for k, v in self.settings.items() if k not in HIDDEN_KEYS}
            data["has_password"] = bool(self.settings.get("password"))
            data["has_token"] = bool(self.settings.get("token"))
            return data

    def update(self, changes: dict) -> dict:
        """Applique une mise à jour partielle en validant les valeurs."""
        cleaned: dict = {}
        validators = {
            "prep_minutes": (0, 240),
            "travel_minutes": (0, 240),
            "margin_minutes": (0, 120),
            "snooze_minutes": (1, 60),
            "refresh_seconds": (15, 3600),
            "volume": (0.0, 1.0),
        }
        with self.lock:
            for key, value in changes.items():
                if key not in DEFAULTS or key in SECRET_KEYS:
                    continue
                if key in validators:
                    low, high = validators[key]
                    try:
                        number = float(value)
                    except (TypeError, ValueError):
                        continue
                    if key == "volume":
                        cleaned[key] = round(min(high, max(low, number)), 2)
                    else:
                        cleaned[key] = int(min(high, max(low, number)))
                elif key == "enabled_days":
                    if isinstance(value, list):
                        days = set()
                        for item in value:
                            try:
                                number = int(item)
                            except (TypeError, ValueError):
                                continue
                            if 0 <= number <= 6:
                                days.add(number)
                        cleaned[key] = sorted(days)
                elif key == "mode":
                    if value in ("first", "custom"):
                        cleaned[key] = value
                elif key == "provider":
                    if value in ("demo", "ecoledirecte"):
                        cleaned[key] = value
                elif key == "custom_time":
                    cleaned[key] = str(value)[:5]
                elif key == "fa":
                    entries = []
                    if isinstance(value, list):
                        for item in value:
                            if (
                                isinstance(item, dict)
                                and item.get("cn")
                                and item.get("cv")
                            ):
                                entries.append(
                                    {
                                        "cn": str(item["cn"]),
                                        "cv": str(item["cv"]),
                                        "uniq": "false",
                                    }
                                )
                    cleaned[key] = entries[:5]
                elif key in ("music", "identifiant", "account_name", "account_class"):
                    cleaned[key] = str(value)[:120]
                elif key in ("wake_lock", "notifications"):
                    cleaned[key] = bool(value)
                else:
                    cleaned[key] = value
            self.settings.update(cleaned)
        return cleaned

    def set_secrets(self, password: str | None = None, token: str | None = None) -> None:
        with self.lock:
            if password is not None:
                self.settings["password"] = password
            if token is not None:
                self.settings["token"] = token

    def last_cache_age(self) -> float | None:
        saved = self.cache.get("saved_at")
        if not saved:
            return None
        try:
            return (datetime.now() - datetime.fromisoformat(saved)).total_seconds()
        except ValueError:
            return None
