"""SQLite storage for per-guild and per-user settings."""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, TypeVar


@dataclass
class GuildSettings:
    enabled: bool = True
    #: read messages written in a voice channel's built-in text chat, in that voice channel
    read_voice_chats: bool = True
    #: additional text channels whose messages are read
    text_channel_ids: list[int] = field(default_factory=list)
    #: voice channel used for messages from ``text_channel_ids`` and for ``stay_connected``
    voice_channel_id: int | None = None
    #: when no voice channel is configured, speak in the author's current voice channel
    follow_author: bool = True
    #: join ``voice_channel_id`` on startup and never leave
    stay_connected: bool = False
    #: only read messages of people who are in the target voice channel
    require_in_voice: bool = False
    read_bots: bool = False
    idle_timeout: int = 300
    #: play a notification sound before every message
    sound_enabled: bool = True
    #: include the bundled sounds in the pool next to the uploaded ones
    builtin_sounds: bool = True
    tts_volume: int = 100  # percent
    sound_volume: int = 60  # percent
    template: str = "{user}: {message}"
    #: characters to read per message; 0 = unlimited
    max_length: int = 300
    #: default language for users who did not choose one (None = host default)
    language: str | None = None
    default_voice: str | None = None
    default_speed: float = 1.0
    ignore_prefixes: list[str] = field(default_factory=lambda: ["!", "//", "$"])
    allowed_role_id: int | None = None


@dataclass
class UserSettings:
    voice: str | None = None
    #: None = guild default speed
    speed: float | None = None
    #: None = guild/host default language
    language: str | None = None
    #: false = never read this user's messages
    enabled: bool = True
    #: name to read instead of the display name
    nickname: str | None = None
    #: chosen notification sound per guild id: sound name, "none", or missing = random
    sounds: dict[str, str] = field(default_factory=dict)


@dataclass
class Sound:
    guild_id: int
    name: str
    path: str


T = TypeVar("T", GuildSettings, UserSettings)


def _load(cls: type[T], raw: str | None) -> T:
    if not raw:
        return cls()
    data: dict[str, Any] = json.loads(raw)
    known = {f.name for f in fields(cls)}
    return cls(**{k: v for k, v in data.items() if k in known})


class Database:
    def __init__(self, path: Path | str) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock, self._conn:
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS guild_settings (guild_id INTEGER PRIMARY KEY, data TEXT NOT NULL)"
            )
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS user_settings (user_id INTEGER PRIMARY KEY, data TEXT NOT NULL)"
            )
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS sounds (guild_id INTEGER NOT NULL, name TEXT NOT NULL, "
                "path TEXT NOT NULL, PRIMARY KEY (guild_id, name))"
            )
        self._guild_cache: dict[int, GuildSettings] = {}
        self._user_cache: dict[int, UserSettings] = {}

    def _get(self, table: str, key_col: str, key: int) -> str | None:
        with self._lock:
            row = self._conn.execute(
                f"SELECT data FROM {table} WHERE {key_col} = ?", (key,)
            ).fetchone()
        return row[0] if row else None

    def _put(self, table: str, key_col: str, key: int, value: Any) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                f"INSERT INTO {table} ({key_col}, data) VALUES (?, ?) "
                f"ON CONFLICT({key_col}) DO UPDATE SET data = excluded.data",
                (key, json.dumps(asdict(value), ensure_ascii=False)),
            )

    def guild(self, guild_id: int) -> GuildSettings:
        if guild_id not in self._guild_cache:
            self._guild_cache[guild_id] = _load(
                GuildSettings, self._get("guild_settings", "guild_id", guild_id)
            )
        return self._guild_cache[guild_id]

    def save_guild(self, guild_id: int, settings: GuildSettings) -> None:
        self._guild_cache[guild_id] = settings
        self._put("guild_settings", "guild_id", guild_id, settings)

    def user(self, user_id: int) -> UserSettings:
        if user_id not in self._user_cache:
            self._user_cache[user_id] = _load(
                UserSettings, self._get("user_settings", "user_id", user_id)
            )
        return self._user_cache[user_id]

    def save_user(self, user_id: int, settings: UserSettings) -> None:
        self._user_cache[user_id] = settings
        self._put("user_settings", "user_id", user_id, settings)

    # -- notification sounds ---------------------------------------------
    def sounds(self, guild_id: int) -> list[Sound]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT name, path FROM sounds WHERE guild_id = ? ORDER BY name COLLATE NOCASE",
                (guild_id,),
            ).fetchall()
        return [Sound(guild_id, name, path) for name, path in rows]

    def add_sound(self, guild_id: int, name: str, path: str) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO sounds (guild_id, name, path) VALUES (?, ?, ?) "
                "ON CONFLICT(guild_id, name) DO UPDATE SET path = excluded.path",
                (guild_id, name, path),
            )

    def remove_sound(self, guild_id: int, name: str) -> Sound | None:
        found = next((s for s in self.sounds(guild_id) if s.name.lower() == name.lower()), None)
        if found:
            with self._lock, self._conn:
                self._conn.execute(
                    "DELETE FROM sounds WHERE guild_id = ? AND name = ?", (guild_id, found.name)
                )
        return found

    def close(self) -> None:
        self._conn.close()
