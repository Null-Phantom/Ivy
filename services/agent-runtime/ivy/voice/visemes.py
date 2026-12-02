"""Deterministic multilingual (Hindi / Hinglish / English) viseme alignment for avatar lip-sync."""

from __future__ import annotations

from ivy_contracts import VisemeId, VoiceVisemeCue

from ivy.voice.vad import pcm16_rms_dbfs

DIGRAPH_VISEMES: dict[str, VisemeId] = {
    "aa": VisemeId.AA,
    "ae": VisemeId.AA,
    "ai": VisemeId.E,
    "ao": VisemeId.AO,
    "au": VisemeId.AO,
    "aw": VisemeId.AO,
    "bh": VisemeId.MBP,
    "ch": VisemeId.SH,
    "dh": VisemeId.TH,
    "ee": VisemeId.IH,
    "ei": VisemeId.E,
    "gh": VisemeId.KG,
    "jh": VisemeId.SH,
    "kh": VisemeId.KG,
    "ng": VisemeId.KG,
    "oo": VisemeId.UW,
    "ou": VisemeId.OH,
    "ph": VisemeId.FV,
    "sh": VisemeId.SH,
    "th": VisemeId.TH,
}

CHAR_VISEMES: dict[str, VisemeId] = {
    # Roman vowels & consonants (English + Hinglish)
    "a": VisemeId.AA,
    "b": VisemeId.MBP,
    "c": VisemeId.S,
    "d": VisemeId.TH,
    "e": VisemeId.E,
    "f": VisemeId.FV,
    "g": VisemeId.KG,
    "h": VisemeId.AA,
    "i": VisemeId.IH,
    "j": VisemeId.SH,
    "k": VisemeId.KG,
    "l": VisemeId.TH,
    "m": VisemeId.MBP,
    "n": VisemeId.TH,
    "o": VisemeId.OH,
    "p": VisemeId.MBP,
    "q": VisemeId.KG,
    "r": VisemeId.E,
    "s": VisemeId.S,
    "t": VisemeId.TH,
    "u": VisemeId.UW,
    "v": VisemeId.FV,
    "w": VisemeId.UW,
    "x": VisemeId.S,
    "y": VisemeId.IH,
    "z": VisemeId.S,
    # Devanagari vowels, matras & key consonants (Hindi)
    "अ": VisemeId.AO,
    "आ": VisemeId.AA,
    "ा": VisemeId.AA,
    "इ": VisemeId.IH,
    "ई": VisemeId.IH,
    "ि": VisemeId.IH,
    "ी": VisemeId.IH,
    "उ": VisemeId.UW,
    "ऊ": VisemeId.UW,
    "ु": VisemeId.UW,
    "ू": VisemeId.UW,
    "ए": VisemeId.E,
    "ऐ": VisemeId.E,
    "े": VisemeId.E,
    "ै": VisemeId.E,
    "ओ": VisemeId.OH,
    "औ": VisemeId.OH,
    "ो": VisemeId.OH,
    "ौ": VisemeId.OH,
    "क": VisemeId.KG,
    "ख": VisemeId.KG,
    "ग": VisemeId.KG,
    "घ": VisemeId.KG,
    "च": VisemeId.SH,
    "छ": VisemeId.SH,
    "ज": VisemeId.SH,
    "झ": VisemeId.SH,
    "त": VisemeId.TH,
    "थ": VisemeId.TH,
    "द": VisemeId.TH,
    "ध": VisemeId.TH,
    "न": VisemeId.TH,
    "प": VisemeId.MBP,
    "फ": VisemeId.FV,
    "ब": VisemeId.MBP,
    "भ": VisemeId.MBP,
    "म": VisemeId.MBP,
    "य": VisemeId.IH,
    "र": VisemeId.E,
    "ल": VisemeId.TH,
    "व": VisemeId.FV,
    "श": VisemeId.SH,
    "ष": VisemeId.SH,
    "स": VisemeId.S,
    "ह": VisemeId.AA,
}


def text_to_viseme_sequence(text: str) -> list[VisemeId]:
    """Convert English, Hinglish, or Hindi text into deduplicated articulation visemes."""
    lowered = text.lower().strip()
    if not lowered:
        return [VisemeId.SIL]

    seq: list[VisemeId] = []
    idx = 0
    while idx < len(lowered):
        ch = lowered[idx]
        if ch in {" ", "\n", "\t", ",", ".", "?", "!", "।"}:
            if seq and seq[-1] != VisemeId.SIL:
                seq.append(VisemeId.SIL)
            idx += 1
            continue

        pair = lowered[idx : idx + 2]
        if len(pair) == 2 and pair in DIGRAPH_VISEMES:
            v = DIGRAPH_VISEMES[pair]
            if not seq or seq[-1] != v:
                seq.append(v)
            idx += 2
            continue

        char_v = CHAR_VISEMES.get(ch)
        if char_v is not None and (not seq or seq[-1] != char_v):
            seq.append(char_v)
        idx += 1

    return seq or [VisemeId.SIL]


def pcm16_normalized_rms(pcm16: bytes) -> float:
    """Compute normalized loudness [0.0, 1.0] from real PCM16 audio chunk bytes."""
    if len(pcm16) < 2:
        return 0.0
    dbfs = pcm16_rms_dbfs(pcm16)
    if dbfs <= -50.0:
        return 0.0
    normalized = (dbfs + 50.0) / 44.0
    return round(max(0.0, min(1.0, normalized)), 4)


def build_chunk_viseme_cues(
    visemes: list[VisemeId],
    start_index: int,
    duration_ms: float,
    rms_level: float,
) -> tuple[list[VoiceVisemeCue], int]:
    """Slice timed viseme cues for one synthesized audio chunk driven by actual RMS energy."""
    if duration_ms <= 10.0 or rms_level <= 0.02 or not visemes:
        return [
            VoiceVisemeCue(
                offset_ms=0.0,
                duration_ms=max(10.0, round(duration_ms, 2)),
                viseme=VisemeId.SIL,
                intensity=0.0,
            )
        ], start_index

    slot_count = max(1, min(6, round(duration_ms / 85.0)))
    step_ms = duration_ms / slot_count
    cues: list[VoiceVisemeCue] = []
    cursor = start_index
    for i in range(slot_count):
        v = visemes[cursor % len(visemes)]
        cursor += 1
        intensity = 0.0 if v == VisemeId.SIL else round(max(0.15, min(1.0, rms_level)), 3)
        cues.append(
            VoiceVisemeCue(
                offset_ms=round(i * step_ms, 2),
                duration_ms=max(10.0, round(step_ms, 2)),
                viseme=v,
                intensity=intensity,
            )
        )
    return cues, cursor
