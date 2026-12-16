import React, { useState } from 'react';
import { RefreshCw, ShieldAlert, X } from 'lucide-react';
import { useApp } from '../context/AppContext';
import { demoStore } from '../api/demoStore';

export const SettingsModal: React.FC<{ onClose: () => void }> = ({ onClose }) => {
  const { config, updateConfig, health, refreshHealth, pushToast } = useApp();
  const [urlA, setUrlA] = useState(config.directUrlA);
  const [urlB, setUrlB] = useState(config.directUrlB);
  const [urlC, setUrlC] = useState(config.directUrlC);

  const handleSaveUrls = () => {
    updateConfig({
      directUrlA: urlA.trim() || 'http://127.0.0.1:8000',
      directUrlB: urlB.trim() || 'http://127.0.0.1:8001',
      directUrlC: urlC.trim() || 'http://127.0.0.1:8002',
    });
    pushToast('服务地址已保存，正在刷新连接状态', 'success');
    setTimeout(() => void refreshHealth(), 50);
  };

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="服务连接与联调设置">
      <div className="modal-card">
        <div className="card-header">
          <h3 className="card-title">服务连接与联调设置</h3>
          <button type="button" className="btn btn-ghost btn-sm" onClick={onClose}>
            <X size={16} />
          </button>
        </div>

        <div className="field-group">
          <span className="field-label">运行数据模式</span>
          <div className="mode-switch">
            <button
              type="button"
              className={config.dataMode === 'demo' ? 'active' : ''}
              onClick={() => updateConfig({ dataMode: 'demo' })}
            >
              演练数据 (Demo)
            </button>
            <button
              type="button"
              className={config.dataMode === 'live' ? 'active' : ''}
              onClick={() => updateConfig({ dataMode: 'live' })}
            >
              真实后端 (Live)
            </button>
          </div>
          <span style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
            演练模式不请求外部服务，内置《迟到》剧本、B 合成任务及 C 质检与跨章漂移数据。
          </span>
        </div>

        <div className="field-group">
          <span className="field-label">Live 连接方式</span>
          <div className="mode-switch">
            <button
              type="button"
              className={config.connectionMode === 'proxy' ? 'active' : ''}
              onClick={() => updateConfig({ connectionMode: 'proxy' })}
            >
              Vite 同源代理 (/proxy/a|b|c)（推荐）
            </button>
            <button
              type="button"
              className={config.connectionMode === 'direct' ? 'active' : ''}
              onClick={() => updateConfig({ connectionMode: 'direct' })}
            >
              浏览器直连
            </button>
          </div>
          <span style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
            由于 B 模块未启用 CORS 头，推荐使用 Vite 同源代理（可在 `.env.local` 中设置 `VITE_A_TARGET` / `VITE_B_TARGET` / `VITE_C_TARGET`）。
          </span>
        </div>

        {config.connectionMode === 'direct' && (
          <>
            <div className="alert alert-warn" style={{ marginBottom: 10, padding: '7px 10px', fontSize: 12 }}>
              <span>
                注意：<code>member2</code>（B 模块）默认未开启 CORS 中间件，浏览器直连 B 接口会被跨域拦截；若非同域反代部署，建议切回「Vite 同源代理」。
              </span>
            </div>
            <div className="grid-3" style={{ marginBottom: 12 }}>
            <div className="field-group" style={{ marginBottom: 0 }}>
              <label className="field-label">A 模块地址</label>
              <input className="input" value={urlA} onChange={(e) => setUrlA(e.target.value)} />
            </div>
            <div className="field-group" style={{ marginBottom: 0 }}>
              <label className="field-label">B 模块地址</label>
              <input className="input" value={urlB} onChange={(e) => setUrlB(e.target.value)} />
            </div>
            <div className="field-group" style={{ marginBottom: 0 }}>
              <label className="field-label">C 模块地址</label>
              <input className="input" value={urlC} onChange={(e) => setUrlC(e.target.value)} />
            </div>
          </div>
          </>
        )}

        {config.connectionMode === 'direct' && (
          <div style={{ marginBottom: 14 }}>
            <button type="button" className="btn btn-sm btn-primary" onClick={handleSaveUrls}>
              保存地址并重测
            </button>
          </div>
        )}

        <div className="card" style={{ background: 'var(--bg-canvas)', marginBottom: 14, padding: 12 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
            <strong style={{ fontSize: 13 }}>实时服务探测 (/health)</strong>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => void refreshHealth()}
              disabled={health.checking}
            >
              <RefreshCw size={12} />
              <span>立即探测</span>
            </button>
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6, fontSize: 12 }}>
            <div>
              <span className={`status-dot ${health.a.ok ? 'ok' : 'err'}`} />{' '}
              <strong>A 剧本后端：</strong>
              {health.a.ok
                ? `在线 · 模型 ${health.a.data?.llm_model} · LLM ${health.a.data?.llm_configured ? '已配置' : '未配置密钥'}`
                : `未连接 (${health.a.error || '离线'})`}
            </div>
            <div>
              <span className={`status-dot ${health.b.ok ? 'ok' : 'err'}`} />{' '}
              <strong>B 合成后端：</strong>
              {health.b.ok
                ? `在线 · Worker ${health.b.data?.worker ? '运行中' : '停止'} · 模型文件 ${health.b.data?.model_files ? '完整' : '缺失'} · FFmpeg ${health.b.data?.ffmpeg ? '可用' : '缺失'}`
                : `未连接 (${health.b.error || '离线'})`}
            </div>
            <div>
              <span className={`status-dot ${health.c.ok ? 'ok' : 'err'}`} />{' '}
              <strong>C 质检报告服务：</strong>
              {health.c.ok
                ? `在线 · 已归档任务数 ${health.c.data?.jobs}`
                : `未连接 (${health.c.error || '离线'})`}
            </div>
          </div>
        </div>

        <div className="alert alert-warn" style={{ marginBottom: 14 }}>
          <div style={{ display: 'flex', gap: 8, alignItems: 'flex-start' }}>
            <ShieldAlert size={18} style={{ flexShrink: 0, marginTop: 2 }} />
            <div>
              <div style={{ fontWeight: 700, marginBottom: 4 }}>B 审核写入保护开关</div>
              <div style={{ fontSize: 12, marginBottom: 8 }}>
                按《ABCD 真实配音闭环联调清单》约定：首轮联调默认由 C 命令行作为唯一审核写入方，前端保持只读展示，避免双方重复提交引发 409 冲突。需要人工在页面提交通过/重试时，可在此解锁。
              </div>
              <label style={{ display: 'inline-flex', alignItems: 'center', gap: 8, cursor: 'pointer', fontSize: 13, fontWeight: 600 }}>
                <input
                  type="checkbox"
                  checked={config.allowReviewWrite}
                  onChange={(e) => updateConfig({ allowReviewWrite: e.target.checked })}
                />
                <span>允许在前端向 B 提交片段审核决定</span>
              </label>
            </div>
          </div>
        </div>

        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          {config.dataMode === 'demo' ? (
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => {
                demoStore.reset();
                pushToast('演练数据已重置为初始状态', 'success');
              }}
            >
              重置演练数据
            </button>
          ) : (
            <span />
          )}
          <button type="button" className="btn btn-primary" onClick={onClose}>
            完成
          </button>
        </div>
      </div>
    </div>
  );
};
