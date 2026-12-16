import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { loadConfig, saveConfig, type ServiceConfig } from '../api/config';
import { probeHealthA } from '../api/moduleA';
import { probeHealthB } from '../api/moduleB';
import { probeHealthC } from '../api/moduleC';
import type { HealthA } from '../types/moduleA';
import type { HealthB } from '../types/moduleB';
import type { HealthC } from '../types/moduleC';

export type NavTab = 'dashboard' | 'script' | 'characters' | 'synthesis' | 'quality';

export interface ToastMessage {
  id: number;
  kind: 'info' | 'success' | 'error';
  text: string;
}

export interface LiveHealthState {
  a: { ok: boolean; data?: HealthA; error?: string };
  b: { ok: boolean; data?: HealthB; error?: string };
  c: { ok: boolean; data?: HealthC; error?: string };
  checking: boolean;
}

interface AppContextValue {
  config: ServiceConfig;
  updateConfig: (patch: Partial<ServiceConfig>) => void;
  activeTab: NavTab;
  setActiveTab: (tab: NavTab) => void;
  selectedProjectId: string;
  setSelectedProjectId: (id: string) => void;
  selectedChapterId: string;
  setSelectedChapterId: (id: string) => void;
  selectedBJobId: string;
  setSelectedBJobId: (id: string) => void;
  recentBJobIds: string[];
  rememberBJobId: (id: string) => void;
  selectedCJobId: string;
  setSelectedCJobId: (id: string) => void;
  health: LiveHealthState;
  refreshHealth: () => Promise<void>;
  settingsOpen: boolean;
  setSettingsOpen: (open: boolean) => void;
  toasts: ToastMessage[];
  pushToast: (text: string, kind?: ToastMessage['kind']) => void;
  dismissToast: (id: number) => void;
}

const AppContext = createContext<AppContextValue | null>(null);

const RECENT_LIVE_JOBS_KEY = 'ai_training_member4_recent_live_b_jobs_v1';
const DEMO_B_JOB_IDS = ['b_demo_chidao_v2_0002', 'b_demo_chidao_v1_0001'];

function loadRecentLiveJobs(): string[] {
  try {
    const raw = localStorage.getItem(RECENT_LIVE_JOBS_KEY);
    return raw ? (JSON.parse(raw) as string[]) : [];
  } catch {
    return [];
  }
}

export const AppProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [config, setConfig] = useState<ServiceConfig>(() => loadConfig());
  const [activeTab, setActiveTab] = useState<NavTab>('dashboard');
  const [selectedProjectId, setSelectedProjectId] = useState<string>('');
  const [selectedChapterId, setSelectedChapterId] = useState<string>('');
  const [selectedBJobId, setSelectedBJobId] = useState<string>('');
  const [selectedCJobId, setSelectedCJobId] = useState<string>('');
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [toasts, setToasts] = useState<ToastMessage[]>([]);

  const [demoBJobIds, setDemoBJobIds] = useState<string[]>(DEMO_B_JOB_IDS);
  const [liveBJobIds, setLiveBJobIds] = useState<string[]>(loadRecentLiveJobs);
  const recentBJobIds = config.dataMode === 'demo' ? demoBJobIds : liveBJobIds;

  const [health, setHealth] = useState<LiveHealthState>({
    a: { ok: false },
    b: { ok: false },
    c: { ok: false },
    checking: false,
  });

  const pushToast = useCallback((text: string, kind: ToastMessage['kind'] = 'info') => {
    const id = Date.now() + Math.floor(Math.random() * 1000);
    setToasts((prev) => [...prev, { id, kind, text }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 4500);
  }, []);

  const dismissToast = useCallback((id: number) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const updateConfig = useCallback((patch: Partial<ServiceConfig>) => {
    setConfig((prev) => {
      const next = { ...prev, ...patch };
      saveConfig(next);
      if (patch.dataMode && patch.dataMode !== prev.dataMode) {
        setSelectedProjectId('');
        setSelectedChapterId('');
        setSelectedBJobId('');
        setSelectedCJobId('');
      }
      return next;
    });
  }, []);

  const rememberBJobId = useCallback(
    (id: string) => {
      if (!id.trim()) return;
      if (config.dataMode === 'demo') {
        setDemoBJobIds((prev) => [id, ...prev.filter((item) => item !== id)].slice(0, 12));
        return;
      }
      setLiveBJobIds((prev) => {
        const next = [id, ...prev.filter((item) => item !== id)].slice(0, 12);
        try {
          localStorage.setItem(RECENT_LIVE_JOBS_KEY, JSON.stringify(next));
        } catch {
          // ignore
        }
        return next;
      });
    },
    [config.dataMode]
  );

  const refreshHealth = useCallback(async () => {
    setHealth((prev) => ({ ...prev, checking: true }));
    const [resA, resB, resC] = await Promise.allSettled([
      probeHealthA(config),
      probeHealthB(config),
      probeHealthC(config),
    ]);
    setHealth({
      a:
        resA.status === 'fulfilled'
          ? { ok: true, data: resA.value }
          : { ok: false, error: resA.reason instanceof Error ? resA.reason.message : '离线' },
      b:
        resB.status === 'fulfilled'
          ? { ok: true, data: resB.value }
          : { ok: false, error: resB.reason instanceof Error ? resB.reason.message : '离线' },
      c:
        resC.status === 'fulfilled'
          ? { ok: true, data: resC.value }
          : { ok: false, error: resC.reason instanceof Error ? resC.reason.message : '离线' },
      checking: false,
    });
  }, [config]);

  useEffect(() => {
    void refreshHealth();
  }, [refreshHealth]);

  return (
    <AppContext.Provider
      value={{
        config,
        updateConfig,
        activeTab,
        setActiveTab,
        selectedProjectId,
        setSelectedProjectId,
        selectedChapterId,
        setSelectedChapterId,
        selectedBJobId,
        setSelectedBJobId,
        recentBJobIds,
        rememberBJobId,
        selectedCJobId,
        setSelectedCJobId,
        health,
        refreshHealth,
        settingsOpen,
        setSettingsOpen,
        toasts,
        pushToast,
        dismissToast,
      }}
    >
      {children}
    </AppContext.Provider>
  );
};

export function useApp(): AppContextValue {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error('useApp must be used inside AppProvider');
  return ctx;
}
