import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '');
  const targetA = env.VITE_A_TARGET || 'http://127.0.0.1:8000';
  const targetB = env.VITE_B_TARGET || 'http://127.0.0.1:8001';
  const targetC = env.VITE_C_TARGET || 'http://127.0.0.1:8002';

  const proxyConfig = {
    '/proxy/a': {
      target: targetA,
      changeOrigin: true,
      rewrite: (path: string) => path.replace(/^\/proxy\/a/, ''),
    },
    '/proxy/b': {
      target: targetB,
      changeOrigin: true,
      rewrite: (path: string) => path.replace(/^\/proxy\/b/, ''),
    },
    '/proxy/c': {
      target: targetC,
      changeOrigin: true,
      rewrite: (path: string) => path.replace(/^\/proxy\/c/, ''),
    },
  };

  return {
    plugins: [react()],
    server: {
      host: '127.0.0.1',
      port: 5173,
      strictPort: true,
      proxy: proxyConfig,
    },
    preview: {
      host: '127.0.0.1',
      port: 5173,
      strictPort: true,
      proxy: proxyConfig,
    },
  };
});
