import { requestJson } from './client';
import { getBaseUrls, type ServiceConfig } from './config';
import { demoStore } from './demoStore';
import type {
  CompareResponse,
  DriftTimelineResponse,
  HealthC,
  QualityJob,
  QualityJobsResponse,
  QualitySegmentsResponse,
  SegmentHistoryResponse,
  WorkbenchJobEntry,
} from '../types/moduleC';

export async function probeHealthC(config: ServiceConfig): Promise<HealthC> {
  const base = getBaseUrls(config).c;
  return requestJson<HealthC>(`${base}/health`, { timeoutMs: 4000 });
}

export async function getHealthC(config: ServiceConfig): Promise<HealthC> {
  if (config.dataMode === 'demo') return demoStore.getHealthC();
  return probeHealthC(config);
}

export async function listQualityJobs(
  config: ServiceConfig,
  limit = 50,
  offset = 0
): Promise<QualityJobsResponse> {
  if (config.dataMode === 'demo') return demoStore.listQualityJobs();
  const base = getBaseUrls(config).c;
  return requestJson<QualityJobsResponse>(`${base}/api/quality/jobs?limit=${limit}&offset=${offset}`);
}

export async function getQualityJob(config: ServiceConfig, jobId: string): Promise<QualityJob> {
  if (config.dataMode === 'demo') return demoStore.getQualityJob(jobId);
  const base = getBaseUrls(config).c;
  return requestJson<QualityJob>(`${base}/api/quality/jobs/${encodeURIComponent(jobId)}`);
}

export async function listQualitySegments(
  config: ServiceConfig,
  jobId: string,
  filters: { state?: string; character_id?: string; issue?: string; limit?: number; offset?: number } = {}
): Promise<QualitySegmentsResponse> {
  if (config.dataMode === 'demo') return demoStore.listQualitySegments(jobId, filters);
  const base = getBaseUrls(config).c;
  const params = new URLSearchParams();
  if (filters.state) params.set('state', filters.state);
  if (filters.character_id) params.set('character_id', filters.character_id);
  if (filters.issue) params.set('issue', filters.issue);
  params.set('limit', String(filters.limit ?? 200));
  params.set('offset', String(filters.offset ?? 0));
  return requestJson<QualitySegmentsResponse>(
    `${base}/api/quality/jobs/${encodeURIComponent(jobId)}/segments?${params.toString()}`
  );
}

export async function getQualitySegmentHistory(
  config: ServiceConfig,
  jobId: string,
  position: number
): Promise<SegmentHistoryResponse> {
  if (config.dataMode === 'demo') return demoStore.getQualitySegmentHistory(jobId, position);
  const base = getBaseUrls(config).c;
  return requestJson<SegmentHistoryResponse>(
    `${base}/api/quality/jobs/${encodeURIComponent(jobId)}/segments/${position}`
  );
}

export async function compareQualityAttempts(
  config: ServiceConfig,
  jobId: string,
  position: number,
  before = 0,
  after?: number
): Promise<CompareResponse> {
  if (config.dataMode === 'demo') {
    return demoStore.compareQualityAttempts(jobId, position, before, after);
  }
  const base = getBaseUrls(config).c;
  const params = new URLSearchParams({ before: String(before) });
  if (after !== undefined) params.set('after', String(after));
  return requestJson<CompareResponse>(
    `${base}/api/quality/jobs/${encodeURIComponent(jobId)}/segments/${position}/compare?${params.toString()}`
  );
}

export async function getDriftTimeline(
  config: ServiceConfig,
  projectId: string,
  characterId: string
): Promise<DriftTimelineResponse> {
  if (config.dataMode === 'demo') return demoStore.getDriftTimeline(projectId, characterId);
  const base = getBaseUrls(config).c;
  return requestJson<DriftTimelineResponse>(
    `${base}/api/quality/projects/${encodeURIComponent(projectId)}/characters/${encodeURIComponent(characterId)}/drift`
  );
}

export async function getWorkbenchCatalog(
  config: ServiceConfig
): Promise<{ jobs: WorkbenchJobEntry[] }> {
  if (config.dataMode === 'demo') {
    return {
      jobs: demoStore.qualityJobs.map((j) => ({
        job_id: j.job_id,
        mode: j.mode,
        state: j.state,
        project_id: null,
        chapter_id: null,
        ordinal: null,
        script_version: null,
        segment_count: j.segment_count,
        candidate_count: j.attempt_count,
        attention_count: j.manual_count,
        retry_count: j.retry_count,
        group: j.mode,
        name: j.mode === 'replay' ? '四角色演练' : '《迟到》离线快照',
        title: j.job_id.slice(0, 10),
      })),
    };
  }
  const base = getBaseUrls(config).c;
  return requestJson<{ jobs: WorkbenchJobEntry[] }>(`${base}/api/quality/workbench`);
}

export function resolveQualityAudioUrl(config: ServiceConfig, audioUrl: string | null | undefined): string {
  if (!audioUrl) return '';
  if (
    config.dataMode === 'demo' ||
    audioUrl.startsWith('blob:') ||
    audioUrl.startsWith('data:')
  ) {
    return audioUrl;
  }
  if (/^https?:\/\//i.test(audioUrl)) {
    if (config.connectionMode === 'proxy') {
      const bOrigin = config.directUrlB.replace(/\/+$/, '');
      if (bOrigin && audioUrl.startsWith(bOrigin + '/')) {
        return `/proxy/b${audioUrl.slice(bOrigin.length)}`;
      }
    }
    return audioUrl;
  }
  const base = getBaseUrls(config).c;
  return `${base}${audioUrl.startsWith('/') ? '' : '/'}${audioUrl}`;
}
