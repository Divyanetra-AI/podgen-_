import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import path from 'path';
import {defineConfig} from 'vite';

// Builds the landing page into ../static/landing with fixed filenames so
// static/index.html can reference them directly (no manifest/templating —
// index.html is served as a plain static file by FastAPI).
export default defineConfig(() => {
  return {
    base: '/static/landing/',
    plugins: [react(), tailwindcss()],
    resolve: {
      alias: {
        '@': path.resolve(__dirname, '.'),
      },
    },
    build: {
      outDir: path.resolve(__dirname, '../static/landing'),
      emptyOutDir: true,
      rollupOptions: {
        input: path.resolve(__dirname, 'src/main.tsx'),
        output: {
          entryFileNames: 'landing.js',
          chunkFileNames: 'landing-[name].js',
          assetFileNames: 'landing.[ext]',
        },
      },
    },
  };
});
