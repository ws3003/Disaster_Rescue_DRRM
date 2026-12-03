/* tests/frontend/helpers.js —— 前端 JS 回归测试共用桩（Node --test 用）：
   把 webui/static/*.js 加载进 vm 沙箱，注入 DOM / fetch / 定时器桩，断言逻辑行为。
   用法：
     npm test                     # 或
     node --test tests/frontend/  # 或从 repo 根目录
   每个 *.test.js 里示例：
     const { loadStatic } = require("./helpers");
     const sb = loadStatic("app.js", { extra: {...}, runDomReady: true });
 */
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const STATIC_DIR = path.resolve(__dirname, "../../webui/static");

/** 极简 DOM 元素桩：innerHTML 赋值即清空 children（模拟真实 DOM），
    .querySelectorAll(".empty") 返回 className 含 empty 的子节点。 */
function makeEl() {
  const el = {
    className: "", textContent: "", _html: "", _sets: 0, src: "", title: "",
    style: {}, hidden: false, children: [], _parent: null, handlers: {},
    get innerHTML() { return this._html; },
    set innerHTML(v) { this._html = v; this._sets += 1; this.children.length = 0; },
    appendChild(c) { c._parent = this; this.children.push(c); return c; },
    prepend(c) { c._parent = this; this.children.unshift(c); return c; },
    remove() {
      if (this._parent) {
        const i = this._parent.children.indexOf(this);
        if (i >= 0) this._parent.children.splice(i, 1);
        this._parent = null;
      }
      return this;
    },
    classList: (() => {
      const set = new Set();
      return {
        _set: set,
        add(c) { set.add(c); },
        remove(c) { set.delete(c); },
        toggle(c, force) {
          const want = force === undefined ? !set.has(c) : !!force;
          if (want) set.add(c); else set.delete(c);
          return want;
        },
        contains(c) { return set.has(c); },
      };
    })(),
    addEventListener(type, fn) {
      el.handlers[type] = (el.handlers[type] || []).concat(fn);
    },
    querySelector() { return null; },
    querySelectorAll(sel) {
      if (String(sel || "").includes(".empty")) {
        return el.children.filter((c) => String(c.className || "").includes("empty"));
      }
      return [];
    },
  };
  return el;
}

/** 极简 document 桩：getElementById / querySelector("#id") 共用同一 id 池；
    addEventListener 存 handler，可用 fireDomReady() 触发 DOMContentLoaded。 */
function makeDocument() {
  const doc = {
    byId: {},
    handlers: [],          // [ [type, fn], ... ]
    visibilityState: "visible",
    addEventListener(type, fn) { doc.handlers.push([type, fn]); },
    removeEventListener() {},
    createElement() { return makeEl(); },
    getElementById(id) { if (!doc.byId[id]) doc.byId[id] = makeEl(); return doc.byId[id]; },
    querySelector(sel) {
      const id = String(sel || "").replace(/^#/, "");
      if (!doc.byId[id]) doc.byId[id] = makeEl();
      return doc.byId[id];
    },
    querySelectorAll() { return []; }, // 测试大多不依赖其行为
    fullscreenElement: null,
    body: makeEl(),                     // 大屏模式等会做 document.body.classList 操作
  };
  return doc;
}

/** 触发 document 上注册的某个事件（如 "DOMContentLoaded"）。 */
function fireDomReady(doc) {
  for (const [type, fn] of doc.handlers) {
    if (type === "DOMContentLoaded") fn();
  }
}

/** 把 static 目录下的 JS 加载进 vm 沙箱。
    - extra: 覆盖/新增沙箱全局（如 fetch 路由、echarts 桩、DRRM）。
    - runDomReady: 加载后立即触发 DOMContentLoaded（页面自启动的模块用，如 env.js）。
    返回 sandbox（含 __timers 保存 setTimeout 调用）。 */
function loadStatic(filename, { extra = {}, runDomReady = false } = {}) {
  const code = fs.readFileSync(path.join(STATIC_DIR, filename), "utf8");
  const timers = [];
  const cleared = [];
  const document = makeDocument();
  const sandbox = Object.assign({
    console,
    document,
    window: {},
    localStorage: { getItem: () => null, setItem() {} },
    setTimeout: (fn, delay) => { const id = timers.length; timers.push({ fn, delay }); return id; },
    clearTimeout: (id) => { cleared.push(id); },
    setInterval: () => 0,
    clearInterval: () => {},
    fetch: () => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({}) }),
    DRRM: { toast() {}, onUnauthorized() {}, confirmDialog() {} },
  }, extra);
  sandbox.__timers = timers;
  sandbox.__cleared = cleared;
  sandbox.__document = document;
  vm.createContext(sandbox);
  vm.runInContext(code, sandbox, { filename });
  if (runDomReady) fireDomReady(document);
  return sandbox;
}

module.exports = { STATIC_DIR, makeEl, makeDocument, fireDomReady, loadStatic };