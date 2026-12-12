"""Engine registry and voice resolution with language-aware fallbacks."""

from __future__ import annotations

import asyncio
import logging

from ..config import Config
from ..downloader import Downloader
from .base import LANGUAGES, Engine, EngineUnavailable, SynthResult, Voice
from .edge import EdgeEngine
from .espeak import EspeakEngine
from .googlecloud import GoogleCloudEngine
from .gtts import GttsEngine
from .piper import PiperEngine
from .polly import PollyEngine
from .silero import SileroEngine
from .yandex import YandexEngine

__all__ = ["TTSManager", "Voice", "SynthResult", "Engine", "EngineUnavailable", "LANGUAGES"]

log = logging.getLogger(__name__)

ENGINE_CLASSES: list[type[Engine]] = [
    PollyEngine,
    SileroEngine,
    PiperEngine,
    EdgeEngine,
    YandexEngine,
    GoogleCloudEngine,
    GttsEngine,
    EspeakEngine,
]


class TTSManager:
    def __init__(self, cfg: Config, downloader: Downloader | None = None) -> None:
        self.cfg = cfg
        self.downloader = downloader or Downloader()
        self.engines: dict[str, Engine] = {}
        for cls in ENGINE_CLASSES:
            engine = cls(cfg, self.downloader)
            self.engines[engine.name] = engine
            reason = engine.check()
            if reason:
                log.info("TTS engine %-7s unavailable: %s", engine.name, reason)
            else:
                log.info("TTS engine %-7s ready (%d voices)", engine.name, len(engine.voices()))

    # -- voices ---------------------------------------------------------
    def available_engines(self) -> list[Engine]:
        return [e for e in self.engines.values() if e.available]

    def voices(self, lang: str | None = None) -> list[Voice]:
        return [v for e in self.available_engines() for v in e.voices() if v.supports(lang)]

    def languages(self) -> dict[str, str]:
        """Languages that at least one available voice can speak."""
        langs: set[str] = set()
        for engine in self.available_engines():
            spoken = engine.languages()
            if spoken is None:
                return dict(LANGUAGES)
            langs |= spoken
        return {k: v for k, v in LANGUAGES.items() if k in langs}

    def find_voice(self, key: str | None) -> Voice | None:
        """Resolve ``engine:voice`` (or a bare voice id / display name)."""
        if not key:
            return None
        if ":" in key:
            engine_name, voice_id = key.split(":", 1)
            engine = self.engines.get(engine_name.lower())
            if engine is None or not engine.available:
                return None
            return engine.get_voice(voice_id)
        low = key.lower()
        for v in self.voices():
            if v.id.lower() == low or v.name.lower() == low:
                return v
        return None

    def describe(self, voice: Voice) -> str:
        return f"{voice.name} ({self.engines[voice.engine].title})"

    def default_voice(self, lang: str) -> Voice | None:
        cands = self.candidates([], lang)
        return cands[0] if cands else None

    def candidates(self, preferred: list[str | None], lang: str) -> list[Voice]:
        """Voices to try in order; only ones that speak ``lang``."""
        keys = [
            *preferred,
            self.cfg.default_voices.get(lang),
            self.cfg.default_voice,
            *self.cfg.fallback_voices,
        ]
        seen: set[str] = set()
        out: list[Voice] = []

        def add(v: Voice | None) -> bool:
            if v and v.key not in seen and v.supports(lang):
                seen.add(v.key)
                out.append(v)
                return True
            return False

        for key in keys:
            add(self.find_voice(key))
        # Last resort: language-specific voices first, then "speaks anything" engines.
        everything = self.voices(lang)
        for multilingual in (False, True):
            for v in everything:
                if (v.languages is None) == multilingual and add(v):
                    break
        return out

    # -- lifecycle --------------------------------------------------------
    async def prepare(self) -> None:
        """Download/load models of every available engine (best effort)."""

        async def one(engine: Engine) -> None:
            try:
                await engine.prepare()
            except Exception:
                log.exception("Failed to prepare TTS engine %s", engine.name)

        await asyncio.gather(*(one(e) for e in self.available_engines()))

    async def synthesize(
        self,
        text: str,
        preferred: list[str | None],
        speed: float = 1.0,
        lang: str | None = None,
    ) -> SynthResult:
        """Synthesize with the first preferred voice that works, falling back on errors."""
        lang = lang or self.cfg.default_language
        errors: list[str] = []
        # Long texts (there is no hard length limit) need more time.
        timeout = 60 + len(text) / 10
        for voice in self.candidates(preferred, lang):
            engine = self.engines[voice.engine]
            try:
                path = await asyncio.wait_for(
                    engine.synthesize(text, voice, speed, lang, self.cfg.cache_dir),
                    timeout=timeout,
                )
            except Exception as exc:  # noqa: BLE001 - fall through to the next voice
                log.warning("TTS %s failed: %r", voice.key, exc)
                errors.append(f"{voice.key}: {exc!r}")
                continue
            if errors:
                log.warning("TTS fell back to %s after: %s", voice.key, "; ".join(errors))
            return SynthResult(
                path, voice, 1.0 if engine.native_speed else speed, tuple(errors)
            )
        raise EngineUnavailable("all TTS voices failed: " + ("; ".join(errors) or "no voices"))
