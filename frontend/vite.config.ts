import { defineConfig } from 'vite';

// 화면(5173)에서 /api 요청을 백엔드(8000)로 넘긴다. 백엔드는 dev-backend.bat 또는 `uv run --locked python -m backend`.
const backend = process.env.QS_BACKEND || 'http://127.0.0.1:8000';

export default defineConfig({
  server: {
    host: '127.0.0.1',
    port: Number(process.env.PORT || 5173),
    strictPort: true,
    proxy: { '/api': { target: backend, changeOrigin: false } },
  },
});
