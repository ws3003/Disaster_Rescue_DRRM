# dv-native —— DRRM WebUI 大屏视觉一层（免框架）

把整套 webui（登录 + 7 个管理页面）统一成「应急指挥中心大屏」观感。只换皮肤、不改业务逻辑。

## 组成与出处（诚实标注）

| 部分 | 出处 | 说明 |
|---|---|---|
| **border-box-8** 四角边框+流动光晕 | **真实移植**自 [DataV-Team/DataV](https://github.com/DataV-Team/DataV)（MIT）`src/components/borderBox8/src/main.vue` | SVG 几何与动画**原样照搬**（path/`animateMotion` 光点/`stroke-dasharray` 流光、默认色 `#235fa7/#4fd2dd`），仅把 Vue 绑定改原生 |
| **decoration-1** 点阵装饰条 | **真实移植**自 DataV `src/components/decoration1/src/main.vue` | 行列点阵、随机闪烁、双高亮 rect 动画原样照搬（默认色 `#fff/#0de7c2`），仅去 Vue |
| digital-flop 数字翻牌 | DataV 原组件依赖 `@jiaminghi/c-render`（≈3.9MB 源码包），**未整车引入**以保轻量 | 用同数据语义的轻量实现（数字递增动画，自动保留单位后缀） |
| 时钟 / 轮播表 / 跑马灯 / boot | 自研壳层 | 非 DataV 组件本体 |

> 依据 MIT 许可注入到本项目静态资源；如需完整 DataV 组件（数字翻牌/轮播表等真 c-render 版），仓库 `vendor/` 已有 `datav.min.js`+`vue.min.js`（`/screen` 在用），可随时切换。

## 用法

1. `head`：`/static/vendor/dv-native/dv-native.css`
2. `</body>` 前：`/static/vendor/dv-native/dv-native.js`（boot 自动执行）
3. 容器加 `data-dv-frame` → 自动套 **真 border-box-8** 动态边框；数字格加 `data-dv-flop` → 数字翻牌。

## API（window.DRMM_DV）

| 方法 | 说明 |
|---|---|
| `DV.borderBox(el)` / `DV.borderBox8(el,{color,dur,reverse})` | 真移植边框框 |
| `DV.decoration1(el,{color,height})` | 真移植点阵装饰条 |
| `DV.decoTopbar()` / `DV.clock()` | 顶栏装饰 / 数字时钟 |
| `DV.flop(el)` | 数字递增动画（MutationObserver，不打扰原写入） |
| `DV.scrollBoard(el,{rows,columns,template,live})` | 轮播行组件，`el._dvSetRows()` 动态喂数 |
| `DV.ticker(el,msgs)` | 底部跑马灯 |
| `DV.boot()` | 扫描 `data-dv-frame`/`data-dv-flop` + 装饰条 + 时钟 |

## 接入页面

`index / env / alerts / media / ai / voice / system / login`共 8 页；`/screen`（Vue+DataV 大屏页）保持原实现不动。