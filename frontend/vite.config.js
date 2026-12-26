import { defineConfig } from 'vite';
import { svelte } from '@sveltejs/vite-plugin-svelte';
import fs from 'node:fs';
import path from 'node:path';

const configPath = path.resolve(__dirname, '../config.json');
const config = JSON.parse(fs.readFileSync(configPath, 'utf-8'));
const serverPort = config.server_port || 8000;

export default defineConfig({
  plugins: [svelte()],
  server: {
    proxy: {
      '/api': `http://127.0.0.1:${serverPort}`
    }
  }
});
