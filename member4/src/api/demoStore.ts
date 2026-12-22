import { ApiError } from './client';
import {
  DEMO_DRIFT_TIMELINE,
  DEMO_QUALITY_HISTORIES,
  DEMO_QUALITY_JOBS,
  DEMO_VOICES,
  createInitialDemoBJobs,
  createInitialDemoBindings,
  createInitialDemoChapters,
  createInitialDemoCharacters,
  createInitialDemoProjects,
  createInitialDemoRevisions,
  createInitialDemoScripts,
} from './demoData';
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
  Segment,
  SegmentPatchPayload,
  SegmentPatchResponse,
} from '../types/moduleA';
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
import type {
  CompareResponse,
  DriftTimelineResponse,
  HealthC,
  QualityJob,
  QualityJobsResponse,
  QualitySegmentsResponse,
  SegmentHistoryResponse,
} from '../types/moduleC';
import { getDemoWavUrl } from '../utils/audioSynth';
import { buildDemoTimeline, buildSrtFromTimeline } from '../utils/timeline';

function genId(): string {
  const bytes = new Uint8Array(16);
  if (typeof crypto !== 'undefined' && crypto.getRandomValues) {
    crypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < 16; i++) bytes[i] = Math.floor(Math.random() * 256);
  }
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
}

function splitDemoChapters(projectId: string, text: string): Chapter[] {
  const chars = Array.from(text);
  const lines = text.split(/\n/);
  const chapters: Chapter[] = [];
  let offset = 0;
  let currentStart = 0;
  let currentTitle = '正文';
  let foundAnyHeading = false;

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const lineLen = Array.from(line).length;
    const trimmed = line.trim();
    const isHeading = /^第[一二三四五六七八九十百千万0-9]+[章节回]/.test(trimmed);
    if (isHeading && i > 0 && offset > currentStart) {
      chapters.push({
        id: genId(),
        project_id: projectId,
        ordinal: chapters.length + 1,
        title: currentTitle,
        start: currentStart,
        end: offset,
        status: 'pending',
        error: null,
        script_version: 0,
        summary: '',
      });
      currentStart = offset;
      currentTitle = trimmed;
      foundAnyHeading = true;
    } else if (isHeading && !foundAnyHeading && offset === 0) {
      currentTitle = trimmed;
      foundAnyHeading = true;
    } else if (isHeading && !foundAnyHeading && offset > 0) {
      chapters.push({
        id: genId(),
        project_id: projectId,
        ordinal: 1,
        title: '序言',
        start: 0,
        end: offset,
        status: 'pending',
        error: null,
        script_version: 0,
        summary: '',
      });
      currentStart = offset;
      currentTitle = trimmed;
      foundAnyHeading = true;
    }
    offset += lineLen + (i < lines.length - 1 ? 1 : 0);
  }

  chapters.push({
    id: genId(),
    project_id: projectId,
    ordinal: chapters.length + 1,
    title: currentTitle,
    start: currentStart,
    end: chars.length,
    status: 'pending',
    error: null,
    script_version: 0,
    summary: '',
  });
  return chapters;
}

class DemoStore {
  projects: ProjectDetail[] = createInitialDemoProjects();
  chaptersByProject: Record<string, Chapter[]> = createInitialDemoChapters();
  charactersByProject: Record<string, Character[]> = createInitialDemoCharacters();
  scriptsByChapter: Record<string, ScriptResponse> = createInitialDemoScripts();
  revisionsByChapter: Record<string, ChapterRevision[]> = createInitialDemoRevisions();

  voices: VoiceProfile[] = [...DEMO_VOICES];
  bindingsByProject: Record<string, BindingsMap> = createInitialDemoBindings();
  bJobs: Record<string, JobStatusResponse> = createInitialDemoBJobs();

  qualityJobs: QualityJob[] = [...DEMO_QUALITY_JOBS];
  qualityHistories: Record<string, SegmentHistoryResponse[]> = DEMO_QUALITY_HISTORIES;
  driftTimeline: DriftTimelineResponse = DEMO_DRIFT_TIMELINE;

  reset() {
    this.projects = createInitialDemoProjects();
    this.chaptersByProject = createInitialDemoChapters();
    this.charactersByProject = createInitialDemoCharacters();
    this.scriptsByChapter = createInitialDemoScripts();
    this.revisionsByChapter = createInitialDemoRevisions();
    this.bindingsByProject = createInitialDemoBindings();
    this.bJobs = createInitialDemoBJobs();
  }

  // ---- Module A ----
  getHealthA(): HealthA {
    return {
      status: 'ok',
      llm_configured: true,
      llm_model: 'qwen4-max (演练模式)',
      version: '0.1.0',
    };
  }

  listProjects(): ProjectSummary[] {
    return this.projects.map((p) => ({
      id: p.id,
      title: p.title,
      created_at: p.created_at,
      source_encoding: p.source_encoding,
      character_count: Array.from(p.source_text).length,
    }));
  }

  getProject(id: string): ProjectDetail {
    const p = this.projects.find((item) => item.id === id);
    if (!p) throw new ApiError(404, 'NOT_FOUND', '请求的项目不存在');
    return p;
  }

  importProject(title: string, text: string): ImportProjectResponse {
    const cleanTitle = title.trim();
    if (!cleanTitle || !text.trim()) {
      throw new ApiError(422, 'INVALID_TEXT', '小说名称或文本无效');
    }
    const id = genId();
    const project: ProjectDetail = {
      id,
      title: cleanTitle,
      source_text: text,
      source_encoding: 'unicode',
      created_at: new Date().toISOString(),
    };
    this.projects.unshift(project);
    const chapters = splitDemoChapters(id, text);
    this.chaptersByProject[id] = chapters;
    this.charactersByProject[id] = [
      { id: genId(), project_id: id, name: '旁白', description: '系统旁白', kind: 'narrator', aliases: [], version: 1 },
      { id: genId(), project_id: id, name: '未知', description: '待核对角色', kind: 'unknown', aliases: [], version: 1 },
    ];
    this.bindingsByProject[id] = {};
    return {
      id,
      title: cleanTitle,
      source_encoding: 'unicode',
      character_count: Array.from(text).length,
      chapters,
    };
  }

  listChapters(projectId: string): Chapter[] {
    this.getProject(projectId);
    return this.chaptersByProject[projectId] || [];
  }

  private findChapter(chapterId: string): { project: ProjectDetail; chapter: Chapter } {
    for (const p of this.projects) {
      const ch = (this.chaptersByProject[p.id] || []).find((c) => c.id === chapterId);
      if (ch) return { project: p, chapter: ch };
    }
    throw new ApiError(404, 'NOT_FOUND', '请求的章节不存在');
  }

  getChapter(chapterId: string): ChapterDetail {
    const { project, chapter } = this.findChapter(chapterId);
    const text = Array.from(project.source_text).slice(chapter.start, chapter.end).join('');
    return { ...chapter, text };
  }

  analyzeChapter(chapterId: string, expectedVersion: number, force: boolean): ScriptResponse {
    const { project, chapter } = this.findChapter(chapterId);
    if (chapter.script_version !== expectedVersion) {
      throw new ApiError(409, 'VERSION_CONFLICT', '剧本版本已更新，请刷新后重试');
    }
    if (chapter.script_version > 0 && !force) {
      throw new ApiError(409, 'SCRIPT_EXISTS', '该章已有剧本，若需整章覆盖请开启强制重新分析');
    }

    const chars = this.charactersByProject[project.id] || [];
    const narrator = chars.find((c) => c.kind === 'narrator')!;
    const people = chars.filter((c) => c.kind === 'person');
    const chapterText = Array.from(project.source_text).slice(chapter.start, chapter.end).join('');

    const segments: Segment[] = [];
    const parts = chapterText.split(/([“][^”]*[”])/g).filter((part) => part.length > 0);
    let cursor = chapter.start;
    let ordinal = 1;
    for (const rawPart of parts) {
      const len = Array.from(rawPart).length;
      const start = cursor;
      const end = cursor + len;
      cursor = end;
      const trimmed = rawPart.trim();
      const isQuote = trimmed.startsWith('“') && trimmed.endsWith('”');
      const speakableText = isQuote ? trimmed.slice(1, -1).trim() : trimmed;
      const charId = isQuote
        ? people[ordinal % Math.max(1, people.length)]?.id || chars.find((c) => c.kind === 'unknown')!.id
        : narrator.id;

      segments.push({
        id: genId(),
        chapter_id: chapter.id,
        ordinal: ordinal++,
        start,
        end,
        raw_text: rawPart,
        text: speakableText,
        type: isQuote ? 'dialogue' : 'narration',
        character_id: charId,
        emotion: isQuote ? 'angry' : 'neutral',
        intensity: isQuote ? 0.6 : 0.2,
        instruction: isQuote ? '带入角色情绪自然朗读' : '自然平稳叙述',
        needs_review: !isQuote && rawPart.includes('“'),
        review_reason: !isQuote && rawPart.includes('“') ? '引号未闭合，请检查边界' : '',
        annotation_source: 'llm',
        version: 1,
        speakable: Boolean(speakableText),
      });
    }

    chapter.script_version += 1;
    chapter.status = 'ready';
    chapter.error = null;
    chapter.summary = `演示分析生成：${chapter.title} 共拆分为 ${segments.length} 个片段。`;

    const script: ScriptResponse = {
      chapter_id: chapter.id,
      project_id: project.id,
      script_version: chapter.script_version,
      status: 'ready',
      error: null,
      summary: chapter.summary,
      analysis_meta: {
        model: 'qwen4-max (演练)',
        prompt_version: 'script-v1.6',
        batch_count: 1,
        elapsed_seconds: 1.15,
      },
      segments,
    };
    this.scriptsByChapter[chapter.id] = script;
    const revs = (this.revisionsByChapter[chapter.id] ||= []);
    revs.unshift({
      id: revs.length + 1,
      script_version: chapter.script_version,
      action: force ? 'reanalyze' : 'analyze',
      before: null,
      after: { segment_count: segments.length },
      changed_segment_ids: segments.map((s) => s.id),
      invalidated_segment_ids: [],
      created_at: new Date().toISOString(),
    });
    return structuredClone(script);
  }

  getScript(chapterId: string): ScriptResponse {
    const { chapter } = this.findChapter(chapterId);
    const script = this.scriptsByChapter[chapterId];
    if (!script) {
      return {
        chapter_id: chapter.id,
        project_id: chapter.project_id,
        script_version: chapter.script_version,
        status: chapter.status,
        error: chapter.error,
        summary: chapter.summary,
        analysis_meta: null,
        segments: [],
      };
    }
    return structuredClone(script);
  }

  patchSegment(segmentId: string, body: SegmentPatchPayload): SegmentPatchResponse {
    for (const script of Object.values(this.scriptsByChapter)) {
      const idx = script.segments.findIndex((s) => s.id === segmentId);
      if (idx === -1) continue;
      const seg = script.segments[idx];
      if (script.script_version !== body.expected_script_version) {
        throw new ApiError(409, 'VERSION_CONFLICT', '剧本版本已更新，请刷新后修改');
      }
      const chars = this.charactersByProject[script.project_id] || [];
      const targetCharId = body.character_id ?? seg.character_id;
      const targetChar = chars.find((c) => c.id === targetCharId);
      if (!targetChar) {
        throw new ApiError(422, 'CROSS_PROJECT_CHARACTER', '角色不存在或属于其他项目');
      }
      const targetType = body.type ?? seg.type;
      if (
        (targetType === 'narration' && targetChar.kind !== 'narrator') ||
        (targetType === 'dialogue' && targetChar.kind === 'narrator')
      ) {
        throw new ApiError(422, 'INVALID_CHARACTER_TYPE', '请同时设置相匹配的片段类型和角色');
      }

      const before = { ...seg };
      const updated: Segment = {
        ...seg,
        text: body.text !== undefined ? body.text : seg.text,
        type: targetType,
        character_id: targetCharId,
        emotion: body.emotion ?? seg.emotion,
        intensity: body.intensity ?? seg.intensity,
        instruction: body.instruction !== undefined ? body.instruction : seg.instruction,
        needs_review:
          targetChar.kind === 'unknown'
            ? true
            : body.needs_review !== undefined
              ? body.needs_review
              : seg.needs_review,
        review_reason:
          targetChar.kind === 'unknown'
            ? body.review_reason || '说话人尚未确定'
            : body.review_reason !== undefined
              ? body.review_reason
              : seg.review_reason,
      };
      updated.speakable = Boolean(updated.text.trim());

      const audioKeys: Array<keyof Segment> = [
        'text',
        'type',
        'character_id',
        'emotion',
        'intensity',
        'instruction',
      ];
      const anyChanged =
        audioKeys.some((k) => updated[k] !== seg[k]) ||
        updated.needs_review !== seg.needs_review ||
        updated.review_reason !== seg.review_reason;

      if (!anyChanged) {
        return {
          script_version: script.script_version,
          changed_segment_ids: [],
          segment: structuredClone(seg),
        };
      }

      const audioChanged = audioKeys.some((k) => updated[k] !== seg[k]);
      updated.version += 1;
      updated.annotation_source = 'human';
      script.segments[idx] = updated;
      script.script_version += 1;

      const { chapter } = this.findChapter(script.chapter_id);
      chapter.script_version = script.script_version;
      chapter.summary = '';

      const affected = audioChanged ? [updated.id] : [];
      const revs = (this.revisionsByChapter[chapter.id] ||= []);
      revs.unshift({
        id: revs.length + 1,
        script_version: script.script_version,
        action: 'edit_segment',
        before,
        after: { ...updated },
        changed_segment_ids: affected,
        invalidated_segment_ids: [],
        created_at: new Date().toISOString(),
      });

      return {
        script_version: script.script_version,
        changed_segment_ids: affected,
        segment: structuredClone(updated),
      };
    }
    throw new ApiError(404, 'NOT_FOUND', '片段不存在');
  }

  listCharacters(projectId: string): Character[] {
    this.getProject(projectId);
    return structuredClone(this.charactersByProject[projectId] || []);
  }

  createCharacter(projectId: string, body: CharacterCreatePayload): Character {
    const existing = this.charactersByProject[projectId] || [];
    const name = body.name.trim();
    const aliases = Array.from(new Set(body.aliases.map((a) => a.trim()).filter(Boolean)));
    if (aliases.includes(name)) {
      throw new ApiError(422, 'INVALID_ALIAS', '别名不能和正式姓名相同');
    }
    const used = new Set<string>();
    for (const c of existing) {
      used.add(c.name);
      c.aliases.forEach((a) => used.add(a));
    }
    if (used.has(name) || aliases.some((a) => used.has(a))) {
      throw new ApiError(409, 'CHARACTER_NAME_CONFLICT', '姓名或别名已属于其他角色');
    }
    const created: Character = {
      id: genId(),
      project_id: projectId,
      name,
      description: body.description.trim(),
      kind: 'person',
      aliases,
      version: 1,
    };
    existing.push(created);
    this.charactersByProject[projectId] = existing;
    return structuredClone(created);
  }

  patchCharacter(characterId: string, body: CharacterPatchPayload): Character {
    for (const list of Object.values(this.charactersByProject)) {
      const idx = list.findIndex((c) => c.id === characterId);
      if (idx === -1) continue;
      const person = list[idx];
      if (person.kind !== 'person') {
        throw new ApiError(422, 'RESERVED_CHARACTER', '系统旁白和未知角色不可修改');
      }
      if (person.version !== body.expected_version) {
        throw new ApiError(409, 'VERSION_CONFLICT', '角色版本已变化，请刷新后重试');
      }
      const nextName = (body.name ?? person.name).trim();
      const nextAliases = Array.from(
        new Set((body.aliases ?? person.aliases).map((a) => a.trim()).filter(Boolean))
      );
      if (nextAliases.includes(nextName)) {
        throw new ApiError(422, 'INVALID_ALIAS', '别名不能和正式姓名相同');
      }
      const used = new Set<string>();
      for (const c of list) {
        if (c.id === person.id) continue;
        used.add(c.name);
        c.aliases.forEach((a) => used.add(a));
      }
      if (used.has(nextName) || nextAliases.some((a) => used.has(a))) {
        throw new ApiError(409, 'CHARACTER_NAME_CONFLICT', '姓名或别名已属于其他角色');
      }
      const next: Character = {
        ...person,
        name: nextName,
        description: body.description !== undefined ? body.description.trim() : person.description,
        aliases: nextAliases,
        version: person.version + 1,
      };
      list[idx] = next;
      return structuredClone(next);
    }
    throw new ApiError(404, 'NOT_FOUND', '角色不存在');
  }

  getChanges(chapterId: string, sinceVersion: number): ChapterChanges {
    const { chapter } = this.findChapter(chapterId);
    if (sinceVersion > chapter.script_version) {
      throw new ApiError(422, 'INVALID_VERSION', '查询版本不能大于当前版本');
    }
    const revs = (this.revisionsByChapter[chapterId] || []).filter(
      (r) => r.script_version > sinceVersion
    );
    const invalidated = new Set<string>();
    const changed = new Set<string>();
    for (const r of revs) {
      r.invalidated_segment_ids.forEach((id) => invalidated.add(id));
      r.changed_segment_ids.forEach((id) => changed.add(id));
    }
    invalidated.forEach((id) => changed.delete(id));
    return {
      chapter_id: chapterId,
      script_version: chapter.script_version,
      changed_segment_ids: Array.from(changed).sort(),
      invalidated_segment_ids: Array.from(invalidated).sort(),
    };
  }

  getHistory(chapterId: string): ChapterRevision[] {
    this.findChapter(chapterId);
    return structuredClone(this.revisionsByChapter[chapterId] || []);
  }

  // ---- Module B ----
  getHealthB(): HealthB {
    return {
      database: 'ready',
      worker: true,
      inference_pid: 14820,
      idle_seconds: 12.4,
      model_files: true,
      ffmpeg: true,
    };
  }

  listVoices(): VoiceProfile[] {
    return this.voices;
  }

  getBindings(projectId: string): BindingsMap {
    return { ...(this.bindingsByProject[projectId] || {}) };
  }

  putBinding(projectId: string, characterId: string, voiceId: string): { voice_id: string } {
    if (!this.voices.some((v) => v.voice_id === voiceId)) {
      throw new ApiError(404, 'NOT_FOUND', '音色档案不存在');
    }
    const map = (this.bindingsByProject[projectId] ||= {});
    map[characterId] = voiceId;
    return { voice_id: voiceId };
  }

  submitChapterJob(chapterId: string, expectedVersion: number): JobSubmitResponse {
    const script = this.getScript(chapterId);
    if (script.status !== 'ready' || script.script_version !== expectedVersion) {
      throw new ApiError(409, 'SCRIPT_CONFLICT', '剧本未就绪或版本已变化，请刷新章节');
    }
    const speakable = script.segments.filter((s) => s.speakable && s.text.trim());
    const unreviewed = speakable.find((s) => s.needs_review);
    if (unreviewed) {
      throw new ApiError(409, 'NEEDS_REVIEW', `请先在 A 模块复核片段 ${unreviewed.ordinal}`);
    }
    return this.submitJob(
      {
        project_id: script.project_id,
        script_version: expectedVersion,
        require_review: true,
        segments: speakable.map((s) => ({
          segment_id: s.id,
          character_id: s.character_id,
          text: s.text,
          emotion: s.emotion,
          intensity: s.intensity,
          delivery: s.instruction.trim() ? { instruction: s.instruction } : undefined,
        })),
      },
      chapterId
    );
  }

  submitJob(submission: JobSubmission, chapterId: string | null = null): JobSubmitResponse {
    const bindings = this.bindingsByProject[submission.project_id] || {};
    for (const seg of submission.segments) {
      if (!bindings[seg.character_id]) {
        throw new ApiError(422, 'MISSING_BINDING', `请先为角色 ${seg.character_id} 绑定音色`);
      }
    }
    const jobId = `b_demo_${genId().slice(0, 12)}`;
    const requireReview = submission.require_review ?? true;
    const job: JobStatusResponse = {
      job_id: jobId,
      state: requireReview ? 'awaiting_review' : 'completed',
      cancel_requested: false,
      project_id: submission.project_id,
      chapter_id: chapterId,
      script_version: submission.script_version,
      error: null,
      metrics: {
        generated_candidates: submission.segments.length,
        cache_hits: 0,
        synthesis_seconds: Number((submission.segments.length * 2.1).toFixed(2)),
        generated_audio_seconds: Number((submission.segments.length * 1.9).toFixed(2)),
        rtf: 1.11,
        retry_synthesis_seconds: 0,
        peak_cuda_mib: 2120,
      },
      segments: submission.segments.map((seg, position) => {
        const voiceId = bindings[seg.character_id];
        return {
          position,
          state: requireReview ? 'review' : 'accepted',
          attempt: 0,
          input: { ...seg, voice_id: voiceId },
          candidates: [
            {
              attempt: 0,
              url: getDemoWavUrl(`${jobId}-${position}-0`, 2.0, 240 + position * 25),
              text: seg.text,
              synthesis_text: seg.text,
              character_id: seg.character_id,
              voice_id: voiceId,
              script_version: submission.script_version,
              speed: 1.0,
              cache_hit: false,
              elapsed_seconds: 2.1,
              duration_seconds: 1.9,
              review: requireReview ? null : { action: 'accept', reason: '自动通过' },
              review_history: requireReview ? [] : [{ action: 'accept', reason: '自动通过' }],
            },
          ],
        };
      }),
    };
    this.bJobs[jobId] = job;
    return { job_id: jobId };
  }

  listBJobs(): JobStatusResponse[] {
    return Object.values(this.bJobs).map((j) => structuredClone(j));
  }

  getBJob(jobId: string): JobStatusResponse {
    const job = this.bJobs[jobId];
    if (!job) throw new ApiError(404, 'NOT_FOUND', '任务不存在');
    return structuredClone(job);
  }

  cancelBJob(jobId: string): { job_id: string; cancel_requested: boolean } {
    const job = this.bJobs[jobId];
    if (!job) throw new ApiError(404, 'NOT_FOUND', '任务不存在');
    job.cancel_requested = true;
    job.state = 'cancelled';
    return { job_id: jobId, cancel_requested: true };
  }

  resumeBJob(jobId: string): { job_id: string } {
    const job = this.bJobs[jobId];
    if (!job) throw new ApiError(404, 'NOT_FOUND', '任务不存在');
    job.cancel_requested = false;
    this.refreshBJobState(job);
    return { job_id: jobId };
  }

  submitBReview(
    jobId: string,
    position: number,
    attempt: number,
    decision: ReviewDecisionPayload
  ): { job_id: string } {
    const job = this.bJobs[jobId];
    if (!job) throw new ApiError(404, 'NOT_FOUND', '任务不存在');
    const seg = job.segments.find((s) => s.position === position);
    if (!seg) throw new ApiError(404, 'NOT_FOUND', '片段不存在');
    const manualResolution = seg.state === 'manual' && decision.action === 'accept';
    if (job.cancel_requested || (seg.state !== 'review' && !manualResolution) || seg.attempt !== attempt) {
      throw new ApiError(409, 'REVIEW_CONFLICT', '当前候选不在待审核状态，请先刷新任务');
    }
    const cand = seg.candidates.find((c) => c.attempt === attempt);
    if (cand) {
      cand.review = decision;
      cand.review_history.push(decision);
    }
    if (decision.action === 'retry' && attempt < 2) {
      const nextAttempt = attempt + 1;
      seg.attempt = nextAttempt;
      seg.state = 'review';
      const nextText = decision.synthesis_text || cand?.synthesis_text || seg.input.text;
      const nextSpeed = decision.speed ?? cand?.speed ?? 1.0;
      seg.candidates.push({
        attempt: nextAttempt,
        url: getDemoWavUrl(`${jobId}-${position}-${nextAttempt}`, 2.1, 250 + nextAttempt * 20),
        text: seg.input.text,
        synthesis_text: nextText,
        character_id: seg.input.character_id,
        voice_id: seg.input.voice_id || 'narrator',
        script_version: job.script_version,
        speed: nextSpeed,
        cache_hit: false,
        elapsed_seconds: 2.35,
        duration_seconds: 2.05,
        review: null,
        review_history: [],
      });
      job.metrics.generated_candidates += 1;
      job.metrics.retry_synthesis_seconds = Number((job.metrics.retry_synthesis_seconds + 2.35).toFixed(2));
    } else {
      const selected = decision.selected_attempt ?? attempt;
      seg.attempt = selected;
      seg.state = decision.action === 'accept' ? 'accepted' : 'manual';
    }
    this.refreshBJobState(job);
    return { job_id: jobId };
  }

  private demoSrtUrls = new Map<string, string>();

  listBJobSummaries(): JobListResponse {
    const items = Object.values(this.bJobs)
      .reverse()
      .map((job) => {
        const firstText = (job.segments[0]?.input.text || '').trim();
        const previewText = firstText.length > 28 ? `${firstText.slice(0, 28)}…` : firstText;
        return {
          job_id: job.job_id,
          state: job.state,
          project_id: job.project_id,
          chapter_id: job.chapter_id,
          script_version: job.script_version,
          segment_count: job.segments.length,
          accepted_count: job.segments.filter((s) => s.state === 'accepted').length,
          preview_text: previewText,
        };
      });
    return { items };
  }

  getBExportTimeline(
    jobId: string,
    pace: ExportPace = 'fixed',
    sfx: ExportSfxMode = 'off'
  ): ExportTimelineResponse {
    const job = this.bJobs[jobId];
    if (!job) throw new ApiError(404, 'NOT_FOUND', '任务不存在');
    if (job.state !== 'completed') {
      throw new ApiError(409, 'JOB_NOT_COMPLETED', '任务尚未完成审核，无法导出时间轴');
    }
    const chars = this.charactersByProject[job.project_id] || [];
    const roleLookup: Record<string, string> = {};
    for (const ch of chars) {
      roleLookup[ch.id] = ch.name;
    }
    return buildDemoTimeline(job, pace, roleLookup, sfx);
  }

  getBExportSrtUrl(jobId: string, pace: ExportPace = 'fixed'): string {
    const key = `${jobId}:${pace}`;
    const existing = this.demoSrtUrls.get(key);
    if (existing) return existing;
    const timeline = this.getBExportTimeline(jobId, pace);
    const srt = buildSrtFromTimeline(timeline);
    const url =
      typeof URL !== 'undefined' && typeof URL.createObjectURL === 'function'
        ? URL.createObjectURL(new Blob([srt], { type: 'text/plain;charset=utf-8' }))
        : `data:text/plain;charset=utf-8,${encodeURIComponent(srt)}`;
    this.demoSrtUrls.set(key, url);
    return url;
  }

  private refreshBJobState(job: JobStatusResponse) {
    const states = new Set(job.segments.map((s) => s.state));
    if (job.cancel_requested) job.state = 'cancelled';
    else if (states.has('pending')) job.state = 'queued';
    else if (states.has('review')) job.state = 'awaiting_review';
    else if (states.has('manual')) job.state = 'manual_review';
    else job.state = 'completed';
  }

  // ---- Module C ----
  getHealthC(): HealthC {
    return { status: 'ok', jobs: this.qualityJobs.length };
  }

  listQualityJobs(): QualityJobsResponse {
    return { items: structuredClone(this.qualityJobs), limit: 50, offset: 0 };
  }

  getQualityJob(jobId: string): QualityJob {
    const found = this.qualityJobs.find((j) => j.job_id === jobId);
    if (!found) throw new ApiError(404, 'NOT_FOUND', '质检任务不存在');
    return structuredClone(found);
  }

  listQualitySegments(
    jobId: string,
    filters: { state?: string; character_id?: string; issue?: string }
  ): QualitySegmentsResponse {
    const list = this.qualityHistories[jobId];
    if (!list) throw new ApiError(404, 'NOT_FOUND', '质检任务不存在');
    const items = list
      .map((h) => h.segment)
      .filter((s) => {
        if (filters.state && s.state !== filters.state) return false;
        if (filters.character_id && s.character_id !== filters.character_id) return false;
        if (filters.issue && s.issue !== filters.issue) return false;
        return true;
      });
    return { total: items.length, items: structuredClone(items) };
  }

  getQualitySegmentHistory(jobId: string, position: number): SegmentHistoryResponse {
    const list = this.qualityHistories[jobId];
    if (!list) throw new ApiError(404, 'NOT_FOUND', '质检任务不存在');
    const found = list.find((h) => h.segment.position === position);
    if (!found) throw new ApiError(404, 'NOT_FOUND', '片段质检记录不存在');
    return structuredClone(found);
  }

  compareQualityAttempts(
    jobId: string,
    position: number,
    before = 0,
    after?: number
  ): CompareResponse {
    const hist = this.getQualitySegmentHistory(jobId, position);
    const byAttempt = new Map(hist.attempts.map((a) => [a.attempt, a]));
    const maxAtt = Math.max(...hist.attempts.map((a) => a.attempt));
    const targetAfter = after ?? maxAtt;
    const left = byAttempt.get(before);
    const right = byAttempt.get(targetAfter);
    if (!left || !right) throw new ApiError(404, 'NOT_FOUND', '候选版本不存在');
    if (targetAfter <= before) throw new ApiError(422, 'INVALID_COMPARE', '后版尝试号必须大于前版');

    const toMetric = (a: typeof left) => ({
      attempt: a.attempt,
      audio_url: a.audio_url,
      issue: a.decision?.issue ?? null,
      self_similarity: a.quality?.identity?.self_similarity ?? null,
      margin: a.quality?.identity?.margin ?? null,
      cer: a.quality?.content_check?.cer ?? null,
      transcript: a.quality?.content_check?.transcript ?? null,
      diagnostic_only: a.quality?.content_check?.diagnostic_only ?? false,
      identity_status: a.quality?.identity?.status,
      short_context: a.quality?.short_context ?? null,
      differences: a.quality?.content_check?.differences ?? [],
      error: a.error ?? null,
    });

    const mLeft = toMetric(left);
    const mRight = toMetric(right);

    const diff = (a: number | null, b: number | null) =>
      a === null || b === null ? null : b - a;

    return {
      segment: hist.segment,
      before: mLeft,
      after: mRight,
      delta: {
        self_similarity: diff(mLeft.self_similarity, mRight.self_similarity),
        margin: diff(mLeft.margin, mRight.margin),
        cer: diff(mLeft.cer, mRight.cer),
      },
      reviews: hist.reviews.filter((r) => r.attempt >= before && r.attempt < targetAfter),
    };
  }

  getDriftTimeline(projectId: string, characterId: string): DriftTimelineResponse {
    if (
      projectId === this.driftTimeline.project_id &&
      characterId === this.driftTimeline.character_id
    ) {
      return structuredClone(this.driftTimeline);
    }
    throw new ApiError(404, 'NOT_FOUND', '该角色尚无跨章声纹建档记录');
  }
}

export const demoStore = new DemoStore();
