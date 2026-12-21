"""Rule-based scene sound effect (SFX) matching and non-destructive timeline overlay mixing for B."""

from __future__ import annotations

import array
import hashlib
import json
import math
import re
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .pacing import CHANNELS, ExportPlan, SAMPLE_RATE, SAMPLE_WIDTH

SFX_RULE_VERSION = "v2"
DEFAULT_SFX_DIR = Path(__file__).with_name("sfx")
MAX_SFX_DURATION_MS = 2200
MIN_SFX_DURATION_MS = 120
MIN_SFX_COOLDOWN_MS = 1500
GAIN_DB_MIN = -24.0
GAIN_DB_MAX = -4.0

SfxMode = Literal["off", "on"]

_EFFECT_ID_RE = re.compile(r"^[a-z0-9_]+$")
_CLAUSE_SPLIT_RE = re.compile(r"[，,。.！!？?；;：:\n]+")
_NEGATION_CUES = (
    "没有听到",
    "没听到",
    "听不到",
    "没听见",
    "听不见",
    "不要",
    "别再",
    "并未",
    "毫无",
    "不再",
    "绝不",
    "不会",
    "并非",
    "不是",
    "没有",
    "别",
    "没",
    "未",
)


@dataclass(frozen=True)
class SfxRule:
    effect_id: str
    keywords: tuple[str, ...]
    placement: Literal["before_gap", "overlay_start"]
    default_gain_db: float
    max_before_gap_ms: int = 300


# Ordered by priority (first non-negated match per segment wins).
SFX_RULES: tuple[SfxRule, ...] = (
    SfxRule("vcr_button", ("定格", "暂停", "按下暂停", "按下开关", "按键"), "before_gap", -8.0, 300),
    SfxRule("tape_rewind", ("倒回", "回卷", "倒带"), "overlay_start", -10.0, 0),
    SfxRule("fast_forward", ("快进",), "overlay_start", -10.0, 0),
    SfxRule("door_knock", ("敲门", "叩门", "敲了敲门", "敲响了门"), "before_gap", -7.0, 250),
    SfxRule("doorbell", ("门铃", "叮铃", "按铃"), "overlay_start", -9.0, 0),
    SfxRule("door_open", ("推开门", "打开门", "拉开门", "推开房门", "门开了", "门被推开", "门吱呀"), "before_gap", -9.0, 250),
    SfxRule("door_close", ("摔门", "关上门", "关上房门", "关上了门", "把门关上", "砰地关", "带上门", "合上门"), "before_gap", -8.0, 250),
    SfxRule("phone_ring", ("电话响", "手机响", "电话铃", "手机铃", "铃声响", "来电铃"), "overlay_start", -10.0, 0),
    SfxRule("glass_break", ("打碎", "摔碎", "玻璃碎", "杯子碎", "碎了一地", "啪嚓", "镜子碎"), "before_gap", -8.0, 200),
    SfxRule("thunder", ("打雷", "雷声", "惊雷", "闷雷", "雷鸣", "轰隆"), "overlay_start", -10.0, 0),
    SfxRule("rain", ("下雨", "雨声", "暴雨", "大雨", "细雨", "雨滴", "窗外的雨", "雨下了"), "overlay_start", -12.0, 0),
    SfxRule("page_turn", ("翻书", "翻页", "翻开书", "翻了一页", "翻开日记", "书页"), "before_gap", -9.0, 200),
    SfxRule("clock_tick", ("滴答", "钟表", "时钟", "挂钟", "秒针", "闹钟"), "overlay_start", -11.0, 0),
    SfxRule("wind", ("刮风", "风声", "大风", "寒风", "狂风", "呼啸", "夜风"), "overlay_start", -12.0, 0),
    SfxRule("car_horn", ("鸣笛", "喇叭声", "按喇叭", "车喇叭", "汽笛"), "before_gap", -10.0, 200),
    SfxRule("heartbeat", ("心跳", "心脏狂跳", "怦怦直跳", "扑通扑通"), "overlay_start", -9.0, 0),
    SfxRule("footsteps", ("脚步", "走近", "走了过来", "步声"), "overlay_start", -10.0, 0),
    SfxRule("applause", ("掌声", "鼓掌", "喝彩"), "overlay_start", -12.0, 0),
)


@dataclass(frozen=True)
class SfxAsset:
    effect_id: str
    label_zh: str
    path: Path
    duration_ms: int
    sha256: str
    default_gain_db: float
    license: str


@dataclass(frozen=True)
class SfxCatalog:
    assets: dict[str, SfxAsset]
    digest: str
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class PlannedSfxEvent:
    position: int
    segment_id: str
    effect_id: str
    label_zh: str
    source: Literal["rule_match", "explicit"]
    matched_keyword: str
    offset_ms: int
    start_ms: int
    duration_ms: int
    gain_db: float
    reason: str
    asset_sha256: str


@dataclass(frozen=True)
class SuppressedSfxEvent:
    position: int
    segment_id: str
    effect_id: str
    keyword: str
    negation: str
    reason: str


@dataclass(frozen=True)
class SfxPlan:
    enabled: bool
    rule_version: str
    catalog_count: int
    events: tuple[PlannedSfxEvent, ...]
    suppressed: tuple[SuppressedSfxEvent, ...]
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class MixAudit:
    num_frames: int
    peak_dbfs: float
    clipped_samples: int
    mixed_events: int


def _clamp_gain(gain_db: float) -> float:
    if not math.isfinite(gain_db):
        return -10.0
    return round(max(GAIN_DB_MIN, min(GAIN_DB_MAX, float(gain_db))), 2)


def load_sfx_catalog(sfx_dir: Path = DEFAULT_SFX_DIR) -> SfxCatalog:
    """Load whitelisted CC0 SFX assets safely; never allow path traversal outside sfx_dir."""
    sfx_root = Path(sfx_dir).resolve()
    manifest_path = sfx_root / "manifest.json"
    if not manifest_path.is_file():
        return SfxCatalog(assets={}, digest="empty", warnings=("未找到场景音效白名单配置，已保留纯人声干声",))

    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        return SfxCatalog(assets={}, digest="empty", warnings=(f"音效白名单解析失败，已保留干声：{exc}",))

    assets: dict[str, SfxAsset] = {}
    warnings: list[str] = []
    for item in raw.get("effects", []):
        eid = str(item.get("effect_id") or "").strip()
        filename = str(item.get("filename") or "").strip()
        if not eid or not _EFFECT_ID_RE.fullmatch(eid) or not filename:
            warnings.append(f"跳过非法音效条目：{eid or filename}")
            continue
        candidate = (sfx_root / filename).resolve()
        if not candidate.is_relative_to(sfx_root) or not candidate.is_file() or candidate.suffix.lower() != ".wav":
            warnings.append(f"跳过越界或缺失音效文件：{eid}")
            continue
        try:
            with wave.open(str(candidate), "rb") as w:
                if (w.getnchannels(), w.getsampwidth(), w.getframerate()) != (CHANNELS, SAMPLE_WIDTH, SAMPLE_RATE):
                    warnings.append(f"跳过非 24kHz 单声道 PCM16 音效：{eid}")
                    continue
                dur_ms = int(round(w.getnframes() * 1000 / SAMPLE_RATE))
            digest = hashlib.sha256(candidate.read_bytes()).hexdigest()
        except (OSError, wave.Error) as exc:
            warnings.append(f"读取音效失败 ({eid})：{exc}")
            continue

        assets[eid] = SfxAsset(
            effect_id=eid,
            label_zh=str(item.get("label_zh") or eid),
            path=candidate,
            duration_ms=dur_ms,
            sha256=digest,
            default_gain_db=_clamp_gain(float(item.get("default_gain_db", -10.0))),
            license=str(item.get("license") or "CC0 1.0"),
        )

    digest_src = json.dumps(
        sorted((k, v.sha256) for k, v in assets.items()),
        separators=(",", ":"),
    ).encode("utf-8")
    catalog_digest = hashlib.sha256(digest_src).hexdigest()[:16] if assets else "empty"
    return SfxCatalog(assets=assets, digest=catalog_digest, warnings=tuple(warnings))


def _find_preceding_negation(text: str, match_start: int) -> str | None:
    """Check up to 10 chars before match_start within the same clause for Chinese negation cues."""
    clause_prefix = text[:match_start]
    parts = _CLAUSE_SPLIT_RE.split(clause_prefix)
    local_prefix = parts[-1][-10:] if parts else ""
    for cue in _NEGATION_CUES:
        if cue in local_prefix:
            return cue
    return None


def _place_event(
    *,
    position: int,
    segment_id: str,
    seg_start_ms: int,
    total_duration_ms: int,
    raw_offset_ms: int,
    asset: SfxAsset,
    gain_db: float,
    source: Literal["rule_match", "explicit"],
    matched_keyword: str,
    reason: str,
) -> PlannedSfxEvent | None:
    """Clamp event strictly into [0, total_duration_ms] so SFX never precedes 0 or extends timeline."""
    start_ms = max(0, seg_start_ms + raw_offset_ms)
    remaining_ms = total_duration_ms - start_ms
    dur_ms = min(asset.duration_ms, MAX_SFX_DURATION_MS, remaining_ms)
    if dur_ms < MIN_SFX_DURATION_MS:
        return None
    effective_offset_ms = start_ms - seg_start_ms
    return PlannedSfxEvent(
        position=position,
        segment_id=segment_id,
        effect_id=asset.effect_id,
        label_zh=asset.label_zh,
        source=source,
        matched_keyword=matched_keyword,
        offset_ms=effective_offset_ms,
        start_ms=start_ms,
        duration_ms=dur_ms,
        gain_db=_clamp_gain(gain_db),
        reason=reason,
        asset_sha256=asset.sha256,
    )


def plan_sfx_events(
    plan: ExportPlan,
    catalog: SfxCatalog,
    *,
    enabled: bool = False,
    explicit_events_by_pos: dict[int, list[dict]] | None = None,
) -> SfxPlan:
    """Plan non-destructive SFX overlay events along ExportPlan using whitelist + negation rules."""
    if not enabled:
        return SfxPlan(
            enabled=False,
            rule_version=SFX_RULE_VERSION,
            catalog_count=len(catalog.assets),
            events=(),
            suppressed=(),
            warnings=(),
        )

    warnings = list(catalog.warnings)
    if not catalog.assets:
        warnings.append("白名单内无可用音效素材，保留纯人声干声")
        return SfxPlan(
            enabled=True,
            rule_version=SFX_RULE_VERSION,
            catalog_count=0,
            events=(),
            suppressed=(),
            warnings=tuple(dict.fromkeys(warnings)),
        )

    events: list[PlannedSfxEvent] = []
    suppressed: list[SuppressedSfxEvent] = []
    last_effect_id: str | None = None
    last_event_start_ms: int = -MIN_SFX_COOLDOWN_MS

    for seg in plan.segments:
        # 1) Explicit structured events (if supplied by A/caller), strictly whitelisted
        explicit_list = (explicit_events_by_pos or {}).get(seg.position) or []
        if explicit_list:
            for item in explicit_list[:1]:
                eid = str(item.get("effect_id") or "").strip()
                if eid not in catalog.assets:
                    warnings.append(f"片段 #{seg.position + 1} 指定的音效 {eid!r} 不在白名单中，已跳过")
                    continue
                if eid == last_effect_id:
                    continue
                asset = catalog.assets[eid]
                raw_offset = int(round(float(item.get("offset_ms", 0))))
                gain = float(item.get("gain_db", asset.default_gain_db))
                placed = _place_event(
                    position=seg.position,
                    segment_id=seg.segment_id,
                    seg_start_ms=seg.start_ms,
                    total_duration_ms=plan.total_duration_ms,
                    raw_offset_ms=raw_offset,
                    asset=asset,
                    gain_db=gain,
                    source="explicit",
                    matched_keyword=eid,
                    reason=f"结构化事件指定 {asset.label_zh}",
                )
                if placed and placed.start_ms - last_event_start_ms >= MIN_SFX_COOLDOWN_MS:
                    events.append(placed)
                    last_effect_id = placed.effect_id
                    last_event_start_ms = placed.start_ms
            continue

        # 2) Pure keyword rule matching with Chinese negation filter
        text = seg.text or ""
        matched_this_seg = False
        for rule in SFX_RULES:
            if matched_this_seg:
                break
            for kw in rule.keywords:
                idx = text.find(kw)
                if idx < 0:
                    continue
                neg = _find_preceding_negation(text, idx)
                if neg is not None:
                    suppressed.append(
                        SuppressedSfxEvent(
                            position=seg.position,
                            segment_id=seg.segment_id,
                            effect_id=rule.effect_id,
                            keyword=kw,
                            negation=neg,
                            reason=f"命中否定词「{neg}」，拦截「{kw}」音效触发",
                        )
                    )
                    break

                if rule.effect_id not in catalog.assets:
                    warnings.append(f"片段 #{seg.position + 1} 命中关键词「{kw}」，但白名单缺少 {rule.effect_id} 素材，保留干声")
                    break

                if rule.effect_id == last_effect_id:
                    break

                asset = catalog.assets[rule.effect_id]
                if rule.placement == "before_gap" and seg.gap_before_ms >= 100:
                    raw_offset = -min(seg.gap_before_ms, rule.max_before_gap_ms)
                    place_desc = f"句前间隙偏移 {raw_offset}ms"
                else:
                    raw_offset = 0
                    place_desc = "句首叠加"

                placed = _place_event(
                    position=seg.position,
                    segment_id=seg.segment_id,
                    seg_start_ms=seg.start_ms,
                    total_duration_ms=plan.total_duration_ms,
                    raw_offset_ms=raw_offset,
                    asset=asset,
                    gain_db=rule.default_gain_db,
                    source="rule_match",
                    matched_keyword=kw,
                    reason=f"规则匹配关键词「{kw}」→ {asset.label_zh}（{place_desc}）",
                )
                if placed is None:
                    break
                if placed.start_ms - last_event_start_ms < MIN_SFX_COOLDOWN_MS:
                    break
                events.append(placed)
                last_effect_id = placed.effect_id
                last_event_start_ms = placed.start_ms
                matched_this_seg = True
                break

    return SfxPlan(
        enabled=True,
        rule_version=SFX_RULE_VERSION,
        catalog_count=len(catalog.assets),
        events=tuple(events),
        suppressed=tuple(suppressed),
        warnings=tuple(dict.fromkeys(warnings)),
    )


def to_sfx_dict(sfx_plan: SfxPlan) -> dict:
    """Serialize SfxPlan to public JSON without leaking any server paths."""
    return {
        "enabled": sfx_plan.enabled,
        "mode": "rule_match",
        "rule_version": sfx_plan.rule_version,
        "catalog_count": sfx_plan.catalog_count,
        "events": [
            {
                "position": ev.position,
                "segment_id": ev.segment_id,
                "effect_id": ev.effect_id,
                "label_zh": ev.label_zh,
                "source": ev.source,
                "matched_keyword": ev.matched_keyword,
                "offset_ms": ev.offset_ms,
                "start_ms": ev.start_ms,
                "duration_ms": ev.duration_ms,
                "gain_db": ev.gain_db,
                "reason": ev.reason,
                "asset_sha256": ev.asset_sha256[:16],
            }
            for ev in sfx_plan.events
        ],
        "suppressed": [
            {
                "position": sp.position,
                "segment_id": sp.segment_id,
                "effect_id": sp.effect_id,
                "keyword": sp.keyword,
                "negation": sp.negation,
                "reason": sp.reason,
            }
            for sp in sfx_plan.suppressed
        ],
        "warnings": list(sfx_plan.warnings),
    }


def overlay_sfx_on_wav(
    dry_wav_path: Path,
    sfx_plan: SfxPlan,
    catalog: SfxCatalog,
    out_wav_path: Path,
) -> MixAudit:
    """Mix planned SFX events onto a 24 kHz mono PCM16 WAV with exact frame count preserved."""
    with wave.open(str(dry_wav_path), "rb") as w:
        if (w.getnchannels(), w.getsampwidth(), w.getframerate()) != (CHANNELS, SAMPLE_WIDTH, SAMPLE_RATE):
            raise ValueError("Expected 24 kHz mono PCM16 dry voice WAV")
        n_frames = w.getnframes()
        raw = w.readframes(n_frames)

    voice_i16 = array.array("h")
    voice_i16.frombytes(raw)
    mix = [s / 32768.0 for s in voice_i16]

    mixed_count = 0
    for ev in sfx_plan.events:
        asset = catalog.assets.get(ev.effect_id)
        if asset is None:
            continue
        start_frame = max(0, int(round(ev.start_ms * SAMPLE_RATE / 1000)))
        if start_frame >= n_frames:
            continue
        max_frames = min(int(round(ev.duration_ms * SAMPLE_RATE / 1000)), n_frames - start_frame)
        if max_frames <= 0:
            continue
        with wave.open(str(asset.path), "rb") as sw:
            sfx_raw = sw.readframes(min(sw.getnframes(), max_frames))
        sfx_i16 = array.array("h")
        sfx_i16.frombytes(sfx_raw)
        use_len = min(len(sfx_i16), max_frames)
        gain = 10.0 ** (ev.gain_db / 20.0)
        fade_tail = min(int(SAMPLE_RATE * 0.025), use_len // 3)
        for i in range(use_len):
            env = 1.0
            if fade_tail > 0 and i >= use_len - fade_tail:
                env = (use_len - i) / float(fade_tail)
            mix[start_frame + i] += (sfx_i16[i] / 32768.0) * gain * env
        mixed_count += 1

    peak = max((abs(v) for v in mix), default=0.0)
    if peak > 0.98:
        scale = 0.98 / peak
        mix = [v * scale for v in mix]
        peak = 0.98

    clipped = 0
    out_i16 = array.array("h")
    for v in mix:
        q = int(round(v * 32767.0))
        if q > 32767:
            q = 32767
            clipped += 1
        elif q < -32768:
            q = -32768
            clipped += 1
        out_i16.append(q)

    with wave.open(str(out_wav_path), "wb") as out:
        out.setparams((CHANNELS, SAMPLE_WIDTH, SAMPLE_RATE, 0, "NONE", "not compressed"))
        out.writeframes(out_i16.tobytes())

    peak_dbfs = round(20.0 * math.log10(max(peak, 1e-6)), 2)
    return MixAudit(num_frames=n_frames, peak_dbfs=peak_dbfs, clipped_samples=clipped, mixed_events=mixed_count)
