import { requestJson } from './client';
import { getBaseUrls, type ServiceConfig } from './config';
import { demoStore } from './demoStore';
import type {
  Chapter,
  ChapterChanges,
  ChapterDetail,
  ChapterRevision,
  Character,
  CharacterCreatePayload,
  CharacterPatchPayload,
  HealthA,
  ImportProjectResponse,
  ProjectDetail,
  ProjectSummary,
  ScriptResponse,
  SegmentPatchPayload,
  SegmentPatchResponse,
} from '../types/moduleA';

export async function probeHealthA(config: ServiceConfig): Promise<HealthA> {
  const base = getBaseUrls(config).a;
  return requestJson<HealthA>(`${base}/health`, { timeoutMs: 4000 });
}

export async function getHealthA(config: ServiceConfig): Promise<HealthA> {
  if (config.dataMode === 'demo') return demoStore.getHealthA();
  return probeHealthA(config);
}

export async function listProjects(
  config: ServiceConfig,
  offset = 0,
  limit = 50
): Promise<ProjectSummary[]> {
  if (config.dataMode === 'demo') return demoStore.listProjects();
  const base = getBaseUrls(config).a;
  return requestJson<ProjectSummary[]>(`${base}/projects?offset=${offset}&limit=${limit}`);
}

export async function getProject(config: ServiceConfig, projectId: string): Promise<ProjectDetail> {
  if (config.dataMode === 'demo') return demoStore.getProject(projectId);
  const base = getBaseUrls(config).a;
  return requestJson<ProjectDetail>(`${base}/projects/${encodeURIComponent(projectId)}`);
}

export async function importTextProject(
  config: ServiceConfig,
  title: string,
  text: string
): Promise<ImportProjectResponse> {
  if (config.dataMode === 'demo') return demoStore.importProject(title, text);
  const base = getBaseUrls(config).a;
  return requestJson<ImportProjectResponse>(`${base}/projects/import`, {
    method: 'POST',
    body: JSON.stringify({ title, text }),
    timeoutMs: 30000,
  });
}

export async function importFileProject(
  config: ServiceConfig,
  file: File,
  title?: string
): Promise<ImportProjectResponse> {
  if (config.dataMode === 'demo') {
    const content = await file.text();
    const fallbackTitle = title?.trim() || file.name.replace(/\.txt$/i, '');
    return demoStore.importProject(fallbackTitle, content);
  }
  const base = getBaseUrls(config).a;
  const form = new FormData();
  form.append('file', file);
  if (title && title.trim()) {
    form.append('title', title.trim());
  }
  return requestJson<ImportProjectResponse>(`${base}/projects/import-file`, {
    method: 'POST',
    body: form,
    timeoutMs: 30000,
  });
}

export async function listChapters(config: ServiceConfig, projectId: string): Promise<Chapter[]> {
  if (config.dataMode === 'demo') return demoStore.listChapters(projectId);
  const base = getBaseUrls(config).a;
  return requestJson<Chapter[]>(`${base}/projects/${encodeURIComponent(projectId)}/chapters`);
}

export async function getChapter(config: ServiceConfig, chapterId: string): Promise<ChapterDetail> {
  if (config.dataMode === 'demo') return demoStore.getChapter(chapterId);
  const base = getBaseUrls(config).a;
  return requestJson<ChapterDetail>(`${base}/chapters/${encodeURIComponent(chapterId)}`);
}

export async function analyzeChapter(
  config: ServiceConfig,
  chapterId: string,
  expectedVersion: number,
  force = false
): Promise<ScriptResponse> {
  if (config.dataMode === 'demo') {
    return demoStore.analyzeChapter(chapterId, expectedVersion, force);
  }
  const base = getBaseUrls(config).a;
  return requestJson<ScriptResponse>(`${base}/chapters/${encodeURIComponent(chapterId)}/analyze`, {
    method: 'POST',
    body: JSON.stringify({ expected_version: expectedVersion, force }),
    timeoutMs: 300000, // 同步章节分析可能耗时数分钟
  });
}

export async function getChapterScript(
  config: ServiceConfig,
  chapterId: string
): Promise<ScriptResponse> {
  if (config.dataMode === 'demo') return demoStore.getScript(chapterId);
  const base = getBaseUrls(config).a;
  return requestJson<ScriptResponse>(`${base}/chapters/${encodeURIComponent(chapterId)}/script`);
}

export async function patchSegment(
  config: ServiceConfig,
  segmentId: string,
  payload: SegmentPatchPayload
): Promise<SegmentPatchResponse> {
  if (config.dataMode === 'demo') return demoStore.patchSegment(segmentId, payload);
  const base = getBaseUrls(config).a;
  return requestJson<SegmentPatchResponse>(`${base}/segments/${encodeURIComponent(segmentId)}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
}

export async function listCharacters(
  config: ServiceConfig,
  projectId: string
): Promise<Character[]> {
  if (config.dataMode === 'demo') return demoStore.listCharacters(projectId);
  const base = getBaseUrls(config).a;
  return requestJson<Character[]>(`${base}/projects/${encodeURIComponent(projectId)}/characters`);
}

export async function createCharacter(
  config: ServiceConfig,
  projectId: string,
  payload: CharacterCreatePayload
): Promise<Character> {
  if (config.dataMode === 'demo') return demoStore.createCharacter(projectId, payload);
  const base = getBaseUrls(config).a;
  return requestJson<Character>(`${base}/projects/${encodeURIComponent(projectId)}/characters`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function patchCharacter(
  config: ServiceConfig,
  characterId: string,
  payload: CharacterPatchPayload
): Promise<Character> {
  if (config.dataMode === 'demo') return demoStore.patchCharacter(characterId, payload);
  const base = getBaseUrls(config).a;
  return requestJson<Character>(`${base}/characters/${encodeURIComponent(characterId)}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
}

export async function getChapterChanges(
  config: ServiceConfig,
  chapterId: string,
  sinceVersion: number
): Promise<ChapterChanges> {
  if (config.dataMode === 'demo') return demoStore.getChanges(chapterId, sinceVersion);
  const base = getBaseUrls(config).a;
  return requestJson<ChapterChanges>(
    `${base}/chapters/${encodeURIComponent(chapterId)}/changes?since_version=${sinceVersion}`
  );
}

export async function getChapterHistory(
  config: ServiceConfig,
  chapterId: string,
  offset = 0,
  limit = 20
): Promise<ChapterRevision[]> {
  if (config.dataMode === 'demo') return demoStore.getHistory(chapterId);
  const base = getBaseUrls(config).a;
  return requestJson<ChapterRevision[]>(
    `${base}/chapters/${encodeURIComponent(chapterId)}/history?offset=${offset}&limit=${limit}`
  );
}
