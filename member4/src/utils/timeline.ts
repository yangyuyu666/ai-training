import type {
  ExportPace,
  ExportSfxMode,
  ExportTimelineResponse,
  JobStatusResponse,
  TimelineSegment,
  TimelineSfxEvent,
  TimelineSfxSuppressed,
} from '../types/moduleB';

export interface EmotionVisualMeta {
  label: string;
  color: string;
  bg: string;
}

export const EMOTION_META: Record<string, EmotionVisualMeta> = {
  angry: { label: '愤怒', color: '#dc2626', bg: '#fef2f2' },
  surprised: { label: '惊讶', color: '#d97706', bg: '#fffbeb' },
  happy: { label: '开心', color: '#15803d', bg: '#f0fdf4' },
  sad: { label: '悲伤', color: '#2563eb', bg: '#eff6ff' },
  fearful: { label: '害怕', color: '#7c3aed', bg: '#f5f3ff' },
  disgusted: { label: '厌恶', color: '#65a30d', bg: '#f7fee7' },
  neutral: { label: '平静', color: '#64748b', bg: '#f8fafc' },
};

export const UNKNOWN_EMOTION_META: EmotionVisualMeta = {
  label: '未标注',
  color: '#94a3b8',
  bg: '#f1f5f9',
};

export function getEmotionMeta(emotion: string | null | undefined): EmotionVisualMeta {
  if (!emotion) return UNKNOWN_EMOTION_META;
  const key = emotion.trim().toLowerCase();
  return EMOTION_META[key] || { label: emotion, color: '#64748b', bg: '#f1f5f9' };
}

export function formatSrtTimestamp(ms: number): string {
  const clamped = Math.max(0, Math.round(ms));
  const hours = Math.floor(clamped / 3_600_000);
  const remH = clamped % 3_600_000;
  const minutes = Math.floor(remH / 60_000);
  const remM = remH % 60_000;
  const seconds = Math.floor(remM / 1_000);
  const millis = remM % 1_000;
  return `${String(hours).padStart(2, '0')}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')},${String(millis).padStart(3, '0')}`;
}

export function formatClockMs(ms: number): string {
  const clamped = Math.max(0, Math.round(ms));
  const totalSec = Math.floor(clamped / 1000);
  const tenths = Math.floor((clamped % 1000) / 100);
  const hours = Math.floor(totalSec / 3600);
  const minutes = Math.floor((totalSec % 3600) / 60);
  const seconds = totalSec % 60;
  if (hours > 0) {
    return `${hours}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`;
  }
  return `${minutes}:${String(seconds).padStart(2, '0')}.${tenths}`;
}

/**
 * Find the active sentence index at currentTimeMs.
 * Strictly returns -1 when currentTimeMs lies in a silence gap between segments or outside bounds.
 */
export function findActiveSegmentIndex(
  segments: TimelineSegment[],
  currentTimeMs: number
): number {
  if (!segments.length || !Number.isFinite(currentTimeMs) || currentTimeMs < 0) {
    return -1;
  }
  for (let i = 0; i < segments.length; i++) {
    const seg = segments[i];
    if (currentTimeMs >= seg.start_ms && currentTimeMs < seg.end_ms) {
      return i;
    }
  }
  return -1;
}

export function resolveSegmentRole(
  seg: Pick<TimelineSegment, 'character_id' | 'role'>,
  roleLookup?: Record<string, string>
): string {
  if (roleLookup && roleLookup[seg.character_id]) {
    return roleLookup[seg.character_id];
  }
  if (seg.role && seg.role.trim()) {
    return seg.role.trim();
  }
  return seg.character_id ? seg.character_id.slice(0, 8) : '未标注';
}

export function buildSrtFromTimeline(
  timeline: ExportTimelineResponse,
  roleLookup?: Record<string, string>
): string {
  const blocks = timeline.segments.map((seg, idx) => {
    const startTc = formatSrtTimestamp(seg.start_ms);
    const endTc = formatSrtTimestamp(Math.max(seg.end_ms, seg.start_ms + 1));
    const role = resolveSegmentRole(seg, roleLookup);
    const prefix = role ? `【${role}】` : '';
    return `${idx + 1}\n${startTc} --> ${endTc}\n${prefix}${seg.text.trim()}`;
  });
  return blocks.length ? `${blocks.join('\n\n')}\n` : '';
}

function demoDynamicGap(
  prev: JobStatusResponse['segments'][number] | null,
  curr: JobStatusResponse['segments'][number]
): { gapMs: number; rule: string; reason: string } {
  if (!prev) return { gapMs: 0, rule: 'first_segment', reason: '首句不追加前置静音' };
  const prevEmo = (prev.input.emotion || '').toLowerCase();
  const currEmo = (curr.input.emotion || '').toLowerCase();
  const prevInt = typeof prev.input.intensity === 'number' ? prev.input.intensity : 0.5;
  const speakerChanged = prev.input.character_id !== curr.input.character_id;
  if (speakerChanged && prevEmo === 'angry' && currEmo === 'angry') {
    return { gapMs: 320, rule: 'angry_exchange', reason: '愤怒角色快速交替 320 ms' };
  }
  if (prevEmo === 'sad') {
    const ms = Math.round(650 + 350 * Math.max(0, Math.min(1, prevInt)));
    return { gapMs: ms, rule: 'after_sad', reason: `悲伤情绪后留白 ${ms} ms` };
  }
  if (!speakerChanged) {
    return { gapMs: 380, rule: 'same_speaker', reason: '同角色连续发言 380 ms' };
  }
  return { gapMs: 500, rule: 'speaker_switch', reason: '普通角色切换 500 ms' };
}

export function buildDemoTimeline(
  job: JobStatusResponse,
  pace: ExportPace,
  roleLookup?: Record<string, string>,
  sfx: ExportSfxMode = 'off'
): ExportTimelineResponse {
  const sampleRate = 24000;
  let cursorFrames = 0;
  const segments: TimelineSegment[] = [];

  for (let i = 0; i < job.segments.length; i++) {
    const seg = job.segments[i];
    const activeCand =
      seg.candidates.find((c) => c.attempt === seg.attempt) || seg.candidates[seg.candidates.length - 1];
    const durMs = Math.max(100, Math.round((activeCand?.duration_seconds || 1.8) * 1000));
    const audioFrames = Math.round((durMs * sampleRate) / 1000);
    const gapInfo =
      i === 0
        ? { gapMs: 0, rule: 'first_segment', reason: '首句不追加前置静音' }
        : pace === 'fixed'
          ? { gapMs: 250, rule: 'fixed_default', reason: '固定节奏 250 ms' }
          : demoDynamicGap(job.segments[i - 1], seg);

    const gapFrames = Math.round((gapInfo.gapMs * sampleRate) / 1000);
    const startFrames = cursorFrames + gapFrames;
    const endFrames = startFrames + audioFrames;
    cursorFrames = endFrames;

    const cid = seg.input.character_id;
    const role = (roleLookup && roleLookup[cid]) || (cid === 'narrator' ? '旁白' : cid.slice(0, 8));

    segments.push({
      position: seg.position,
      segment_id: seg.input.segment_id,
      attempt: seg.attempt,
      character_id: cid,
      voice_id: seg.input.voice_id || activeCand?.voice_id || '',
      role,
      text: seg.input.text,
      synthesis_text: activeCand?.synthesis_text || seg.input.text,
      emotion: seg.input.emotion ?? null,
      intensity: seg.input.intensity ?? null,
      instruction: seg.input.delivery?.instruction || '',
      gap_before_ms: gapInfo.gapMs,
      target_gap_ms: gapInfo.gapMs,
      gap_rule: gapInfo.rule,
      gap_reason: gapInfo.reason,
      gap_compensated: false,
      leading_silence_ms: 0,
      trailing_silence_ms: 0,
      duration_ms: durMs,
      start_ms: Math.round((startFrames * 1000) / sampleRate),
      end_ms: Math.round((endFrames * 1000) / sampleRate),
    });
  }

  const totalDurationMs = Math.round((cursorFrames * 1000) / sampleRate);
  const sfxEvents: TimelineSfxEvent[] = [];
  const sfxSuppressed: TimelineSfxSuppressed[] = [];
  if (sfx === 'on') {
    const demoRules = [
      { effect_id: 'vcr_button', label_zh: '录像机/磁带机按键暂停声', kws: ['定格', '暂停', '按下暂停', '按下开关', '按键'], gain_db: -8 },
      { effect_id: 'tape_rewind', label_zh: '录像带/磁带回卷声', kws: ['倒回', '回卷', '倒带'], gain_db: -10 },
      { effect_id: 'door_knock', label_zh: '敲门声（木门）', kws: ['敲门', '叩门', '敲了敲门', '敲响了门'], gain_db: -7 },
      { effect_id: 'doorbell', label_zh: '机械门铃声（叮铃）', kws: ['门铃', '叮铃', '按铃'], gain_db: -9 },
      { effect_id: 'door_open', label_zh: '开门/推门声', kws: ['推开门', '打开门', '拉开门', '推开房门', '门开了', '门被推开', '门吱呀'], gain_db: -9 },
      { effect_id: 'door_close', label_zh: '关门/摔门声', kws: ['摔门', '关上门', '关上房门', '关上了门', '把门关上', '砰地关', '带上门', '合上门'], gain_db: -8 },
      { effect_id: 'phone_ring', label_zh: '电话铃声', kws: ['电话响', '手机响', '电话铃', '手机铃', '铃声响', '来电铃'], gain_db: -10 },
      { effect_id: 'glass_break', label_zh: '玻璃/杯子碎裂声', kws: ['打碎', '摔碎', '玻璃碎', '杯子碎', '碎了一地', '啪嚓', '镜子碎'], gain_db: -8 },
      { effect_id: 'thunder', label_zh: '雷声（轰鸣）', kws: ['打雷', '雷声', '惊雷', '闷雷', '雷鸣', '轰隆'], gain_db: -10 },
      { effect_id: 'rain', label_zh: '雨声（落雨）', kws: ['下雨', '雨声', '暴雨', '大雨', '细雨', '雨滴', '窗外的雨', '雨下了'], gain_db: -12 },
      { effect_id: 'page_turn', label_zh: '翻书/翻页声', kws: ['翻书', '翻页', '翻开书', '翻了一页', '翻开日记', '书页'], gain_db: -9 },
      { effect_id: 'clock_tick', label_zh: '钟表滴答声', kws: ['滴答', '钟表', '时钟', '挂钟', '秒针', '闹钟'], gain_db: -11 },
      { effect_id: 'wind', label_zh: '风声（呼啸）', kws: ['刮风', '风声', '大风', '寒风', '狂风', '呼啸', '夜风'], gain_db: -12 },
      { effect_id: 'car_horn', label_zh: '汽车鸣笛声', kws: ['鸣笛', '喇叭声', '按喇叭', '车喇叭', '汽笛'], gain_db: -10 },
      { effect_id: 'heartbeat', label_zh: '心跳声（紧张）', kws: ['心跳', '心脏狂跳', '怦怦直跳', '扑通扑通'], gain_db: -9 },
      { effect_id: 'footsteps', label_zh: '木地板脚步声', kws: ['脚步', '走近', '走了过来', '步声'], gain_db: -10 },
      { effect_id: 'applause', label_zh: '剧场掌声', kws: ['掌声', '鼓掌', '喝彩'], gain_db: -12 },
    ];
    const negations = ['没有听到', '没听到', '不要', '没有', '别'];
    for (const seg of segments) {
      for (const rule of demoRules) {
        const kw = rule.kws.find((k) => seg.text.includes(k));
        if (!kw) continue;
        const idx = seg.text.indexOf(kw);
        const prefix = seg.text.slice(Math.max(0, idx - 8), idx);
        const neg = negations.find((n) => prefix.includes(n));
        if (neg) {
          sfxSuppressed.push({
            position: seg.position,
            segment_id: seg.segment_id,
            effect_id: rule.effect_id,
            keyword: kw,
            negation: neg,
            reason: `命中否定词「${neg}」，拦截「${kw}」音效触发`,
          });
        } else {
          sfxEvents.push({
            position: seg.position,
            segment_id: seg.segment_id,
            effect_id: rule.effect_id,
            label_zh: rule.label_zh,
            source: 'rule_match',
            matched_keyword: kw,
            offset_ms: 0,
            start_ms: seg.start_ms,
            duration_ms: Math.min(1200, Math.max(200, totalDurationMs - seg.start_ms)),
            gain_db: rule.gain_db,
            reason: `规则匹配关键词「${kw}」→ ${rule.label_zh}`,
            asset_sha256: 'demo_cc0',
          });
        }
        break;
      }
    }
  }

  return {
    schema_version: 1,
    rule_version: 'v2',
    job_id: job.job_id,
    project_id: job.project_id,
    chapter_id: job.chapter_id,
    script_version: job.script_version,
    pace,
    sample_rate: sampleRate,
    total_frames: cursorFrames,
    total_duration_ms: totalDurationMs,
    segments,
    sfx: {
      enabled: sfx === 'on',
      mode: 'rule_match',
      rule_version: 'v2',
      catalog_count: 17,
      events: sfxEvents,
      suppressed: sfxSuppressed,
      warnings: [],
    },
  };
}
