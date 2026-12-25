import { defineConfig } from '@playwright/test'

const python = process.platform === 'win32' ? '..\\.venv\\Scripts\\python' : '../.venv/bin/python'

// Starts the API on the emptied test database, builds the web pages the way they
// would be published, then opens Chrome. Your own database is never used.
export default defineConfig({
  testDir: 'e2e',
  use: { baseURL: 'http://localhost:5199', channel: 'chrome' },
  webServer: [
    {
      command: `${python} ../tests/browser_test_server.py`,
      url: 'http://127.0.0.1:8123/docs',
    },
    {
      command: 'npm run build && npx vite preview --port 5199 --strictPort',
      url: 'http://localhost:5199',
      env: { API_URL: 'http://127.0.0.1:8123' },
    },
  ],
})
