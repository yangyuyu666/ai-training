import type { ScriptResponse, Segment } from '../types/moduleA';
import type { JobSubmission } from '../types/moduleB';
import type { QualityJob, QualitySegmentSummary, SegmentHistoryResponse } from '../types/moduleC';

export function downloadJson(filename: string, data: unknown): void {
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json;charset=utf-8' });
  triggerDownload(blob, filename);
}

export function downloadText(filename: string, content: string, mime = 'text/plain;charset=utf-8'): void {
  const blob = new Blob([content], { type: mime });
  triggerDownload(blob, filename);
}

function triggerDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/**
 * Convert Module A's chapter script into Module B's POST /jobs payload,
 * skipping speakable=false segments and preserving ordinal order.
 */
export function buildBJobSubmission(script: ScriptResponse, requireReview = true): {
  submission: JobSubmission;
  skippedCount: number;
  unreviewedSegments: Segment[];
} {
  const sorted = [...script.segments].sort((a, b) => a.ordinal - b.ordinal);
  const speakable = sorted.filter((s) => s.speakable && s.text.trim().length > 0);
  const unreviewedSegments = speakable.filter((s) => s.needs_review);

  const submission: JobSubmission = {
    project_id: script.project_id,
    script_version: script.script_version,
    require_review: requireReview,
    segments: speakable.map((seg) => ({
      segment_id: seg.id,
      character_id: seg.character_id,
      text: seg.text,
      emotion: seg.emotion,
      intensity: seg.intensity,
      delivery: seg.instruction.trim() ? { instruction: seg.instruction } : undefined,
    })),
  };

  return {
    submission,
    skippedCount: sorted.length - speakable.length,
    unreviewedSegments,
  };
}

function escapeCsv(val: unknown): string {
  const str = val === null || val === undefined ? '' : String(val);
  if (/[",\r\n]/.test(str)) {
    return `"${str.replace(/"/g, '""')}"`;
  }
  return str;
}

/**
 * Export Quality Audit CSV following C10 specification:
 * 0-based position & attempt, all candidates for current job, BOM-prefixed UTF-8.
 */
export function exportQualityCsv(
  job: QualityJob,
  segments: QualitySegmentSummary[],
  histories: Record<number, SegmentHistoryResponse>,
  localNotes: Record<string, string>
): void {
  const headers = [
    'job_id',
    'position',
    'attempt',
    'is_active_attempt',
    'segment_id',
    'character_id',
    'segment_state',
    'issue',
    'suggestion',
    'self_similarity',
    'margin',
    'cer',
    'diagnostic_only',
    'short_context_status',
    'expected_text',
    'transcript',
    'latest_review_status',
    'latest_review_action',
    'local_note',
  ];

  const rows: string[] = [headers.map(escapeCsv).join(',')];

  for (const seg of segments) {
    const hist = histories[seg.position];
    const attempts = hist?.attempts ?? [];
    if (!attempts.length) {
      rows.push(
        [
          job.job_id,
          seg.position,
          seg.attempt,
          'true',
          seg.segment_id,
          seg.character_id,
          seg.state,
          seg.issue ?? '',
          seg.suggestion ?? '',
          seg.self_similarity ?? '',
          seg.margin ?? '',
          seg.cer ?? '',
          '',
          seg.short_context_status ?? '',
          seg.text,
          '',
          '',
          '',
          '',
        ]
          .map(escapeCsv)
          .join(',')
      );
      continue;
    }

    for (const att of attempts) {
      const reviewForAttempt = [...(hist?.reviews ?? [])]
        .reverse()
        .find((r) => r.attempt === att.attempt);
      const noteKey = `${job.job_id}:${seg.position}:${att.attempt}:${att.audio_sha256 || 'none'}`;
      const identity = att.quality?.identity;
      const content = att.quality?.content_check;
      const sc = att.quality?.short_context;
      rows.push(
        [
          job.job_id,
          seg.position,
          att.attempt,
          att.attempt === seg.attempt ? 'true' : 'false',
          seg.segment_id,
          seg.character_id,
          seg.state,
          att.decision?.issue ?? seg.issue ?? '',
          att.decision?.payload?.action ?? seg.suggestion ?? '',
          identity?.self_similarity ?? '',
          identity?.margin ?? '',
          content?.cer ?? '',
          content?.diagnostic_only ? 'true' : 'false',
          sc?.status ?? '',
          att.candidate?.text ?? seg.text,
          content?.transcript ?? '',
          reviewForAttempt?.status ?? '',
          reviewForAttempt?.payload?.action ?? '',
          localNotes[noteKey] ?? '',
        ]
          .map(escapeCsv)
          .join(',')
      );
    }
  }

  const csvContent = '\uFEFF' + rows.join('\r\n');
  downloadText(`quality-report-${job.job_id.slice(0, 10)}.csv`, csvContent, 'text/csv;charset=utf-8');
}
