import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

const backend = 'http://127.0.0.1:8000';

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    fs: { allow: ['.', '../SafarBackend/data'] },
    proxy: {
      '/api': backend,
      '/health': backend,
      '/ws/safar': { target: backend, ws: true },
      '/ws/voice': { target: backend, ws: true },
    },
  },
});
