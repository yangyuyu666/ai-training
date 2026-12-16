import React from 'react';
import {
  AudioWaveform,
  BookOpenText,
  FileAudio2,
  LayoutDashboard,
  RefreshCw,
  Settings,
  ShieldCheck,
  Users,
  X,
} from 'lucide-react';
import { useApp, type NavTab } from '../context/AppContext';
import { SettingsModal } from './SettingsModal';

interface NavItemDef {
  id: NavTab;
  label: string;
  tag: string;
  icon: React.ReactNode;
}

const NAV_ITEMS: NavItemDef[] = [
  { id: 'dashboard', label: '总览工作台', tag: '全链路', icon: <LayoutDashboard size={17} /> },
  { id: 'script', label: '剧本工坊', tag: 'A 模块', icon: <BookOpenText size={17} /> },
  { id: 'characters', label: '角色与音色', tag: 'A+B+C11', icon: <Users size={17} /> },
  { id: 'synthesis', label: '配音与导出', tag: 'B 模块', icon: <FileAudio2 size={17} /> },
  { id: 'quality', label: '质检与漂移', tag: 'C 模块', icon: <ShieldCheck size={17} /> },
];

export const Layout: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const {
    config,
    updateConfig,
    activeTab,
    setActiveTab,
    health,
    refreshHealth,
    settingsOpen,
    setSettingsOpen,
    toasts,
    dismissToast,
  } = useApp();

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand-block">
          <div className="brand-title">
            <span className="brand-mark">
              <AudioWaveform size={18} />
            </span>
            <span>韵诵千言</span>
          </div>
          <div className="brand-sub">AI 多角色有声小说平台 · D 前端</div>
        </div>

        <nav className="nav-list" aria-label="主导航">
          {NAV_ITEMS.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`nav-item ${activeTab === item.id ? 'active' : ''}`}
              onClick={() => setActiveTab(item.id)}
            >
              {item.icon}
              <span>{item.label}</span>
              <span className="nav-tag">{item.tag}</span>
            </button>
          ))}
        </nav>

        <div className="sidebar-footer">
          <button
            type="button"
            className="nav-item"
            onClick={() => setSettingsOpen(true)}
          >
            <Settings size={17} />
            <span>服务连接与设置</span>
          </button>
          <div style={{ fontSize: 11, color: 'rgba(247,244,237,0.55)', padding: '0 10px' }}>
            审核写入：{config.allowReviewWrite ? '已解锁（需确认）' : '只读保护中'}
          </div>
        </div>
      </aside>

      <div className="main-column">
        <header className="topbar">
          <div className="topbar-left">
            <div className="mode-switch" role="group" aria-label="数据模式切换">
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
                联调服务 (Live)
              </button>
            </div>
            {config.dataMode === 'demo' && (
              <span className="badge badge-brand">当前为本地内置演练数据，可离线体验全流程</span>
            )}
          </div>

          <div className="topbar-right">
            <button
              type="button"
              className="health-chip"
              onClick={() => setSettingsOpen(true)}
              title="点击配置 A/B/C 服务地址"
            >
              <span className={`status-dot ${health.a.ok ? 'ok' : 'err'}`} />
              <span>A 剧本</span>
            </button>
            <button
              type="button"
              className="health-chip"
              onClick={() => setSettingsOpen(true)}
              title="点击配置 A/B/C 服务地址"
            >
              <span className={`status-dot ${health.b.ok ? 'ok' : 'err'}`} />
              <span>B 合成</span>
            </button>
            <button
              type="button"
              className="health-chip"
              onClick={() => setSettingsOpen(true)}
              title="点击配置 A/B/C 服务地址"
            >
              <span className={`status-dot ${health.c.ok ? 'ok' : 'err'}`} />
              <span>C 质检</span>
            </button>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => void refreshHealth()}
              disabled={health.checking}
              title="探测 A/B/C 实时服务状态"
            >
              <RefreshCw size={13} className={health.checking ? 'spin' : ''} />
              <span>{health.checking ? '探测中' : '刷新状态'}</span>
            </button>
          </div>
        </header>

        <main className="page-content">{children}</main>
      </div>

      {settingsOpen && <SettingsModal onClose={() => setSettingsOpen(false)} />}

      <div className="toast-stack" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={`toast-item ${t.kind}`}>
            <span>{t.text}</span>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              style={{ color: '#fff', padding: 2 }}
              onClick={() => dismissToast(t.id)}
              aria-label="关闭提示"
            >
              <X size={14} />
            </button>
          </div>
        ))}
      </div>
    </div>
  );
};
