export type DataMode = 'demo' | 'live';
export type ConnectionMode = 'proxy' | 'direct';

export interface ServiceConfig {
  dataMode: DataMode;
  connectionMode: ConnectionMode;
  directUrlA: string;
  directUrlB: string;
  directUrlC: string;
  allowReviewWrite: boolean;
}

const CONFIG_KEY = 'ai_training_member4_config_v1';

export const DEFAULT_CONFIG: ServiceConfig = {
  dataMode: 'demo',
  connectionMode: 'proxy',
  directUrlA: 'http://127.0.0.1:8000',
  directUrlB: 'http://127.0.0.1:8001',
  directUrlC: 'http://127.0.0.1:8002',
  allowReviewWrite: false,
};

export function loadConfig(): ServiceConfig {
  try {
    const raw = localStorage.getItem(CONFIG_KEY);
    if (!raw) return { ...DEFAULT_CONFIG };
    const parsed = JSON.parse(raw) as Partial<ServiceConfig>;
    return {
      ...DEFAULT_CONFIG,
      ...parsed,
    };
  } catch {
    return { ...DEFAULT_CONFIG };
  }
}

export function saveConfig(config: ServiceConfig): void {
  try {
    localStorage.setItem(CONFIG_KEY, JSON.stringify(config));
  } catch {
    // Ignore storage quota errors
  }
}

export function getBaseUrls(config: ServiceConfig): { a: string; b: string; c: string } {
  if (config.connectionMode === 'proxy') {
    return {
      a: '/proxy/a',
      b: '/proxy/b',
      c: '/proxy/c',
    };
  }
  return {
    a: config.directUrlA.replace(/\/+$/, ''),
    b: config.directUrlB.replace(/\/+$/, ''),
    c: config.directUrlC.replace(/\/+$/, ''),
  };
}
