/* =====================================================================
 * dv-native.js —— DRRM WebUI · 大屏视觉原生组件（免框架）
 * =====================================================================
 * 组成：
 *   ① 真移植段：borderBox8 / decoration1 —— 原样移植自 DataV-Team/DataV
 *      （MIT，https://github.com/DataV-Team/DataV，源文件见 README.md）。
 *      Vue 绑定改原生（svg 几何+动画未改动），默认色保持 DataV 原值。
 *   ② 壳层自研段：数字时钟 clock / 轻量数字翻牌 flop（同等数据语义）/
 *      scrollBoard / ticker / boot。
 * 全局命名空间 window.DRMM_DV。文件末尾自动 boot()。
 * ===================================================================== */
(function () {
  'use strict';

  var DV = window.DRMM_DV = {};
  var NS = 'http://www.w3.org/2000/svg';
  var XLINK = 'http://www.w3.org/1999/xlink';
  var SEQ = 0;

  function onReady(fn) {
    if (document.readyState !== 'loading') fn();
    else document.addEventListener('DOMContentLoaded', fn);
  }
  function uid() { SEQ += 1; return 'dvb8-' + SEQ + '-' + Date.now().toString(36); }
  function svgEl(tag, attrs, parent) {
    var el = document.createElementNS(NS, tag);
    if (attrs) for (var k in attrs) {
      if (!Object.prototype.hasOwnProperty.call(attrs, k)) continue;
      el.setAttribute(k, attrs[k]);
    }
    if (parent) parent.appendChild(el);
    return el;
  }
  function useObserve(target, cb) {
    /* 优先 ResizeObserver，缺省回退 window.resize */
    if (typeof ResizeObserver !== 'undefined') { new ResizeObserver(cb).observe(target); return; }
    window.addEventListener('resize', cb);
  }
  function mixChannels(colors) {
    return (Array.isArray(colors) && colors.length) ? colors.slice(0, 2) : null;
  }

  /* ===================================================================
   * ① 真移植：border-box-8（四角边框 + 沿框流动光晕）
   * 源：DataV  src/components/borderBox8/src/main.vue
   * =================================================================== */
  DV.borderBox8 = function (el, opt) {
    if (!el || el.dataset.dvBb8 === '1') return el;
    opt = opt || {};
    var colors = mixChannels(opt.color) || ['#235fa7', '#4fd2dd'];
    var dur = opt.dur || 3;
    var reverse = !!opt.reverse;
    var bg = opt.backgroundColor || 'transparent';

    var idc = uid();
    var pathId = idc + '-path', gradId = idc + '-grad', maskId = idc + '-mask';

    var wrap = document.createElement('div');
    wrap.className = 'dv-border-box-8';
    wrap.style.cssText = 'position:absolute;top:0;left:0;width:100%;height:100%;' +
      'pointer-events:none;z-index:1;overflow:hidden;';
    el.appendChild(wrap);

    var svg = svgEl('svg', { 'class': 'dv-border-svg-container' }, wrap);

    var defs = svgEl('defs', null, svg);
    var path = svgEl('path', { id: pathId, fill: 'transparent' }, defs);
    var grad = svgEl('radialGradient', { id: gradId, cx: '50%', cy: '50%', r: '50%' }, defs);
    svgEl('stop', { offset: '0%', 'stop-color': '#fff', 'stop-opacity': '1' }, grad);
    svgEl('stop', { offset: '100%', 'stop-color': '#fff', 'stop-opacity': '0' }, grad);
    var mask = svgEl('mask', { id: maskId }, defs);
    var circle = svgEl('circle', { cx: '0', cy: '0', r: '150', fill: 'url(#' + gradId + ')' }, mask);
    var motion = svgEl('animateMotion', { dur: dur + 's', rotate: 'auto', repeatCount: 'indefinite' }, circle);

    var poly = svgEl('polygon', { fill: bg }, svg);
    var use1 = svgEl('use', { stroke: colors[0], 'stroke-width': '1' }, svg);
    var use2 = svgEl('use', { stroke: colors[1], 'stroke-width': '3', mask: 'url(#' + maskId + ')' }, svg);
    var anim = svgEl('animate', { attributeName: 'stroke-dasharray', dur: dur + 's', repeatCount: 'indefinite' }, use2);
    [use1, use2].forEach(function (u) {
      u.setAttribute('href', '#' + pathId);
      u.setAttributeNS(XLINK, 'xlink:href', '#' + pathId);
    });

    var render = function () {
      var w = Math.max(1, Math.floor(el.clientWidth));
      var h = Math.max(1, Math.floor(el.clientHeight));
      svg.setAttribute('width', w);
      svg.setAttribute('height', h);
      var pathD = reverse
        ? 'M 2.5, 2.5 L 2.5, ' + (h - 2.5) + ' L ' + (w - 2.5) + ', ' + (h - 2.5) + ' L ' + (w - 2.5) + ', 2.5 L 2.5, 2.5'
        : 'M2.5, 2.5 L' + (w - 2.5) + ', 2.5 L' + (w - 2.5) + ', ' + (h - 2.5) + ' L2.5, ' + (h - 2.5) + ' L2.5, 2.5';
      var length = (w + h - 5) * 2;
      path.setAttribute('d', pathD);
      motion.setAttribute('path', pathD);
      anim.setAttribute('from', '0, ' + length);
      anim.setAttribute('to', length + ', 0');
      poly.setAttribute('points', '5, 5 ' + (w - 5) + ', 5 ' + (w - 5) + ' ' + (h - 5) + ' 5, ' + (h - 5));
    };
    render();
    useObserve(el, render);

    el.dataset.dvBb8 = '1';
    return el;
  };

  /* ===================================================================
   * ① 真移植：decoration-1（点阵式装饰条）
   * 源：DataV  src/components/decoration1/src/main.vue
   * =================================================================== */
  DV.decoration1 = function (container, opt) {
    if (!container || container.dataset.dvDec1 === '1') return;
    opt = opt || {};
    var colors = mixChannels(opt.color) || ['#fff', '#0de7c2'];
    var W = 200, H = 50, rowNum = 4, rowPoints = 20, psl = 2.5, half = psl / 2;
    var hGap = W / (rowPoints + 1), vGap = H / (rowNum + 1);
    var points = [], i, j;
    for (i = 0; i < rowNum; i++) for (j = 0; j < rowPoints; j++) {
      points.push([hGap * (j + 1), vGap * (i + 1)]);
    }
    var rect1 = points[rowPoints * 2 - 1];
    var rect2 = points[rowPoints * 2 - 3];

    var strip = document.createElement('div');
    strip.className = 'dv-decoration-1';
    strip.style.cssText = 'position:absolute;left:0;right:0;bottom:0;height:' +
      (opt.height || 12) + 'px;pointer-events:none;z-index:0;overflow:hidden;';
    container.appendChild(strip);

    var svg = svgEl('svg', { width: '200', height: '50' }, strip);
    var scale = function () {
      var w = Math.max(1, strip.clientWidth || container.clientWidth || W);
      var h = Math.max(1, strip.clientHeight || opt.height || H);
      svg.style.transform = 'scale(' + (w / W) + ',' + (h / H) + ')';
    };

    /* 点阵：按 DataV 模板的随机跳过渲染（渲染期一次性采样） */
    for (i = 0; i < points.length; i++) {
      if (Math.random() > 0.6) {
        var p = points[i];
        var r = svgEl('rect', { fill: colors[0], x: p[0] - half, y: p[1] - half, width: psl, height: psl });
        if (Math.random() > 0.6) {
          svgEl('animate', { attributeName: 'fill', values: colors[0] + ';transparent', dur: '1s', begin: (Math.random() * 2) + 's', repeatCount: 'indefinite' }, r);
        }
        svg.appendChild(r);
      }
    }

    /* 高亮方块 rect1（膨胀扩散） */
    var r1 = svgEl('rect', { fill: colors[1], x: rect1[0] - psl, y: rect1[1] - psl, width: psl * 2, height: psl * 2 }, svg);
    svgEl('animate', { attributeName: 'width', values: '0;' + (psl * 2), dur: '2s', repeatCount: 'indefinite' }, r1);
    svgEl('animate', { attributeName: 'height', values: '0;' + (psl * 2), dur: '2s', repeatCount: 'indefinite' }, r1);
    svgEl('animate', { attributeName: 'x', values: rect1[0] + ';' + (rect1[0] - psl), dur: '2s', repeatCount: 'indefinite' }, r1);
    svgEl('animate', { attributeName: 'y', values: rect1[1] + ';' + (rect1[1] - psl), dur: '2s', repeatCount: 'indefinite' }, r1);

    /* 高亮长条 rect2（呼吸伸缩） */
    var r2 = svgEl('rect', { fill: colors[1], x: rect2[0] - 40, y: rect2[1] - psl, width: 40, height: psl * 2 }, svg);
    svgEl('animate', { attributeName: 'width', values: '0;40;0', dur: '2s', repeatCount: 'indefinite' }, r2);
    svgEl('animate', { attributeName: 'x', values: rect2[0] + ';' + (rect2[0] - 40) + ';' + rect2[0], dur: '2s', repeatCount: 'indefinite' }, r2);

    scale();
    useObserve(strip, scale);

    container.dataset.dvDec1 = '1';
    return container;
  };

  /* 顶栏下缘装饰条（decoration-1） */
  DV.decoTopbar = function () {
    var tb = document.querySelector('.topbar');
    if (tb) DV.decoration1(tb);
  };

  /* ---- 壳层：borderBox 门面（data-dv-frame → 真 border-box-8） ---- */
  DV.borderBox = function (el) {
    if (!el || el.closest('.dv-done')) return el;
    el.classList.add('dv-frame', 'dv-done');
    return DV.borderBox8(el);
  };
  DV.frameAll = function (scope) {
    var list = (scope || document).querySelectorAll('[data-dv-frame]');
    for (var i = 0; i < list.length; i++) DV.borderBox(list[i]);
  };

  /* ---------------- 壳层：数字时钟 ---------------- */
  DV.clock = function () {
    var chips = document.querySelector('.topbar .chips');
    if (!chips || chips.querySelector('.dv-clock')) return;
    var c = document.createElement('span');
    c.className = 'chip dv-clock';
    c.title = '本机时间';
    c.id = 'dvClock';
    chips.appendChild(c);
    var pad = function (n) { return String(n).padStart(2, '0'); };
    var tick = function () {
      var d = new Date();
      c.textContent = '🕒 ' + pad(d.getHours()) + ':' + pad(d.getMinutes()) + ':' + pad(d.getSeconds());
    };
    tick();
    setInterval(tick, 1000);
  };

  /* ---------------- 壳层：轻量数字翻牌（DataV digitalFlop 数据语义，不含 c-render） ---------------- */
  DV.flop = function (el, opt) {
    if (!el || el.dataset.dvFlop === '1') return;
    if (!window.MutationObserver) return;
    opt = opt || {};
    var dur = opt.duration || 700;
    el.classList.add('dv-flop');
    el.dataset.dvFlop = '1';

    var busy = false, last = null;
    var parse = function (txt) {
      var m = /^([-+]?[\d][\d\.,]*)([\s\S]*)$/.exec(txt || '');
      if (!m) return null;
      var num = parseFloat(m[1].replace(/,/g, ''));
      if (isNaN(num)) return null;
      return { num: num, suffix: m[2] };
    };
    var render = function (val, suffix) {
      var s = Number.isInteger(val) ? String(val) : val.toFixed(Math.abs(val) >= 100 ? 0 : 1);
      el.textContent = s + suffix;
    };
    var anim = function (from, to, suffix, raw) {
      busy = true;
      var t0 = null;
      var step = function (ts) {
        if (t0 === null) t0 = ts;
        var k = Math.min(1, (ts - t0) / dur);
        var eased = 1 - Math.pow(1 - k, 3);
        render(from + (to - from) * eased, suffix);
        if (k < 1) requestAnimationFrame(step);
        else { el.textContent = raw; busy = false; last = to; }
      };
      requestAnimationFrame(step);
    };
    var obs = new MutationObserver(function () {
      if (busy) return;
      var raw = el.textContent || '';
      var p = parse(raw);
      if (!p) { last = null; return; }
      if (last === p.num) return;
      var from = (last == null) ? p.num : last;
      anim(from, p.num, p.suffix, raw);
    });
    obs.observe(el, { childList: true, subtree: true, characterData: true });
    var init = parse(el.textContent || '');
    if (init) last = init.num;
  };
  DV.flopAll = function (scope) {
    var list = (scope || document).querySelectorAll('[data-dv-flop]');
    for (var i = 0; i < list.length; i++) DV.flop(list[i]);
  };

  /* ---------------- 壳层：高危告警常驻横幅（全页一眼可见） ---------------- */
  DV.alertBar = function (opt) {
    if (document.getElementById('dvAlertBar')) return;
    if (typeof fetch !== 'function') return;
    var interval = (opt && opt.interval) || 8000;
    var bar = document.createElement('a');
    bar.id = 'dvAlertBar';
    bar.href = '/alerts';
    bar.title = '前往告警中心查看详情';
    document.body.appendChild(bar);

    var isHigh = function (r) {
      var sev = String(r.severity || '').toUpperCase();
      var type = String(r.type || '');
      return type === 'high_risk_alert' || sev === 'HIGH' || sev === 'HIGH_RISK' || sev === 'CRITICAL';
    };
    var poll = function () {
      fetch('/api/alerts?category=person&page_size=100', { cache: 'no-store' })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (d) {
          if (!d || !Array.isArray(d.data)) return;
          var highs = d.data.filter(isHigh);
          if (!highs.length) { bar.className = ''; bar.style.display = 'none'; return; }
          var t = highs[0];
          var txt = '🚨 高危告警 ' + highs.length + ' 条 · 最新: ' +
            (t.state || t.title || t.type || '告警') +
            (t.risk_score != null ? ' · 风险 ' + Number(t.risk_score).toFixed(2) : '') +
            (t.ts ? ' [' + t.ts + ']' : '') + ' → 查看详情';
          bar.textContent = txt;
          bar.className = 'on';
          bar.style.display = '';
        })
        .catch(function () {});
    };
    poll();
    setInterval(poll, interval);
  };

  /* ---------------- 壳层：轮播表 / 跑马灯 ---------------- */
  DV.scrollBoard = function (el, opt) {
    if (!el || el.dataset.dvSb === '1') return;
    opt = opt || {};
    var rows = opt.rows || [];
    var cols = opt.columns || [];
    var height = opt.height || 260;
    var step = opt.step || 2600;
    var head = opt.header !== false;

    el.dataset.dvSb = '1';
    el.classList.add('dv-sb');
    el.style.height = height + 'px';
    if (opt.mask) el.classList.add('dv-sb-mask');

    if (head && cols.length) {
      var h = document.createElement('div');
      h.className = 'dv-sb-row dv-sb-head';
      h.style.background = 'rgba(56,189,248,.10)';
      h.style.borderLeftColor = 'transparent';
      h.style.gridTemplateColumns = opt.template || ('repeat(' + cols.length + ', minmax(0,1fr))');
      h.innerHTML = cols.map(function (c) { return '<span class="dv-sb-col dim">' + c.label + '</span>'; }).join('');
      el.appendChild(h);
    }
    var body = document.createElement('div');
    el.appendChild(body);
    body.style.overflow = 'hidden';
    body.style.height = (height - (head ? 32 : 0)) + 'px';

    var render = function () {
      if (!rows.length) { body.innerHTML = '<div class="dv-sb-row"><span class="dv-sb-col dim">暂无可滚动数据</span></div>'; return; }
      var i, j, inner = '', tpl = opt.template || ('repeat(' + cols.length + ', minmax(0,1fr))');
      for (i = 0; i < rows.length; i++) {
        inner += '<div class="dv-sb-row" style="grid-template-columns:' + tpl + '">';
        for (j = 0; j < cols.length; j++) {
          var c = cols[j];
          var val = rows[i][c.key] != null ? rows[i][c.key] : '—';
          inner += '<span class="dv-sb-col ' + (c.cls || '') + '">' + val + '</span>';
        }
        inner += '</div>';
      }
      body.innerHTML = inner;
    };
    render();

    var timer = null, idx = 0;
    var start = function () {
      if (!opt.live) return;
      timer = setInterval(function () {
        if (idx >= rows.length) idx = 0;
        body.appendChild(body.children[idx]);
        idx++;
      }, step);
    };
    var stop = function () { if (timer) { clearInterval(timer); timer = null; } };
    el._dvSetRows = function (r) { rows = r || []; idx = 0; render(); };
    el._dvStart = start;
    el._dvStop = stop;
    if (opt.live) { start(); if (opt.pauseOnHover) { el.addEventListener('mouseenter', stop); el.addEventListener('mouseleave', start); } }
    return el;
  };

  DV.ticker = function (el, msgs) {
    if (!el) return;
    var inner = document.createElement('div');
    inner.className = 'dv-ticker-in';
    el.classList.add('dv-ticker');
    inner.innerHTML = (msgs || []).map(function (m) {
      return '<span class="dv-ticker-msg">' + m + '<span class="sep">◆</span></span>';
    }).join('');
    el.appendChild(inner);
  };

  /* ---------------- boot ---------------- */
  DV.boot = function () {
    DV.frameAll();
    DV.flopAll();
    DV.decoTopbar();
    DV.clock();
    DV.alertBar();
  };

  onReady(DV.boot);
})();