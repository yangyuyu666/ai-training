import React, { useCallback, useEffect, useState } from 'react';
import { Check, Edit3, Plus, Upload, Users, Volume2, X } from 'lucide-react';
import { useApp } from '../context/AppContext';
import { ApiError } from '../api/client';
import {
  createCharacter,
  listCharacters,
  listProjects,
  patchCharacter,
} from '../api/moduleA';
import {
  getBindings,
  getVoicePreviewUrl,
  listVoices,
  putBinding,
} from '../api/moduleB';
import type { Character, ProjectSummary } from '../types/moduleA';
import type { BindingsMap, VoiceProfile } from '../types/moduleB';
import type { CastingProposalFile } from '../types/moduleC';
import { AudioPlayer } from '../components/AudioPlayer';
import { shortId } from '../utils/text';

export const CharactersVoicesPage: React.FC = () => {
  const { config, selectedProjectId, setSelectedProjectId, pushToast } = useApp();

  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [characters, setCharacters] = useState<Character[]>([]);
  const [voices, setVoices] = useState<VoiceProfile[]>([]);
  const [bindings, setBindings] = useState<BindingsMap>({});
  const [previewVoiceId, setPreviewVoiceId] = useState<string>('');
  const [savingBindingCharId, setSavingBindingCharId] = useState<string>('');

  // Character modal
  const [charModalMode, setCharModalMode] = useState<'create' | 'edit' | null>(null);
  const [editingChar, setEditingChar] = useState<Character | null>(null);
  const [charName, setCharName] = useState('');
  const [charDesc, setCharDesc] = useState('');
  const [charAliases, setCharAliases] = useState('');
  const [charConflict, setCharConflict] = useState<string | null>(null);
  const [savingChar, setSavingChar] = useState(false);

  // C11 casting proposal
  const [castingProposal, setCastingProposal] = useState<CastingProposalFile | null>(null);

  const loadAll = useCallback(async () => {
    const [projRes, voiceRes] = await Promise.allSettled([
      listProjects(config),
      listVoices(config),
    ]);

    if (voiceRes.status === 'fulfilled') {
      const voiceList = voiceRes.value;
      setVoices(voiceList);
      setPreviewVoiceId((prev) =>
        prev && voiceList.some((v) => v.voice_id === prev)
          ? prev
          : voiceList[0]?.voice_id || ''
      );
    } else {
      setVoices([]);
      pushToast(
        voiceRes.reason instanceof Error
          ? `B 音色列表加载失败：${voiceRes.reason.message}`
          : 'B 音色列表加载失败',
        'error'
      );
    }

    if (projRes.status === 'fulfilled') {
      const projList = projRes.value;
      setProjects(projList);
      const targetProj =
        selectedProjectId && projList.some((p) => p.id === selectedProjectId)
          ? selectedProjectId
          : projList[0]?.id || '';
      if (targetProj && targetProj !== selectedProjectId) {
        setSelectedProjectId(targetProj);
      }
      if (targetProj) {
        try {
          const [charList, bindMap] = await Promise.all([
            listCharacters(config, targetProj),
            getBindings(config, targetProj).catch(() => ({} as BindingsMap)),
          ]);
          setCharacters(charList);
          setBindings(bindMap);
        } catch (err) {
          setCharacters([]);
          setBindings({});
          pushToast(err instanceof Error ? err.message : '加载项目角色失败', 'error');
        }
      } else {
        setCharacters([]);
        setBindings({});
      }
    } else {
      setProjects([]);
      setCharacters([]);
      setBindings({});
      pushToast('A 模块暂未连接，已跳过项目与角色加载；B 音色库仍可试听', 'info');
    }
  }, [config, selectedProjectId, setSelectedProjectId, pushToast]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const openCreateModal = () => {
    setCharModalMode('create');
    setEditingChar(null);
    setCharName('');
    setCharDesc('');
    setCharAliases('');
    setCharConflict(null);
  };

  const openEditModal = (ch: Character) => {
    setCharModalMode('edit');
    setEditingChar(ch);
    setCharName(ch.name);
    setCharDesc(ch.description);
    setCharAliases(ch.aliases.join(', '));
    setCharConflict(null);
  };

  const handleSaveCharacter = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedProjectId) return;
    setSavingChar(true);
    setCharConflict(null);
    const aliases = charAliases
      .split(/[,，\n]/)
      .map((s) => s.trim())
      .filter(Boolean);

    try {
      if (charModalMode === 'create') {
        await createCharacter(config, selectedProjectId, {
          name: charName.trim(),
          description: charDesc.trim(),
          aliases,
        });
        pushToast(`已新建角色「${charName.trim()}」`, 'success');
      } else if (charModalMode === 'edit' && editingChar) {
        await patchCharacter(config, editingChar.id, {
          expected_version: editingChar.version,
          name: charName.trim(),
          description: charDesc.trim(),
          aliases,
        });
        pushToast(`角色「${charName.trim()}」已更新`, 'success');
      }
      setCharModalMode(null);
      await loadAll();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setCharConflict(err.message || '角色版本冲突或名称/别名与其他角色重复，请刷新后核对');
      } else {
        pushToast(err instanceof Error ? err.message : '保存角色失败', 'error');
      }
    } finally {
      setSavingChar(false);
    }
  };

  const handleBindVoice = async (characterId: string, voiceId: string) => {
    if (!selectedProjectId || !voiceId) return;
    setSavingBindingCharId(characterId);
    try {
      await putBinding(config, selectedProjectId, characterId, voiceId);
      setBindings((prev) => ({ ...prev, [characterId]: voiceId }));
      pushToast(`已绑定音色 ${voiceId}`, 'success');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : '绑定音色失败', 'error');
    } finally {
      setSavingBindingCharId('');
    }
  };

  const handleUploadCasting = async (file: File | undefined) => {
    if (!file) return;
    try {
      const text = await file.text();
      const parsed = JSON.parse(text) as CastingProposalFile;
      if (!parsed || !Array.isArray(parsed.roles)) {
        throw new Error('JSON 中缺少 roles 数组');
      }
      setCastingProposal(parsed);
      pushToast(`已读取 C11 选声方案（${parsed.roles.length} 条角色建议）`, 'success');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : '解析 C11 JSON 失败', 'error');
    }
  };

  const handleApplyCastingProposals = async () => {
    if (!castingProposal || !selectedProjectId) return;
    const validProposals = castingProposal.roles.filter(
      (r) =>
        r.status === 'proposal' &&
        r.character_id &&
        r.voice_id &&
        voices.some((v) => v.voice_id === r.voice_id)
    );
    if (!validProposals.length) {
      pushToast('没有可直接应用到当前 B 音色库的 proposal 绑定', 'error');
      return;
    }
    let applied = 0;
    for (const item of validProposals) {
      try {
        await putBinding(config, selectedProjectId, item.character_id!, item.voice_id!);
        applied++;
      } catch {
        // continue
      }
    }
    await loadAll();
    pushToast(`已将 ${applied}/${validProposals.length} 条选声建议绑定到 B`, 'success');
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">角色与音色管理 · A + B + C11</h1>
          <p className="page-desc">
            维护稳定角色 ID 与别名，试听 B 模块参考音色并建立绑定，支持导入 C11 智能选声方案。
          </p>
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <select
            className="select"
            style={{ width: 230 }}
            value={selectedProjectId}
            onChange={(e) => setSelectedProjectId(e.target.value)}
            aria-label="选择项目"
          >
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.title}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="btn btn-primary"
            disabled={!selectedProjectId}
            onClick={openCreateModal}
          >
            <Plus size={15} />
            <span>新建角色</span>
          </button>
        </div>
      </div>

      <div className="split-workspace" style={{ marginBottom: 18 }}>
        {/* Left: Characters + Bindings */}
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">
              <Users size={16} />
              <span>项目角色表与 B 音色绑定 ({characters.length})</span>
            </h2>
          </div>

          {characters.length === 0 ? (
            <div className="empty-state">请先在「剧本工坊」选择或导入项目。</div>
          ) : (
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>角色 / 稳定 ID</th>
                    <th>别名与设定</th>
                    <th>B 音色绑定</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {characters.map((ch) => {
                    const boundVoice = bindings[ch.id] || '';
                    return (
                      <tr key={ch.id}>
                        <td>
                          <div style={{ fontWeight: 700, display: 'flex', alignItems: 'center', gap: 6 }}>
                            <span>{ch.name}</span>
                            <span
                              className={`badge ${
                                ch.kind === 'narrator'
                                  ? 'badge-blue'
                                  : ch.kind === 'unknown'
                                    ? 'badge-warn'
                                    : ''
                              }`}
                            >
                              {ch.kind}
                            </span>
                          </div>
                          <div className="mono" style={{ fontSize: 11, color: 'var(--text-muted)', marginTop: 2 }}>
                            {shortId(ch.id, 14)} · v{ch.version}
                          </div>
                        </td>
                        <td>
                          <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                            {ch.description || '—'}
                          </div>
                          {ch.aliases.length > 0 && (
                            <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap', marginTop: 4 }}>
                              {ch.aliases.map((al) => (
                                <span key={al} className="badge">
                                  {al}
                                </span>
                              ))}
                            </div>
                          )}
                        </td>
                        <td>
                          <select
                            className="select"
                            style={{ minWidth: 165 }}
                            value={boundVoice}
                            disabled={savingBindingCharId === ch.id}
                            onChange={(e) => void handleBindVoice(ch.id, e.target.value)}
                            aria-label={`为 ${ch.name} 选择音色`}
                          >
                            <option value="">-- 未绑定 --</option>
                            {voices.map((v) => (
                              <option key={v.voice_id} value={v.voice_id}>
                                {v.voice_id}
                                {v.label ? ` · ${v.label}` : ''} (v{v.version})
                              </option>
                            ))}
                          </select>
                        </td>
                        <td>
                          <button
                            type="button"
                            className="btn btn-sm"
                            disabled={ch.kind !== 'person'}
                            title={ch.kind !== 'person' ? '系统旁白与未知角色不可修改' : '编辑角色'}
                            onClick={() => openEditModal(ch)}
                          >
                            <Edit3 size={13} />
                            <span>编辑</span>
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* Right: B Voice Library & Audition */}
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">
              <Volume2 size={16} />
              <span>B 音色档案库试听 ({voices.length})</span>
            </h2>
          </div>
          {voices.length === 0 ? (
            <div className="empty-state">暂未读取到 B 模块音色列表。</div>
          ) : (
            <div className="list-stack">
              {voices.map((v) => {
                const isActive = previewVoiceId === v.voice_id;
                const previewUrl = getVoicePreviewUrl(config, v.voice_id);
                return (
                  <div
                    key={v.voice_id}
                    className={`segment-row ${isActive ? 'selected' : ''}`}
                    onClick={() => setPreviewVoiceId(v.voice_id)}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, marginBottom: 6 }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                        <strong className="mono">{v.voice_id}</strong>
                        {v.label && (
                          <span style={{ fontSize: 12, color: 'var(--text-secondary)' }}>{v.label}</span>
                        )}
                      </div>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                        {v.gender && <span className="badge">{v.gender}</span>}
                        <span className="badge">v{v.version}</span>
                      </div>
                    </div>
                    <AudioPlayer src={previewUrl} compact label="试听参考音" />
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>

      {/* C11 Casting Proposal Importer */}
      <div className="card">
        <div className="card-header">
          <div>
            <h2 className="card-title">C11 智能选声方案导入与核验</h2>
            <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 2 }}>
              支持导入 C11 导出的选声 JSON；仅 <code>status=proposal</code> 且角色 ID、音色已建档的条目可直接应用绑定。
            </div>
          </div>
          <label className="btn btn-sm" style={{ cursor: 'pointer' }}>
            <Upload size={14} />
            <span>导入 C11 选声 JSON</span>
            <input
              type="file"
              accept=".json"
              style={{ display: 'none' }}
              onChange={(e) => void handleUploadCasting(e.target.files?.[0])}
            />
          </label>
        </div>

        {!castingProposal ? (
          <div className="empty-state" style={{ padding: '20px 12px' }}>
            尚未导入 C11 选声方案文件。
          </div>
        ) : (
          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
              <span style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                方案项目：<span className="mono">{castingProposal.project_id || '未指定'}</span>
                {castingProposal.project_id &&
                  selectedProjectId &&
                  castingProposal.project_id !== selectedProjectId && (
                    <span className="badge badge-warn" style={{ marginLeft: 8 }}>
                      注意：与当前选中项目 ID 不一致
                    </span>
                  )}
              </span>
              <button
                type="button"
                className="btn btn-sm btn-primary"
                onClick={() => void handleApplyCastingProposals()}
              >
                <Check size={14} />
                <span>应用全部 proposal 绑定到 B</span>
              </button>
            </div>
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>角色名 / ID</th>
                    <th>状态</th>
                    <th>建议 voice_id</th>
                    <th>参考 SHA-256</th>
                    <th>说明</th>
                  </tr>
                </thead>
                <tbody>
                  {castingProposal.roles.map((r, idx) => (
                    <tr key={idx}>
                      <td>
                        <strong>{r.name || r.label || '未命名'}</strong>
                        <div className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                          {r.character_id || '无正式 character_id'}
                        </div>
                      </td>
                      <td>
                        <span
                          className={`badge ${
                            r.status === 'proposal'
                              ? 'badge-ok'
                              : r.status === 'needs_profile'
                                ? 'badge-warn'
                                : 'badge-danger'
                          }`}
                        >
                          {r.status}
                        </span>
                      </td>
                      <td className="mono">{r.voice_id || '—'}</td>
                      <td className="mono" style={{ fontSize: 11 }}>
                        {shortId(r.reference_sha256 || r.audition_sha256, 16)}
                      </td>
                      <td style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                        {r.status === 'proposal'
                          ? '可作为 B 绑定建议'
                          : r.status === 'needs_profile'
                            ? '需先准备参考录音并在 B 建档'
                            : r.status === 'needs_character_id'
                              ? '临时角色，需映射 A 的正式角色 ID'
                              : r.reason || '无可用声音'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>

      {/* Create / Edit Character Modal */}
      {charModalMode && (
        <div className="modal-backdrop" role="dialog" aria-modal="true">
          <div className="modal-card">
            <div className="card-header">
              <h3 className="card-title">{charModalMode === 'create' ? '新建角色' : '编辑角色'}</h3>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setCharModalMode(null)}>
                <X size={16} />
              </button>
            </div>
            {charConflict && (
              <div className="alert alert-danger" style={{ marginBottom: 12 }}>
                <span>{charConflict}</span>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => {
                    setCharModalMode(null);
                    void loadAll();
                  }}
                >
                  刷新列表
                </button>
              </div>
            )}
            <form onSubmit={(e) => void handleSaveCharacter(e)}>
              <div className="field-group">
                <label className="field-label">正式姓名</label>
                <input
                  className="input"
                  required
                  maxLength={80}
                  value={charName}
                  onChange={(e) => setCharName(e.target.value)}
                />
              </div>
              <div className="field-group">
                <label className="field-label">角色描述 / 声线特征</label>
                <textarea
                  className="textarea"
                  rows={3}
                  maxLength={1000}
                  value={charDesc}
                  onChange={(e) => setCharDesc(e.target.value)}
                />
              </div>
              <div className="field-group">
                <label className="field-label">别名（逗号或换行分隔，留空表示清空）</label>
                <input
                  className="input"
                  value={charAliases}
                  onChange={(e) => setCharAliases(e.target.value)}
                  placeholder="例如：张师兄, 小张"
                />
              </div>
              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
                <button type="button" className="btn" onClick={() => setCharModalMode(null)}>
                  取消
                </button>
                <button type="submit" className="btn btn-primary" disabled={savingChar}>
                  {savingChar ? '保存中…' : '保存'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};
