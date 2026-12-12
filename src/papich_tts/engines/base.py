from __future__ import annotations

import abc
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..config import Config
    from ..downloader import Downloader


class EngineUnavailable(RuntimeError):
    pass


#: Languages offered in the UI (code -> name). Discord selects hold at most 25.
LANGUAGES: dict[str, str] = {
    "ru": "Русский",
    "uk": "Українська",
    "be": "Беларуская",
    "kk": "Қазақша",
    "en": "English",
    "de": "Deutsch",
    "fr": "Français",
    "es": "Español",
    "it": "Italiano",
    "pt": "Português",
    "pl": "Polski",
    "cs": "Čeština",
    "tr": "Türkçe",
    "uz": "Oʻzbekcha",
    "ka": "ქართული",
    "hy": "Հայերեն",
    "az": "Azərbaycanca",
    "lv": "Latviešu",
    "lt": "Lietuvių",
    "et": "Eesti",
    "fi": "Suomi",
    "ja": "日本語",
    "ko": "한국어",
    "zh": "中文",
    "ar": "العربية",
}


def lang_of(locale: str) -> str:
    """``ru-RU`` / ``ru_RU`` -> ``ru``"""
    return locale.replace("_", "-").split("-", 1)[0].lower()


@dataclass(frozen=True)
class Voice:
    engine: str
    id: str
    name: str
    description: str = ""
    #: base language codes ("ru", "en", ...) this voice speaks; ``None`` = any language
    languages: tuple[str, ...] | None = None

    @property
    def key(self) -> str:
        return f"{self.engine}:{self.id}"

    def supports(self, lang: str | None) -> bool:
        return lang is None or self.languages is None or lang in self.languages


@dataclass
class SynthResult:
    path: Path
    voice: Voice
    # Speed that still has to be applied at playback time (ffmpeg atempo);
    # 1.0 when the engine handled the speed natively.
    playback_speed: float = 1.0
    #: voices tried before ``voice`` that failed ("engine:id: error"); empty when the
    #: first choice worked, so non-empty means a fallback voice is speaking.
    failed: tuple[str, ...] = ()


class Engine(abc.ABC):
    name: str = ""
    title: str = ""
    #: whether ``synthesize`` applies ``speed`` itself
    native_speed: bool = False

    def __init__(self, cfg: "Config", downloader: "Downloader") -> None:
        self.cfg = cfg
        self.downloader = downloader

    # -- availability --------------------------------------------------
    @abc.abstractmethod
    def check(self) -> str | None:
        """Return ``None`` if usable, otherwise a human readable reason."""

    @property
    def available(self) -> bool:
        return self.check() is None

    # -- voices ----------------------------------------------------------
    @abc.abstractmethod
    def voices(self) -> list[Voice]: ...

    def get_voice(self, voice_id: str) -> Voice | None:
        for v in self.voices():
            if v.id.lower() == voice_id.lower():
                return v
        return None

    # -- lifecycle ---------------------------------------------------------
    async def prepare(self) -> None:
        """Download models etc. Called at startup when preloading is on."""

    @abc.abstractmethod
    async def synthesize(
        self, text: str, voice: Voice, speed: float, lang: str, out_dir: Path
    ) -> Path:
        """Write audio for ``text`` (in language ``lang``) into ``out_dir``; return the path."""

    # -- helpers -----------------------------------------------------------
    def languages(self) -> set[str] | None:
        """Languages spoken by this engine, ``None`` if it can speak (almost) anything."""
        langs: set[str] = set()
        for v in self.voices():
            if v.languages is None:
                return None
            langs.update(v.languages)
        return langs

    @staticmethod
    def new_path(out_dir: Path, ext: str) -> Path:
        out_dir.mkdir(parents=True, exist_ok=True)
        return out_dir / f"{uuid.uuid4().hex}.{ext}"


_SENTENCE_RE = re.compile(r"(?<=[.!?…])\s+")


def split_text(text: str, limit: int) -> list[str]:
    """Split text into chunks no longer than ``limit``, preferring sentence borders."""
    text = text.strip()
    if len(text) <= limit:
        return [text] if text else []
    chunks: list[str] = []
    current = ""
    for sentence in _SENTENCE_RE.split(text):
        while len(sentence) > limit:
            cut = sentence.rfind(" ", 0, limit)
            if cut <= 0:
                cut = limit
            piece, sentence = sentence[:cut], sentence[cut:].lstrip()
            if current:
                chunks.append(current)
                current = ""
            chunks.append(piece.strip())
        if not current:
            current = sentence
        elif len(current) + 1 + len(sentence) <= limit:
            current = f"{current} {sentence}"
        else:
            chunks.append(current)
            current = sentence
    if current:
        chunks.append(current)
    return [c for c in chunks if c]
