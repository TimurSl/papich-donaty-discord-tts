"""Amazon Polly voices — "Бот Максим" (Maxim) and "Татьяна" of donation-alert fame.

Two backends:

* ``aws`` — the real Amazon Polly API via boto3 (needs AWS credentials in the
  usual places: ``AWS_ACCESS_KEY_ID``/``AWS_SECRET_ACCESS_KEY``, profile, ...).
* ``streamelements`` — StreamElements' speech endpoint that proxies Polly
  voices, the one most stream widgets use. No AWS account needed, but the
  endpoint now answers 401 without a token: set ``STREAMELEMENTS_TOKEN`` to the
  JWT from https://streamelements.com/dashboard/account/channels ("Show secrets").
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from xml.sax.saxutils import escape

import aiohttp

from .base import Engine, Voice, split_text

log = logging.getLogger(__name__)

def _v(vid: str, name: str, lang: str, desc: str) -> Voice:
    return Voice("polly", vid, name, desc, (lang,))


VOICES = [
    _v("Maxim", "Максим", "ru", "Бот Максим — классический голос донатов"),
    _v("Tatyana", "Татьяна", "ru", "Женский голос донатов"),
    _v("Brian", "Brian", "en", "Британский донатный Брайан"),
    _v("Amy", "Amy", "en", "British, female"),
    _v("Joey", "Joey", "en", "US, male"),
    _v("Justin", "Justin", "en", "US, child"),
    _v("Ivy", "Ivy", "en", "US, child"),
    _v("Hans", "Hans", "de", "Deutsch, männlich"),
    _v("Marlene", "Marlene", "de", "Deutsch, weiblich"),
    _v("Mathieu", "Mathieu", "fr", "Français, homme"),
    _v("Celine", "Céline", "fr", "Français, femme"),
    _v("Enrique", "Enrique", "es", "Español, hombre"),
    _v("Conchita", "Conchita", "es", "Español, mujer"),
    _v("Giorgio", "Giorgio", "it", "Italiano, uomo"),
    _v("Carla", "Carla", "it", "Italiano, donna"),
    _v("Jacek", "Jacek", "pl", "Polski, męski"),
    _v("Ewa", "Ewa", "pl", "Polski, żeński"),
    _v("Ricardo", "Ricardo", "pt", "Português, homem"),
    _v("Filiz", "Filiz", "tr", "Türkçe, kadın"),
    _v("Takumi", "Takumi", "ja", "日本語"),
    _v("Mizuki", "Mizuki", "ja", "日本語"),
]


def _have_aws_credentials() -> bool:
    try:
        import boto3  # noqa: F401
        import botocore.session
    except ImportError:
        return False
    try:
        return botocore.session.get_session().get_credentials() is not None
    except Exception:  # pragma: no cover - weird local configs
        return False


def normalize_token(token: str | None) -> str | None:
    """Accept the JWT as pasted: with quotes, a ``Bearer`` prefix or ``KEY=`` in front."""
    if not token:
        return None
    token = token.strip()
    if token.upper().startswith("STREAMELEMENTS_TOKEN="):
        token = token.split("=", 1)[1].strip()
    token = token.strip("\"'").strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    return token or None


class PollyEngine(Engine):
    name = "polly"
    title = "Amazon Polly"

    def __init__(self, cfg, downloader) -> None:
        super().__init__(cfg, downloader)
        self._aws_ok = cfg.polly.enabled and cfg.polly.backend in ("auto", "aws") and _have_aws_credentials()
        backend = cfg.polly.backend
        if backend == "auto":
            backend = "aws" if self._aws_ok else "streamelements"
        self.backend = backend
        self._client = None
        self._se_token = normalize_token(cfg.polly.streamelements_token)
        log.info("Polly backend: %s", backend)
        if backend == "streamelements" and not self._se_token:
            log.warning(
                "STREAMELEMENTS_TOKEN is not set: StreamElements answers 401 without it, so "
                "Polly voices (Бот Максим) will fail and the fallback voices will be used. "
                "Set STREAMELEMENTS_TOKEN or AWS credentials."
            )

    @property
    def native_speed(self) -> bool:  # type: ignore[override]
        return self.backend == "aws"

    def check(self) -> str | None:
        if not self.cfg.polly.enabled:
            return "disabled in config"
        if self.backend == "aws" and not self._aws_ok:
            return "boto3 or AWS credentials missing"
        if self.backend not in ("aws", "streamelements"):
            return f"unknown backend {self.backend!r}"
        return None

    def voices(self) -> list[Voice]:
        return VOICES

    async def synthesize(
        self, text: str, voice: Voice, speed: float, lang: str, out_dir: Path
    ) -> Path:
        if self.backend == "aws":
            return await asyncio.to_thread(self._synth_aws, text, voice, speed, out_dir)
        return await self._synth_streamelements(text, voice, out_dir)

    # -- AWS -------------------------------------------------------------
    def _synth_aws(self, text: str, voice: Voice, speed: float, out_dir: Path) -> Path:
        if self._client is None:
            import boto3

            self._client = boto3.client("polly", region_name=self.cfg.polly.region)
        rate = f"{int(round(max(0.2, min(speed, 2.0)) * 100))}%"
        path = self.new_path(out_dir, "mp3")
        with open(path, "wb") as fh:
            # Polly accepts at most 3000 billed characters per request.
            for chunk in split_text(text, 2500):
                ssml = f'<speak><prosody rate="{rate}">{escape(chunk)}</prosody></speak>'
                resp = self._client.synthesize_speech(
                    Text=ssml,
                    TextType="ssml",
                    VoiceId=voice.id,
                    OutputFormat="mp3",
                    Engine="standard",
                )
                fh.write(resp["AudioStream"].read())
        return path

    # -- StreamElements --------------------------------------------------
    async def _synth_streamelements(self, text: str, voice: Voice, out_dir: Path) -> Path:
        headers = {"User-Agent": "papich-tts"}
        if self._se_token:
            headers["Authorization"] = f"Bearer {self._se_token}"
        path = self.new_path(out_dir, "mp3")
        timeout = aiohttp.ClientTimeout(total=30)
        async with aiohttp.ClientSession(timeout=timeout, headers=headers, trust_env=True) as s:
            with open(path, "wb") as fh:
                # The endpoint rejects very long texts; split and concatenate mp3 frames.
                for chunk in split_text(text, 500):
                    params = {"voice": voice.id, "text": chunk}
                    async with s.get(self.cfg.polly.streamelements_url, params=params) as resp:
                        ctype = resp.headers.get("Content-Type", "")
                        if resp.status != 200 or not ctype.startswith("audio"):
                            body = (await resp.text(errors="replace"))[:200]
                            if resp.status in (401, 403):
                                hint = (
                                    "STREAMELEMENTS_TOKEN is rejected"
                                    if self._se_token
                                    else "STREAMELEMENTS_TOKEN is not set"
                                )
                                raise RuntimeError(
                                    f"StreamElements TTS: HTTP {resp.status}, {hint} ({body})"
                                )
                            raise RuntimeError(
                                f"StreamElements TTS failed: HTTP {resp.status} {body}"
                            )
                        fh.write(await resp.read())
        return path
