"""Rule-based dynamic pausing, frame-exact timeline planning, and SRT rendering for B."""

from __future__ import annotations

import array
import math
import re
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

SAMPLE_RATE = 24000
CHANNELS = 1
SAMPLE_WIDTH = 2
FIXED_GAP_MS = 250
FIXED_GAP_FRAMES = 6000  # 250 ms at 24 kHz (12,000 zero bytes, matching legacy _assemble)
MIN_DYNAMIC_GAP_MS = 250
MAX_EXPLICIT_PAUSE_MS = 2000
PACING_RULE_VERSION = "v2"
TIMELINE_SCHEMA_VERSION = 1

PaceMode = Literal["fixed", "dynamic"]

_WINDOW_MS = 10
_WINDOW_SAMPLES = SAMPLE_RATE * _WINDOW_MS // 1000  # 240 samples = 10 ms
_SILENCE_RMS_FLOOR = 180.0
_SILENCE_REL_RATIO = 0.025
_MAX_SILENCE_FRACTION = 0.45
_SILENCE_COMPENSATION_ALLOWANCE_MS = 180

_CLEAN_PUNCT_RE = re.compile(r"[\s\"'“”‘’「」『』《》〈〉（）()【】\[\]，,。.！!？?、：:；;…—\-~～]+")
_INTERRUPTION_PHRASES = (
    "停一下",
    "等等",
    "等一下",
    "等会",
    "等会儿",
    "住手",
    "别动",
    "闭嘴",
    "慢着",
    "小心",
    "快看",
    "别说",
    "站住",
    "嘘",
    "停",
)


@dataclass(frozen=True)
class WavMetrics:
    num_frames: int
    duration_ms: int
    leading_silence_ms: int
    trailing_silence_ms: int
    silence_reliable: bool


@dataclass(frozen=True)
class GapDecision:
    rule_id: str
    target_gap_ms: int
    appended_gap_ms: int
    prev_trailing_silence_ms: int
    curr_leading_silence_ms: int
    compensated: bool
    reason: str


@dataclass(frozen=True)
class PlannedSegment:
    position: int
    segment_id: str
    attempt: int
    character_id: str
    voice_id: str
    role: str
    text: str
    synthesis_text: str
    emotion: str | None
    intensity: float | None
    instruction: str
    audio_path: Path
    audio_frames: int
    duration_ms: int
    gap_frames: int
    gap_before_ms: int
    target_gap_ms: int
    gap_rule: str
    gap_reason: str
    gap_compensated: bool
    leading_silence_ms: int
    trailing_silence_ms: int
    start_frames: int
    end_frames: int
    start_ms: int
    end_ms: int


@dataclass(frozen=True)
class ExportPlan:
    job_id: str
    project_id: str
    chapter_id: str | None
    script_version: int | str
    pace: PaceMode
    rule_version: str
    sample_rate: int
    total_frames: int
    total_duration_ms: int
    segments: tuple[PlannedSegment, ...]


def _clamp_intensity(value) -> float:
    if value is None or isinstance(value, bool):
        return 0.5
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return 0.5
    if not math.isfinite(numeric):
        return 0.5
    return max(0.0, min(1.0, numeric))


def _normalize_emotion(value) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip().lower()


def _clean_text(text: str) -> str:
    return _CLEAN_PUNCT_RE.sub("", text or "")


def _is_short_interruption(seg: dict, prev_seg: dict | None = None) -> bool:
    text = str(seg.get("text") or "").strip()
    cleaned = _clean_text(text)
    if not cleaned or len(cleaned) > 8:
        return False
    if cleaned in _INTERRUPTION_PHRASES:
        return True
    if prev_seg is not None and _is_calm_narration(prev_seg):
        return False
    emotion = _normalize_emotion(seg.get("emotion"))
    if emotion in ("happy", "sad"):
        return False
    intensity = _clamp_intensity(seg.get("intensity"))
    has_exclaim = ("！" in text) or ("!" in text)
    return len(cleaned) <= 4 and has_exclaim and intensity >= 0.65


def _is_calm_narration(seg: dict) -> bool:
    role_kind = str(seg.get("role_kind") or "").strip().lower()
    voice_id = str(seg.get("voice_id") or "").strip().lower()
    char_id = str(seg.get("character_id") or "").strip().lower()
    role = str(seg.get("role") or "").strip()
    if role_kind == "narrator" or voice_id == "narrator" or char_id == "narrator" or role == "旁白":
        return True
    emotion = _normalize_emotion(seg.get("emotion"))
    intensity = _clamp_intensity(seg.get("intensity"))
    return emotion in ("neutral", "") and intensity <= 0.45


def _explicit_pause_ms(seg: dict) -> int | None:
    delivery = seg.get("delivery") if isinstance(seg.get("delivery"), dict) else {}
    raw = seg.get("pause_before_ms")
    if raw is None:
        raw = delivery.get("pause_before_ms")
    if raw is None or isinstance(raw, bool):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    return int(round(max(float(MIN_DYNAMIC_GAP_MS), min(float(MAX_EXPLICIT_PAUSE_MS), value))))


def _has_scene_break(prev_seg: dict, curr_seg: dict) -> bool:
    prev_delivery = prev_seg.get("delivery") if isinstance(prev_seg.get("delivery"), dict) else {}
    curr_delivery = curr_seg.get("delivery") if isinstance(curr_seg.get("delivery"), dict) else {}
    return bool(
        curr_seg.get("scene_break")
        or prev_seg.get("scene_break_after")
        or curr_delivery.get("scene_break")
        or prev_delivery.get("scene_break_after")
    )


def _has_suspense_reveal_marker(curr_seg: dict) -> bool:
    curr_delivery = curr_seg.get("delivery") if isinstance(curr_seg.get("delivery"), dict) else {}
    return bool(curr_seg.get("suspense_reveal") or curr_delivery.get("suspense_reveal"))


def measure_wav_metrics(wav_path: Path) -> WavMetrics:
    """Measure exact frame count and 10 ms window leading/trailing silence without modifying WAV."""
    with wave.open(str(wav_path), "rb") as source:
        if (source.getnchannels(), source.getsampwidth(), source.getframerate()) != (
            CHANNELS,
            SAMPLE_WIDTH,
            SAMPLE_RATE,
        ):
            raise ValueError("Expected mono 24 kHz PCM16 candidates")
        num_frames = source.getnframes()
        raw_bytes = source.readframes(num_frames)

    duration_ms = int(round(num_frames * 1000 / SAMPLE_RATE))
    if num_frames < _WINDOW_SAMPLES * 4:
        return WavMetrics(
            num_frames=num_frames,
            duration_ms=duration_ms,
            leading_silence_ms=0,
            trailing_silence_ms=0,
            silence_reliable=False,
        )

    samples = array.array("h")
    samples.frombytes(raw_bytes)
    n_windows = len(samples) // _WINDOW_SAMPLES
    if n_windows < 4:
        return WavMetrics(
            num_frames=num_frames,
            duration_ms=duration_ms,
            leading_silence_ms=0,
            trailing_silence_ms=0,
            silence_reliable=False,
        )

    rms_values: list[float] = []
    peak_rms = 0.0
    for idx in range(n_windows):
        start = idx * _WINDOW_SAMPLES
        chunk = samples[start : start + _WINDOW_SAMPLES]
        mean_sq = sum(s * s for s in chunk) / _WINDOW_SAMPLES
        rms = math.sqrt(mean_sq)
        rms_values.append(rms)
        if rms > peak_rms:
            peak_rms = rms

    if peak_rms < _SILENCE_RMS_FLOOR:
        return WavMetrics(
            num_frames=num_frames,
            duration_ms=duration_ms,
            leading_silence_ms=0,
            trailing_silence_ms=0,
            silence_reliable=False,
        )

    threshold = max(_SILENCE_RMS_FLOOR, peak_rms * _SILENCE_REL_RATIO)
    lead_win = 0
    for rms in rms_values:
        if rms < threshold:
            lead_win += 1
        else:
            break
    trail_win = 0
    for rms in reversed(rms_values):
        if rms < threshold:
            trail_win += 1
        else:
            break

    max_side_ms = int(duration_ms * _MAX_SILENCE_FRACTION)
    leading_ms = min(lead_win * _WINDOW_MS, max_side_ms)
    trailing_ms = min(trail_win * _WINDOW_MS, max_side_ms)
    return WavMetrics(
        num_frames=num_frames,
        duration_ms=duration_ms,
        leading_silence_ms=leading_ms,
        trailing_silence_ms=trailing_ms,
        silence_reliable=True,
    )


def compute_gap_before(
    prev_seg: dict | None,
    curr_seg: dict,
    prev_wav: WavMetrics | None,
    curr_wav: WavMetrics | None,
    pace: PaceMode = "dynamic",
) -> GapDecision:
    """Compute target and appended gap (in ms) before curr_seg using pure priority rules."""
    if prev_seg is None:
        return GapDecision(
            rule_id="first_segment",
            target_gap_ms=0,
            appended_gap_ms=0,
            prev_trailing_silence_ms=0,
            curr_leading_silence_ms=curr_wav.leading_silence_ms if curr_wav else 0,
            compensated=False,
            reason="首句不追加前置静音",
        )

    if pace == "fixed":
        return GapDecision(
            rule_id="fixed_default",
            target_gap_ms=FIXED_GAP_MS,
            appended_gap_ms=FIXED_GAP_MS,
            prev_trailing_silence_ms=prev_wav.trailing_silence_ms if prev_wav else 0,
            curr_leading_silence_ms=curr_wav.leading_silence_ms if curr_wav else 0,
            compensated=False,
            reason=f"固定节奏 {FIXED_GAP_MS} ms",
        )

    prev_cid = str(prev_seg.get("character_id") or "").strip()
    curr_cid = str(curr_seg.get("character_id") or "").strip()
    prev_emo = _normalize_emotion(prev_seg.get("emotion"))
    curr_emo = _normalize_emotion(curr_seg.get("emotion"))
    prev_int = _clamp_intensity(prev_seg.get("intensity"))
    curr_int = _clamp_intensity(curr_seg.get("intensity"))
    curr_text = str(curr_seg.get("text") or "").strip()
    speaker_changed = bool(prev_cid and curr_cid and prev_cid != curr_cid)

    # Priority 1: Explicit user pause
    explicit = _explicit_pause_ms(curr_seg)
    if explicit is not None:
        rule_id, target_ms, reason = "explicit_pause", explicit, f"显式指定句前停顿 {explicit} ms"
    # Priority 2: Reliable scene break
    elif _has_scene_break(prev_seg, curr_seg):
        rule_id, target_ms, reason = "scene_break", 1250, "场景切换留白 1250 ms"
    # Priority 3: Short urgent interruption
    elif speaker_changed and _is_short_interruption(curr_seg, prev_seg):
        rule_id, target_ms, reason = "short_interruption", 250, "短促打断快速切入 250 ms"
    # Priority 4: Sudden interruption followed by calm narration
    elif speaker_changed and _is_short_interruption(prev_seg) and _is_calm_narration(curr_seg):
        rule_id, target_ms, reason = "post_interruption_narration", 850, "突然打断后切回叙述留白 850 ms"
    # Priority 5: Suspense reveal or calm narration into strong surprise/reveal
    elif _has_suspense_reveal_marker(curr_seg) or (
        speaker_changed
        and _is_calm_narration(prev_seg)
        and (
            (curr_emo == "surprised" and curr_int >= 0.70)
            or (
                curr_emo in ("happy", "fearful", "surprised")
                and curr_int >= 0.78
                and ("！" in curr_text or "!" in curr_text)
            )
        )
    ):
        rule_id, target_ms, reason = "suspense_or_surprise_reveal", 1000, "悬念铺垫转强烈惊讶/揭晓 1000 ms"
    # Priority 6: Previous line was sad (650..1000 ms scaled by intensity)
    elif prev_emo == "sad":
        target_ms = int(round(650 + 350 * prev_int))
        rule_id, reason = "after_sad", f"悲伤情绪后留白（强度 {prev_int:.2f}）{target_ms} ms"
    # Priority 7: Rapid angry alternation
    elif speaker_changed and prev_emo == "angry" and curr_emo == "angry":
        rule_id, target_ms, reason = "angry_exchange", 320, "愤怒角色快速交替 320 ms"
    # Priority 8: Same speaker continuation vs normal speaker switch
    elif prev_cid and curr_cid:
        if prev_cid == curr_cid:
            rule_id, target_ms, reason = "same_speaker", 380, "同角色连续发言 380 ms"
        else:
            rule_id, target_ms, reason = "speaker_switch", 500, "普通角色切换 500 ms"
    # Priority 9: Fallback when speaker context is missing
    else:
        rule_id, target_ms, reason = "fallback_default", 400, "缺少上下文，回退默认 400 ms"

    prev_trail = prev_wav.trailing_silence_ms if prev_wav else 0
    curr_lead = curr_wav.leading_silence_ms if curr_wav else 0
    if prev_wav and curr_wav and prev_wav.silence_reliable and curr_wav.silence_reliable:
        natural_silence = prev_trail + curr_lead
        excess_silence = max(0, natural_silence - _SILENCE_COMPENSATION_ALLOWANCE_MS)
        appended_ms = max(MIN_DYNAMIC_GAP_MS, target_ms - excess_silence)
        compensated = True
        if appended_ms != target_ms:
            reason = (
                f"{reason}（首尾静音 {prev_trail}+{curr_lead} ms 超出常规 "
                f"{_SILENCE_COMPENSATION_ALLOWANCE_MS} ms → 补 {appended_ms} ms，保底 {MIN_DYNAMIC_GAP_MS} ms）"
            )
    else:
        appended_ms = max(MIN_DYNAMIC_GAP_MS, target_ms)
        compensated = False
        if prev_wav is not None or curr_wav is not None:
            reason = f"{reason}（静音估计受限，沿用未补偿规则值）"

    return GapDecision(
        rule_id=rule_id,
        target_gap_ms=target_ms,
        appended_gap_ms=appended_ms,
        prev_trailing_silence_ms=prev_trail,
        curr_leading_silence_ms=curr_lead,
        compensated=compensated,
        reason=reason,
    )


def _resolve_role_label(input_seg: dict, role_map: dict[str, str] | None) -> str:
    explicit_role = input_seg.get("role")
    if isinstance(explicit_role, str) and explicit_role.strip():
        return explicit_role.strip()
    char_id = str(input_seg.get("character_id") or "").strip()
    if role_map and char_id in role_map and role_map[char_id].strip():
        return role_map[char_id].strip()
    if char_id.lower() == "narrator":
        return "旁白"
    return char_id[:8] if len(char_id) > 12 else (char_id or "未标注")


def build_export_plan(
    *,
    job_id: str,
    project_id: str,
    chapter_id: str | None,
    script_version: int | str,
    entries: list[tuple[int, int, dict, dict, Path]],
    pace: PaceMode = "fixed",
    role_map: dict[str, str] | None = None,
) -> ExportPlan:
    """Build a single frame-exact export plan shared by WAV, MP3, SRT, and timeline JSON."""
    if pace not in ("fixed", "dynamic"):
        raise ValueError(f"Unsupported pace: {pace}")

    planned: list[PlannedSegment] = []
    cursor_frames = 0
    prev_seg: dict | None = None
    prev_wav: WavMetrics | None = None

    for idx, (position, attempt, input_seg, cand_meta, wav_path) in enumerate(entries):
        wav_metrics = measure_wav_metrics(wav_path)
        decision = compute_gap_before(prev_seg, input_seg, prev_wav, wav_metrics, pace=pace)
        if idx == 0:
            gap_frames = 0
        elif pace == "fixed":
            gap_frames = FIXED_GAP_FRAMES
        else:
            gap_frames = int(round(decision.appended_gap_ms * SAMPLE_RATE / 1000))

        start_frames = cursor_frames + gap_frames
        end_frames = start_frames + wav_metrics.num_frames
        start_ms = int(round(start_frames * 1000 / SAMPLE_RATE))
        end_ms = int(round(end_frames * 1000 / SAMPLE_RATE))
        cursor_frames = end_frames

        delivery = input_seg.get("delivery") if isinstance(input_seg.get("delivery"), dict) else {}
        instruction = str(delivery.get("instruction") or cand_meta.get("instruction") or "").strip()
        raw_intensity = input_seg.get("intensity")
        intensity_val: float | None = None
        if raw_intensity is not None and not isinstance(raw_intensity, bool):
            try:
                num = float(raw_intensity)
                if math.isfinite(num):
                    intensity_val = round(max(0.0, min(1.0, num)), 4)
            except (TypeError, ValueError):
                intensity_val = None

        raw_emotion = input_seg.get("emotion")
        emotion_val = str(raw_emotion).strip() if isinstance(raw_emotion, str) and raw_emotion.strip() else None

        planned.append(
            PlannedSegment(
                position=position,
                segment_id=str(input_seg.get("segment_id") or cand_meta.get("segment_id") or f"seg_{position}"),
                attempt=attempt,
                character_id=str(input_seg.get("character_id") or ""),
                voice_id=str(input_seg.get("voice_id") or cand_meta.get("voice_id") or ""),
                role=_resolve_role_label(input_seg, role_map),
                text=str(input_seg.get("text") or cand_meta.get("text") or ""),
                synthesis_text=str(cand_meta.get("synthesis_text") or input_seg.get("text") or ""),
                emotion=emotion_val,
                intensity=intensity_val,
                instruction=instruction,
                audio_path=wav_path,
                audio_frames=wav_metrics.num_frames,
                duration_ms=wav_metrics.duration_ms,
                gap_frames=gap_frames,
                gap_before_ms=int(round(gap_frames * 1000 / SAMPLE_RATE)),
                target_gap_ms=decision.target_gap_ms,
                gap_rule=decision.rule_id,
                gap_reason=decision.reason,
                gap_compensated=decision.compensated,
                leading_silence_ms=wav_metrics.leading_silence_ms,
                trailing_silence_ms=wav_metrics.trailing_silence_ms,
                start_frames=start_frames,
                end_frames=end_frames,
                start_ms=start_ms,
                end_ms=end_ms,
            )
        )
        prev_seg = input_seg
        prev_wav = wav_metrics

    total_duration_ms = int(round(cursor_frames * 1000 / SAMPLE_RATE))
    return ExportPlan(
        job_id=job_id,
        project_id=project_id,
        chapter_id=chapter_id,
        script_version=script_version,
        pace=pace,
        rule_version=PACING_RULE_VERSION,
        sample_rate=SAMPLE_RATE,
        total_frames=cursor_frames,
        total_duration_ms=total_duration_ms,
        segments=tuple(planned),
    )


def to_timeline_dict(plan: ExportPlan) -> dict:
    """Serialize ExportPlan to public JSON dict without leaking server file paths."""
    return {
        "schema_version": TIMELINE_SCHEMA_VERSION,
        "rule_version": plan.rule_version,
        "job_id": plan.job_id,
        "project_id": plan.project_id,
        "chapter_id": plan.chapter_id,
        "script_version": plan.script_version,
        "pace": plan.pace,
        "sample_rate": plan.sample_rate,
        "total_frames": plan.total_frames,
        "total_duration_ms": plan.total_duration_ms,
        "segments": [
            {
                "position": seg.position,
                "segment_id": seg.segment_id,
                "attempt": seg.attempt,
                "character_id": seg.character_id,
                "voice_id": seg.voice_id,
                "role": seg.role,
                "text": seg.text,
                "synthesis_text": seg.synthesis_text,
                "emotion": seg.emotion,
                "intensity": seg.intensity,
                "instruction": seg.instruction,
                "gap_before_ms": seg.gap_before_ms,
                "target_gap_ms": seg.target_gap_ms,
                "gap_rule": seg.gap_rule,
                "gap_reason": seg.gap_reason,
                "gap_compensated": seg.gap_compensated,
                "leading_silence_ms": seg.leading_silence_ms,
                "trailing_silence_ms": seg.trailing_silence_ms,
                "duration_ms": seg.duration_ms,
                "start_ms": seg.start_ms,
                "end_ms": seg.end_ms,
            }
            for seg in plan.segments
        ],
    }


def format_srt_timestamp(ms: int) -> str:
    """Format milliseconds to standard SRT timecode HH:MM:SS,mmm (supports >= 1 hour)."""
    clamped = max(0, int(ms))
    hours, rem = divmod(clamped, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, millis = divmod(rem, 1_000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def render_srt(plan: ExportPlan) -> str:
    """Render UTF-8 SRT subtitle text with 1-based cue numbering."""
    blocks: list[str] = []
    for idx, seg in enumerate(plan.segments, start=1):
        start_tc = format_srt_timestamp(seg.start_ms)
        end_tc = format_srt_timestamp(max(seg.end_ms, seg.start_ms + 1))
        text = seg.text.strip()
        prefix = f"【{seg.role}】" if seg.role else ""
        blocks.append(f"{idx}\n{start_tc} --> {end_tc}\n{prefix}{text}")
    return "\n\n".join(blocks) + ("\n" if blocks else "")
