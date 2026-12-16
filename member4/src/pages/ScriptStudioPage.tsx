import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  Download,
  FileText,
  History,
  Play,
  Plus,
  RefreshCw,
  Send,
  Sparkles,
  X,
} from 'lucide-react';
import { useApp } from '../context/AppContext';
import { ApiError } from '../api/client';
import {
  analyzeChapter,
  getChapter,
  getChapterChanges,
  getChapterHistory,
  getChapterScript,
  importFileProject,
  importTextProject,
  listChapters,
  listCharacters,
  listProjects,
  patchSegment,
} from '../api/moduleA';
import type {
  Chapter,
  ChapterChanges,
  ChapterRevision,
  Character,
  Emotion,
  ProjectSummary,
  ScriptResponse,
  Segment,
  SegmentType,
} from '../types/moduleA';
import {
  EMOTION_LABELS,
  SEGMENT_TYPE_LABELS,
  STATE_LABELS,
  shortId,
  sliceUnicode,
} from '../utils/text';
import { buildBJobSubmission, downloadJson } from '../utils/export';

type SegmentFilter = 'all' | 'review' | 'dialogue' | 'narration' | 'unknown' | 'un_speakable';
type DrawerTab = 'edit' | 'history' | 'changes';

export const ScriptStudioPage: React.FC = () => {
  const {
    config,
    selectedProjectId,
    setSelectedProjectId,
    selectedChapterId,
    setSelectedChapterId,
    setActiveTab,
    pushToast,
  } = useApp();

  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [chapters, setChapters] = useState<Chapter[]>([]);
  const [characters, setCharacters] = useState<Character[]>([]);
  const [script, setScript] = useState<ScriptResponse | null>(null);
  const [chapterSourceText, setChapterSourceText] = useState<string>('');
  const [chapterStartOffset, setChapterStartOffset] = useState<number>(0);

  const [selectedSegId, setSelectedSegId] = useState<string>('');
  const [filter, setFilter] = useState<SegmentFilter>('all');
  const [search, setSearch] = useState('');
  const [drawerTab, setDrawerTab] = useState<DrawerTab>('edit');

  const [revisions, setRevisions] = useState<ChapterRevision[]>([]);
  const [sinceVersion, setSinceVersion] = useState<number>(1);
  const [changes, setChanges] = useState<ChapterChanges | null>(null);

  const [analyzing, setAnalyzing] = useState(false);
  const [savingSeg, setSavingSeg] = useState(false);
  const [conflictAlert, setConflictAlert] = useState<string | null>(null);

  // Import modal
  const [importOpen, setImportOpen] = useState(false);
  const [importMode, setImportMode] = useState<'paste' | 'file'>('paste');
  const [importTitle, setImportTitle] = useState('');
  const [importText, setImportText] = useState('');
  const [importFile, setImportFile] = useState<File | null>(null);
  const [importing, setImporting] = useState(false);

  // Segment draft state
  const [draftType, setDraftType] = useState<SegmentType>('dialogue');
  const [draftCharId, setDraftCharId] = useState('');
  const [draftText, setDraftText] = useState('');
  const [draftEmotion, setDraftEmotion] = useState<Emotion>('neutral');
  const [draftIntensity, setDraftIntensity] = useState<number>(0.5);
  const [draftInstruction, setDraftInstruction] = useState('');
  const [draftNeedsReview, setDraftNeedsReview] = useState(false);
  const [draftReviewReason, setDraftReviewReason] = useState('');

  const loadProjects = useCallback(async () => {
    try {
      const list = await listProjects(config);
      setProjects(list);
      if (list.length > 0 && (!selectedProjectId || !list.some((p) => p.id === selectedProjectId))) {
        setSelectedProjectId(list[0].id);
      } else if (list.length === 0 && selectedProjectId) {
        setSelectedProjectId('');
        setSelectedChapterId('');
      }
    } catch (err) {
      pushToast(err instanceof Error ? err.message : '读取项目列表失败', 'error');
    }
  }, [config, selectedProjectId, setSelectedProjectId, pushToast]);

  useEffect(() => {
    void loadProjects();
  }, [loadProjects]);

  const loadProjectData = useCallback(async () => {
    if (!selectedProjectId) {
      setChapters([]);
      setCharacters([]);
      return;
    }
    try {
      const [chList, charList] = await Promise.all([
        listChapters(config, selectedProjectId),
        listCharacters(config, selectedProjectId),
      ]);
      setChapters(chList);
      setCharacters(charList);
      if (chList.length > 0 && (!selectedChapterId || !chList.some((c) => c.id === selectedChapterId))) {
        setSelectedChapterId(chList[0].id);
      }
    } catch (err) {
      pushToast(err instanceof Error ? err.message : '读取章节与角色失败', 'error');
    }
  }, [config, selectedProjectId, selectedChapterId, setSelectedChapterId, pushToast]);

  useEffect(() => {
    void loadProjectData();
  }, [loadProjectData]);

  const loadChapterScript = useCallback(async () => {
    if (!selectedChapterId) {
      setScript(null);
      return;
    }
    try {
      const [scr, chDetail] = await Promise.all([
        getChapterScript(config, selectedChapterId),
        getChapter(config, selectedChapterId),
      ]);
      setScript(scr);
      setChapterSourceText(chDetail.text || '');
      setChapterStartOffset(chDetail.start || 0);
      setConflictAlert(null);
      if (scr.segments.length > 0) {
        setSelectedSegId((prev) =>
          prev && scr.segments.some((s) => s.id === prev) ? prev : scr.segments[0].id
        );
      } else {
        setSelectedSegId('');
      }
      setSinceVersion(Math.max(0, scr.script_version - 1));
    } catch (err) {
      pushToast(err instanceof Error ? err.message : '读取章节剧本失败', 'error');
    }
  }, [config, selectedChapterId, pushToast]);

  useEffect(() => {
    void loadChapterScript();
  }, [loadChapterScript]);

  const charById = useMemo(() => {
    const map: Record<string, Character> = {};
    characters.forEach((c) => {
      map[c.id] = c;
    });
    return map;
  }, [characters]);

  const selectedSegment: Segment | undefined = useMemo(
    () => script?.segments.find((s) => s.id === selectedSegId),
    [script, selectedSegId]
  );

  useEffect(() => {
    if (!selectedSegment) return;
    setDraftType(selectedSegment.type);
    setDraftCharId(selectedSegment.character_id);
    setDraftText(selectedSegment.text);
    setDraftEmotion(selectedSegment.emotion);
    setDraftIntensity(selectedSegment.intensity);
    setDraftInstruction(selectedSegment.instruction);
    setDraftNeedsReview(selectedSegment.needs_review);
    setDraftReviewReason(selectedSegment.review_reason);
  }, [selectedSegment]);

  const filteredSegments = useMemo(() => {
    if (!script) return [];
    const q = search.trim().toLowerCase();
    return script.segments.filter((seg) => {
      const ch = charById[seg.character_id];
      if (filter === 'review' && !seg.needs_review) return false;
      if (filter === 'dialogue' && seg.type !== 'dialogue') return false;
      if (filter === 'narration' && seg.type !== 'narration') return false;
      if (filter === 'unknown' && ch?.kind !== 'unknown') return false;
      if (filter === 'un_speakable' && seg.speakable) return false;
      if (q) {
        const hit =
          seg.text.toLowerCase().includes(q) ||
          seg.raw_text.toLowerCase().includes(q) ||
          (ch?.name || '').toLowerCase().includes(q) ||
          seg.instruction.toLowerCase().includes(q);
        if (!hit) return false;
      }
      return true;
    });
  }, [script, filter, search, charById]);

  const activeChapter = chapters.find((c) => c.id === selectedChapterId);

  const handleAnalyze = async (force: boolean) => {
    if (!activeChapter) return;
    if (force && !window.confirm('强制重新分析将覆盖该章已有剧本与人工修订（旧片段 ID 将进入废弃列表），确认继续吗？')) {
      return;
    }
    setAnalyzing(true);
    try {
      const result = await analyzeChapter(
        config,
        activeChapter.id,
        activeChapter.script_version,
        force
      );
      setScript(result);
      await loadProjectData();
      pushToast(`章节《${activeChapter.title}》分析完成（V${result.script_version}）`, 'success');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : '章节分析失败', 'error');
    } finally {
      setAnalyzing(false);
    }
  };

  const handleTypeChange = (nextType: SegmentType) => {
    setDraftType(nextType);
    const narrator = characters.find((c) => c.kind === 'narrator');
    const firstPerson = characters.find((c) => c.kind === 'person') || characters.find((c) => c.kind === 'unknown');
    if (nextType === 'narration' && narrator) {
      setDraftCharId(narrator.id);
    } else if (nextType === 'dialogue' && charById[draftCharId]?.kind === 'narrator' && firstPerson) {
      setDraftCharId(firstPerson.id);
    }
  };

  const handleSaveSegment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedSegment || !script) return;
    setSavingSeg(true);
    setConflictAlert(null);
    try {
      const res = await patchSegment(config, selectedSegment.id, {
        expected_script_version: script.script_version,
        type: draftType,
        character_id: draftCharId,
        text: draftText,
        emotion: draftEmotion,
        intensity: Number(draftIntensity),
        instruction: draftInstruction,
        needs_review: draftNeedsReview,
        review_reason: draftReviewReason,
      });
      await loadChapterScript();
      await loadProjectData();
      pushToast(
        res.changed_segment_ids.length
          ? `已保存（剧本版本升至 V${res.script_version}，已标记重录）`
          : `已保存（V${res.script_version}）`,
        'success'
      );
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setConflictAlert(err.message || '剧本版本已变化（409 VERSION_CONFLICT），请先刷新后再确认保存。');
      } else {
        pushToast(err instanceof Error ? err.message : '保存片段失败', 'error');
      }
    } finally {
      setSavingSeg(false);
    }
  };

  const handleLoadHistory = async () => {
    if (!selectedChapterId) return;
    try {
      const list = await getChapterHistory(config, selectedChapterId);
      setRevisions(list);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : '读取版本历史失败', 'error');
    }
  };

  const handleQueryChanges = async () => {
    if (!selectedChapterId) return;
    try {
      const res = await getChapterChanges(config, selectedChapterId, sinceVersion);
      setChanges(res);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : '查询版本差异失败', 'error');
    }
  };

  useEffect(() => {
    if (drawerTab === 'history') void handleLoadHistory();
    if (drawerTab === 'changes') void handleQueryChanges();
  }, [drawerTab, selectedChapterId]);

  const handleImportSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setImporting(true);
    try {
      const res =
        importMode === 'paste'
          ? await importTextProject(config, importTitle, importText)
          : await importFileProject(config, importFile!, importTitle);
      setImportOpen(false);
      setImportTitle('');
      setImportText('');
      setImportFile(null);
      await loadProjects();
      setSelectedProjectId(res.id);
      if (res.chapters[0]) setSelectedChapterId(res.chapters[0].id);
      pushToast(`成功导入《${res.title}》（${res.chapters.length} 章）`, 'success');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : '导入失败', 'error');
    } finally {
      setImporting(false);
    }
  };

  const handleExportBJson = () => {
    if (!script) return;
    const { submission, skippedCount, unreviewedSegments } = buildBJobSubmission(script, true);
    if (!submission.segments.length) {
      pushToast('当前章节没有可朗读的片段', 'error');
      return;
    }
    if (unreviewedSegments.length > 0) {
      pushToast(`提示：尚有 ${unreviewedSegments.length} 条待复核片段，导出文件请核对后再提交正式配音`, 'info');
    }
    downloadJson(`job-v${script.script_version}-${script.chapter_id.slice(0, 8)}.json`, submission);
    pushToast(`已导出 ${submission.segments.length} 条片段（跳过 ${skippedCount} 条不可朗读）`, 'success');
  };

  const reviewCount = script?.segments.filter((s) => s.needs_review).length || 0;

  // Compute local slice preview inside chapter source text using Unicode code-point offsets
  const localUnicodeSlice = useMemo(() => {
    if (!selectedSegment || !chapterSourceText) return '';
    const relStart = selectedSegment.start - chapterStartOffset;
    const relEnd = selectedSegment.end - chapterStartOffset;
    if (relStart < 0 || relEnd < relStart) return selectedSegment.raw_text;
    return sliceUnicode(chapterSourceText, relStart, relEnd);
  }, [selectedSegment, chapterSourceText, chapterStartOffset]);

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">剧本工坊 · A 模块</h1>
          <p className="page-desc">
            小说导入、分章与 LLM 标注、Unicode 原文位置追溯、待复核人工修正与版本差异查询。
          </p>
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <select
            className="select"
            style={{ width: 220 }}
            value={selectedProjectId}
            onChange={(e) => {
              setSelectedProjectId(e.target.value);
              setSelectedChapterId('');
            }}
            aria-label="选择小说项目"
          >
            {projects.length === 0 && <option value="">暂无项目</option>}
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.title}
              </option>
            ))}
          </select>
          <button type="button" className="btn btn-primary" onClick={() => setImportOpen(true)}>
            <Plus size={15} />
            <span>导入小说</span>
          </button>
        </div>
      </div>

      {/* Chapter selector bar */}
      <div className="card" style={{ marginBottom: 16 }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
            <span className="field-label">当前章节：</span>
            <select
              className="select"
              style={{ width: 240 }}
              value={selectedChapterId}
              onChange={(e) => setSelectedChapterId(e.target.value)}
              aria-label="选择章节"
            >
              {chapters.map((ch) => (
                <option key={ch.id} value={ch.id}>
                  第 {ch.ordinal} 章 · {ch.title} (V{ch.script_version})
                </option>
              ))}
            </select>
            {activeChapter && (
              <>
                <span
                  className={`badge ${
                    activeChapter.status === 'ready'
                      ? 'badge-ok'
                      : activeChapter.status === 'failed'
                        ? 'badge-danger'
                        : 'badge-warn'
                  }`}
                >
                  {STATE_LABELS[activeChapter.status] || activeChapter.status}
                </span>
                <span className="badge">剧本版本 V{activeChapter.script_version}</span>
                {reviewCount > 0 && <span className="badge badge-warn">待复核 {reviewCount} 条</span>}
              </>
            )}
          </div>

          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            {activeChapter && activeChapter.script_version === 0 && (
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={analyzing}
                onClick={() => void handleAnalyze(false)}
              >
                <Sparkles size={14} />
                <span>{analyzing ? '模型分析中…' : '开始章节分析'}</span>
              </button>
            )}
            {activeChapter && activeChapter.script_version > 0 && (
              <button
                type="button"
                className="btn btn-sm"
                disabled={analyzing}
                onClick={() => void handleAnalyze(true)}
              >
                <RefreshCw size={14} />
                <span>{analyzing ? '重新分析中…' : '强制重新分析'}</span>
              </button>
            )}
            <button
              type="button"
              className="btn btn-sm"
              disabled={!script || script.segments.length === 0}
              onClick={handleExportBJson}
            >
              <Download size={14} />
              <span>导出 B 任务 JSON</span>
            </button>
            <button
              type="button"
              className="btn btn-sm btn-primary"
              disabled={!script || script.status !== 'ready'}
              onClick={() => setActiveTab('synthesis')}
            >
              <Send size={14} />
              <span>去 B 配音</span>
            </button>
          </div>
        </div>

        {activeChapter?.summary && (
          <div style={{ marginTop: 10, padding: '8px 12px', background: 'var(--bg-canvas)', borderRadius: 8, fontSize: 12 }}>
            <strong>章节前情摘要：</strong>
            {activeChapter.summary}
          </div>
        )}
        {activeChapter?.error && (
          <div className="alert alert-danger" style={{ marginTop: 10 }}>
            <span>分析错误：{activeChapter.error}</span>
          </div>
        )}
      </div>

      {/* Main split workspace */}
      <div className="split-workspace">
        {/* Left: segment list */}
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">
              <FileText size={16} />
              <span>剧本片段 ({filteredSegments.length}/{script?.segments.length ?? 0})</span>
            </h2>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              <input
                className="input"
                style={{ width: 170, padding: '4px 8px', fontSize: 12 }}
                placeholder="搜索台词/角色/指令…"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
              <select
                className="select"
                style={{ width: 120, padding: '4px 8px', fontSize: 12 }}
                value={filter}
                onChange={(e) => setFilter(e.target.value as SegmentFilter)}
              >
                <option value="all">全部片段</option>
                <option value="review">仅待复核</option>
                <option value="dialogue">仅对白</option>
                <option value="narration">仅旁白</option>
                <option value="unknown">未知角色</option>
                <option value="un_speakable">不朗读</option>
              </select>
            </div>
          </div>

          {!script || script.segments.length === 0 ? (
            <div className="empty-state">
              {activeChapter?.status === 'pending'
                ? '本章节尚未分析，请点击上方「开始章节分析」。'
                : '当前筛选下没有剧本片段。'}
            </div>
          ) : (
            <div className="list-stack" style={{ maxHeight: '64vh', overflowY: 'auto', paddingRight: 4 }}>
              {filteredSegments.map((seg) => {
                const char = charById[seg.character_id];
                const isSelected = seg.id === selectedSegId;
                return (
                  <div
                    key={seg.id}
                    className={`segment-row ${isSelected ? 'selected' : ''} ${
                      seg.needs_review ? 'needs-review' : ''
                    } ${!seg.speakable ? 'muted' : ''}`}
                    onClick={() => {
                      setSelectedSegId(seg.id);
                      setDrawerTab('edit');
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, marginBottom: 4 }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                        <span className="mono" style={{ fontSize: 12, fontWeight: 700 }}>
                          #{String(seg.ordinal).padStart(2, '0')}
                        </span>
                        <span className={`badge ${seg.type === 'dialogue' ? 'badge-blue' : ''}`}>
                          {SEGMENT_TYPE_LABELS[seg.type]}
                        </span>
                        <span className="badge badge-brand">{char?.name || shortId(seg.character_id)}</span>
                        <span className="badge">{seg.emotion} ({seg.intensity.toFixed(1)})</span>
                        {!seg.speakable && <span className="badge">跳过朗读</span>}
                        {seg.needs_review && <span className="badge badge-warn">待复核</span>}
                      </div>
                      <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                        v{seg.version} · [{seg.start}:{seg.end}]
                      </span>
                    </div>

                    <div style={{ fontSize: 14, fontWeight: 500 }}>
                      {seg.text || <span style={{ color: 'var(--text-muted)' }}>（空朗读文本，B 将跳过）</span>}
                    </div>
                    {seg.instruction && (
                      <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 3 }}>
                        指令：{seg.instruction}
                      </div>
                    )}
                    {seg.needs_review && seg.review_reason && (
                      <div style={{ fontSize: 12, color: 'var(--warn)', marginTop: 4 }}>
                        <AlertTriangle size={12} style={{ verticalAlign: 'middle' }} /> {seg.review_reason}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Right: Inspector & History/Changes */}
        <div className="card">
          <div className="tabs">
            <button
              type="button"
              className={`tab-btn ${drawerTab === 'edit' ? 'active' : ''}`}
              onClick={() => setDrawerTab('edit')}
            >
              片段核对与修改
            </button>
            <button
              type="button"
              className={`tab-btn ${drawerTab === 'history' ? 'active' : ''}`}
              onClick={() => setDrawerTab('history')}
            >
              <History size={13} style={{ verticalAlign: 'middle', marginRight: 4 }} />
              版本历史
            </button>
            <button
              type="button"
              className={`tab-btn ${drawerTab === 'changes' ? 'active' : ''}`}
              onClick={() => setDrawerTab('changes')}
            >
              待重算查询 (给 B)
            </button>
          </div>

          {drawerTab === 'edit' && (
            <>
              {conflictAlert && (
                <div className="alert alert-danger" style={{ marginBottom: 12 }}>
                  <div>
                    <div style={{ fontWeight: 700 }}>版本冲突 (409)</div>
                    <div style={{ fontSize: 12 }}>{conflictAlert}</div>
                  </div>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => void loadChapterScript()}
                  >
                    刷新最新剧本
                  </button>
                </div>
              )}

              {!selectedSegment ? (
                <div className="empty-state">请在左侧选择一条剧本片段。</div>
              ) : (
                <form onSubmit={(e) => void handleSaveSegment(e)}>
                  <div
                    style={{
                      padding: 10,
                      borderRadius: 8,
                      background: 'var(--bg-canvas)',
                      marginBottom: 12,
                      fontSize: 12,
                    }}
                  >
                    <div style={{ fontWeight: 600, marginBottom: 4 }}>
                      原文切片追溯 (Unicode [{selectedSegment.start}..{selectedSegment.end}])
                    </div>
                    <div style={{ color: 'var(--text-secondary)' }}>{localUnicodeSlice}</div>
                  </div>

                  <div className="grid-2">
                    <div className="field-group">
                      <label className="field-label">片段类型</label>
                      <select
                        className="select"
                        value={draftType}
                        onChange={(e) => handleTypeChange(e.target.value as SegmentType)}
                      >
                        <option value="narration">旁白 (narration)</option>
                        <option value="dialogue">对白 (dialogue)</option>
                      </select>
                    </div>
                    <div className="field-group">
                      <label className="field-label">归属角色</label>
                      <select
                        className="select"
                        value={draftCharId}
                        onChange={(e) => setDraftCharId(e.target.value)}
                      >
                        {characters
                          .filter((c) =>
                            draftType === 'narration' ? c.kind === 'narrator' : c.kind !== 'narrator'
                          )
                          .map((c) => (
                            <option key={c.id} value={c.id}>
                              {c.name} ({c.kind})
                            </option>
                          ))}
                      </select>
                    </div>
                  </div>

                  <div className="field-group">
                    <label className="field-label">朗读文本 text（清空则标记 speakable=false，跳过配音）</label>
                    <textarea
                      className="textarea"
                      rows={3}
                      value={draftText}
                      onChange={(e) => setDraftText(e.target.value)}
                    />
                  </div>

                  <div className="grid-2">
                    <div className="field-group">
                      <label className="field-label">情绪标签</label>
                      <select
                        className="select"
                        value={draftEmotion}
                        onChange={(e) => setDraftEmotion(e.target.value as Emotion)}
                      >
                        {Object.entries(EMOTION_LABELS).map(([k, label]) => (
                          <option key={k} value={k}>
                            {label}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="field-group">
                      <label className="field-label">表达强度 ({draftIntensity.toFixed(2)})</label>
                      <input
                        type="range"
                        min={0}
                        max={1}
                        step={0.05}
                        value={draftIntensity}
                        onChange={(e) => setDraftIntensity(Number(e.target.value))}
                        style={{ marginTop: 8 }}
                      />
                    </div>
                  </div>

                  <div className="field-group">
                    <label className="field-label">朗读指令 (instruction)</label>
                    <input
                      className="input"
                      value={draftInstruction}
                      onChange={(e) => setDraftInstruction(e.target.value)}
                      placeholder="例如：压低声音怯怯解释 / 重读“才”字"
                    />
                  </div>

                  <div className="field-group">
                    <label style={{ display: 'inline-flex', alignItems: 'center', gap: 8, cursor: 'pointer', fontSize: 13 }}>
                      <input
                        type="checkbox"
                        checked={draftNeedsReview}
                        onChange={(e) => setDraftNeedsReview(e.target.checked)}
                      />
                      <span>标记为待人工复核 (needs_review)</span>
                    </label>
                  </div>

                  {draftNeedsReview && (
                    <div className="field-group">
                      <label className="field-label">复核原因</label>
                      <input
                        className="input"
                        value={draftReviewReason}
                        onChange={(e) => setDraftReviewReason(e.target.value)}
                      />
                    </div>
                  )}

                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 14 }}>
                    <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                      提交版本 expected_script_version = {script?.script_version}
                    </span>
                    <button type="submit" className="btn btn-primary" disabled={savingSeg}>
                      <Play size={13} />
                      <span>{savingSeg ? '保存中…' : '保存片段修正'}</span>
                    </button>
                  </div>
                </form>
              )}
            </>
          )}

          {drawerTab === 'history' && (
            <div className="list-stack" style={{ maxHeight: '55vh', overflowY: 'auto' }}>
              {revisions.length === 0 ? (
                <div className="empty-state">暂无修订记录。</div>
              ) : (
                revisions.map((rev) => (
                  <div key={String(rev.id)} className="segment-row" style={{ cursor: 'default' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <span className="badge badge-brand">V{rev.script_version} · {rev.action}</span>
                      <span style={{ fontSize: 11, color: 'var(--text-muted)' }}>{rev.created_at}</span>
                    </div>
                    <div style={{ fontSize: 12, marginTop: 6, color: 'var(--text-secondary)' }}>
                      待重算 ID：{rev.changed_segment_ids.length} 条 · 废弃 ID：
                      {rev.invalidated_segment_ids.length} 条
                    </div>
                  </div>
                ))
              )}
            </div>
          )}

          {drawerTab === 'changes' && (
            <div>
              <div style={{ display: 'flex', gap: 8, alignItems: 'flex-end', marginBottom: 12 }}>
                <div className="field-group" style={{ marginBottom: 0, flex: 1 }}>
                  <label className="field-label">起始对比版本 (since_version)</label>
                  <input
                    type="number"
                    min={0}
                    max={script?.script_version ?? 0}
                    className="input"
                    value={sinceVersion}
                    onChange={(e) => setSinceVersion(Number(e.target.value))}
                  />
                </div>
                <button type="button" className="btn btn-primary" onClick={() => void handleQueryChanges()}>
                  查询变更
                </button>
              </div>
              {changes && (
                <div className="diff-box">
                  <div>
                    <strong>当前版本：</strong>V{changes.script_version}
                  </div>
                  <div>
                    <strong>待重算片段 (changed_segment_ids)：</strong>
                    {changes.changed_segment_ids.length ? (
                      <div className="mono" style={{ fontSize: 11, marginTop: 4 }}>
                        {changes.changed_segment_ids.join(', ')}
                      </div>
                    ) : (
                      '无'
                    )}
                  </div>
                  <div>
                    <strong>已废弃片段 (invalidated_segment_ids)：</strong>
                    {changes.invalidated_segment_ids.length ? (
                      <div className="mono" style={{ fontSize: 11, marginTop: 4 }}>
                        {changes.invalidated_segment_ids.join(', ')}
                      </div>
                    ) : (
                      '无'
                    )}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Import modal */}
      {importOpen && (
        <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="导入小说">
          <div className="modal-card">
            <div className="card-header">
              <h3 className="card-title">导入小说文本</h3>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setImportOpen(false)}>
                <X size={16} />
              </button>
            </div>
            <div className="tabs">
              <button
                type="button"
                className={`tab-btn ${importMode === 'paste' ? 'active' : ''}`}
                onClick={() => setImportMode('paste')}
              >
                粘贴正文导入
              </button>
              <button
                type="button"
                className={`tab-btn ${importMode === 'file' ? 'active' : ''}`}
                onClick={() => setImportMode('file')}
              >
                上传 .txt 文件
              </button>
            </div>

            <form onSubmit={(e) => void handleImportSubmit(e)}>
              <div className="field-group">
                <label className="field-label">小说名称 {importMode === 'file' ? '（可选，默认文件名）' : ''}</label>
                <input
                  className="input"
                  required={importMode === 'paste'}
                  value={importTitle}
                  onChange={(e) => setImportTitle(e.target.value)}
                  placeholder="例如：西游记节选"
                />
              </div>

              {importMode === 'paste' ? (
                <div className="field-group">
                  <label className="field-label">小说正文</label>
                  <textarea
                    className="textarea"
                    rows={8}
                    required
                    value={importText}
                    onChange={(e) => setImportText(e.target.value)}
                    placeholder="第一章 ...&#10;张三推开门，怒道：“你怎么才来！”"
                  />
                </div>
              ) : (
                <div className="field-group">
                  <label className="field-label">选择 .txt 文件（支持 UTF-8 / GB18030 / UTF-16 BOM，≤ 10 MiB）</label>
                  <input
                    type="file"
                    accept=".txt"
                    required
                    onChange={(e) => setImportFile(e.target.files?.[0] || null)}
                  />
                </div>
              )}

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
                <button type="button" className="btn" onClick={() => setImportOpen(false)}>
                  取消
                </button>
                <button type="submit" className="btn btn-primary" disabled={importing}>
                  {importing ? '导入中…' : '确认导入'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};
