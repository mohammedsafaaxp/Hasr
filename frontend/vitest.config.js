import { defineConfig } from 'vitest/config'
import vue from '@vitejs/plugin-vue'

// Unit tests only: the frappe-ui build plugin (boot data, output paths) is not needed here.
export default defineConfig({
  plugins: [vue()],
  test: {
    environment: 'jsdom',
    include: ['tests/**/*.test.js'],
  },
})
