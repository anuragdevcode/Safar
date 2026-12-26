import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

const backend = 'http://127.0.0.1:8000';

export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: {
    rollupOptions: {
      output: {
        manualChunks(id: string) {
          if (id.includes('/node_modules/')) {
            if (
              id.includes('/node_modules/react/') ||
              id.includes('/node_modules/react-dom/') ||
              id.includes('/node_modules/scheduler/')
            ) {
              return 'react-vendor';
            }
            if (id.includes('/node_modules/leaflet/')) return 'leaflet';
            if (id.includes('/node_modules/motion/') || id.includes('/node_modules/framer-motion/')) {
              return 'motion';
            }
            if (id.includes('/node_modules/zod/')) return 'zod';
            if (id.includes('/node_modules/lucide-react/')) return 'icons';
            if (id.includes('/node_modules/zustand/')) return 'state';
          }
          if (id.includes('/src/constants/i18n')) return 'i18n';
          if (id.includes('/src/data/destinations')) return 'catalog';
          return undefined;
        },
      },
    },
  },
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
