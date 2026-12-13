"""Compare ASR output with the original script. Differences require listening."""

from array import array
import re
import unicodedata

import cn2an


def _number(match: re.Match) -> str:
    raw = match["value"]
    digits = raw.replace(",", "")
    year = len(digits) == 4 and match.string[match.end():].startswith("年")
    direct = year or (len(digits) > 1 and digits.startswith("0") and "." not in digits)
    if len(digits) > 16:
        return match[0]
    try:
        spoken = cn2an.an2cn(digits, "direct" if direct else "low")
    except ValueError:
        return match[0]
    return ("百分之" if match["percent"] else "") + spoken


def normalize_text(text: str) -> str:
    """Compare spoken forms, preserving meaningful repetition and lexical differences."""
    text = unicodedata.normalize("NFKC", text).casefold()
    text = re.sub(r"(?<![0-9])[-−](?=[0-9])", "负", text)
    text = re.sub(r"(?P<value>(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?)(?P<percent>%?)",
                  _number, text)
    return "".join(c for c in text if not c.isspace() and
                   (c in "%#@" or unicodedata.category(c)[0] not in "PC"))


def _align(ref, hyp):
    # Each cell stores the minimum edit count. Traceback prefers an exact
    # match, then substitution, deletion, insertion. Coordinates are zero-based.
    rows = [array("H", range(len(hyp) + 1))]
    for i, char in enumerate(ref, 1):
        prev, row = rows[-1], array("H", [i])
        for j, other in enumerate(hyp, 1):
            row.append(min(prev[j-1] + (char != other), prev[j] + 1, row[j-1] + 1))
        rows.append(row)
    i, j = len(ref), len(hyp)
    edits = []
    while i or j:
        if i and j and ref[i-1] == hyp[j-1]:
            i, j = i-1, j-1
            continue
        if i and j and rows[i][j] == rows[i-1][j-1] + 1:
            kind, i, j = "substitution", i-1, j-1
        elif i and rows[i][j] == rows[i-1][j] + 1:
            kind, i = "deletion", i-1
        else:
            kind, j = "insertion", j-1
        edits.append((kind, i, j))
    return list(reversed(edits))


def compare_text(expected: str, transcript: str) -> dict:
    ref, hyp = normalize_text(expected), normalize_text(transcript)
    report = {"expected_text": expected, "transcript": transcript, "normalized_expected": ref,
              "normalized_transcript": hyp, "reference_length": len(ref), "cer": None,
              "normalization": "zh-nfkc-spoken-numbers-v1"}
    if not ref:
        return {**report, "status": "missing_text"}
    if max(len(ref), len(hyp)) > 2048:
        return {**report, "status": "text_too_long"}
    edits = _align(ref, hyp)
    counts = {"substitution": 0, "deletion": 0, "insertion": 0}
    spans = []
    for kind, i, j in edits:
        counts[kind] += 1
        last = spans[-1] if spans else None
        if (last is None or last["type"] != kind or last["ref_end"] != i or last["hyp_end"] != j):
            last = {"type": kind, "ref_start": i, "hyp_start": j}
            spans.append(last)
        last["ref_end"] = i + (kind != "insertion")
        last["hyp_end"] = j + (kind != "deletion")
    for span in spans:
        span["expected"] = ref[span["ref_start"]:span["ref_end"]]
        word = hyp[span["hyp_start"]:span["hyp_end"]]
        span["recognized"] = word
        if span["type"] == "insertion":
            span["possible_repeat"] = (hyp[:span["hyp_start"]].endswith(word)
                                       or hyp[span["hyp_end"]:].startswith(word))
    status = "pass" if not edits else ("needs_review" if hyp else "empty_transcript")
    return {**report, "status": status, "cer": len(edits) / len(ref), "counts": counts,
            "edit_distance": len(edits), "differences": spans}


def check_content(expected, waveform, info, recognizer):
    if recognizer is None:
        return {"status": "not_run", "cer": None}
    if not expected or not normalize_text(expected):
        return {"status": "missing_text", "cer": None}
    if not info.has_enough_audio:
        return {"status": "insufficient_audio", "cer": None}
    try:
        transcript = recognizer.transcribe(waveform)
    except (RuntimeError, ValueError, OSError) as exc:
        return {"status": "asr_error", "cer": None, "error": str(exc)}
    return {**compare_text(expected, transcript), "model": recognizer.metadata}
