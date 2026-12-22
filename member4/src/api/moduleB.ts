import { requestJson } from './client';
import { getBaseUrls, type ServiceConfig } from './config';
import { demoStore } from './demoStore';
import type {
  BindingsMap,
  ExportPace,
  ExportSfxMode,
  ExportTimelineResponse,
  HealthB,
  JobListResponse,
  JobStatusResponse,
  JobSubmission,
  JobSubmitResponse,
  ReviewDecisionPayload,
  VoiceProfile,
} from '../types/moduleB';
import { getDemoWavUrl } from '../utils/audioSynth';

export async function probeHealthB(config: ServiceConfig): Promise<HealthB> {
  const base = getBaseUrls(config).b;
  return requestJson<HealthB>(`${base}/health`, { timeoutMs: 4000 });
}

export async function getHealthB(config: ServiceConfig): Promise<HealthB> {
  if (config.dataMode === 'demo') return demoStore.getHealthB();
  return probeHealthB(config);
}

export async function listVoices(config: ServiceConfig): Promise<VoiceProfile[]> {
  if (config.dataMode === 'demo') return demoStore.listVoices();
  const base = getBaseUrls(config).b;
  return requestJson<VoiceProfile[]>(`${base}/voices`);
}

export function getVoicePreviewUrl(config: ServiceConfig, voiceId: string): string {
  if (config.dataMode === 'demo') {
    return getDemoWavUrl(`voice-preview-${voiceId}`, 2.5, voiceId === 'narrator' ? 210 : 280);
  }
  const base = getBaseUrls(config).b;
  return `${base}/voices/${encodeURIComponent(voiceId)}/preview`;
}

export async function getBindings(config: ServiceConfig, projectId: string): Promise<BindingsMap> {
  if (config.dataMode === 'demo') return demoStore.getBindings(projectId);
  const base = getBaseUrls(config).b;
  return requestJson<BindingsMap>(`${base}/projects/${encodeURIComponent(projectId)}/bindings`);
}

export async function putBinding(
  config: ServiceConfig,
  projectId: string,
  characterId: string,
  voiceId: string
): Promise<{ voice_id: string }> {
  if (config.dataMode === 'demo') return demoStore.putBinding(projectId, characterId, voiceId);
  const base = getBaseUrls(config).b;
  return requestJson<{ voice_id: string }>(
    `${base}/projects/${encodeURIComponent(projectId)}/bindings/${encodeURIComponent(characterId)}`,
    {
      method: 'PUT',
      body: JSON.stringify({ voice_id: voiceId }),
    }
  );
}

export async function submitChapterJob(
  config: ServiceConfig,
  chapterId: string,
  expectedVersion: number
): Promise<JobSubmitResponse> {
  if (config.dataMode === 'demo') return demoStore.submitChapterJob(chapterId, expectedVersion);
  const base = getBaseUrls(config).b;
  return requestJson<JobSubmitResponse>(
    `${base}/chapters/${encodeURIComponent(chapterId)}/jobs?expected_version=${expectedVersion}`,
    {
      method: 'POST',
      timeoutMs: 30000,
    }
  );
}

export async function submitJob(
  config: ServiceConfig,
  submission: JobSubmission
): Promise<JobSubmitResponse> {
  if (config.dataMode === 'demo') return demoStore.submitJob(submission);
  const base = getBaseUrls(config).b;
  return requestJson<JobSubmitResponse>(`${base}/jobs`, {
    method: 'POST',
    body: JSON.stringify(submission),
    timeoutMs: 30000,
  });
}

export async function listJobs(
  config: ServiceConfig,
  limit = 50
): Promise<JobListResponse> {
  if (config.dataMode === 'demo') return demoStore.listBJobSummaries();
  const base = getBaseUrls(config).b;
  return requestJson<JobListResponse>(`${base}/jobs?limit=${limit}`);
}

export async function getJobStatus(
  config: ServiceConfig,
  jobId: string
): Promise<JobStatusResponse> {
  if (config.dataMode === 'demo') return demoStore.getBJob(jobId);
  const base = getBaseUrls(config).b;
  return requestJson<JobStatusResponse>(`${base}/jobs/${encodeURIComponent(jobId)}`);
}

export async function cancelJob(
  config: ServiceConfig,
  jobId: string
): Promise<{ job_id: string; cancel_requested: boolean }> {
  if (config.dataMode === 'demo') return demoStore.cancelBJob(jobId);
  const base = getBaseUrls(config).b;
  return requestJson<{ job_id: string; cancel_requested: boolean }>(
    `${base}/jobs/${encodeURIComponent(jobId)}/cancel`,
    { method: 'POST' }
  );
}

export async function resumeJob(config: ServiceConfig, jobId: string): Promise<{ job_id: string }> {
  if (config.dataMode === 'demo') return demoStore.resumeBJob(jobId);
  const base = getBaseUrls(config).b;
  return requestJson<{ job_id: string }>(`${base}/jobs/${encodeURIComponent(jobId)}/resume`, {
    method: 'POST',
  });
}

export async function submitSegmentReview(
  config: ServiceConfig,
  jobId: string,
  position: number,
  attempt: number,
  decision: ReviewDecisionPayload
): Promise<{ job_id: string }> {
  if (config.dataMode === 'demo') return demoStore.submitBReview(jobId, position, attempt, decision);
  const base = getBaseUrls(config).b;
  return requestJson<{ job_id: string }>(
    `${base}/jobs/${encodeURIComponent(jobId)}/segments/${position}/review/${attempt}`,
    {
      method: 'POST',
      body: JSON.stringify(decision),
    }
  );
}

export function resolveCandidateAudioUrl(config: ServiceConfig, candidateUrl: string): string {
  if (!candidateUrl) return '';
  if (config.dataMode === 'demo' || candidateUrl.startsWith('blob:') || candidateUrl.startsWith('data:')) {
    return candidateUrl;
  }
  if (/^https?:\/\//i.test(candidateUrl)) {
    return candidateUrl;
  }
  const base = getBaseUrls(config).b;
  return `${base}${candidateUrl.startsWith('/') ? '' : '/'}${candidateUrl}`;
}

export function getExportUrl(
  config: ServiceConfig,
  jobId: string,
  format: 'wav' | 'mp3' | 'srt',
  pace: ExportPace = 'fixed',
  sfx: ExportSfxMode = 'off'
): string {
  if (config.dataMode === 'demo') {
    if (format === 'srt') {
      return demoStore.getBExportSrtUrl(jobId, pace);
    }
    const timeline = demoStore.getBExportTimeline(jobId, pace, sfx);
    const sec = Math.max(1, timeline.total_duration_ms / 1000);
    return getDemoWavUrl(
      `export-${jobId}-${format}-${pace}-${sfx}`,
      sec,
      sfx === 'on' ? 270 : pace === 'dynamic' ? 255 : 240
    );
  }
  const base = getBaseUrls(config).b;
  const basePath = `${base}/jobs/${encodeURIComponent(jobId)}/export/${format}`;
  const params = new URLSearchParams();
  if (pace !== 'fixed' || format === 'srt') {
    params.set('pace', pace);
  }
  if (sfx === 'on' && format !== 'srt') {
    params.set('sfx', 'on');
  }
  const qs = params.toString();
  return qs ? `${basePath}?${qs}` : basePath;
}

export async function getExportTimeline(
  config: ServiceConfig,
  jobId: string,
  pace: ExportPace = 'fixed',
  signal?: AbortSignal,
  sfx: ExportSfxMode = 'off'
): Promise<ExportTimelineResponse> {
  if (config.dataMode === 'demo') {
    return demoStore.getBExportTimeline(jobId, pace, sfx);
  }
  const base = getBaseUrls(config).b;
  const params = new URLSearchParams({ pace });
  if (sfx === 'on') {
    params.set('sfx', 'on');
  }
  return requestJson<ExportTimelineResponse>(
    `${base}/jobs/${encodeURIComponent(jobId)}/export/timeline?${params.toString()}`,
    { signal, timeoutMs: 20000 }
  );
}
