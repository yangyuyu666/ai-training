import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  Download,
  GitCompare,
  MessageSquare,
  RefreshCw,
  ShieldCheck,
} from 'lucide-react';
import { useApp } from '../context/AppContext';
import { listCharacters } from '../api/moduleA';
import {
  compareQualityAttempts,
  getDriftTimeline,
  getQualityJob,
  getQualitySegmentHistory,
  listQualityJobs,
  listQualitySegments,
  resolveQualityAudioUrl,
} from '../api/moduleC';
import type {
  CompareResponse,
  DriftChapter,
  DriftTimelineResponse,
  QualityJob,
  QualitySegmentSummary,
  SegmentHistoryResponse,
} from '../types/moduleC';
import { AudioPlayer } from '../components/AudioPlayer';
import { DiffViewer } from '../components/DiffViewer';
import { SimilarityMatrix } from '../components/SimilarityMatrix';
import { DriftChart } from '../components/DriftChart';
import {
  ISSUE_LABELS,
  STATE_LABELS,
  formatCer,
  formatCosine,
  formatDeltaCer,
  formatDeltaCosine,
  formatDuration,
  formatPosition,
  shortId,
} from '../utils/text';
import { exportQualityCsv } from '../utils/export';

const LOCAL_NOTES_KEY = 'ai_training_member4_quality_notes_v1';

function loadLocalNotes(): Record<string, string> {
  try {
    const raw = localStorage.getItem(LOCAL_NOTES_KEY);
    return raw ? (JSON.parse(raw) as Record<string, string>) : {};
  } catch {
    return {};
  }
}

export const QualityAuditPage: React.FC = () => {
  const { config, selectedProjectId, selectedCJobId, setSelectedCJobId, pushToast } = useApp();

  const [subView, setSubView] = useState<'audit' | 'drift'>('audit');

  // Audit state
  const [jobs, setJobs] = useState<QualityJob[]>([]);
  const [activeJob, setActiveJob] = useState<QualityJob | null>(null);
  const [segments, setSegments] = useState<QualitySegmentSummary[]>([]);
  const [historiesCache, setHistoriesCache] = useState<Record<number, SegmentHistoryResponse>>({});
  const [characterNames, setCharacterNames] = useState<Record<string, string>>({});

  const [stateFilter, setStateFilter] = useState('');
  const [issueFilter, setIssueFilter] = useState('');
  const [charFilter, setCharFilter] = useState('');

  const [selectedPos, setSelectedPos] = useState<number | null>(null);
  const [detail, setDetail] = useState<SegmentHistoryResponse | null>(null);
  const [viewAttempt, setViewAttempt] = useState<number>(0);

  const [compareBefore, setCompareBefore] = useState<number>(0);
  const [compareAfter, setCompareAfter] = useState<number>(1);
  const [compareResult, setCompareResult] = useState<CompareResponse | null>(null);

  const [localNotes, setLocalNotes] = useState<Record<string, string>>(loadLocalNotes);
  const [noteDraft, setNoteDraft] = useState('');

  // C9 Drift state
  const [driftProjectId, setDriftProjectId] = useState('aishell3-c9-demo');
  const [driftCharacterId, setDriftCharacterId] = useState('lead');
  const [driftData, setDriftData] = useState<DriftTimelineResponse | null>(null);
  const [selectedDriftChapter, setSelectedDriftChapter] = useState<DriftChapter | null>(null);
  const [driftError, setDriftError] = useState<string | null>(null);

  useEffect(() => {
    if (!selectedProjectId) return;
    listCharacters(config, selectedProjectId)
      .then((list) => {
        const map: Record<string, string> = {};
        list.forEach((c) => {
          map[c.id] = c.name;
        });
        setCharacterNames(map);
      })
      .catch(() => {
        // optional enrichment
      });
  }, [config, selectedProjectId]);

  const loadJobs = useCallback(async () => {
    try {
      const res = await listQualityJobs(config);
      setJobs(res.items);
      if (res.items.length > 0) {
        const target =
          selectedCJobId && res.items.some((j) => j.job_id === selectedCJobId)
            ? selectedCJobId
            : res.items[0].job_id;
        if (target !== selectedCJobId) setSelectedCJobId(target);
      } else if (selectedCJobId) {
        setSelectedCJobId('');
      }
    } catch (err) {
      pushToast(err instanceof Error ? err.message : '读取质检任务列表失败', 'error');
    }
  }, [config, selectedCJobId, setSelectedCJobId, pushToast]);

  useEffect(() => {
    void loadJobs();
  }, [loadJobs]);

  const loadJobSegments = useCallback(async () => {
    if (!selectedCJobId) {
      setActiveJob(null);
      setSegments([]);
      return;
    }
    try {
      const [jobInfo, segRes] = await Promise.all([
        getQualityJob(config, selectedCJobId),
        listQualitySegments(config, selectedCJobId, {
          state: stateFilter || undefined,
          issue: issueFilter || undefined,
          character_id: charFilter || undefined,
        }),
      ]);
      setActiveJob(jobInfo);
      setSegments(segRes.items);
      setHistoriesCache({});
      if (segRes.items.length > 0) {
        setSelectedPos((prev) =>
          prev !== null && segRes.items.some((s) => s.position === prev)
            ? prev
            : segRes.items[0].position
        );
      } else {
        setSelectedPos(null);
        setDetail(null);
      }
    } catch (err) {
      pushToast(err instanceof Error ? err.message : '读取质检片段失败', 'error');
    }
  }, [config, selectedCJobId, stateFilter, issueFilter, charFilter, pushToast]);

  useEffect(() => {
    void loadJobSegments();
  }, [loadJobSegments]);

  const loadSegmentDetail = useCallback(async () => {
    if (!selectedCJobId || selectedPos === null) {
      setDetail(null);
      return;
    }
    try {
      const res = await getQualitySegmentHistory(config, selectedCJobId, selectedPos);
      setDetail(res);
      setHistoriesCache((prev) => ({ ...prev, [selectedPos]: res }));
      // Default to segment.attempt (NOT last attempt!)
      setViewAttempt(res.segment.attempt);

      if (res.attempts.length >= 2) {
        const minAtt = res.attempts[0].attempt;
        const maxAtt = res.attempts[res.attempts.length - 1].attempt;
        setCompareBefore(minAtt);
        setCompareAfter(maxAtt);
        const cmp = await compareQualityAttempts(config, selectedCJobId, selectedPos, minAtt, maxAtt);
        setCompareResult(cmp);
      } else {
        setCompareResult(null);
      }
    } catch (err) {
      pushToast(err instanceof Error ? err.message : '读取片段详情失败', 'error');
    }
  }, [config, selectedCJobId, selectedPos, pushToast]);

  useEffect(() => {
    void loadSegmentDetail();
  }, [loadSegmentDetail]);

  const currentAttemptRecord = useMemo(
    () => detail?.attempts.find((a) => a.attempt === viewAttempt) || detail?.attempts[0],
    [detail, viewAttempt]
  );

  const activeNoteKey = useMemo(() => {
    if (!activeJob || selectedPos === null || !currentAttemptRecord) return '';
    return `${activeJob.job_id}:${selectedPos}:${currentAttemptRecord.attempt}:${
      currentAttemptRecord.audio_sha256 || 'none'
    }`;
  }, [activeJob, selectedPos, currentAttemptRecord]);

  useEffect(() => {
    setNoteDraft(activeNoteKey ? localNotes[activeNoteKey] || '' : '');
  }, [activeNoteKey, localNotes]);

  const handleSaveLocalNote = () => {
    if (!activeNoteKey) return;
    const next = { ...localNotes };
    if (noteDraft.trim()) {
      next[activeNoteKey] = noteDraft.trim();
    } else {
      delete next[activeNoteKey];
    }
    setLocalNotes(next);
    try {
      localStorage.setItem(LOCAL_NOTES_KEY, JSON.stringify(next));
    } catch {
      // ignore
    }
    pushToast('本地试听笔记已保存（仅存当前浏览器）', 'success');
  };

  const handleRunCompare = async (before: number, after: number) => {
    if (!selectedCJobId || selectedPos === null || after <= before) return;
    try {
      const cmp = await compareQualityAttempts(config, selectedCJobId, selectedPos, before, after);
      setCompareResult(cmp);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : '对比候选失败', 'error');
    }
  };

  const handleExportCsv = async () => {
    if (!activeJob) return;
    const allSegs = await listQualitySegments(config, activeJob.job_id, {});
    const fullMap: Record<number, SegmentHistoryResponse> = { ...historiesCache };
    await Promise.all(
      allSegs.items.map(async (s) => {
        if (!fullMap[s.position]) {
          try {
            fullMap[s.position] = await getQualitySegmentHistory(config, activeJob.job_id, s.position);
          } catch {
            // ignore
          }
        }
      })
    );
    exportQualityCsv(activeJob, allSegs.items, fullMap, localNotes);
    pushToast(`已导出质检报告 CSV（共 ${allSegs.items.length} 段全量候选）`, 'success');
  };

  const loadDrift = useCallback(async () => {
    if (!driftProjectId.trim() || !driftCharacterId.trim()) return;
    setDriftError(null);
    try {
      const res = await getDriftTimeline(config, driftProjectId.trim(), driftCharacterId.trim());
      setDriftData(res);
      setSelectedDriftChapter(res.chapters[0] || null);
    } catch (err) {
      setDriftData(null);
      setSelectedDriftChapter(null);
      setDriftError(err instanceof Error ? err.message : '查询跨章漂移失败');
    }
  }, [config, driftProjectId, driftCharacterId]);

  useEffect(() => {
    if (subView === 'drift') {
      void loadDrift();
    }
  }, [subView, config.dataMode]);

  const uniqueChars = useMemo(
    () => Array.from(new Set(segments.map((s) => s.character_id))),
    [segments]
  );

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">质检与跨章漂移 · C 模块</h1>
          <p className="page-desc">
            CAM++ 声纹矩阵、SenseVoice 逐字差异、短句 C8 辅助复核、重试前/后对听与 C9 跨章音色漂移曲线。
          </p>
        </div>
        <div className="mode-switch">
          <button
            type="button"
            className={subView === 'audit' ? 'active' : ''}
            onClick={() => setSubView('audit')}
          >
            质检任务复核 (C1–C10)
          </button>
          <button
            type="button"
            className={subView === 'drift' ? 'active' : ''}
            onClick={() => setSubView('drift')}
          >
            跨章声纹趋势 (C9)
          </button>
        </div>
      </div>

      {subView === 'audit' ? (
        <>
          {/* Job selector & KPI bar */}
          <div className="card" style={{ marginBottom: 16 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, flexWrap: 'wrap', marginBottom: activeJob ? 12 : 0 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                <span className="field-label">质检归档任务：</span>
                <select
                  className="select"
                  style={{ width: 320 }}
                  value={selectedCJobId}
                  onChange={(e) => setSelectedCJobId(e.target.value)}
                >
                  {jobs.map((j) => (
                    <option key={j.job_id} value={j.job_id}>
                      {shortId(j.job_id, 14)} · {j.mode} · 通过 {j.accepted_count}/{j.segment_count}
                    </option>
                  ))}
                </select>
                {activeJob && (
                  <>
                    <span className="badge">{activeJob.mode}</span>
                    <span className="badge badge-brand">
                      {STATE_LABELS[activeJob.state] || activeJob.state}
                    </span>
                  </>
                )}
              </div>

              <div style={{ display: 'flex', gap: 8 }}>
                <button type="button" className="btn btn-sm" onClick={() => void loadJobSegments()}>
                  <RefreshCw size={13} />
                  <span>刷新</span>
                </button>
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  disabled={!activeJob}
                  onClick={() => void handleExportCsv()}
                >
                  <Download size={13} />
                  <span>导出 CSV 报告</span>
                </button>
              </div>
            </div>

            {activeJob && (
              <div className="grid-4">
                <div style={{ padding: 10, background: 'var(--bg-canvas)', borderRadius: 8 }}>
                  <div className="kpi-value" style={{ fontSize: 19 }}>{activeJob.segment_count}</div>
                  <div className="kpi-label">片段总数</div>
                </div>
                <div style={{ padding: 10, background: 'var(--bg-canvas)', borderRadius: 8 }}>
                  <div className="kpi-value" style={{ fontSize: 19, color: 'var(--ok)' }}>
                    {activeJob.accepted_count}
                  </div>
                  <div className="kpi-label">已通过</div>
                </div>
                <div style={{ padding: 10, background: 'var(--bg-canvas)', borderRadius: 8 }}>
                  <div className="kpi-value" style={{ fontSize: 19, color: 'var(--warn)' }}>
                    {activeJob.manual_count}
                  </div>
                  <div className="kpi-label">待人工复核</div>
                </div>
                <div style={{ padding: 10, background: 'var(--bg-canvas)', borderRadius: 8 }}>
                  <div className="kpi-value" style={{ fontSize: 19 }}>
                    {activeJob.attempt_count} / {activeJob.retry_count}
                  </div>
                  <div className="kpi-label">总候选数 / 已提交重试数</div>
                </div>
              </div>
            )}
          </div>

          {/* Segments + Detail split */}
          <div className="split-workspace">
            {/* Left: Segment list */}
            <div className="card">
              <div className="card-header">
                <h2 className="card-title">
                  <ShieldCheck size={16} />
                  <span>片段质检列表 ({segments.length})</span>
                </h2>
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                  <select
                    className="select"
                    style={{ width: 110, padding: '4px 6px', fontSize: 12 }}
                    value={stateFilter}
                    onChange={(e) => setStateFilter(e.target.value)}
                  >
                    <option value="">全部状态</option>
                    <option value="manual">待人工</option>
                    <option value="accepted">已通过</option>
                    <option value="review">待审核</option>
                  </select>
                  <select
                    className="select"
                    style={{ width: 130, padding: '4px 6px', fontSize: 12 }}
                    value={issueFilter}
                    onChange={(e) => setIssueFilter(e.target.value)}
                  >
                    <option value="">全部问题</option>
                    <option value="pass">通过 (pass)</option>
                    <option value="omission">漏读 (omission)</option>
                    <option value="repetition">重复 (repetition)</option>
                    <option value="role_confusion">串角 (role_confusion)</option>
                    <option value="insufficient_audio">短句证据不足</option>
                  </select>
                  <select
                    className="select"
                    style={{ width: 115, padding: '4px 6px', fontSize: 12 }}
                    value={charFilter}
                    onChange={(e) => setCharFilter(e.target.value)}
                  >
                    <option value="">全部角色</option>
                    {uniqueChars.map((cid) => (
                      <option key={cid} value={cid}>
                        {characterNames[cid] || shortId(cid, 10)}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              {segments.length === 0 ? (
                <div className="empty-state">当前筛选下无质检片段。</div>
              ) : (
                <div className="list-stack" style={{ maxHeight: '66vh', overflowY: 'auto', paddingRight: 4 }}>
                  {segments.map((seg) => {
                    const isSel = seg.position === selectedPos;
                    return (
                      <div
                        key={seg.position}
                        className={`segment-row ${isSel ? 'selected' : ''} ${
                          seg.state === 'manual' ? 'needs-review' : ''
                        }`}
                        onClick={() => setSelectedPos(seg.position)}
                      >
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6, flexWrap: 'wrap', marginBottom: 4 }}>
                          <div style={{ display: 'flex', gap: 5, alignItems: 'center', flexWrap: 'wrap' }}>
                            <span className="mono" style={{ fontWeight: 700 }} title={`position=${seg.position}`}>
                              #{formatPosition(seg.position)}
                            </span>
                            <span
                              className={`badge ${
                                seg.state === 'accepted'
                                  ? 'badge-ok'
                                  : seg.state === 'manual'
                                    ? 'badge-warn'
                                    : 'badge-blue'
                              }`}
                            >
                              状态：{STATE_LABELS[seg.state] || seg.state}
                            </span>
                            {seg.suggestion && (
                              <span className="badge">建议：{seg.suggestion}</span>
                            )}
                            {seg.issue && (
                              <span className={`badge ${seg.issue === 'pass' ? 'badge-ok' : 'badge-danger'}`}>
                                {ISSUE_LABELS[seg.issue] || seg.issue}
                              </span>
                            )}
                            {seg.short_context_status === 'role_conflict' && (
                              <span className="badge badge-danger">核对角色</span>
                            )}
                            {seg.short_context_status === 'consistent' && (
                              <span className="badge badge-blue">声纹辅助支持，待试听</span>
                            )}
                          </div>
                          <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                            att={seg.attempt}
                          </span>
                        </div>

                        <div style={{ fontWeight: 600, marginBottom: 4 }}>{seg.text}</div>

                        <div style={{ display: 'flex', gap: 12, fontSize: 12, color: 'var(--text-secondary)', flexWrap: 'wrap' }}>
                          <span>角色：{characterNames[seg.character_id] || seg.character_id}</span>
                          <span>
                            相似度：<strong className="mono">{formatCosine(seg.self_similarity)}</strong>
                          </span>
                          <span style={{ color: seg.margin !== null && seg.margin < 0 ? 'var(--danger)' : undefined }}>
                            余量：<strong className="mono">{formatCosine(seg.margin)}</strong>
                          </span>
                          <span>
                            CER：<strong className="mono">{formatCer(seg.cer)}</strong>
                          </span>
                        </div>

                        {seg.reason && (
                          <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 4 }}>
                            {seg.reason}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            {/* Right: Segment detail */}
            <div className="card">
              {!detail || !currentAttemptRecord ? (
                <div className="empty-state">请在左侧选择片段查看详细质检证据。</div>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
                    <div>
                      <h2 className="card-title">
                        片段 #{formatPosition(detail.segment.position)} 质检详情
                      </h2>
                      <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                        当前有效尝试：<code>attempt={detail.segment.attempt}</code> · 角色{' '}
                        {characterNames[detail.segment.character_id] || detail.segment.character_id}
                      </div>
                    </div>

                    {/* Attempt tabs */}
                    <div className="mode-switch">
                      {detail.attempts.map((a) => (
                        <button
                          key={a.attempt}
                          type="button"
                          className={viewAttempt === a.attempt ? 'active' : ''}
                          onClick={() => setViewAttempt(a.attempt)}
                        >
                          候选 #{a.attempt}
                          {a.attempt === detail.segment.attempt ? ' (当前)' : ''}
                        </button>
                      ))}
                    </div>
                  </div>

                  {/* Audio playback */}
                  <AudioPlayer
                    src={resolveQualityAudioUrl(config, currentAttemptRecord.audio_url)}
                    label={`播放候选 attempt=${currentAttemptRecord.attempt}`}
                    downloadName={`quality-pos${detail.segment.position}-att${currentAttemptRecord.attempt}.wav`}
                  />

                  <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', fontSize: 12 }}>
                    <span className="badge">
                      时长 {formatDuration(currentAttemptRecord.quality?.audio?.duration_seconds)}
                    </span>
                    <span className="badge">
                      有效声音 {formatDuration(currentAttemptRecord.quality?.audio?.energy_active_seconds)}
                    </span>
                    <span className="badge">
                      音色档案 {currentAttemptRecord.candidate?.voice_id || '—'}
                    </span>
                    {currentAttemptRecord.candidate?.synthesis_text &&
                      currentAttemptRecord.candidate.synthesis_text !== detail.segment.text && (
                        <span className="badge badge-warn">
                          实际合成文本：{currentAttemptRecord.candidate.synthesis_text}
                        </span>
                      )}
                  </div>

                  {/* Content check / DiffViewer */}
                  <div>
                    <div className="field-label" style={{ marginBottom: 6 }}>
                      SenseVoice 逐字内容核对
                    </div>
                    <DiffViewer
                      contentCheck={currentAttemptRecord.quality?.content_check}
                      fallbackExpected={detail.segment.text}
                    />
                  </div>

                  {/* Identity / SimilarityMatrix */}
                  <div>
                    <div className="field-label" style={{ marginBottom: 6 }}>
                      CAM++ 角色声纹对比矩阵（余弦相似度原值）
                    </div>
                    <SimilarityMatrix
                      identity={currentAttemptRecord.quality?.identity}
                      characterNames={characterNames}
                    />
                  </div>

                  {/* C8 Short Context */}
                  {currentAttemptRecord.quality?.short_context && (
                    <div className="alert alert-info" style={{ flexDirection: 'column', gap: 6 }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', width: '100%', alignItems: 'center' }}>
                        <strong>C8 短句上下文辅助复核（诊断仅供参考）</strong>
                        <span className="badge badge-blue">
                          {currentAttemptRecord.quality.short_context.status === 'role_conflict'
                            ? '核对角色'
                            : currentAttemptRecord.quality.short_context.status === 'consistent'
                              ? '声纹辅助支持，待试听'
                              : currentAttemptRecord.quality.short_context.status}
                        </span>
                      </div>
                      <div style={{ fontSize: 12 }}>
                        原始参考分：{formatCosine(currentAttemptRecord.quality.short_context.reference_similarity)} ·
                        多句聚合分：{formatCosine(currentAttemptRecord.quality.short_context.pooled_similarity)} ·
                        聚合余量：{formatCosine(currentAttemptRecord.quality.short_context.pooled_margin)} ·
                        锚点录音：{currentAttemptRecord.quality.short_context.anchors?.length ?? 0} 条
                      </div>
                    </div>
                  )}

                  {/* Compare before/after (only shown when >= 2 attempts) */}
                  {detail.attempts.length >= 2 && (
                    <div className="card" style={{ padding: 12, background: 'var(--bg-canvas)' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8, flexWrap: 'wrap', gap: 8 }}>
                        <strong style={{ fontSize: 13 }}>
                          <GitCompare size={14} style={{ verticalAlign: 'middle', marginRight: 5 }} />
                          候选前后对比
                        </strong>
                        <div style={{ display: 'flex', gap: 6, alignItems: 'center', fontSize: 12 }}>
                          <select
                            className="select"
                            style={{ width: 95, padding: '3px 6px', fontSize: 12 }}
                            value={compareBefore}
                            onChange={(e) => {
                              const nextBefore = Number(e.target.value);
                              setCompareBefore(nextBefore);
                              void handleRunCompare(nextBefore, compareAfter);
                            }}
                          >
                            {detail.attempts.map((a) => (
                              <option key={a.attempt} value={a.attempt}>
                                前: #{a.attempt}
                              </option>
                            ))}
                          </select>
                          <span>→</span>
                          <select
                            className="select"
                            style={{ width: 95, padding: '3px 6px', fontSize: 12 }}
                            value={compareAfter}
                            onChange={(e) => {
                              const nextAfter = Number(e.target.value);
                              setCompareAfter(nextAfter);
                              void handleRunCompare(compareBefore, nextAfter);
                            }}
                          >
                            {detail.attempts.map((a) => (
                              <option key={a.attempt} value={a.attempt}>
                                后: #{a.attempt}
                              </option>
                            ))}
                          </select>
                        </div>
                      </div>

                      {compareResult && (
                        <div style={{ display: 'flex', flexDirection: 'column', gap: 8, fontSize: 12 }}>
                          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                            <span className="badge badge-blue">
                              CER 变化：{formatDeltaCer(compareResult.delta.cer)}
                            </span>
                            <span className="badge">
                              相似度变化：{formatDeltaCosine(compareResult.delta.self_similarity)}
                            </span>
                            <span className="badge">
                              余量变化：{formatDeltaCosine(compareResult.delta.margin)}
                            </span>
                          </div>
                          <div className="grid-2">
                            <div>
                              <div style={{ fontWeight: 600, marginBottom: 4 }}>
                                前版 #{compareResult.before.attempt} ({compareResult.before.issue || '—'})
                              </div>
                              <AudioPlayer
                                src={resolveQualityAudioUrl(config, compareResult.before.audio_url)}
                                compact
                              />
                            </div>
                            <div>
                              <div style={{ fontWeight: 600, marginBottom: 4 }}>
                                后版 #{compareResult.after.attempt} ({compareResult.after.issue || '—'})
                              </div>
                              <AudioPlayer
                                src={resolveQualityAudioUrl(config, compareResult.after.audio_url)}
                                compact
                              />
                            </div>
                          </div>
                        </div>
                      )}
                    </div>
                  )}

                  {/* Review Receipts */}
                  <div>
                    <div className="field-label" style={{ marginBottom: 6 }}>
                      审核回执记录（仅 status=submitted 表示 B 已接收）
                    </div>
                    {detail.reviews.length === 0 ? (
                      <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>暂无已提交回执。</div>
                    ) : (
                      <div className="list-stack">
                        {detail.reviews.map((rev, idx) => (
                          <div
                            key={idx}
                            style={{
                              padding: '7px 10px',
                              borderRadius: 6,
                              background: 'var(--bg-canvas)',
                              fontSize: 12,
                              display: 'flex',
                              justifyContent: 'space-between',
                              gap: 8,
                              flexWrap: 'wrap',
                            }}
                          >
                            <span>
                              <strong>attempt={rev.attempt}</strong> · {rev.payload.action}
                              {rev.payload.speed ? ` (speed=${rev.payload.speed})` : ''}
                              {rev.payload.instruction ? ` (${rev.payload.instruction})` : ''}
                              {rev.payload.reason ? ` — ${rev.payload.reason}` : ''}
                            </span>
                            <span
                              className={`badge ${
                                rev.status === 'submitted' ? 'badge-ok' : 'badge-warn'
                              }`}
                            >
                              {rev.status}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Local Notes */}
                  <div>
                    <div className="field-label" style={{ marginBottom: 4 }}>
                      <MessageSquare size={12} style={{ verticalAlign: 'middle', marginRight: 4 }} />
                      本地试听笔记（仅保存于当前浏览器，不提交 B）
                    </div>
                    <div style={{ display: 'flex', gap: 8 }}>
                      <input
                        className="input"
                        value={noteDraft}
                        onChange={(e) => setNoteDraft(e.target.value)}
                        placeholder="记录此候选听感、重音或处理意见…"
                      />
                      <button type="button" className="btn btn-sm" onClick={handleSaveLocalNote}>
                        保存笔记
                      </button>
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        </>
      ) : (
        /* C9 Cross-Chapter Drift Timeline */
        <div>
          <div className="card" style={{ marginBottom: 16 }}>
            <div style={{ display: 'flex', gap: 10, alignItems: 'flex-end', flexWrap: 'wrap' }}>
              <div className="field-group" style={{ marginBottom: 0, width: 220 }}>
                <label className="field-label">项目 ID (project_id)</label>
                <input
                  className="input mono"
                  value={driftProjectId}
                  onChange={(e) => setDriftProjectId(e.target.value)}
                />
              </div>
              <div className="field-group" style={{ marginBottom: 0, width: 200 }}>
                <label className="field-label">角色 ID (character_id)</label>
                <input
                  className="input mono"
                  value={driftCharacterId}
                  onChange={(e) => setDriftCharacterId(e.target.value)}
                />
              </div>
              <button type="button" className="btn btn-primary" onClick={() => void loadDrift()}>
                <Activity size={14} />
                <span>查询跨章趋势</span>
              </button>
            </div>
            {driftData?.note && (
              <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 10 }}>
                {driftData.note}
              </div>
            )}
          </div>

          {driftError && (
            <div className="alert alert-warn" style={{ marginBottom: 16 }}>
              <span>{driftError}（尚未建档的角色返回 404；演练模式可查 <code>aishell3-c9-demo</code> / <code>lead</code>）</span>
            </div>
          )}

          {driftData && (
            <div className="split-workspace">
              <div className="card">
                <div className="card-header">
                  <h2 className="card-title">各章声纹中位数曲线 (median_reference)</h2>
                  <span className="badge">遇到 reset_reason 自动断开曲线</span>
                </div>
                <DriftChart
                  chapters={driftData.chapters}
                  selectedChapterId={selectedDriftChapter?.chapter_id || null}
                  onSelectChapter={(ch) => setSelectedDriftChapter(ch)}
                />

                <div className="table-wrap" style={{ marginTop: 14 }}>
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>章节</th>
                        <th>音色档案</th>
                        <th>中位数</th>
                        <th>状态</th>
                        <th>待复核位置</th>
                      </tr>
                    </thead>
                    <tbody>
                      {driftData.chapters.map((ch) => (
                        <tr
                          key={ch.chapter_id}
                          className={`clickable ${
                            selectedDriftChapter?.chapter_id === ch.chapter_id ? 'selected' : ''
                          }`}
                          onClick={() => setSelectedDriftChapter(ch)}
                        >
                          <td>
                            <strong>第 {ch.ordinal} 章</strong>
                            <div className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                              {ch.chapter_id}
                            </div>
                          </td>
                          <td className="mono">{ch.voice_id}</td>
                          <td className="mono">{formatCosine(ch.median_reference)}</td>
                          <td>
                            <span
                              className={`badge ${
                                ch.status === 'persistent_drift'
                                  ? 'badge-danger'
                                  : ch.status === 'watch'
                                    ? 'badge-warn'
                                    : ch.status === 'baseline'
                                      ? 'badge-blue'
                                      : 'badge-ok'
                              }`}
                            >
                              {ch.status}
                            </span>
                            {ch.reset_reason && (
                              <span className="badge badge-brand" style={{ marginLeft: 4 }}>
                                {ch.reset_reason}
                              </span>
                            )}
                          </td>
                          <td className="mono">
                            {ch.review_positions.length
                              ? ch.review_positions.map((p) => `#${formatPosition(p)}`).join(', ')
                              : '无'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              <div className="card">
                {!selectedDriftChapter ? (
                  <div className="empty-state">点击左侧章节节点查看逐句明细。</div>
                ) : (
                  <div>
                    <div className="card-header">
                      <h2 className="card-title">第 {selectedDriftChapter.ordinal} 章明细</h2>
                      <span className="mono" style={{ fontSize: 11 }}>
                        job={shortId(selectedDriftChapter.job_id, 16)}
                      </span>
                    </div>

                    {selectedDriftChapter.conflicts.length > 0 && (
                      <div className="alert alert-danger" style={{ marginBottom: 12 }}>
                        <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                          <AlertTriangle size={15} />
                          <span style={{ fontSize: 12 }}>
                            存在串角片段（不参与章内中位数统计）：position{' '}
                            {selectedDriftChapter.conflicts.join(', ')}
                          </span>
                        </div>
                      </div>
                    )}

                    <div className="list-stack">
                      {selectedDriftChapter.lines.map((line) => (
                        <div key={line.position} className="segment-row" style={{ cursor: 'default' }}>
                          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                            <span className="mono" style={{ fontWeight: 700 }}>
                              #{formatPosition(line.position)} (att={line.attempt})
                            </span>
                            <span
                              className={`badge ${
                                line.status === 'conflict'
                                  ? 'badge-danger'
                                  : line.status === 'shift'
                                    ? 'badge-warn'
                                    : 'badge-ok'
                              }`}
                            >
                              {line.status}
                            </span>
                          </div>
                          <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 4 }}>
                            参考相似度：<span className="mono">{formatCosine(line.reference_similarity)}</span> ·
                            余量：<span className="mono">{formatCosine(line.margin)}</span>
                            {line.reference_drop !== undefined && line.reference_drop !== null && (
                              <> · 较基线下降：<span className="mono">{formatCosine(line.reference_drop)}</span></>
                            )}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
