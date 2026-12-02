"""Multilingual detection and conversational routing for Hindi, Hinglish, and English."""

from __future__ import annotations

import re

from ivy_contracts import LocaleCode, VoiceGender

DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
WORD_RE = re.compile(r"[a-zA-Z]+")

HINGLISH_MARKERS = frozenset(
    {
        "aaj",
        "aap",
        "abhi",
        "acha",
        "achha",
        "aur",
        "batao",
        "bhai",
        "chahiye",
        "dekho",
        "dost",
        "haan",
        "hai",
        "hain",
        "hoon",
        "hum",
        "kaise",
        "kal",
        "kahan",
        "karna",
        "karo",
        "kya",
        "kyun",
        "mein",
        "mera",
        "meri",
        "mere",
        "mujhe",
        "nahi",
        "namaste",
        "please",
        "samjha",
        "samjhao",
        "suno",
        "theek",
        "thik",
        "tum",
        "yaar",
    }
)

# Common English stopwords overlap ignored when counting Hinglish-specific terms.
PURE_HINGLISH_CORE = HINGLISH_MARKERS - {"please"}


def detect_language(text: str, preferred_locale: LocaleCode = LocaleCode.EN_IN) -> LocaleCode:
    """Detect Devanagari Hindi (`hi-IN`), Romanized Hinglish (`hi-Latn`), or English."""
    stripped = text.strip()
    if not stripped:
        return preferred_locale

    if DEVANAGARI_RE.search(stripped):
        return LocaleCode.HI_IN

    words = {w.lower() for w in WORD_RE.findall(stripped)}
    hinglish_hits = len(words & PURE_HINGLISH_CORE)
    if hinglish_hits >= 2 or (hinglish_hits == 1 and len(words) <= 5):
        return LocaleCode.HI_LATN

    if preferred_locale == LocaleCode.EN_US:
        return LocaleCode.EN_US
    return LocaleCode.EN_IN


def resolve_response_locale(
    detected: LocaleCode,
    preferred: LocaleCode,
    *,
    auto_switch: bool = True,
) -> LocaleCode:
    """Determine response locale while honoring user language preference and switching."""
    if not auto_switch:
        return preferred
    return detected


def build_voice_system_prompt(
    response_locale: LocaleCode,
    voice_gender: VoiceGender,
) -> str:
    """Build calm, natural conversational instructions without impersonating any real person."""
    locale_guidance = {
        LocaleCode.HI_IN: (
            "Respond naturally in conversational Hindi (Devanagari) with clear, everyday phrasing."
        ),
        LocaleCode.HI_LATN: (
            "Respond naturally in friendly Hinglish (Hindi-English mix in Roman script) "
            "matching the user's tone."
        ),
        LocaleCode.EN_IN: "Respond clearly in warm, natural Indian English.",
        LocaleCode.EN_US: "Respond clearly in warm, natural English.",
    }[response_locale]

    persona_note = (
        "Adopt a calm, warm, helpful conversational tone (original Ivy assistant persona; "
        "do not imitate any real individual)."
        if voice_gender == VoiceGender.FEMALE
        else "Adopt a calm, steady, helpful conversational tone (original Ivy assistant persona; "
        "do not imitate any real individual)."
    )

    return (
        "You are Ivy, a calm, intelligent personal desktop voice assistant. "
        f"{persona_note} {locale_guidance} "
        "Keep spoken replies concise and easy to listen to unless the user asks for depth."
    )
