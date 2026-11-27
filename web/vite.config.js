import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// GitHub Pages 專案頁需要 base=/<repo>/;由 CI 以 BASE_PATH 注入,本機預設 './'
export default defineConfig({
  plugins: [react()],
  base: process.env.BASE_PATH || './',
})
