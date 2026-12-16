import type { Emotion, SegmentType } from '../types/moduleA';
import type { ReviewDecisionPayload } from '../types/moduleB';
import type { ContentDifference } from '../types/moduleC';

/**
 * Slice a string using Unicode code-point indices (matching Python string indexing),
 * rather than JavaScript UTF-16 code unit indices.
 */
export function sliceUnicode(text: string, start: number, end: number): string {
  return Array.from(text).slice(start, end).join('');
}

export function unicodeLength(text: string): number {
  return Array.from(text).length;
}

/**
 * Format CER per Module C rules: null/undefined -> "未测", otherwise percentage.
 */
export function formatCer(cer: number | null | undefined): string {
  if (cer === null || cer === undefined || Number.isNaN(cer)) {
    return '未测';
  }
  return `${(cer * 100).toFixed(2)}%`;
}

/**
 * Format cosine similarity or margin as raw value (never percentage).
 */
export function formatCosine(value: number | null | undefined, digits = 4): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return '—';
  }
  return value.toFixed(digits);
}

/**
 * Format delta CER in percentage points (after - before).
 */
export function formatDeltaCer(delta: number | null | undefined): string {
  if (delta === null || delta === undefined || Number.isNaN(delta)) {
    return '—';
  }
  const pp = delta * 100;
  const sign = pp > 0 ? '+' : '';
  return `${sign}${pp.toFixed(2)} pp`;
}

export function formatDeltaCosine(delta: number | null | undefined): string {
  if (delta === null || delta === undefined || Number.isNaN(delta)) {
    return '—';
  }
  const sign = delta > 0 ? '+' : '';
  return `${sign}${delta.toFixed(4)}`;
}

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || Number.isNaN(seconds)) {
    return '—';
  }
  return `${seconds.toFixed(2)}s`;
}

export function formatPosition(position: number): string {
  return String(position + 1).padStart(2, '0');
}

export function shortId(id: string | null | undefined, len = 8): string {
  if (!id) return '—';
  return id.length <= len ? id : `${id.slice(0, len)}…`;
}

export const EMOTION_LABELS: Record<Emotion, string> = {
  neutral: '平静 (neutral)',
  happy: '喜悦 (happy)',
  sad: '悲伤 (sad)',
  angry: '愤怒 (angry)',
  fearful: '恐惧 (fearful)',
  surprised: '惊讶 (surprised)',
};

export const SEGMENT_TYPE_LABELS: Record<SegmentType, string> = {
  narration: '旁白',
  dialogue: '对白',
};

export const ISSUE_LABELS: Record<string, string> = {
  pass: '通过',
  omission: '疑似漏读',
  repetition: '疑似重复',
  insertion: '疑似多读',
  substitution: '疑似错读',
  role_confusion: '角色混淆 / 串角',
  speaker_mismatch: '说话人不匹配',
  insufficient_audio: '音频证据不足',
  uncalibrated: '未标定阈值（待人工）',
  clipping: '疑似削波失真',
  asr_error: '转写异常',
  empty_transcript: '空转写',
  text_changed: '合成文本已调整',
};

export const STATE_LABELS: Record<string, string> = {
  pending: '待处理',
  analyzing: '分析中',
  ready: '已就绪',
  failed: '失败',
  queued: '排队中',
  running: '合成中',
  awaiting_review: '待质检/审核',
  manual_review: '待人工复核',
  completed: '已完成',
  cancelled: '已取消',
  review: '待审核',
  accepted: '已通过',
  manual: '待人工',
};

export interface RetryDraft {
  field: 'speed' | 'instruction' | 'synthesis_text';
  speed: number;
  instruction: string;
  synthesis_text: string;
  reason: string;
}

export interface RetryCurrentOptions {
  attempt: number;
  speed: number;
  instruction: string;
  synthesis_text: string;
}

export function validateRetryPayload(
  current: RetryCurrentOptions,
  draft: RetryDraft
): { valid: true; payload: ReviewDecisionPayload } | { valid: false; error: string } {
  if (current.attempt >= 2) {
    return { valid: false, error: '当前尝试号已达上限 (attempt=2)，不能继续重试，请使用通过或转人工' };
  }

  const base: ReviewDecisionPayload = {
    action: 'retry',
    reason: draft.reason.trim() || '人工指定重试调整',
  };

  if (draft.field === 'speed') {
    if (Number.isNaN(draft.speed) || draft.speed < 0.5 || draft.speed > 2.0) {
      return { valid: false, error: '语速须在 0.5 ～ 2.0 之间' };
    }
    if (Math.abs(draft.speed - current.speed) < 1e-6) {
      return { valid: false, error: '重试语速必须与当前语速不同' };
    }
    return { valid: true, payload: { ...base, speed: Number(draft.speed.toFixed(2)) } };
  }

  if (draft.field === 'instruction') {
    const val = draft.instruction.trim();
    if (!val) {
      return { valid: false, error: '朗读指令不能为空' };
    }
    if (val === current.instruction.trim()) {
      return { valid: false, error: '新的朗读指令必须与当前设置不同' };
    }
    return { valid: true, payload: { ...base, instruction: val } };
  }

  const textVal = draft.synthesis_text.trim();
  if (!textVal) {
    return { valid: false, error: '合成文本不能为空' };
  }
  if (textVal === current.synthesis_text.trim()) {
    return { valid: false, error: '新的合成文本必须与当前文本不同' };
  }
  return { valid: true, payload: { ...base, synthesis_text: textVal } };
}

export interface DiffSpan {
  text: string;
  kind: 'equal' | 'deletion' | 'insertion' | 'substitution';
  possibleRepeat?: boolean;
}

/**
 * Build aligned highlighted spans for normalizedExpected (ref) and normalizedTranscript (hyp)
 * using 0-based half-open code-point intervals from Module C's content_check.differences.
 */
export function buildDiffSpans(
  normalizedExpected: string,
  normalizedTranscript: string,
  differences: ContentDifference[] = []
): { refSpans: DiffSpan[]; hypSpans: DiffSpan[] } {
  const refChars = Array.from(normalizedExpected);
  const hypChars = Array.from(normalizedTranscript);

  if (!differences.length) {
    return {
      refSpans: refChars.length ? [{ text: normalizedExpected, kind: 'equal' }] : [],
      hypSpans: hypChars.length ? [{ text: normalizedTranscript, kind: 'equal' }] : [],
    };
  }

  const refSorted = [...differences].sort((a, b) => a.ref_start - b.ref_start);
  const hypSorted = [...differences].sort((a, b) => a.hyp_start - b.hyp_start);

  const refSpans: DiffSpan[] = [];
  let refCursor = 0;
  for (const d of refSorted) {
    if (d.ref_start > refCursor) {
      refSpans.push({
        text: refChars.slice(refCursor, d.ref_start).join(''),
        kind: 'equal',
      });
    }
    if (d.ref_end > d.ref_start) {
      refSpans.push({
        text: refChars.slice(d.ref_start, d.ref_end).join(''),
        kind: d.type === 'substitution' ? 'substitution' : 'deletion',
      });
    }
    refCursor = Math.max(refCursor, d.ref_end);
  }
  if (refCursor < refChars.length) {
    refSpans.push({
      text: refChars.slice(refCursor).join(''),
      kind: 'equal',
    });
  }

  const hypSpans: DiffSpan[] = [];
  let hypCursor = 0;
  for (const d of hypSorted) {
    if (d.hyp_start > hypCursor) {
      hypSpans.push({
        text: hypChars.slice(hypCursor, d.hyp_start).join(''),
        kind: 'equal',
      });
    }
    if (d.hyp_end > d.hyp_start) {
      hypSpans.push({
        text: hypChars.slice(d.hyp_start, d.hyp_end).join(''),
        kind: d.type === 'substitution' ? 'substitution' : 'insertion',
        possibleRepeat: Boolean(d.possible_repeat),
      });
    }
    hypCursor = Math.max(hypCursor, d.hyp_end);
  }
  if (hypCursor < hypChars.length) {
    hypSpans.push({
      text: hypChars.slice(hypCursor).join(''),
      kind: 'equal',
    });
  }

  return { refSpans, hypSpans };
}
