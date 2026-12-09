/// <reference types="vitest/config" />
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

const backend = process.env.VITE_BACKEND_URL ?? 'http://127.0.0.1:8000'
const host = process.env.VITE_HOST ?? '127.0.0.1'
const proxy = { '/api': backend, '/health': backend, '/ready': backend }

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { host, port: 5173, proxy },
  preview: { host, port: 4173, proxy },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
    css: false,
  },
})
