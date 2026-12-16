import React, { useEffect, useState } from 'react';
import {
  ArrowRight,
  BookOpenText,
  CheckCircle2,
  FileAudio2,
  Server,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';
import { useApp } from '../context/AppContext';
import { listProjects } from '../api/moduleA';
import { getJobStatus, listVoices } from '../api/moduleB';
import { listQualityJobs } from '../api/moduleC';
import type { ProjectSummary } from '../types/moduleA';
import type { JobStatusResponse, VoiceProfile } from '../types/moduleB';
import type { QualityJob } from '../types/moduleC';
import { STATE_LABELS, shortId } from '../utils/text';

export const DashboardPage: React.FC = () => {
  const {
    config,
    health,
    setActiveTab,
    setSelectedProjectId,
    setSelectedBJobId,
    setSelectedCJobId,
    recentBJobIds,
    setSettingsOpen,
  } = useApp();

  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [voices, setVoices] = useState<VoiceProfile[]>([]);
  const [bJobs, setBJobs] = useState<JobStatusResponse[]>([]);
  const [cJobs, setCJobs] = useState<QualityJob[]>([]);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let active = true;
    const load = async () => {
      setLoading(true);
      const [pRes, vRes, cRes] = await Promise.allSettled([
        listProjects(config),
        listVoices(config),
        listQualityJobs(config),
      ]);
      const jobPromises = recentBJobIds.slice(0, 4).map((id) => getJobStatus(config, id));
      const bRes = await Promise.allSettled(jobPromises);

      if (!active) return;
      setProjects(pRes.status === 'fulfilled' ? pRes.value : []);
      setVoices(vRes.status === 'fulfilled' ? vRes.value : []);
      setCJobs(cRes.status === 'fulfilled' ? cRes.value.items : []);
      setBJobs(
        bRes
          .filter((r): r is PromiseFulfilledResult<JobStatusResponse> => r.status === 'fulfilled')
          .map((r) => r.value)
      );
      setLoading(false);
    };
    void load();
    return () => {
      active = false;
    };
  }, [config, recentBJobIds]);

  const totalQualityManual = cJobs.reduce((acc, j) => acc + j.manual_count, 0);
  const totalQualityAccepted = cJobs.reduce((acc, j) => acc + j.accepted_count, 0);
  const completedBJobs = bJobs.filter((j) => j.state === 'completed').length;

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">全链路总览工作台</h1>
          <p className="page-desc">
            打通「A 剧本分析 → B 角色配音与缓存复用 → C 声纹与转写质检 → 成品导出」完整制作闭环。
          </p>
        </div>
        <button type="button" className="btn" onClick={() => setSettingsOpen(true)}>
          <Server size={15} />
          <span>连接与模式配置</span>
        </button>
      </div>

      {/* 4-stage pipeline cards */}
      <div className="grid-4" style={{ marginBottom: 18 }}>
        <div className="card">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <span className="badge badge-brand">阶段 1 · A 模块</span>
            <BookOpenText size={18} color="var(--brand)" />
          </div>
          <div className="kpi-value" style={{ marginTop: 10 }}>
            {projects.length} 个项目
          </div>
          <div className="kpi-label">TXT 导入、LLM 分块标注、人工修订与版本追溯</div>
          <button
            type="button"
            className="btn btn-sm"
            style={{ marginTop: 12 }}
            onClick={() => setActiveTab('script')}
          >
            <span>进入剧本工坊</span>
            <ArrowRight size={13} />
          </button>
        </div>

        <div className="card">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <span className="badge badge-blue">阶段 2 · A + B + C11</span>
            <Sparkles size={18} color="var(--accent-blue)" />
          </div>
          <div className="kpi-value" style={{ marginTop: 10 }}>
            {voices.length} 个音色
          </div>
          <div className="kpi-label">角色管理、音色试听绑定与 C11 选声方案导入</div>
          <button
            type="button"
            className="btn btn-sm"
            style={{ marginTop: 12 }}
            onClick={() => setActiveTab('characters')}
          >
            <span>管理角色与音色</span>
            <ArrowRight size={13} />
          </button>
        </div>

        <div className="card">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <span className="badge badge-warn">阶段 3 · B 模块</span>
            <FileAudio2 size={18} color="var(--warn)" />
          </div>
          <div className="kpi-value" style={{ marginTop: 10 }}>
            {bJobs.length} 个追踪任务
          </div>
          <div className="kpi-label">
            在线章节 / 离线快照提交、候选试听与定向重录（已完成 {completedBJobs}）
          </div>
          <button
            type="button"
            className="btn btn-sm"
            style={{ marginTop: 12 }}
            onClick={() => setActiveTab('synthesis')}
          >
            <span>进入配音与导出</span>
            <ArrowRight size={13} />
          </button>
        </div>

        <div className="card">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <span className="badge badge-ok">阶段 4 · C 模块</span>
            <ShieldCheck size={18} color="var(--ok)" />
          </div>
          <div className="kpi-value" style={{ marginTop: 10 }}>
            {cJobs.length} 份质检报告
          </div>
          <div className="kpi-label">
            通过 {totalQualityAccepted} 段 · 待人工 {totalQualityManual} 段 · C9 跨章漂移
          </div>
          <button
            type="button"
            className="btn btn-sm"
            style={{ marginTop: 12 }}
            onClick={() => setActiveTab('quality')}
          >
            <span>进入质检与漂移</span>
            <ArrowRight size={13} />
          </button>
        </div>
      </div>

      {/* Service connectivity panel */}
      <div className="card" style={{ marginBottom: 18 }}>
        <div className="card-header">
          <h2 className="card-title">服务接入状态与联调提示</h2>
          <span className="badge">
            {config.dataMode === 'demo' ? '当前展示：内置演练数据' : '当前展示：真实联调接口'}
          </span>
        </div>
        <div className="grid-3">
          <div style={{ padding: 12, borderRadius: 8, background: 'var(--bg-canvas)' }}>
            <div style={{ fontWeight: 700, marginBottom: 4 }}>
              <span className={`status-dot ${health.a.ok ? 'ok' : 'err'}`} /> member1 · A 剧本后端
            </div>
            <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
              {health.a.ok
                ? `已连通（模型 ${health.a.data?.llm_model}，密钥${health.a.data?.llm_configured ? '已配置' : '未配置'}）`
                : '默认端口 8000 · 在 member1 目录启动 uvicorn app.main:app --port 8000'}
            </div>
          </div>
          <div style={{ padding: 12, borderRadius: 8, background: 'var(--bg-canvas)' }}>
            <div style={{ fontWeight: 700, marginBottom: 4 }}>
              <span className={`status-dot ${health.b.ok ? 'ok' : 'err'}`} /> member2 · B 语音合成
            </div>
            <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
              {health.b.ok
                ? `已连通（Worker ${health.b.data?.worker ? '运行中' : '未启动'} · FFmpeg ${health.b.data?.ffmpeg ? '可用' : '不可用'}）`
                : '默认端口 8001 · 通过 Vite /proxy/b 代理访问（规避无 CORS 头限制）'}
            </div>
          </div>
          <div style={{ padding: 12, borderRadius: 8, background: 'var(--bg-canvas)' }}>
            <div style={{ fontWeight: 700, marginBottom: 4 }}>
              <span className={`status-dot ${health.c.ok ? 'ok' : 'err'}`} /> member3 · C 质检服务
            </div>
            <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
              {health.c.ok
                ? `已连通（已归档质检任务 ${health.c.data?.jobs} 条）`
                : '默认端口 8002 · 可运行 python scripts/serve_demo.py 或 serve-reports'}
            </div>
          </div>
        </div>
      </div>

      {/* Recent items */}
      <div className="grid-3">
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">最近小说项目 (A)</h2>
            {loading && <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>加载中…</span>}
          </div>
          {projects.length === 0 ? (
            <div className="empty-state">暂无项目，前往「剧本工坊」导入小说。</div>
          ) : (
            <div className="list-stack">
              {projects.slice(0, 5).map((p) => (
                <div
                  key={p.id}
                  className="segment-row"
                  onClick={() => {
                    setSelectedProjectId(p.id);
                    setActiveTab('script');
                  }}
                >
                  <div style={{ fontWeight: 600 }}>{p.title}</div>
                  <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 4 }}>
                    <span className="mono">{shortId(p.id, 12)}</span> · {p.character_count} 字 ·{' '}
                    {p.source_encoding}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-header">
            <h2 className="card-title">最近配音任务 (B)</h2>
          </div>
          {bJobs.length === 0 ? (
            <div className="empty-state">暂无已追踪的 B 任务，可在「配音与导出」提交或查询 job_id。</div>
          ) : (
            <div className="list-stack">
              {bJobs.map((job) => (
                <div
                  key={job.job_id}
                  className="segment-row"
                  onClick={() => {
                    setSelectedBJobId(job.job_id);
                    setActiveTab('synthesis');
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <span className="mono" style={{ fontWeight: 600 }}>
                      {shortId(job.job_id, 14)}
                    </span>
                    <span
                      className={`badge ${
                        job.state === 'completed'
                          ? 'badge-ok'
                          : job.state === 'failed'
                            ? 'badge-danger'
                            : 'badge-warn'
                      }`}
                    >
                      {STATE_LABELS[job.state] || job.state}
                    </span>
                  </div>
                  <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 4 }}>
                    V{job.script_version} · {job.segments.length} 段 · 缓存命中{' '}
                    {job.metrics.cache_hits}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-header">
            <h2 className="card-title">质检归档概览 (C)</h2>
          </div>
          {cJobs.length === 0 ? (
            <div className="empty-state">暂无质检归档任务。</div>
          ) : (
            <div className="list-stack">
              {cJobs.slice(0, 5).map((job) => (
                <div
                  key={job.job_id}
                  className="segment-row"
                  onClick={() => {
                    setSelectedCJobId(job.job_id);
                    setActiveTab('quality');
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <span className="mono" style={{ fontWeight: 600 }}>
                      {shortId(job.job_id, 14)}
                    </span>
                    <span className="badge">{job.mode}</span>
                  </div>
                  <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 4 }}>
                    <CheckCircle2 size={12} style={{ verticalAlign: 'middle' }} /> 通过{' '}
                    {job.accepted_count}/{job.segment_count} · 待人工 {job.manual_count} · 重试{' '}
                    {job.retry_count}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
