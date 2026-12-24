import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5174,
    fs: { allow: ['.', '../shared'] },
    proxy: {
      '/health': 'http://127.0.0.1:8787',
      '/ws/voice': {
        target: 'http://127.0.0.1:8787',
        ws: true,
      },
    },
  },
});
