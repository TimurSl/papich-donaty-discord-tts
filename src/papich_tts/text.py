"""Turning Discord messages into something pleasant to read aloud."""

from __future__ import annotations

import re

URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
CODEBLOCK_RE = re.compile(r"```.*?```", re.DOTALL)
INLINE_CODE_RE = re.compile(r"`([^`]*)`")
SPOILER_RE = re.compile(r"\|\|.+?\|\|", re.DOTALL)
CUSTOM_EMOJI_RE = re.compile(r"<a?:(\w+):\d+>")
MENTION_LEFTOVER_RE = re.compile(r"<[@#][!&]?\d+>")
TIMESTAMP_RE = re.compile(r"<t:\d+(?::\w)?>")
MARKDOWN_RE = re.compile(r"(\*\*|__|~~|\*)")
HEADER_RE = re.compile(r"^\s{0,3}(#{1,3}|-#|>+)\s+", re.MULTILINE)
REPEAT_RE = re.compile(r"(.)\1{9,}", re.DOTALL)
SPACE_RE = re.compile(r"\s+")
# Emoji & pictographs (rough but dependency free)
EMOJI_RE = re.compile(
    "[\U0001f000-\U0001faff\U00002600-\U000027bf\U0001f1e6-\U0001f1ff"
    "\U0000fe0f\U0000200d\U00002b00-\U00002bff\U00002300-\U000023ff]+"
)

_TRANSLIT = [
    ("shch", "щ"), ("sch", "щ"), ("yo", "ё"), ("zh", "ж"), ("kh", "х"), ("ts", "ц"),
    ("ch", "ч"), ("sh", "ш"), ("yu", "ю"), ("ya", "я"), ("ye", "е"), ("ph", "ф"),
    ("th", "т"), ("ee", "и"), ("oo", "у"),
    ("a", "а"), ("b", "б"), ("c", "к"), ("d", "д"), ("e", "е"), ("f", "ф"), ("g", "г"),
    ("h", "х"), ("i", "и"), ("j", "дж"), ("k", "к"), ("l", "л"), ("m", "м"), ("n", "н"),
    ("o", "о"), ("p", "п"), ("q", "к"), ("r", "р"), ("s", "с"), ("t", "т"), ("u", "у"),
    ("v", "в"), ("w", "в"), ("x", "кс"), ("y", "й"), ("z", "з"),
]
_LATIN_WORD_RE = re.compile(r"[A-Za-z]+")


def _translit_word(word: str) -> str:
    out = []
    low = word.lower()
    i = 0
    while i < len(low):
        for src, dst in _TRANSLIT:
            if low.startswith(src, i):
                out.append(dst)
                i += len(src)
                break
        else:
            out.append(low[i])
            i += 1
    res = "".join(out)
    return res.capitalize() if word[:1].isupper() else res


def transliterate_latin(text: str) -> str:
    """Rough Latin -> Cyrillic so Russian-only models don't skip English words."""
    return _LATIN_WORD_RE.sub(lambda m: _translit_word(m.group(0)), text)


def clean_text(
    text: str,
    *,
    max_length: int = 300,
    link_word: str = "ссылка",
    code_word: str = "код",
    spoiler_word: str = "спойлер",
    keep_emoji: bool = False,
) -> str:
    """Clean an already ``clean_content``-ed message for TTS."""
    text = CODEBLOCK_RE.sub(f" {code_word} ", text)
    text = INLINE_CODE_RE.sub(r"\1", text)
    text = SPOILER_RE.sub(f" {spoiler_word} ", text)
    text = URL_RE.sub(f" {link_word} ", text)
    text = CUSTOM_EMOJI_RE.sub(lambda m: f" {m.group(1)} " if keep_emoji else " ", text)
    text = TIMESTAMP_RE.sub(" ", text)
    text = MENTION_LEFTOVER_RE.sub(" ", text)
    text = HEADER_RE.sub("", text)
    text = MARKDOWN_RE.sub("", text)
    if not keep_emoji:
        text = EMOJI_RE.sub(" ", text)
    text = text.replace("@", "").replace("#", " ").replace("_", " ")
    text = REPEAT_RE.sub(lambda m: m.group(1) * 10, text)
    text = SPACE_RE.sub(" ", text).strip()
    if max_length and len(text) > max_length:
        cut = text.rfind(" ", 0, max_length)
        text = text[: cut if cut > max_length // 2 else max_length].rstrip(" ,.;:") + "…"
    return text


def clean_name(name: str) -> str:
    name = CUSTOM_EMOJI_RE.sub(" ", name)
    name = EMOJI_RE.sub(" ", name)
    name = re.sub(r"[_\-.|]+", " ", name)
    return SPACE_RE.sub(" ", name).strip() or "Аноним"


def render_template(template: str, *, user: str, message: str, channel: str = "", server: str = "") -> str:
    try:
        return template.format(user=user, message=message, channel=channel, server=server)
    except (KeyError, IndexError, ValueError):
        return f"{user}: {message}"


def has_speakable(text: str) -> bool:
    return any(ch.isalnum() for ch in text)
