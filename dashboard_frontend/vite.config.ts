import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import path from 'path';
import {defineConfig} from 'vite';

// Builds the dashboard into ../static/dashboard with fixed filenames so
// static/index.html can reference them directly (no manifest/templating —
// index.html is served as a plain static file by FastAPI). Same pattern as
// landing_frontend/vite.config.ts.
export default defineConfig(() => {
  return {
    base: '/static/dashboard/',
    plugins: [react(), tailwindcss()],
    resolve: {
      alias: {
        '@': path.resolve(__dirname, '.'),
      },
    },
    build: {
      outDir: path.resolve(__dirname, '../static/dashboard'),
      emptyOutDir: true,
      rollupOptions: {
        input: path.resolve(__dirname, 'src/main.tsx'),
        output: {
          entryFileNames: 'dashboard.js',
          chunkFileNames: 'dashboard-[name].js',
          assetFileNames: 'dashboard.[ext]',
        },
      },
    },
  };
});
