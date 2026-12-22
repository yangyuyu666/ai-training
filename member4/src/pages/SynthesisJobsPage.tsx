import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  FileAudio2,
  Lock,
  PauseCircle,
  Play,
  RefreshCw,
  Send,
  Upload,
} from 'lucide-react';
import { PRESET_LIVE_B_JOB_LABELS, useApp } from '../context/AppContext';
import {
  getChapterScript,
  listChapters,
  listCharacters,
  listProjects,
} from '../api/moduleA';
import {
  cancelJob,
  getBindings,
  getJobStatus,
  listJobs,
  resolveCandidateAudioUrl,
  resumeJob,
  submitChapterJob,
  submitJob,
  submitSegmentReview,
} from '../api/moduleB';
import type { Chapter, ProjectSummary, ScriptResponse } from '../types/moduleA';
import type {
  BindingsMap,
  JobSegmentStatus,
  JobStatusResponse,
  JobSubmission,
  JobSummaryItem,
  ReviewAction,
} from '../types/moduleB';
import { AudioPlayer } from '../components/AudioPlayer';
import { AudiobookSyncPlayer } from '../components/AudiobookSyncPlayer';
import {
  STATE_LABELS,
  formatDuration,
  formatPosition,
  shortId,
  validateRetryPayload,
} from '../utils/text';
import { buildBJobSubmission } from '../utils/export';

export const SynthesisJobsPage: React.FC = () => {
  const {
    config,
    selectedProjectId,
    setSelectedProjectId,
    selectedChapterId,
    setSelectedChapterId,
    selectedBJobId,
    setSelectedBJobId,
    recentBJobIds,
    rememberBJobId,
    setSettingsOpen,
    pushToast,
  } = useApp();

  const [submitTab, setSubmitTab] = useState<'chapter' | 'snapshot'>('chapter');
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [chapters, setChapters] = useState<Chapter[]>([]);
  const [scriptPreview, setScriptPreview] = useState<ScriptResponse | null>(null);
  const [bindings, setBindings] = useState<BindingsMap>({});

  const [snapshotJsonText, setSnapshotJsonText] = useState('');
  const [requireReview, setRequireReview] = useState(true);
  const [submitting, setSubmitting] = useState(false);

  const [jobIdInput, setJobIdInput] = useState(selectedBJobId || recentBJobIds[0] || '');
  const [serverJobs, setServerJobs] = useState<JobSummaryItem[]>([]);
  const [loadingJobList, setLoadingJobList] = useState(false);
  const [activeJob, setActiveJob] = useState<JobStatusResponse | null>(null);
  const [roleLookup, setRoleLookup] = useState<Record<string, string>>({});
  const [autoPoll, setAutoPoll] = useState(false);
  const [loadingJob, setLoadingJob] = useState(false);

  // Manual review modal/panel state for selected segment position
  const [reviewingPos, setReviewingPos] = useState<number | null>(null);
  const [reviewAction, setReviewAction] = useState<ReviewAction>('accept');
  const [reviewReason, setReviewReason] = useState('');
  const [selectedAttempt, setSelectedAttempt] = useState<number | undefined>(undefined);
  const [retryField, setRetryField] = useState<'speed' | 'instruction' | 'synthesis_text'>('speed');
  const [retrySpeed, setRetrySpeed] = useState<number>(0.9);
  const [retryInstruction, setRetryInstruction] = useState<string>('');
  const [retrySynthText, setRetrySynthText] = useState<string>('');
  const [submittingReview, setSubmittingReview] = useState(false);

  const loadProjectsAndChapters = useCallback(async () => {
    try {
      const list = await listProjects(config);
      setProjects(list);
      const pid =
        selectedProjectId && list.some((p) => p.id === selectedProjectId)
          ? selectedProjectId
          : list[0]?.id || '';
      if (pid && pid !== selectedProjectId) setSelectedProjectId(pid);
      if (pid) {
        const [chList, bindMap] = await Promise.all([
          listChapters(config, pid),
          getBindings(config, pid).catch(() => ({} as BindingsMap)),
        ]);
        setChapters(chList);
        setBindings(bindMap);
        const cid =
          selectedChapterId && chList.some((c) => c.id === selectedChapterId)
            ? selectedChapterId
            : chList[0]?.id || '';
        if (cid && cid !== selectedChapterId) setSelectedChapterId(cid);
        if (cid) {
          const scr = await getChapterScript(config, cid).catch(() => null);
          setScriptPreview(scr);
        }
      }
    } catch {
      // A module might be offline if user only connects B
    }
  }, [config, selectedProjectId, setSelectedProjectId, selectedChapterId, setSelectedChapterId]);

  useEffect(() => {
    void loadProjectsAndChapters();
  }, [loadProjectsAndChapters]);

  const fetchSeqRef = useRef(0);
  const selectedBJobIdRef = useRef(selectedBJobId);
  selectedBJobIdRef.current = selectedBJobId;
  const recentBJobIdsRef = useRef(recentBJobIds);
  recentBJobIdsRef.current = recentBJobIds;

  const fetchJob = useCallback(
    async (targetId: string, silent = false) => {
      const cleanId = targetId.trim();
      if (!cleanId) return;
      const seq = ++fetchSeqRef.current;
      if (!silent) setLoadingJob(true);
      try {
        const res = await getJobStatus(config, cleanId);
        if (seq !== fetchSeqRef.current) return;
        setActiveJob(res);
        setJobIdInput(res.job_id);
        setSelectedBJobId(res.job_id);
        rememberBJobId(res.job_id);
      } catch (err) {
        if (seq !== fetchSeqRef.current) return;
        if (!silent) {
          pushToast(err instanceof Error ? err.message : '查询任务失败', 'error');
        }
      } finally {
        if (!silent && seq === fetchSeqRef.current) setLoadingJob(false);
      }
    },
    [config, setSelectedBJobId, rememberBJobId, pushToast]
  );

  const loadJobList = useCallback(
    async (autoSelect = false) => {
      setLoadingJobList(true);
      let topServerId = '';
      try {
        const res = await listJobs(config, 50);
        const items = res.items || [];
        setServerJobs(items);
        if (items.length > 0) {
          const preferred = items.find((j) => j.state === 'completed') || items[0];
          topServerId = preferred.job_id;
        }
      } catch {
        // Gracefully fall back to local recentBJobIds when older B backend has no GET /jobs
        setServerJobs([]);
      } finally {
        setLoadingJobList(false);
      }

      if (autoSelect) {
        const target = selectedBJobIdRef.current || topServerId || recentBJobIdsRef.current[0] || '';
        if (target) {
          setJobIdInput(target);
          void fetchJob(target, true);
        }
      }
    },
    [config, fetchJob]
  );

  useEffect(() => {
    setActiveJob(null);
    void loadJobList(true);
  }, [config.dataMode, config.connectionMode]);

  useEffect(() => {
    const projectId = activeJob?.project_id;
    if (!projectId) {
      setRoleLookup({});
      return;
    }
    let cancelled = false;
    listCharacters(config, projectId)
      .then((chars) => {
        if (cancelled) return;
        const map: Record<string, string> = {};
        for (const ch of chars) {
          map[ch.id] = ch.name;
        }
        setRoleLookup(map);
      })
      .catch(() => {
        if (!cancelled) setRoleLookup({});
      });
    return () => {
      cancelled = true;
    };
  }, [config, activeJob?.project_id]);

  useEffect(() => {
    if (!autoPoll || !activeJob) return;
    if (!['queued', 'running'].includes(activeJob.state)) return;
    const timer = setInterval(() => {
      void fetchJob(activeJob.job_id, true);
    }, 2500);
    return () => clearInterval(timer);
  }, [autoPoll, activeJob, fetchJob]);

  const activeChapter = chapters.find((c) => c.id === selectedChapterId);
  const speakableSegments = scriptPreview?.segments.filter((s) => s.speakable && s.text.trim()) || [];
  const unreviewedCount = speakableSegments.filter((s) => s.needs_review).length;
  const missingBindings = Array.from(
    new Set(speakableSegments.map((s) => s.character_id).filter((cid) => !bindings[cid]))
  );

  const handleSubmitOnlineChapter = async () => {
    if (!activeChapter) return;
    setSubmitting(true);
    try {
      const res = await submitChapterJob(config, activeChapter.id, activeChapter.script_version);
      setJobIdInput(res.job_id);
      rememberBJobId(res.job_id);
      setSelectedBJobId(res.job_id);
      setAutoPoll(true);
      await fetchJob(res.job_id);
      void loadJobList();
      pushToast(`任务已提交：${shortId(res.job_id, 14)}`, 'success');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : '提交在线章节任务失败', 'error');
    } finally {
      setSubmitting(false);
    }
  };

  const handleGenerateSnapshotFromA = () => {
    if (!scriptPreview) return;
    const { submission } = buildBJobSubmission(scriptPreview, requireReview);
    setSnapshotJsonText(JSON.stringify(submission, null, 2));
  };

  const handleUploadSnapshotFile = async (file: File | undefined) => {
    if (!file) return;
    const text = await file.text();
    setSnapshotJsonText(text);
  };

  const handleSubmitSnapshot = async () => {
    setSubmitting(true);
    try {
      const parsed = JSON.parse(snapshotJsonText) as JobSubmission;
      parsed.require_review = requireReview;
      const res = await submitJob(config, parsed);
      setJobIdInput(res.job_id);
      rememberBJobId(res.job_id);
      setSelectedBJobId(res.job_id);
      setAutoPoll(true);
      await fetchJob(res.job_id);
      void loadJobList();
      pushToast(`快照任务已提交：${shortId(res.job_id, 14)}`, 'success');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : '提交快照任务失败', 'error');
    } finally {
      setSubmitting(false);
    }
  };

  const openReviewBox = (seg: JobSegmentStatus) => {
    const activeCand = seg.candidates.find((c) => c.attempt === seg.attempt);
    setReviewingPos(seg.position);
    setReviewAction('accept');
    setReviewReason('');
    setSelectedAttempt(seg.attempt);
    setRetryField('speed');
    setRetrySpeed(activeCand?.speed === 0.9 ? 0.85 : 0.9);
    setRetryInstruction(seg.input.delivery?.instruction || '');
    setRetrySynthText(activeCand?.synthesis_text || seg.input.text);
  };

  const handleSubmitReview = async (seg: JobSegmentStatus) => {
    if (!activeJob) return;
    if (!config.allowReviewWrite) {
      pushToast('当前为只读保护状态，请在设置中解锁“允许向 B 提交审核”', 'error');
      return;
    }
    const activeCand = seg.candidates.find((c) => c.attempt === seg.attempt);
    let payload;
    if (reviewAction === 'retry') {
      const check = validateRetryPayload(
        {
          attempt: seg.attempt,
          speed: activeCand?.speed ?? 1.0,
          instruction: seg.input.delivery?.instruction || '',
          synthesis_text: activeCand?.synthesis_text || seg.input.text,
        },
        {
          field: retryField,
          speed: retrySpeed,
          instruction: retryInstruction,
          synthesis_text: retrySynthText,
          reason: reviewReason,
        }
      );
      if (!check.valid) {
        pushToast(check.error, 'error');
        return;
      }
      payload = check.payload;
    } else {
      payload = {
        action: reviewAction,
        reason: reviewReason.trim() || (reviewAction === 'accept' ? '人工试听通过' : '转交人工复核'),
        ...(reviewAction === 'accept' && selectedAttempt !== undefined
          ? { selected_attempt: selectedAttempt }
          : {}),
      };
    }

    setSubmittingReview(true);
    try {
      await submitSegmentReview(config, activeJob.job_id, seg.position, seg.attempt, payload);
      setReviewingPos(null);
      await fetchJob(activeJob.job_id);
      pushToast(`片段 ${formatPosition(seg.position)} 审核已提交 (${reviewAction})`, 'success');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : '提交审核失败', 'error');
    } finally {
      setSubmittingReview(false);
    }
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">配音合成与成品导出 · B 模块</h1>
          <p className="page-desc">
            提交在线章节或离线快照至 CosyVoice 队列，实时追踪候选试听、缓存命中、定向重试与整章 WAV/MP3 导出。
          </p>
        </div>
      </div>

      <div className="split-sidebar" style={{ marginBottom: 18 }}>
        {/* Left: Submit job panel */}
        <div className="card">
          <div className="tabs">
            <button
              type="button"
              className={`tab-btn ${submitTab === 'chapter' ? 'active' : ''}`}
              onClick={() => setSubmitTab('chapter')}
            >
              在线章节提交
            </button>
            <button
              type="button"
              className={`tab-btn ${submitTab === 'snapshot' ? 'active' : ''}`}
              onClick={() => setSubmitTab('snapshot')}
            >
              离线 JSON 提交
            </button>
          </div>

          {submitTab === 'chapter' ? (
            <div>
              <div className="field-group">
                <label className="field-label">项目</label>
                <select
                  className="select"
                  value={selectedProjectId}
                  onChange={(e) => setSelectedProjectId(e.target.value)}
                >
                  {projects.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.title}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field-group">
                <label className="field-label">章节</label>
                <select
                  className="select"
                  value={selectedChapterId}
                  onChange={(e) => setSelectedChapterId(e.target.value)}
                >
                  {chapters.map((ch) => (
                    <option key={ch.id} value={ch.id}>
                      第 {ch.ordinal} 章 · {ch.title} (V{ch.script_version})
                    </option>
                  ))}
                </select>
              </div>

              {activeChapter && (
                <div className="diff-box" style={{ marginBottom: 12, fontSize: 12 }}>
                  <div>
                    <strong>章节状态：</strong>
                    {STATE_LABELS[activeChapter.status] || activeChapter.status} (V{activeChapter.script_version})
                  </div>
                  <div>
                    <strong>可朗读片段：</strong>
                    {speakableSegments.length} 条
                  </div>
                  {unreviewedCount > 0 && (
                    <div style={{ color: 'var(--danger)' }}>
                      <AlertCircle size={13} style={{ verticalAlign: 'middle' }} /> 尚有 {unreviewedCount} 条待复核片段，B 将拒绝提交 (409)
                    </div>
                  )}
                  {missingBindings.length > 0 && (
                    <div style={{ color: 'var(--danger)' }}>
                      <AlertCircle size={13} style={{ verticalAlign: 'middle' }} /> 有 {missingBindings.length} 个角色未绑定音色 (422)
                    </div>
                  )}
                </div>
              )}

              <button
                type="button"
                className="btn btn-primary"
                style={{ width: '100%' }}
                disabled={!activeChapter || submitting}
                onClick={() => void handleSubmitOnlineChapter()}
              >
                <Send size={14} />
                <span>{submitting ? '提交中…' : '提交在线章节合成任务'}</span>
              </button>
            </div>
          ) : (
            <div>
              <div style={{ display: 'flex', gap: 6, marginBottom: 10, flexWrap: 'wrap' }}>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={!scriptPreview}
                  onClick={handleGenerateSnapshotFromA}
                >
                  从当前章节生成 JSON
                </button>
                <label className="btn btn-sm" style={{ cursor: 'pointer' }}>
                  <Upload size={13} />
                  <span>导入 job.json</span>
                  <input
                    type="file"
                    accept=".json"
                    style={{ display: 'none' }}
                    onChange={(e) => void handleUploadSnapshotFile(e.target.files?.[0])}
                  />
                </label>
              </div>
              <div className="field-group">
                <textarea
                  className="textarea mono"
                  rows={8}
                  style={{ fontSize: 11 }}
                  value={snapshotJsonText}
                  onChange={(e) => setSnapshotJsonText(e.target.value)}
                  placeholder='{"project_id":"...","script_version":1,"segments":[...]}'
                />
              </div>
              <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12, marginBottom: 10 }}>
                <input
                  type="checkbox"
                  checked={requireReview}
                  onChange={(e) => setRequireReview(e.target.checked)}
                />
                <span>开启音频质检审核 (require_review=true)</span>
              </label>
              <button
                type="button"
                className="btn btn-primary"
                style={{ width: '100%' }}
                disabled={!snapshotJsonText.trim() || submitting}
                onClick={() => void handleSubmitSnapshot()}
              >
                <Send size={14} />
                <span>{submitting ? '提交中…' : '提交 POST /jobs'}</span>
              </button>
            </div>
          )}

          {/* Tracked job IDs */}
          <div style={{ marginTop: 18, paddingTop: 14, borderTop: '1px solid var(--border-subtle)' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
              <div className="field-label" style={{ marginBottom: 0 }}>
                任务列表（自动拉取）
              </div>
              <button
                type="button"
                className="btn btn-sm"
                style={{ padding: '2px 8px', fontSize: 11 }}
                disabled={loadingJobList}
                onClick={() => void loadJobList()}
              >
                <RefreshCw size={11} />
                <span>{loadingJobList ? '同步中…' : '刷新列表'}</span>
              </button>
            </div>
            <div style={{ display: 'flex', gap: 6, marginBottom: 10 }}>
              <input
                className="input mono"
                style={{ fontSize: 12 }}
                value={jobIdInput}
                onChange={(e) => setJobIdInput(e.target.value)}
                placeholder="输入 job_id…"
              />
              <button
                type="button"
                className="btn btn-sm btn-primary"
                disabled={loadingJob}
                onClick={() => void fetchJob(jobIdInput)}
              >
                查询
              </button>
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
              {(() => {
                const summaryById = new Map<string, JobSummaryItem>();
                for (const item of serverJobs) {
                  summaryById.set(item.job_id, item);
                }
                const mergedIds = Array.from(
                  new Set([...serverJobs.map((j) => j.job_id), ...recentBJobIds])
                );
                return mergedIds.map((jid) => {
                  const summary = summaryById.get(jid);
                  const label =
                    PRESET_LIVE_B_JOB_LABELS[jid] ||
                    (summary
                      ? `${summary.preview_text || shortId(jid, 14)} · V${summary.script_version}`
                      : shortId(jid, 18));
                  const subTag = summary
                    ? `${STATE_LABELS[summary.state] || summary.state} ${summary.accepted_count}/${summary.segment_count}`
                    : PRESET_LIVE_B_JOB_LABELS[jid]
                      ? shortId(jid, 8)
                      : '';
                  return (
                    <button
                      key={jid}
                      type="button"
                      className={`btn btn-sm ${activeJob?.job_id === jid ? 'btn-primary' : ''}`}
                      style={{ justifyContent: 'space-between', gap: 6 }}
                      title={summary ? `${jid} (${summary.preview_text})` : jid}
                      onClick={() => {
                        setJobIdInput(jid);
                        void fetchJob(jid);
                      }}
                    >
                      <span style={{ textAlign: 'left', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        {label}
                      </span>
                      {subTag && (
                        <span className="mono" style={{ fontSize: 10, opacity: 0.78, flexShrink: 0 }}>
                          {subTag}
                        </span>
                      )}
                    </button>
                  );
                });
              })()}
            </div>
          </div>
        </div>

        {/* Right: Job Status & Segments */}
        <div className="card">
          {!activeJob ? (
            <div className="empty-state">
              <FileAudio2 size={32} style={{ opacity: 0.4, marginBottom: 8 }} />
              <div>请选择左侧历史任务或提交新任务。</div>
            </div>
          ) : (
            <div>
              <div className="card-header">
                <div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                    <h2 className="card-title mono">{shortId(activeJob.job_id, 20)}</h2>
                    <span
                      className={`badge ${
                        activeJob.state === 'completed'
                          ? 'badge-ok'
                          : activeJob.state === 'failed' || activeJob.state === 'cancelled'
                            ? 'badge-danger'
                            : 'badge-warn'
                      }`}
                    >
                      {STATE_LABELS[activeJob.state] || activeJob.state}
                    </span>
                    <span className="badge">V{activeJob.script_version}</span>
                  </div>
                  <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 4 }}>
                    项目 <span className="mono">{shortId(activeJob.project_id, 10)}</span>
                    {activeJob.chapter_id ? ` · 章节 ${shortId(activeJob.chapter_id, 10)}` : ''}
                  </div>
                </div>

                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
                  <label style={{ fontSize: 12, display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                    <input
                      type="checkbox"
                      checked={autoPoll}
                      onChange={(e) => setAutoPoll(e.target.checked)}
                    />
                    自动轮询
                  </label>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => void fetchJob(activeJob.job_id)}
                  >
                    <RefreshCw size={13} />
                    <span>刷新</span>
                  </button>
                  {['queued', 'running', 'awaiting_review'].includes(activeJob.state) && (
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() =>
                        void cancelJob(config, activeJob.job_id).then(() => fetchJob(activeJob.job_id))
                      }
                    >
                      <PauseCircle size={13} />
                      <span>取消</span>
                    </button>
                  )}
                  {['cancelled', 'failed'].includes(activeJob.state) && (
                    <button
                      type="button"
                      className="btn btn-sm btn-primary"
                      onClick={() =>
                        void resumeJob(config, activeJob.job_id).then(() => fetchJob(activeJob.job_id))
                      }
                    >
                      <Play size={13} />
                      <span>恢复</span>
                    </button>
                  )}
                </div>
              </div>

              {activeJob.error && (
                <div className="alert alert-danger" style={{ marginBottom: 12 }}>
                  <span>任务错误：{activeJob.error}</span>
                </div>
              )}

              {/* Metrics strip */}
              <div className="grid-4" style={{ marginBottom: 16 }}>
                <div style={{ padding: 10, background: 'var(--bg-canvas)', borderRadius: 8 }}>
                  <div className="kpi-value" style={{ fontSize: 18 }}>
                    {activeJob.metrics.generated_candidates} / {activeJob.metrics.cache_hits}
                  </div>
                  <div className="kpi-label">新合成候选 / 缓存命中</div>
                </div>
                <div style={{ padding: 10, background: 'var(--bg-canvas)', borderRadius: 8 }}>
                  <div className="kpi-value" style={{ fontSize: 18 }}>
                    {formatDuration(activeJob.metrics.synthesis_seconds)}
                  </div>
                  <div className="kpi-label">合成耗时</div>
                </div>
                <div style={{ padding: 10, background: 'var(--bg-canvas)', borderRadius: 8 }}>
                  <div className="kpi-value" style={{ fontSize: 18 }}>
                    {activeJob.metrics.rtf ?? '—'}
                  </div>
                  <div className="kpi-label">RTF (耗时/音频时长)</div>
                </div>
                <div style={{ padding: 10, background: 'var(--bg-canvas)', borderRadius: 8 }}>
                  <div className="kpi-value" style={{ fontSize: 18 }}>
                    {activeJob.metrics.peak_cuda_mib ? `${activeJob.metrics.peak_cuda_mib} MiB` : '—'}
                  </div>
                  <div className="kpi-label">峰值显存</div>
                </div>
              </div>

              {/* Audiobook export panel with dynamic pacing, synced subtitles & emotion curve */}
              {activeJob.state === 'completed' && (
                <AudiobookSyncPlayer
                  config={config}
                  jobId={activeJob.job_id}
                  roleLookup={roleLookup}
                />
              )}

              {/* Segment list */}
              <div className="list-stack">
                {activeJob.segments.map((seg) => {
                  const isReviewing = reviewingPos === seg.position;
                  const canReview = seg.state === 'review' || seg.state === 'manual';

                  return (
                    <div key={seg.position} className="segment-row" style={{ cursor: 'default' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap', marginBottom: 6 }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                          <span className="mono" style={{ fontWeight: 700 }} title={`position=${seg.position}`}>
                            #{formatPosition(seg.position)}
                          </span>
                          <span
                            className={`badge ${
                              seg.state === 'accepted'
                                ? 'badge-ok'
                                : seg.state === 'manual'
                                  ? 'badge-warn'
                                  : seg.state === 'review'
                                    ? 'badge-blue'
                                    : ''
                            }`}
                          >
                            {STATE_LABELS[seg.state] || seg.state}
                          </span>
                          <span className="badge">当前 attempt={seg.attempt}</span>
                          <span className="badge badge-brand">
                            音色 {seg.input.voice_id || '—'}
                          </span>
                        </div>

                        {canReview && (
                          <button
                            type="button"
                            className="btn btn-sm btn-primary"
                            onClick={() => (isReviewing ? setReviewingPos(null) : openReviewBox(seg))}
                          >
                            {isReviewing ? '收起审核' : '人工审核 / 重试'}
                          </button>
                        )}
                      </div>

                      <div style={{ fontWeight: 600, marginBottom: 4 }}>{seg.input.text}</div>
                      {seg.input.delivery?.instruction && (
                        <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginBottom: 8 }}>
                          指令：{seg.input.delivery.instruction}
                        </div>
                      )}

                      {/* Candidates list */}
                      <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                        {seg.candidates.map((cand) => (
                          <div
                            key={cand.attempt}
                            style={{
                              padding: 8,
                              borderRadius: 8,
                              background:
                                cand.attempt === seg.attempt ? '#fff9f7' : 'var(--bg-canvas)',
                              border:
                                cand.attempt === seg.attempt
                                  ? '1px solid var(--brand)'
                                  : '1px solid var(--border-subtle)',
                            }}
                          >
                            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6, flexWrap: 'wrap', gap: 6 }}>
                              <div style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
                                <span className="mono" style={{ fontSize: 12, fontWeight: 700 }}>
                                  尝试 attempt={cand.attempt}
                                </span>
                                {cand.attempt === seg.attempt && (
                                  <span className="badge badge-brand">当前选用</span>
                                )}
                                {cand.cache_hit && <span className="badge badge-ok">缓存命中</span>}
                                <span className="badge">语速 {cand.speed ?? 1.0}x</span>
                                <span className="badge">时长 {formatDuration(cand.duration_seconds)}</span>
                              </div>
                              {cand.review && (
                                <span className="badge">
                                  回执：{cand.review.action} {cand.review.reason ? `· ${cand.review.reason}` : ''}
                                </span>
                              )}
                            </div>
                            <AudioPlayer
                              src={resolveCandidateAudioUrl(config, cand.url)}
                              compact
                              preload="none"
                              downloadName={`seg-${seg.position}-att-${cand.attempt}.wav`}
                            />
                          </div>
                        ))}
                      </div>

                      {/* Review submission form */}
                      {isReviewing && (
                        <div
                          style={{
                            marginTop: 10,
                            padding: 12,
                            borderRadius: 8,
                            background: 'var(--bg-canvas)',
                            border: '1px solid var(--border-strong)',
                          }}
                        >
                          {!config.allowReviewWrite && (
                            <div className="alert alert-warn" style={{ marginBottom: 10 }}>
                              <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                                <Lock size={15} />
                                <span style={{ fontSize: 12 }}>
                                  当前为只读保护状态，防止与 C 命令行写入冲突。需由前端回写时请点击右侧解锁。
                                </span>
                              </div>
                              <button
                                type="button"
                                className="btn btn-sm"
                                onClick={() => setSettingsOpen(true)}
                              >
                                去设置解锁
                              </button>
                            </div>
                          )}

                          <div className="grid-2">
                            <div className="field-group">
                              <label className="field-label">审核动作</label>
                              <select
                                className="select"
                                value={reviewAction}
                                onChange={(e) => setReviewAction(e.target.value as ReviewAction)}
                              >
                                <option value="accept">通过 (accept)</option>
                                {seg.attempt < 2 && seg.state === 'review' && (
                                  <option value="retry">定向重试 (retry · 仅改一项)</option>
                                )}
                                {seg.state === 'review' && (
                                  <option value="manual">转交人工 (manual)</option>
                                )}
                              </select>
                            </div>

                            {reviewAction === 'accept' && seg.candidates.length > 1 && (
                              <div className="field-group">
                                <label className="field-label">选用候选版本 (selected_attempt)</label>
                                <select
                                  className="select"
                                  value={selectedAttempt ?? seg.attempt}
                                  onChange={(e) => setSelectedAttempt(Number(e.target.value))}
                                >
                                  {seg.candidates.map((c) => (
                                    <option key={c.attempt} value={c.attempt}>
                                      attempt={c.attempt} (语速 {c.speed ?? 1.0}x)
                                    </option>
                                  ))}
                                </select>
                              </div>
                            )}
                          </div>

                          {reviewAction === 'retry' && (
                            <div className="grid-2">
                              <div className="field-group">
                                <label className="field-label">单次调整字段（B 约束仅改一项）</label>
                                <select
                                  className="select"
                                  value={retryField}
                                  onChange={(e) =>
                                    setRetryField(
                                      e.target.value as 'speed' | 'instruction' | 'synthesis_text'
                                    )
                                  }
                                >
                                  <option value="speed">语速 (speed: 0.5~2.0)</option>
                                  <option value="instruction">朗读指令 (instruction)</option>
                                  <option value="synthesis_text">合成文本 (synthesis_text)</option>
                                </select>
                              </div>
                              <div className="field-group">
                                <label className="field-label">调整值</label>
                                {retryField === 'speed' ? (
                                  <input
                                    type="number"
                                    step={0.05}
                                    min={0.5}
                                    max={2.0}
                                    className="input"
                                    value={retrySpeed}
                                    onChange={(e) => setRetrySpeed(Number(e.target.value))}
                                  />
                                ) : retryField === 'instruction' ? (
                                  <input
                                    className="input"
                                    value={retryInstruction}
                                    onChange={(e) => setRetryInstruction(e.target.value)}
                                  />
                                ) : (
                                  <input
                                    className="input"
                                    value={retrySynthText}
                                    onChange={(e) => setRetrySynthText(e.target.value)}
                                  />
                                )}
                              </div>
                            </div>
                          )}

                          <div className="field-group">
                            <label className="field-label">审核说明 (reason)</label>
                            <input
                              className="input"
                              value={reviewReason}
                              onChange={(e) => setReviewReason(e.target.value)}
                              placeholder="例如：音色稳定，断句自然 / 语速偏快降速重录"
                            />
                          </div>

                          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
                            <button
                              type="button"
                              className="btn btn-sm"
                              onClick={() => setReviewingPos(null)}
                            >
                              取消
                            </button>
                            <button
                              type="button"
                              className="btn btn-sm btn-primary"
                              disabled={!config.allowReviewWrite || submittingReview}
                              onClick={() => void handleSubmitReview(seg)}
                            >
                              {submittingReview ? '提交中…' : '提交至 B 接口'}
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
