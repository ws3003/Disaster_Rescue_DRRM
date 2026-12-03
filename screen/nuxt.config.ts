/*
 * 灾害现场智能监测与救援辅助系统 —— 新大屏 frontend（基于 feidu 改造）
 * 技术栈与依赖版本完全沿用 feidu（Nuxt 3.16 / Vue 3.5 / Tailwind 4 / ECharts / Element Plus）。
 * 仅新增最小配置：
 *   - ssr:false            纯 SPA，产物为静态文件，经现有 WebUI(8081) 挂载 /screen-v2/
 *   - app.baseURL='/screen-v2/'  所有资源路径自动加前缀（JS/CSS/图片/favicon）
 *   - nitro.devProxy       开发期把 /api /stream.mjpg /login.html 代理到 WebUI 后端(8081)
 * 不升级任何依赖，不删除 feidu 原依赖。
 */
const backend = process.env.WEBUI_BACKEND || "http://127.0.0.1:8081";

export default defineNuxtConfig({
  ssr: false,
  compatibilityDate: "2024-11-01",
  devtools: { enabled: false },

  app: {
    baseURL: "/screen-v2/",
    head: {
      title: "灾害现场智能监测与救援辅助系统",
      meta: [{ charset: "utf-8" }],
      link: [
        { rel: "icon", type: "image/x-icon", href: "/screen-v2/favicon.ico" },
      ],
    },
  },

  // CSS 引入策略：不激活 @tailwindcss/vite 插件（Nuxt 3.16.1 与 Tailwind v4 Vite 插件存在
  // .nuxt 虚拟模块生成不兼容问题，且本大屏自实现 feidu 风格样式，并未使用 Tailwind 工具类）。
  // tailwindcss/@tailwindcss/vite 依赖仍保留在 package.json（沿用 feidu 技术栈与锁定版本）。

  css: [
    "~/assets/css/main.css",
    "element-plus/dist/index.css",
  ],

  // 关闭目录前缀组件名（alerts/AlarmList.vue → <AlarmList>，而非 <AlertsAlarmList>）
  components: [{ path: "~/components", pathPrefix: false }],

  // 开发代理：开发服务器(3000)上把后端请求转发到 WebUI(8081)，保持同源 + cookie 会话。
  nitro: {
    devProxy: {
      "/api": { target: backend, changeOrigin: true },
      "/stream.mjpg": { target: backend, changeOrigin: true },
      "/login.html": { target: backend, changeOrigin: true },
    },
  },
});