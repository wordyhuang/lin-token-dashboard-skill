/* ============ Token 消耗看板 · 工作台页版 ============
   布局：左侧自建侧边栏（总览 + 每个已装 Agent）+ 右侧内容区（wd-panel 平铺）
   不再使用 wd-station 外框架 —— 工作台页只需 wd-panel 作为一级容器。
   数据层：range / view / 当前 agent 是唯一响应式源，derive(range, agentIdx) 纯函数
   一次遍历算完全部维度并按 key 缓存；computed 只读缓存对象，无模块级可变 state。
   ============================================================ */
(function () {
  'use strict';

  const D = window.__TOKEN_DATA__;
  const AG = D.agents;
  const PROJ = D.projects;
  const PAL = ['#4b7fb5', '#c9704a', '#5f9e6e', '#9a7bb5', '#c9a24a', '#5d9aa1', '#b5788f', '#7d8fa8'];
  const palColor = i => PAL[i % PAL.length];

  /* ---------- 格式化 ---------- */
  const nf0 = n => Math.round(n).toLocaleString('zh-CN');
  /* 大数缩写：≥1 亿用「亿」，≥1 万用「万」并保留千分位与 1 位小数（1,253.2万），
     窄面板里比「12532000」省空间，也便于横向比较量级。 */
  const fmt = n => {
    const v = Math.abs(n);
    const num = (div, dec) => Number(n / div).toLocaleString('zh-CN', { maximumFractionDigits: dec });
    if (v >= 1e8) return num(1e8, 2) + '亿';
    if (v >= 1e4) return num(1e4, 1) + '万';
    return nf0(n);
  };
  const pct = (a, b) => b ? (a / b * 100).toFixed(1) + '%' : '—';
  const esc = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  /* 图形里用 data-tip 承载悬停内容（JSON 行对），由面板统一转成自绘浮层；
     原生 title 会走浏览器灰框，样式与页面其它提示不一致，故不再使用。 */
  const tipAttr = rows => ' data-tip="' + esc(JSON.stringify(rows)) + '"';
  const dayKey = ms => {
    const d = new Date(ms);
    return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  };
  const fmtDur = s => !s ? '—' : s >= 3600 ? (s / 3600).toFixed(1) + ' 小时'
    : s >= 60 ? (s / 60).toFixed(1) + ' 分' : s.toFixed(1) + ' 秒';
  /* 悬停提示里要的是精确值，不能用 fmt 的「亿 / 万」缩写。
     nxf 保留最多 2 位小数，yfx 固定 2 位（积分折算常小于 1 元，取整会抹成 ¥0）。 */
  const nxf = v => Number(v || 0).toLocaleString('zh-CN', { maximumFractionDigits: 2 });
  const yfx = v => '¥' + Number(v || 0).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

  /* ---------- KPI 卡片配色与趋势指标映射 ----------
     每张关键指标卡固定一种颜色，点击后消耗趋势切到该指标的序列，
     并通过卡片上的圆点与描边标记当前选中项。 */
  const KPI_COLORS = ['#4b7fb5', '#c9704a', '#5f9e6e', '#9a7bb5', '#c9a24a', '#5d9aa1',
    '#b5788f', '#7d8fa8', '#6f8f5a', '#a8734a', '#6d7fbf', '#8f6b9e'];
  const hexA = (hex, a) => {
    const n = parseInt(hex.slice(1), 16);
    return 'rgba(' + (n >> 16 & 255) + ',' + (n >> 8 & 255) + ',' + (n & 255) + ',' + a + ')';
  };
  const KPI_METRICS = {
    tt: { name: '合计 Token', fmt: v => fmt(v) },
    daily: { name: '日均 Token', fmt: v => fmt(v) },
    req: { name: '调用次数', fmt: v => nf0(v) + ' 次' },
    io: { name: '输入 / 输出比', fmt: v => v.toFixed(2) + ':1' },
    cache: { name: '缓存命中率', fmt: v => v.toFixed(1) + '%' },
    think: { name: '思考 Token', fmt: v => fmt(v) },
    dur: { name: 'AI 耗时', fmt: v => fmtDur(v) },
    fail: { name: '失败请求', fmt: v => nf0(v) + ' 次' },
    credit: { name: '官方积分', fmt: v => fmt(v) },
    conv: { name: '积分折算', fmt: v => yfx(v) },
    api: { name: '同量 API 直购', fmt: v => yfx(v) },
    tools: { name: '使用工具', fmt: v => nf0(v) + ' 个' },
  };

  /* ============================================================
     数据派生：一次遍历算完，按 range|day|agent 缓存
     range 取值：'7' / '30' / '90' / 'all' / 'day' / 'custom'
     （day 需配合日期字符串；custom 传 '开始~结束'）
     ============================================================ */
  const _cache = Object.create(null);
  const _order = [];
  const CACHE_N = 12;   // 单日翻页时每天一份，留 12 份够翻 ⏮⏭ 不抖动

  function derive(range, day, agent) {
    const key = range + '|' + (day || '-') + '|' + (agent === null ? '-' : agent);
    if (_cache[key]) return _cache[key];

    let lo, hi;
    /* 自定义区间：day 传 '开始~结束'，统计含结束日全天 */
    if (range === 'custom' && day) {
      const p = String(day).split('~');
      const d0 = new Date(p[0] + 'T00:00:00');
      const d1 = new Date(p[1] + 'T00:00:00');
      lo = Math.floor(d0.getTime() / 6e4);
      hi = Math.floor(new Date(d1.getFullYear(), d1.getMonth(), d1.getDate() + 1).getTime() / 6e4);
    } else if (range === 'day' && day) {
      // 单日窗口 = 本地日 00:00 至次日 00:00，边界按日历加一天算（不硬加 86400000，避开时区/夏令时）
      const d0 = new Date(day + 'T00:00:00');
      const d1 = new Date(d0.getFullYear(), d0.getMonth(), d0.getDate() + 1);
      lo = Math.floor(d0.getTime() / 6e4);
      hi = Math.floor(d1.getTime() / 6e4);
    } else {
      hi = Math.floor(Date.now() / 6e4);
      const days = range === 'all' ? 3650 : (+range || 30);
      lo = hi - days * 1440;
    }
    const span = hi - lo;
    // 环比窗口：单日 → 前一日；其他 → 前一个等长区间
    const pLo = lo - span;

    const o = {
      range: range, day: day || null, agent: agent, lo: lo, hi: hi,
      tt: 0, it: 0, ot: 0, ch: 0, cw: 0, n: 0, cr: 0, crN: 0,
      dur: 0, durN: 0, fail: 0, th: 0,
      ptt: 0, pn: 0, pcr: 0, pcrN: 0,
      sessN: 0, dayN: 0, firstTs: null, lastTs: null,
      sk: {}, skillCalls: 0,
      byAgent: {}, byDay: {}, byModel: {}, byModelReq: {}, byModelCh: {}, byModelIt: {}, byProj: {},
      hours: new Array(24).fill(0), hoursReq: new Array(24).fill(0), hoursByModel: {},
      /* 趋势指标序列：按小时、按天各留一份，供 KPI 点击切换统计口径 */
      hoursIt: new Array(24).fill(0), hoursOt: new Array(24).fill(0),
      hoursCh: new Array(24).fill(0), hoursTh: new Array(24).fill(0),
      hoursDur: new Array(24).fill(0), hoursFail: new Array(24).fill(0),
      hoursCr: new Array(24).fill(0), hoursApi: new Array(24).fill(0),
      credModel: {}, credProj: {}, heat: {},
      tools: new Set(), sessSet: new Set(), daySet: new Set(),
    };

    /* API 直购价按请求累计到对应时段，KPI 点击「同量 API 直购」时才有序列可画 */
    const pm = D._prices || {};
    const pk = Object.keys(pm);

    for (const s of D.sess) {
      if (agent !== null && s.a !== agent) continue;
      for (const k in s.tk) o.tools.add(k);
      if (!s.r.length) continue;
      const sa = s.a, sid = s.id, sk = sa + ':' + sid;
      for (const r of s.r) {
        const ts = r[0];
        if (ts >= lo && ts < hi) {
          const mi = r[1], ttv = r[2];
          /* 该请求按官方牌价折算的理论成本（与 apiCost 口径一致） */
          let apiC = 0;
          if (pk.length) {
            const mn = (D.models[mi] || '').toLowerCase();
            const base = mn ? pk.find(k => mn.startsWith(k.toLowerCase())) : null;
            if (base) {
              const pr = pm[base];
              apiC = (r[3] - r[5]) / 1e6 * pr[0] + r[4] / 1e6 * pr[1] + r[5] / 1e6 * pr[2];
            }
          }
          o.tt += ttv; o.it += r[3]; o.ot += r[4]; o.ch += r[5]; o.cw += r[6]; o.n++;
          if (r[7] != null) { o.cr += r[7]; o.crN++; }
          if (r[8]) { o.dur += r[8]; o.durN++; }
          if (!r[9]) o.fail++;
          o.th += r[10] || 0;
          if (o.firstTs === null || ts < o.firstTs) o.firstTs = ts;
          if (o.lastTs === null || ts > o.lastTs) o.lastTs = ts;
          o.sessSet.add(sk);

          const dk = dayKey(ts * 6e4);
          o.daySet.add(dk);
          const dt = new Date(ts * 6e4);
          const hh = dt.getHours();
          const slot = hh * 3 + Math.floor(dt.getMinutes() / 20);

          let ag = o.byAgent[sa];
          if (!ag) ag = o.byAgent[sa] = { tt: 0, n: 0, it: 0, ch: 0, ot: 0, cr: 0, crN: 0, cc: 0, th: 0, fail: 0, dur: 0, durN: 0, sess: 0, sessSet: new Set(), firstTs: null, lastTs: null };
          ag.tt += ttv; ag.n++; ag.it += r[3]; ag.ch += r[5]; ag.ot += r[4]; ag.cc += (r[11] || 0);
          ag.th += r[10] || 0;
          if (!r[9]) ag.fail++;
          if (r[8]) { ag.dur += r[8]; ag.durN++; }
          if (r[7] != null) { ag.cr += r[7]; ag.crN++; }
          ag.sessSet.add(sid);
          if (ag.firstTs === null || ts < ag.firstTs) ag.firstTs = ts;
          if (ag.lastTs === null || ts > ag.lastTs) ag.lastTs = ts;

          let dy = o.byDay[dk];
          if (!dy) dy = o.byDay[dk] = {
            tt: 0, m: {}, d: new Set(), n: 0, it: 0, ot: 0, ch: 0, th: 0,
            cr: 0, dur: 0, durN: 0, fail: 0, api: 0,
          };
          dy.tt += ttv; dy.m[mi] = (dy.m[mi] || 0) + ttv; dy.d.add(sk);
          dy.n++; dy.it += r[3]; dy.ot += r[4]; dy.ch += r[5]; dy.th += r[10] || 0;
          if (r[7] != null) dy.cr += r[7];
          if (r[8]) { dy.dur += r[8]; dy.durN++; }
          if (!r[9]) dy.fail++;
          dy.api += apiC;

          o.byModel[mi] = (o.byModel[mi] || 0) + ttv;
          o.byModelCh[mi] = (o.byModelCh[mi] || 0) + r[5];
          o.byModelIt[mi] = (o.byModelIt[mi] || 0) + r[3];
          (o.byModelReq[mi] = o.byModelReq[mi] || []).push(ttv);
          if (r[7] != null) o.credModel[mi] = (o.credModel[mi] || 0) + r[7];

          let pj = o.byProj[s.p];
          if (!pj) pj = o.byProj[s.p] = { tt: 0, it: 0, ch: 0, n: 0, ag: new Set() };
          pj.tt += ttv; pj.it += r[3]; pj.ch += r[5]; pj.n++; pj.ag.add(sa);
          if (r[7] != null) o.credProj[s.p] = (o.credProj[s.p] || 0) + r[7];

          o.hours[hh] += ttv;
          o.hoursReq[hh]++;
          o.hoursIt[hh] += r[3]; o.hoursOt[hh] += r[4]; o.hoursCh[hh] += r[5];
          o.hoursTh[hh] += r[10] || 0; o.hoursApi[hh] += apiC;
          if (r[8]) o.hoursDur[hh] += r[8];
          if (!r[9]) o.hoursFail[hh]++;
          if (r[7] != null) o.hoursCr[hh] += r[7];
          let hm = o.hoursByModel[mi];
          if (!hm) hm = o.hoursByModel[mi] = new Array(24).fill(0);
          hm[hh] += ttv;

          let hd = o.heat[dk];
          if (!hd) hd = o.heat[dk] = new Array(72).fill(0);
          hd[slot]++;
        } else if (ts >= pLo && ts < lo) {
          o.ptt += r[2]; o.pn++;
          if (r[7] != null) { o.pcr += r[7]; o.pcrN++; }
        }
      }
    }

    for (const k in o.byAgent) o.byAgent[k].sess = o.byAgent[k].sessSet.size;
    o.sessN = o.sessSet.size;
    o.dayN = o.daySet.size;

    /* Skill 调用：事件自带秒级时间，换算成分钟与请求时间轴对齐。
       同一 Skill 在同一请求里调用多次时，请求 token 只计一次，避免重复累加。 */
    for (const e of (D._skills || [])) {
      if (!e || !e.s || !e.ts) continue;
      if (agent !== null && e.a !== agent) continue;
      const sm = Math.floor(e.ts / 60);
      if (sm < lo || sm >= hi) continue;
      let g = o.sk[e.s];
      if (!g) g = o.sk[e.s] = { n: 0, sess: new Set(), cids: new Set(), tok: 0, tokN: 0, last: 0, ag: e.a, ags: new Set() };
      g.n++;
      g.ags.add(e.a);
      if (e.sid) g.sess.add(e.sid);
      if (e.c && !g.cids.has(e.c)) {
        g.cids.add(e.c);
        if (e.tk != null) { g.tok += e.tk; g.tokN++; }
      }
      if (e.ts > g.last) g.last = e.ts;
      o.skillCalls++;
    }

    _cache[key] = o;
    _order.push(key);
    while (_order.length > CACHE_N) delete _cache[_order.shift()];
    return o;
  }

  /* ---------- 日期工具（单日模式的翻页基准） ---------- */
  // 按日历移动 n 天（用 Date 构造器而不是加减毫秒，DST 也不会错位）
  const shiftDay = (ds, n) => {
    if (!ds) return ds;
    const d = new Date(ds + 'T00:00:00');
    return dayKey(new Date(d.getFullYear(), d.getMonth(), d.getDate() + n).getTime());
  };
  // 自定义区间的快捷选项：off=0 本月、-1 上月、1 下月，返回 [月初, 月末]
  const monthRange = off => {
    const now = new Date();
    const first = new Date(now.getFullYear(), now.getMonth() + off, 1);
    const last = new Date(now.getFullYear(), now.getMonth() + off + 1, 0);
    return [first, last];
  };

  /* ---------- SVG / 图形工具 ---------- */
  /* ---------- 数据首末日期（单日模式的翻页边界） ----------
     全量请求 2w+ 条，每次 computed 都遍历一遍太浪费；日历渲染时 disabled-date 会
     逐格调用，更是雪崩。首访算一次，之后读缓存。 */
  let _bounds = null;
  function bounds() {
    if (_bounds) return _bounds;
    let mn = null, mx = null;
    for (const s of D.sess) {
      for (const r of s.r) {
        const ts = r[0];
        if (!ts) continue;
        const k = dayKey(ts * 6e4);
        if (mn === null || k < mn) mn = k;
        if (mx === null || k > mx) mx = k;
      }
    }
    const today = dayKey(Date.now());
    // max 取「今天」与「最后一条记录」的较大者：今天还没用也算可翻到
    _bounds = { min: mn || today, max: mx && mx > today ? mx : today, lastData: mx || today };
    return _bounds;
  }


  /* ---------- 热力图 ----------
     统一成「按小时聚合」的口径，配 5 档色阶与图例，
     让读数方式一目了然：颜色越深 = 该时段请求越多。 */
  const HEAT_RGB = '75,127,181';
  const HEAT_ALPHA = [0.14, 0.30, 0.46, 0.62, 0.82];
  const heatLevel = (v, mx) => v ? Math.max(0, Math.min(4, Math.floor(Math.pow(v / mx, 0.45) * 5))) : -1;
  const heatCellBg = lv => lv < 0 ? 'var(--el-fill-color-lighter)'
    : 'rgba(' + HEAT_RGB + ',' + HEAT_ALPHA[lv] + ')';
  const HEAT_TIP = (name, n) => name + ' · ' + n + ' 次请求';

  function heatLegend(mx, unit) {
    let out = '<div class="tk-heat__legend"><span>少</span>';
    for (let i = 0; i < 5; i++) out += '<i style="background:rgba(' + HEAT_RGB + ',' + HEAT_ALPHA[i] + ')"></i>';
    out += '<span>多</span><span class="tk-heat__legend-key">峰值 ' + mx + ' 次/' + unit + '</span></div>';
    return out;
  }

  /* 单日：24 行（小时）× 3 列（20 分钟），保留 20 分钟粒度 */
  function heatDay(dd, key) {
    const arr = dd.heat[key];
    if (!arr) return '<div class="tk-empty">该日无活动</div>';
    let mx = 1, tot = 0;
    for (const v of arr) { if (v > mx) mx = v; tot += v; }
    let out = '<div class="tk-heat tk-heat--day">';
    out += '<div class="tk-heat__row tk-heat__row--head"><span class="tk-heat__lab"></span>';
    const qs = ['00', '20', '40'];
    for (let q = 0; q < 3; q++) out += '<span class="tk-heat__q">' + qs[q] + '</span>';
    out += '</div>';
    for (let h = 0; h < 24; h++) {
      const hh = String(h).padStart(2, '0');
      out += '<div class="tk-heat__row"><span class="tk-heat__lab">' + hh + ':00</span>';
      for (let q = 0; q < 3; q++) {
        const v = arr[h * 3 + q];
        const qe = q === 0 ? '19' : q === 1 ? '39' : '59';
        out += '<i style="background:' + heatCellBg(heatLevel(v, mx)) + '"' +
          tipAttr([['时段', hh + ':' + qs[q] + '–' + hh + ':' + qe], ['请求次数', nf0(v) + ' 次']]) + '></i>';
      }
      out += '</div>';
    }
    out += '</div>' + heatLegend(mx, '20 分钟');
    out += '<div class="tk-heat__foot"><span>整天共 ' + nf0(tot) + ' 次请求</span><span>按 1 小时为一行、每行 3 个 20 分钟格</span></div>';
    return out;
  }

  function sparkPoints(trend) {
    if (!trend.length) return '';
    const min = Math.min.apply(null, trend);
    const range = (Math.max.apply(null, trend) - min) || 1;
    return trend.map((v, i) => {
      const x = trend.length === 1 ? 50 : (i * 100) / (trend.length - 1);
      const y = 23 - ((v - min) / range) * 22;
      return x.toFixed(1) + ',' + y.toFixed(1);
    }).join(' ');
  }
  const sparkArea = t => t.length ? (sparkPoints(t) + ' 100,24 0,24') : '';

  /* ---------- 语义色集中映射 ---------- */
  const statusType = s => s === 'ok' ? 'success' : s === 'no_token' ? 'warning'
    : s === 'error' ? 'danger' : 'info';
  const statusText = s => ({ ok: '有 token', no_token: '无 token', error: '采集失败', absent: '未安装', empty: '无数据' }[s] || s);
  const deltaMeta = d => d >= 0 ? { type: 'success', icon: 'TopRight' } : { type: 'danger', icon: 'BottomRight' };

  /* ============================================================
     Vue 应用
     ============================================================ */
  const { createApp } = Vue;

  const app = createApp({
    data() {
      return {
        view: 'overview',        // overview | agent
        curAgent: null,          // agent 下标（view==='agent' 时有效）
        range: '30',
        day: null,               // 单日模式日期 'YYYY-MM-DD'（range==='day' 时生效）
        customRange: null,       // 自定义区间 [开始, 结束]（range==='custom' 时生效）
        rangeOptions: [
          { text: '近 7 天', value: '7' },
          { text: '近 30 天', value: '30' },
          { text: '近 90 天', value: '90' },
          { text: '全部', value: 'all' },
          { text: '单日', value: 'day' },
          { text: '自定义', value: 'custom' },
        ],
        dateShortcuts: [
          { text: '本月', value: () => monthRange(0) },
          { text: '上月', value: () => monthRange(-1) },
          { text: '下月', value: () => monthRange(1) },
        ],
        drillProj: null,
        drillSess: null,
        projQ: '',
        projSort: 'tt',
        selModel: null,
        /* 当前被点击的 KPI 指标（决定消耗趋势画哪条序列） */
        kpiSel: 'tt',
        /* 趋势图当前悬停的数据点序号（null=未悬停） */
        trendHover: null,
        showAbsent: false,
        genAt: D.gen,
        /* 悬停浮层：固定定位跟随鼠标，只在列表行上出现 */
        tip: { on: false, x: 0, y: 0, title: '', rows: [] },
        /* 当前全屏面板标识；同一时间只允许一个面板全屏。
           有更多内容可展示的榜单/明细在全屏时取消截断，图表则放大并增加刻度。 */
        fsOpen: null,
        /* Skill 介绍弹窗：点排行里的 Skill 名打开，介绍取自本机元信息 */
        skDlg: { show: false, name: '', row: null, info: null },
      };
    },
    computed: {
      agentList() { return AG; },
      /* 总览：全部 agent；详情：只看当前 agent */
      /* 单日传日期、自定义传 '开始~结束'，其余范围不传 */
      windowArg() {
        if (this.range === 'day') return this.day || null;
        if (this.range === 'custom' && this.customRange && this.customRange.length === 2)
          return this.customRange[0] + '~' + this.customRange[1];
        return null;
      },
      d() {
        const win = this.windowArg;
        return this.view === 'agent' && this.curAgent !== null
          ? derive(this.range, win, this.curAgent) : derive(this.range, win, null);
      },
      allD() { return derive(this.range, this.windowArg, null); },
      /* 单日模式下可翻到的边界：数据最早一天 ~ 今天 */
      dayBounds() { return bounds(); },
      isDayMode() { return this.range === 'day'; },
      isCustomMode() { return this.range === 'custom'; },
      /* 最近一个有数据的日期，切到单日时的落点 */
      lastDataDay() { return bounds().lastData; },
      mb() { return D._memb || { hi: 0.029, mo: 0.029, yr: 0.0232, src: '内置默认' }; },

      /* --- 侧边栏 --- */
      installed() { return AG.map((a, i) => ({ i: i, a: a })).filter(x => x.a.status === 'ok' || x.a.status === 'no_token'); },
      /* 未装 / 无数据的 agent：D.agents 只含已装，这份来自 meta，供侧栏折叠区 */
      absent() { return (D._absent || []).slice(); },
      sideItems() {
        const dd = this.allD;
        return this.installed.map(x => {
          const w = dd.byAgent[x.i];
          return {
            i: x.i, name: x.a.l, k: x.a.k, status: x.a.status,
            color: palColor(x.i),
            tt: w ? w.tt : 0, ttText: w && w.tt ? fmt(w.tt) : '—',
            n: w ? w.n : 0,
            hit: w ? pct(w.ch, w.it) : '—',
            on: this.view === 'agent' && this.curAgent === x.i,
            has: !!w,
          };
        });
      },
      absentItems() {
        return this.absent.map(x => ({ i: -1, name: x.l, status: x.status, text: statusText(x.status) }));
      },
      curAgentObj() { return this.curAgent === null ? null : AG[this.curAgent]; },
      curAgentMeta() { return this.curAgent === null ? {} : ((D._meta || {})[AG[this.curAgent].k] || {}); },
      curAgentWin() { return this.curAgent === null ? null : (this.allD.byAgent[this.curAgent] || null); },

      /* --- 趋势 --- */
      /* 单日模式没有「日序列」，改按 24 小时铺开，否则折线只剩一个孤点 */
      series() {
        const dd = this.d;
        if (this.isDayMode) {
          return dd.hours.map((v, h) => ({
            day: this.day || '', lab: String(h).padStart(2, '0') + '时', tt: v, h: h,
          }));
        }
        return Object.keys(dd.byDay).sort().map(k => ({ day: k, lab: k.slice(5), tt: dd.byDay[k].tt }));
      },
      seriesVals() { return this.metricSeries(this.kpiSel); },
      /* 指标名称、格式化与配色，供趋势图与面板描述复用 */
      kpiMetric() {
        if (this.kpiSel === 'daily' && this.isDayMode) return { name: '当小时 Token', fmt: v => fmt(v) };
        return KPI_METRICS[this.kpiSel] || KPI_METRICS.tt;
      },
      kpiColor() {
        const k = this.kpis.find(x => x.key === this.kpiSel);
        return k ? k.color : KPI_COLORS[0];
      },
      /* 趋势面板描述：单日按小时铺开，别再写「X 至 X」 */
      trendCap() {
        const name = this.kpiMetric.name;
        if (this.isDayMode) {
          const d = this.day || '';
          return (d + ' · 0-24 时 · ' + name + (this.d.n ? '' : '（无请求）'));
        }
        const s = this.series;
        return s.length ? s[0].day + ' 至 ' + s[s.length - 1].day + ' · ' + name : '无数据';
      },
      /* KPI 卡上的迷你折线始终画 Token，避免点击其他指标后语义串台 */
      sparkVals() { const s = this.series; return s.map(x => x.tt).slice(-12); },
      trend() {
        const data = this.seriesVals;
        /* 全屏时加大画布并加密刻度：宽屏下折线细节更清楚 */
        const fs = this.fsOpen === 'trend';
        /* 左侧留 64px：Y 轴要放得下「1,253.2万」「¥1,253.20」这类较宽标签 */
        const W = 900, H = fs ? 320 : 220, L = 64, R = 18, T = 16, B = 30;
        const iw = W - L - R, ih = H - T - B;
        const max = data.length ? Math.max.apply(null, data) : 0;
        const X = i => L + (data.length <= 1 ? iw / 2 : (i * iw) / (data.length - 1));
        const Y = v => T + (1 - (max ? v / max : 0)) * ih;
        const pts = data.map((v, i) => X(i).toFixed(1) + ',' + Y(v).toFixed(1)).join(' ');
        const grid = [0, 1, 2, 3, 4].map(i => {
          const v = max * i / 4;
          return { y: Y(v).toFixed(1), label: this.kpiFmt(v) };
        });
        const dots = data.map((v, i) => ({ x: X(i).toFixed(1), y: Y(v).toFixed(1), v: v, i: i }));
        const s = this.series;
        // 单日按小时铺开：固定标 00/06/12/18 四个整点，不要用取整插值（会跳出 03时/07时 这种怪刻度）
        const xlabels = [];
        if (this.isDayMode) {
          const stepH = fs ? 3 : 6;
          for (let h = 0; h < 24; h += stepH) {
            if (h < s.length) xlabels.push({ x: X(h).toFixed(1), text: s[h].lab });
          }
        } else {
          const n = Math.min(fs ? 12 : 7, s.length);
          for (let i = 0; i < n; i++) {
            const idx = n <= 1 ? 0 : Math.round(i * (s.length - 1) / (n - 1));
            xlabels.push({ x: X(idx).toFixed(1), text: s[idx].lab });
          }
        }
        return { W, H, L, R, T, B, pts, grid, dots, xlabels, max };
      },

      /* --- KPI（总览 12 卡 / 单 agent 10 卡） --- */
      kpis() {
        const c = this.d, mb = this.mb;
        const hit = c.it ? c.ch / c.it * 100 : 0;
        const ptt = c.ptt;
        const day = this.isDayMode;
        // 单日口径下「日均」就是该日总量，「上期」就是前一日，标签要跟着换说法，
        // 否则「日均 = 合计」「上期」两个词会互相矛盾。
        const base = [
          { key: 'tt', label: '合计 Token', value: fmt(c.tt), delta: ptt ? (c.tt - ptt) / ptt * 100 : null,
            sub: ptt ? (day ? '前一日 ' : '上期 ') + fmt(ptt) : (day ? '前一日无数据' : '无上期数据'), spark: day ? null : this.sparkVals,
            tip: [['合计 Token', nxf(c.tt)], [day ? '前一日' : '上期', ptt ? nxf(ptt) : '无数据'],
              ['环比', ptt ? ((c.tt - ptt) / ptt * 100).toFixed(1) + '%' : '—']] },
          { key: 'daily', label: day ? '当小时峰值' : '日均',
            value: day ? fmt(this.hourPeak.v) : fmt(c.dayN ? c.tt / c.dayN : 0),
            delta: null,
            sub: day ? ('峰值 ' + String(this.hourPeak.h).padStart(2, '0') + ':00 · 全天 ' + c.n + ' 次调用') : (c.dayN + ' 个活跃日'),
            spark: null,
            tip: day
              ? [['峰值小时', String(this.hourPeak.h).padStart(2, '0') + ':00'], ['峰值 Token', nxf(this.hourPeak.v)], ['全天调用', nxf(c.n) + ' 次']]
              : [['日均 Token', nxf(c.dayN ? c.tt / c.dayN : 0)], ['活跃日', c.dayN + ' 天'], ['合计 Token', nxf(c.tt)]] },
          { key: 'req', label: '调用次数', value: nf0(c.n), delta: null, sub: c.sessN + ' 个会话', spark: null,
            tip: [['调用次数', nxf(c.n) + ' 次'], ['会话数', c.sessN + ' 个'], ['单均 Token', nxf(c.n ? c.tt / c.n : 0)]] },
          { key: 'io', label: '输入 / 输出比', value: c.ot ? (c.it / c.ot).toFixed(1) + ':1' : '—', delta: null, sub: '入 ' + fmt(c.it) + ' · 出 ' + fmt(c.ot), spark: null,
            tip: [['输入（含缓存）', nxf(c.it)], ['输出', nxf(c.ot)], ['输入 / 输出', c.ot ? (c.it / c.ot).toFixed(2) + ':1' : '—']] },
          { key: 'cache', label: '缓存命中率', value: hit.toFixed(1) + '%', delta: null, sub: '命中 ' + fmt(c.ch) + ' · 写 ' + fmt(c.cw), spark: null,
            tip: [['命中率', nxf(hit) + '%'], ['命中 Token', nxf(c.ch)], ['写入 Token', nxf(c.cw)], ['总输入', nxf(c.it)]] },
          { key: 'think', label: '思考 Token', value: c.th ? fmt(c.th) : '—', delta: null, sub: c.th ? pct(c.th, c.tt) + ' 占总量' : '该来源无此字段', spark: null,
            tip: c.th ? [['思考 Token', nxf(c.th)], ['占总量', pct(c.th, c.tt)]] : [['思考 Token', '该来源未上报']] },
          { key: 'dur', label: 'AI 耗时', value: fmtDur(c.dur), delta: null, sub: c.durN ? nf0(c.durN) + ' 次采样' : '日志无耗时字段', spark: null,
            tip: c.durN ? [['总耗时', nxf(c.dur) + ' 秒'], ['采样次数', nxf(c.durN) + ' 次'], ['单均耗时', nxf(c.dur / c.durN) + ' 秒']] : [['AI 耗时', '日志无耗时字段']] },
          { key: 'fail', label: '失败请求', value: nf0(c.fail), delta: null, sub: c.n ? pct(c.fail, c.n) : '—', spark: null,
            tip: [['失败请求', nxf(c.fail) + ' 次'], ['失败率', c.n ? pct(c.fail, c.n) : '—'], ['总请求', nxf(c.n) + ' 次']] },
          { key: 'credit', label: '官方积分', value: c.crN ? fmt(c.cr) : '—', delta: (c.pcrN && c.crN) ? (c.cr - c.pcr) / c.pcr * 100 : null,
            sub: c.crN ? '逐请求回传' : '该来源无此字段', spark: null,
            tip: c.crN ? [['积分合计', nxf(c.cr)], ['带积分请求', nxf(c.crN) + ' 次'],
              [day ? '前一日' : '上期', c.pcrN ? nxf(c.pcr) : '无数据']] : [['官方积分', '该来源无此字段']] },
          { key: 'conv', label: '积分折算', value: c.crN ? yfx(c.cr * (mb.hi || 0.029)) : '—', delta: null, sub: '@ ¥' + (mb.hi || 0.029) + '/积分', spark: null,
            tip: c.crN ? [['折算金额', yfx(c.cr * (mb.hi || 0.029))], ['积分', nxf(c.cr)], ['单价', '¥' + (mb.hi || 0.029) + '/积分']] : [['积分折算', '无积分数据']] },
          { key: 'api', label: '同量 API 直购', value: this.apiCost ? yfx(this.apiCost) : '—', delta: null, sub: '理论值，非实际支出', spark: null,
            tip: this.apiCost ? [['理论直购价', yfx(this.apiCost)], ['说明', '按官方牌价折算，非实际支出']] : [['同量 API 直购', '无价格数据']] },
          { key: 'tools', label: '使用工具', value: c.tools.size + ' 个', delta: null, sub: '跨 ' + this.installed.length + ' 个 agent', spark: null,
            tip: [['工具数', c.tools.size + ' 个'], ['代表工具', Array.from(c.tools).slice(0, 8).join(' / ') || '—']] },
        ];
        // 每张卡固定一种配色；迷你折线按各自指标口径绘制，tools 无时间序列，不可点击
        const colored = base.map((k, i) => {
          const color = KPI_COLORS[i % KPI_COLORS.length];
          const hasSeries = k.key !== 'tools';
          return Object.assign({}, k, {
            color: color, tint: hexA(color, 0.12), bd: hexA(color, 0.24), hasSeries: hasSeries,
            spark: hasSeries ? this.metricSeries(k.key) : null,
          });
        });
        // 详情页 10 卡：去掉积分折算、使用工具（单个 agent 口径下这两项无意义），
        // 配 5 列 × 2 行刚好占满，比 8 卡 4 列多 2 个空格子更整齐。
        if (this.view === 'agent') {
          return colored.filter(k => k.key !== 'conv' && k.key !== 'tools');
        }
        return colored;
      },

      /* 单日里「日均」换成「当小时峰值」用，取该日 24 小时里的最大值 */
      hourPeak() {
        const h = this.d.hours;
        let pi = 0;
        h.forEach((v, i) => { if (v > h[pi]) pi = i; });
        return { h: pi, v: h[pi] || 0 };
      },

      apiCost() {
        const dd = this.d, pm = D._prices || {};
        const keys = Object.keys(pm);
        if (!keys.length) return 0;
        let cost = 0;
        for (const s of D.sess) {
          if (dd.agent !== null && s.a !== dd.agent) continue;
          for (const r of s.r) {
            if (r[0] < dd.lo || r[0] >= dd.hi) continue;
            const mn = (D.models[r[1]] || '').toLowerCase();
            if (!mn) continue;
            const base = keys.find(k => mn.startsWith(k.toLowerCase()));
            if (!base) continue;
            const pr = pm[base];
            cost += (r[3] - r[5]) / 1e6 * pr[0] + r[4] / 1e6 * pr[1] + r[5] / 1e6 * pr[2];
          }
        }
        return cost;
      },

      /* --- 总览用：Agent 对比卡（恒为全量口径） --- */
      agentCards() {
        const dd = this.allD;
        return this.installed.map(x => {
          const w = dd.byAgent[x.i] || null;
          return {
            i: x.i, a: x.a, w: w,
            hit: w && w.it ? Math.round(w.ch / w.it * 100) : null,
            on: this.view === 'agent' && this.curAgent === x.i,
          };
        });
      },

      /* --- 榜单 --- */
      modelRank() {
        const dd = this.d;
        const tot = Object.values(dd.byModel).reduce((a, b) => a + b, 0) || 1;
        const list = Object.keys(dd.byModel).map(mi => ({
          i: +mi, name: D.models[+mi] || '未知', tt: dd.byModel[mi],
          n: (dd.byModelReq[mi] || []).length,
          share: (dd.byModel[mi] / tot * 100).toFixed(1) + '%',
          /* 缓存命中率 = 缓存命中 Token / 总输入 Token（与 KPI 口径一致） */
          hit: dd.byModelIt[mi] ? (dd.byModelCh[mi] / dd.byModelIt[mi] * 100).toFixed(1) + '%' : '—',
        })).sort((a, b) => b.tt - a.tt);
        return this.fsOpen === 'model' ? list : list.slice(0, 10);
      },
      modelMax() { const m = this.modelRank; return m.length ? m[0].tt : 0; },
      modelCount() { return Object.keys(this.d.byModel).length; },

      projRank() {
        const dd = this.d, q = this.projQ.trim().toLowerCase();
        const rows = Object.keys(dd.byProj).map(pi => ({
          i: +pi, name: PROJ[+pi] ? PROJ[+pi].n : '未知',
          tt: dd.byProj[pi].tt, n: dd.byProj[pi].n, ag: Array.from(dd.byProj[pi].ag),
          /* 缓存量取日志里的缓存命中 Token；缓存率 = 命中 / 总输入，与模型榜、请求明细同一口径 */
          ch: dd.byProj[pi].ch || 0,
          hit: pct(dd.byProj[pi].ch, dd.byProj[pi].it),
        })).filter(x => x.tt > 0);
        const filt = q ? rows.filter(x => x.name.toLowerCase().indexOf(q) >= 0) : rows;
        filt.sort((a, b) => this.projSort === 'n' ? b.n - a.n : b.tt - a.tt);
        return (this.fsOpen === 'drill' || this.fsOpen === 'proj') ? filt : filt.slice(0, 8);
      },
      projMax() { const p = this.projRank; return p.length ? p[0].tt : 0; },
      projTotal() { return this.projRank.reduce((a, x) => a + x.tt, 0); },

      /* --- 下钻：项目 → 会话 → 请求 --- */
      drillProject() { return this.drillProj === null ? null : (PROJ[this.drillProj] || null); },
      drillProjName() { const p = this.drillProject; return p ? p.n : (this.drillProj === null ? '' : '未知项目'); },
      drillSessMax() { const s = this.drillSessions; return s.length ? s[0].tt : 0; },
      drillSessTitle() {
        if (this.drillSess === null) return '';
        const s = D.sess.find(x => x.p === this.drillProj && x.id === this.drillSess);
        return s ? s.t : this.drillSess;
      },
      drillSessions() {
        if (this.drillProj === null) return [];
        const dd = this.d, pi = this.drillProj;
        const out = [];
        for (const s of D.sess) {
          if (s.p !== pi) continue;
          if (dd.agent !== null && s.a !== dd.agent) continue;
          let tt = 0, n = 0, it = 0, ch = 0;
          for (const r of s.r) {
            if (r[0] < dd.lo || r[0] >= dd.hi) continue;
            tt += r[2]; it += r[3]; ch += r[5]; n++;
          }
          if (tt) out.push({ sid: s.id, a: s.a, t: s.t, tt: tt, n: n, hit: pct(ch, it) });
        }
        out.sort((a, b) => b.tt - a.tt);
        return this.fsOpen === 'drill' ? out : out.slice(0, 40);
      },
      drillReqs() {
        if (this.drillProj === null || this.drillSess === null) return [];
        const dd = this.d;
        const out = [];
        for (const s of D.sess) {
          if (s.p !== this.drillProj || s.id !== this.drillSess) continue;
          for (const r of s.r) {
            if (r[0] < dd.lo || r[0] >= dd.hi) continue;
            out.push({
              ts: new Date(r[0] * 6e4),
              model: D.models[r[1] || 0] || '未知',
              tt: r[2], it: r[3], ot: r[4], ch: r[5],
              hit: r[3] ? (r[5] / r[3] * 100).toFixed(1) + '%' : '—',
              cr: r[7], dur: r[8], ok: r[9],
            });
          }
        }
        out.sort((a, b) => b.ts - a.ts);
        return this.fsOpen === 'drill' ? out : out.slice(0, 60);
      },

      /* --- 详情页：该 agent 的会话明细 --- */
      agentSessions() {
        if (this.view !== 'agent' || this.curAgent === null) return [];
        const dd = this.d;
        const out = [];
        for (const s of D.sess) {
          if (s.a !== this.curAgent) continue;
          let tt = 0, n = 0, last = 0, fail = 0, it = 0, ch = 0;
          for (const r of s.r) {
            if (r[0] < dd.lo || r[0] >= dd.hi) continue;
            tt += r[2]; it += r[3]; ch += r[5]; n++;
            if (!r[9]) fail++;
            if (r[0] > last) last = r[0];
          }
          if (tt) out.push({ sid: s.id, t: s.t, p: s.p, pname: PROJ[s.p] ? PROJ[s.p].n : '未知', tt: tt, n: n, fail: fail, last: last, hit: pct(ch, it) });
        }
        out.sort((a, b) => b.tt - a.tt);
        return this.fsOpen === 'sess' ? out : out.slice(0, 60);
      },
      agentSessTotal() { return this.agentSessions.reduce((a, x) => a + x.tt, 0); },
      agentSessMax() { const s = this.agentSessions; return s.length ? s[0].tt : 0; },

      /* --- 热力图 --- */
      heatHtml() {
        const dd = this.d;
        if (this.isDayMode) return heatDay(dd, this.day);
        /* 多日模式按「周几 × 小时」聚合：7 行 24 列，一眼看出工作日/周末、
           上午/下午的活跃规律，比 45 行 × 72 个细格清楚得多。 */
        const days = Object.keys(dd.heat).sort();
        if (!days.length) return '<div class="tk-empty">当前窗口无活动</div>';
        const cells = new Array(168).fill(0);
        for (const k of days) {
          const wk = (new Date(k + 'T00:00:00').getDay() + 6) % 7; // 周一 = 0
          const arr = dd.heat[k];
          for (let i = 0; i < 72; i++) cells[wk * 24 + Math.floor(i / 3)] += arr[i];
        }
        let mx = 1, tot = 0, pk = 0;
        for (let i = 0; i < 168; i++) {
          const v = cells[i];
          tot += v;
          if (v > mx) { mx = v; pk = i; }
        }
        const wkN = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
        const pkh = pk % 24;
        const peakText = wkN[Math.floor(pk / 24)] + ' ' + String(pkh).padStart(2, '0') + ':00–' + String((pkh + 1) % 24).padStart(2, '0') + ':00';
        let out = '<div class="tk-heat tk-heat--week">';
        out += '<div class="tk-heat__row tk-heat__row--head"><span class="tk-heat__lab"></span>';
        for (let h = 0; h < 24; h++) {
          out += '<span class="tk-heat__q">' + String(h).padStart(2, '0') + '</span>';
        }
        out += '</div>';
        for (let w = 0; w < 7; w++) {
          out += '<div class="tk-heat__row"><span class="tk-heat__lab">' + wkN[w] + '</span>';
          for (let h = 0; h < 24; h++) {
            const v = cells[w * 24 + h];
            out += '<i style="background:' + heatCellBg(heatLevel(v, mx)) + '"' +
              tipAttr([['时段', wkN[w] + ' ' + String(h).padStart(2, '0') + ':00–' + String((h + 1) % 24).padStart(2, '0') + ':00'],
                ['请求次数', nf0(v) + ' 次']]) + '></i>';
          }
          out += '</div>';
        }
        out += '</div>' + heatLegend(mx, '小时');
        out += '<div class="tk-heat__foot"><span>共 ' + days.length + ' 天 · 合计 ' + nf0(tot) + ' 次请求</span><span>峰值 ' + peakText + '</span></div>';
        return out;
      },

      /* --- 单次请求大小分布 --- */
      distHtml() {
        const dd = this.d;
        const mis = Object.keys(dd.byModelReq);
        if (!mis.length) return '<div class="tk-empty">当前窗口无数据</div>';
        const rows = mis.map(mi => +mi).sort((a, b) => dd.byModelReq[b].length - dd.byModelReq[a].length).slice(0, this.distTopN);
        const st = rows.map(mi => {
          const arr = dd.byModelReq[mi].slice().sort((x, y) => x - y);
          const n = arr.length;
          const p = q => arr[Math.min(n - 1, Math.max(0, Math.ceil(q * n) - 1))];
          return { mi: mi, n: n, p50: p(.5), p90: p(.9) };
        });
        const all = [];
        for (const mi of rows) for (const v of dd.byModelReq[mi]) all.push(v);
        const sorted = all.slice().sort((a, b) => a - b);
        const gq = q => sorted[Math.min(sorted.length - 1, Math.max(0, Math.ceil(q * sorted.length) - 1))];
        const gp50 = gq(.5);
        const cap = Math.max(1e5, Math.ceil(gq(.995) * 1.06 / 5e4) * 5e4);

        const W = 900, nameW = 200, cntX = nameW + 10, x50 = cntX + 58, x90 = x50 + 66;
        const lw = x90 + 92, barW = 54;
        const X = v => lw + (W - lw - 10) * Math.min(1, v / cap);
        const pScale = Math.max.apply(null, st.map(s => s.p90).concat([1]));
        const rh = 46, bh = 24, pT = 28, axY = pT + st.length * rh + 4, K = 36;
        const cntM = st.map(() => new Array(K).fill(0));
        for (let ri = 0; ri < st.length; ri++) {
          for (const v of dd.byModelReq[st[ri].mi]) cntM[ri][Math.min(K - 1, Math.floor(v / cap * K))]++;
        }
        let out = '<svg viewBox="0 0 ' + W + ' ' + (axY + 18) + '" role="img" aria-label="单次请求大小分布">';
        out += '<line x1="' + X(gp50).toFixed(1) + '" y1="' + (pT - 8) + '" x2="' + X(gp50).toFixed(1) + '" y2="' + axY +
          '" stroke="var(--el-border-color)" stroke-width="0.8" stroke-dasharray="3 2"/>';
        out += '<text x="' + (X(gp50) + 4).toFixed(1) + '" y="' + (pT - 10) + '" class="tk-tk2">全局 50% ' + fmt(gp50) + '</text>';
        out += '<text x="0" y="' + (pT - 10) + '" class="tk-th2">模型</text>';
        out += '<text x="' + cntX + '" y="' + (pT - 10) + '" class="tk-th2">次数</text>';
        out += '<text x="' + x50 + '" y="' + (pT - 10) + '" class="tk-th2">50%</text>';
        out += '<text x="' + x90 + '" y="' + (pT - 10) + '" class="tk-th2">90%</text>';

        st.forEach((s, ri) => {
          const col = palColor(s.mi), baseY = pT + ri * rh + 26;
          const raw = cntM[ri];
          const sm = raw.map((v, i) => ((raw[i - 1] || 0) + 2 * v + (raw[i + 1] || 0)) / 4);
          const mxx = Math.max.apply(null, sm.concat([1e-9]));
          let d2 = 'M' + lw + ' ' + baseY;
          for (let i = 0; i < K; i++) {
            const x = lw + (W - lw - 10) * (i + 0.5) / K;
            d2 += ' L' + x.toFixed(1) + ' ' + (baseY - sm[i] / mxx * bh).toFixed(1);
          }
          d2 += ' L' + (W - 10) + ' ' + baseY + ' Z';
          const nm = (D.models[s.mi] || '未知');
          const short = nm.length > 30 ? nm.slice(0, 26) + '…' : nm;
          out += '<path d="' + d2 + '" fill="' + col + '" fill-opacity="0.28" stroke="' + col + '" stroke-width="0.8"' +
            tipAttr([['模型', nm], ['样本请求', nf0(s.n) + ' 次'],
              ['50% 请求 ≤', fmt(s.p50)], ['90% 请求 ≤', fmt(s.p90)]]) + '></path>';
          out += '<line x1="' + X(s.p50).toFixed(1) + '" y1="' + (baseY - bh - 1) + '" x2="' + X(s.p50).toFixed(1) +
            '" y2="' + baseY + '" stroke="' + col + '" stroke-width="1.6"/>';
          out += '<circle cx="' + X(s.p90).toFixed(1) + '" cy="' + (baseY - 4) + '" r="2" fill="var(--el-text-color-secondary)"/>';
          out += '<text x="0" y="' + (baseY - 7) + '" class="tk-tn">' + esc(short) + '</text>';
          out += '<text x="' + cntX + '" y="' + (baseY - 7) + '" class="tk-tn2">' + nf0(s.n) + '</text>';
          out += '<text x="' + x50 + '" y="' + (baseY - 11) + '" class="tk-tn2">' + fmt(s.p50) + '</text>';
          out += '<rect x="' + x50 + '" y="' + (baseY - 6) + '" width="' + barW + '" height="5" fill="var(--el-fill-color-light)" rx="2"/>';
          out += '<rect x="' + x50 + '" y="' + (baseY - 6) + '" width="' + Math.max(1.2, s.p50 / pScale * barW).toFixed(1) +
            '" height="5" fill="' + col + '" fill-opacity="0.9" rx="2"/>';
          out += '<text x="' + x90 + '" y="' + (baseY - 11) + '" class="tk-tn2">' + fmt(s.p90) + '</text>';
          out += '<rect x="' + x90 + '" y="' + (baseY - 6) + '" width="' + barW + '" height="5" fill="var(--el-fill-color-light)" rx="2"/>';
          out += '<rect x="' + x90 + '" y="' + (baseY - 6) + '" width="' + Math.max(1.2, s.p90 / pScale * barW).toFixed(1) +
            '" height="5" fill="' + col + '" fill-opacity="0.42" rx="2"/>';
        });

        out += '<line x1="' + lw + '" y1="' + axY + '" x2="' + (W - 10) + '" y2="' + axY + '" stroke="var(--el-border-color-light)"/>';
        for (let v = 0; v <= cap; v += 1e5) {
          const x = X(v).toFixed(1);
          out += '<line x1="' + x + '" y1="' + axY + '" x2="' + x + '" y2="' + (axY + 3) + '" stroke="var(--el-text-color-secondary)"/>';
          out += '<text x="' + x + '" y="' + (axY + 14) + '" class="tk-tk2" text-anchor="middle">' + (v === 0 ? '0' : (v / 1e4) + '万') + '</text>';
        }
        out += '</svg>';
        return out;
      },
      distTopN() { return this.fsOpen === 'dist' ? 12 : 6; },
      distCap() {
        const dd = this.d;
        let n = 0, mi = 0;
        for (const k in dd.byModelReq) { n += dd.byModelReq[k].length; mi++; }
        return 'TOP ' + Math.min(this.distTopN, mi) + ' 模型 · ' + nf0(n) + ' 次请求';
      },

      /* --- 时段分布：24 根按模型堆叠柱 --- */
      hourStack() {
        const dd = this.d;
        let mx = 1;
        for (const v of dd.hours) if (v > mx) mx = v;
        const mis = Object.keys(dd.hoursByModel).map(mi => +mi);
        const tot = dd.tt || 1;
        const cols = dd.hours.map((v, h) => {
          const segs = mis.map(mi => ({ mi: mi, v: dd.hoursByModel[mi][h], color: palColor(mi) })).filter(s => s.v > 0);
          const sum = segs.reduce((a, s) => a + s.v, 0) || 1;
          const segsOut = segs
            .slice().sort((a, b) => b.v - a.v)
            .map(s => ({ color: s.color, pct: (s.v / sum * 100).toFixed(2) }));
          /* 悬停明细：该小时合计 / 请求数 / 窗口占比 / TOP 模型（精确值） */
          const tip = [
            ['合计', nxf(v) + ' tokens'],
            ['请求次数', nxf(dd.hoursReq[h]) + ' 次'],
            ['缓存命中率', pct(dd.hoursCh[h], dd.hoursIt[h])],
            ['窗口占比', pct(v, tot)],
          ];
          segs.slice().sort((a, b) => b.v - a.v).slice(0, 5).forEach(s => {
            tip.push([D.models[s.mi] || '未知', nxf(s.v)]);
          });
          return {
            h: h, v: v, hp: (v / mx * 100).toFixed(2),
            segs: segsOut, tip: tip,
            showLbl: this.fsOpen === 'hours' || h % 3 === 0,
          };
        });
        const legend = mis.sort((a, b) => dd.byModel[b] - dd.byModel[a]).slice(0, 6)
          .map(mi => ({ mi: mi, name: D.models[mi] || '未知', color: palColor(mi) }));
        let peak = 0;
        dd.hours.forEach((v, h) => { if (v > dd.hours[peak]) peak = h; });
        return { cols: cols, max: mx, legend: legend, peak: peak };
      },

      /* --- 每日用量构成（单日模式改为 24 小时构成） --- */
      dailyHtml() {
        const dd = this.d;
        const day = this.isDayMode;
        // 单日只有一根柱，画出来毫无信息量；改成 24 小时模型堆叠，横向仍按小时铺开
        const keys = day ? new Array(24).fill(0).map((_, h) => String(h).padStart(2, '0'))
          : Object.keys(dd.byDay).sort();
        if (!keys.length) return '<div class="tk-empty">当前窗口无数据</div>';
        /* 全屏时画布加高、横轴刻度加密 */
        const fs = this.fsOpen === 'daily';
        const W = 900, H = fs ? 220 : 160, L = 42, R = 12, T = 14, B = 24;
        const pw = W - L - R, ph = H - T - B;
        let mx = 1;
        if (day) { for (const v of dd.hours) if (v > mx) mx = v; }
        else { for (const k of keys) if (dd.byDay[k].tt > mx) mx = dd.byDay[k].tt; }
        const bw = Math.max(2, Math.min(16, pw / keys.length * 0.74));
        let out = '<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="每日用量构成">';
        out += '<line x1="' + L + '" y1="' + (T + ph) + '" x2="' + (W - R) + '" y2="' + (T + ph) + '" stroke="var(--el-border-color-light)"/>';
        keys.forEach((k, di) => {
          const x = L + pw * ((di + 0.5) / keys.length);
          let y0 = T + ph;
          // 单日：该小时的各模型用量；常规：该日的各模型用量
          const m = day
            ? Object.keys(dd.hoursByModel).reduce((acc, mi) => {
                const v = dd.hoursByModel[mi][di];
                if (v) acc[mi] = v;
                return acc;
              }, {})
            : dd.byDay[k].m;
          const colTot = day ? (dd.hours[di] || 0) : (dd.byDay[k] ? dd.byDay[k].tt : 0);
          for (const mi in m) {
            const v = m[mi], hh = (v / mx) * ph;
            if (this.selModel !== null && this.selModel !== +mi) { y0 -= hh; continue; }
            const nm = D.models[+mi] || '未知';
            const rows = [[day ? '小时' : '日期', day ? k + ':00' : k], ['模型', nm], ['Token', nxf(v)]];
            if (colTot) rows.push(['占该列', (v / colTot * 100).toFixed(1) + '%']);
            out += '<rect x="' + (x - bw / 2).toFixed(1) + '" y="' + (y0 - hh).toFixed(1) + '" width="' + bw.toFixed(1) +
              '" height="' + hh.toFixed(1) + '" fill="' + palColor(+mi) + '" fill-opacity="0.86"' + tipAttr(rows) + '></rect>';
            y0 -= hh;
          }
        });
        out += '<text x="2" y="' + (T + 9) + '" class="tk-tk2">' + fmt(mx) + '</text>';
        const step = Math.ceil(keys.length / (fs ? 24 : 12));
        keys.forEach((k, di) => {
          if (keys.length <= 16 || di % step === 0) {
            const x = L + pw * ((di + 0.5) / keys.length);
            out += '<text x="' + x.toFixed(1) + '" y="' + (H - 7) + '" class="tk-tk2" text-anchor="middle">' + k + '</text>';
          }
        });
        out += '</svg>';
        return out;
      },
      dailyTop5() {
        const dd = this.d;
        const keys = Object.keys(dd.byModel).map(mi => +mi).sort((a, b) => dd.byModel[b] - dd.byModel[a]).slice(0, 5);
        return keys.map(k => ({ i: k, name: D.models[k] || '未知', tt: dd.byModel[k],
          hit: pct(dd.byModelCh[k], dd.byModelIt[k]), color: palColor(k), on: this.selModel === k }));
      },

      /* --- 上下文构成（WorkBuddy 上报的样本，不随窗口） --- */
      ctxBars() {
        /* 总览用 WorkBuddy 的全量样本；详情页只认该 Agent 自己上报的 ctx，
           不能回落到 D._ctx，否则没有上下文字段的 Agent 会显示别人的数据。 */
        const c = (this.view === 'agent'
          ? (this.curAgentMeta && this.curAgentMeta.ctx)
          : D._ctx) || {};
        const LBL = { systemPrompt: '系统提示词', conversation: '对话历史', tools: '工具定义', mcp: 'MCP 服务', skills: 'Skill 描述', rules: '规则文件' };
        const items = Object.keys(c).filter(k => k !== 'version').map(k => ({
          key: k, label: LBL[k] || k, v: c[k],
        })).sort((a, b) => b.v - a.v);
        const tot = items.reduce((a, x) => a + x.v, 0) || 1;
        const idx = { systemPrompt: 0, conversation: 1, tools: 2, mcp: 3, skills: 4, rules: 5 };
        return items.map(x => ({ label: x.label, v: x.v, pct: (x.v / tot * 100).toFixed(1), txt: fmt(x.v), color: palColor(idx[x.key] || 0) }));
      },
      ctxTotal() {
        const c = (this.view === 'agent'
          ? (this.curAgentMeta && this.curAgentMeta.ctx)
          : D._ctx) || {};
        let s = 0;
        for (const k in c) if (k !== 'version') s += c[k];
        return s;
      },

      /* --- Skill 使用排行（按调用次数；请求 token 仅参考、不可相加） --- */
      skillRank() {
        const dd = this.d;
        const rows = Object.keys(dd.sk).map(name => {
          const g = dd.sk[name];
          return { name: name, n: g.n, sess: g.sess.size, req: g.cids.size,
                   tok: g.tok, tokN: g.tokN, last: g.last, a: g.ag, ags: Array.from(g.ags) };
        }).sort((a, b) => b.n - a.n || b.tok - a.tok || a.name.localeCompare(b.name));
        const fs = this.fsOpen === 'skill';
        return {
          rows: fs ? rows : rows.slice(0, 12),
          all: rows.length,
          total: dd.skillCalls,
          max: rows.length ? rows[0].n : 1,
        };
      },

      /* --- 积分 TOP --- */
      credTop() {
        const dd = this.d;
        const tot = Object.values(dd.credModel).reduce((a, b) => a + b, 0);
        if (!tot) return { tot: 0, models: [], projs: [] };
        const mk = (obj, nameFn) => Object.keys(obj)
          .filter(k => obj[k] > 0)   // 0 积分模型不进榜，否则榜首尾全是无意义的 0
          .map(k => ({ k: k, name: nameFn(+k), v: obj[k] }))
          .sort((a, b) => b.v - a.v);
        const fs = this.fsOpen === 'cred';
        const models = mk(dd.credModel, k => D.models[k] || '未知');
        const projs = mk(dd.credProj, k => PROJ[k] ? PROJ[k].n : '未知');
        const cut = arr => fs ? arr : arr.slice(0, 8);
        const outModels = cut(models), outProjs = cut(projs);
        return { tot, models: outModels, projs: outProjs,
          mmax: outModels.length ? outModels[0].v : 1, pmax: outProjs.length ? outProjs[0].v : 1 };
      },

      /* --- 页头 --- */
      /* 副标题按实际采到的 agent 拼，别把没装的也写上去 */
      agentBar() {
        const on = this.installed.map(x => x.a.l);
        return on.length ? on.join(' · ') : '未发现可用日志';
      },
      rangeLabel() {
        if (this.range === 'day') return this.day ? (this.day + ' 单日') : '单日';
        if (this.range === 'custom' && this.customRange && this.customRange.length === 2)
          return this.customRange[0] + ' ~ ' + this.customRange[1];
        return this.range === 'all' ? '全部历史' : '近 ' + this.range + ' 天';
      },
      winText() {
        const dd = this.d;
        if (this.range === 'day' && this.day) {
          // 单日固定显示该日，不让「首条/末条记录时间」把范围说小了
          const p = n => String(n).padStart(2, '0');
          return this.day + ' 00:00 – 24:00' + (dd.n ? '' : '（无请求）');
        }
        if (dd.firstTs === null) return '该窗口无数据';
        const p = n => String(n).padStart(2, '0');
        const f = new Date(dd.firstTs * 6e4), l = new Date(dd.lastTs * 6e4);
        return dayKey(f.getTime()) + ' 至 ' + dayKey(l.getTime()) + '（' + p(f.getHours()) + ':' + p(f.getMinutes()) + ' 起）';
      },
      /* 单日模式下的翻页可用性 + 目标日期 */
      dayNav() {
        const b = this.dayBounds, cur = this.day || b.max;
        return {
          prev: shiftDay(cur, -1), next: shiftDay(cur, 1),
          canPrev: shiftDay(cur, -1) >= b.min,
          canNext: shiftDay(cur, 1) <= b.max,
          isLatest: cur >= b.max,
        };
      },
    },
    methods: {
      fmt, nf0, nxf, yfx, pct, palColor, sparkPoints, sparkArea, fmtDur,
      statusType, statusText, deltaMeta,

      /* 某个指标在时间轴上的逐点值；趋势图与各卡片迷你折线共用同一套口径 */
      metricSeries(key) {
        const dd = this.d, day = this.isDayMode;
        const rate = this.mb.hi || 0.029;
        return this.series.map(x => {
          const h = x.h;
          const d = day ? {
            tt: dd.hours[h], n: dd.hoursReq[h], it: dd.hoursIt[h], ot: dd.hoursOt[h],
            ch: dd.hoursCh[h], th: dd.hoursTh[h], dur: dd.hoursDur[h],
            fail: dd.hoursFail[h], cr: dd.hoursCr[h], api: dd.hoursApi[h],
          } : (dd.byDay[x.day] || {});
          switch (key) {
            case 'req': return d.n || 0;
            case 'io': return d.ot ? d.it / d.ot : 0;
            case 'cache': return d.it ? d.ch / d.it * 100 : 0;
            case 'think': return d.th || 0;
            case 'dur': return d.dur || 0;
            case 'fail': return d.fail || 0;
            case 'credit': return d.cr || 0;
            case 'conv': return (d.cr || 0) * rate;
            case 'api': return d.api || 0;
            default: return d.tt || 0;
          }
        });
      },

      /* 全屏状态：wd-panel 的 fullscreen-change 回调只带布尔值，面板标识由调用处传入 */
      fsOn(id) { return this.fsOpen === id; },
      onFs(id, v) { this.fsOpen = v ? id : (this.fsOpen === id ? null : this.fsOpen); },

      /* KPI 点击：切换消耗趋势的统计口径；tools 没有时间序列，点不动 */
      pickKpi(k) {
        if (!k.hasSeries) return;
        this.kpiSel = k.key;
        this.trendHover = null;
      },
      kpiFmt(v) { return this.kpiMetric.fmt(v); },

      /* 导航类操作统一先关浮层：点击的元素会在重渲染后消失，mouseleave 不会触发，旧浮层会残留。 */
      openOverview() { this.tipOff(); this.view = 'overview'; this.curAgent = null; this.fsOpen = null; this.resetDrill(); },
      openAgent(i) {
        this.tipOff();
        this.view = 'agent'; this.curAgent = i; this.fsOpen = null; this.resetDrill();
        this.selModel = null;
      },
      resetDrill() { this.drillProj = null; this.drillSess = null; this.projQ = ''; },
      pickRange(v) {
        this.tipOff();
        // 首次切到单日：默认落在「最近一个有数据的日子」，而不是今天（今天可能还没用）
        if (v === 'day' && !this.day) {
          const b = this.dayBounds;
          this.day = this.lastDataDay || b.max;
        }
        // 首次切到自定义：默认本月，之后可改日期或点「本月/上月/下月」
        if (v === 'custom' && !this.customRange) {
          const r = monthRange(0);
          this.customRange = [dayKey(r[0].getTime()), dayKey(r[1].getTime())];
        }
        this.range = v;
      },

      /* --- 单日翻页 --- */
      pickDay(v) { if (v) this.day = String(v).slice(0, 10); },
      /* 双日历回传的是日期数组；value-format 已给字符串，Date 也兼容 */
      pickCustomRange(v) {
        if (!v || !v[0] || !v[1]) return;
        const s = x => typeof x === 'string' ? x.slice(0, 10) : dayKey(new Date(x).getTime());
        this.customRange = [s(v[0]), s(v[1])];
      },
      stepDay(n) {
        const nav = this.dayNav;
        const t = n < 0 ? nav.prev : nav.next;
        if (n < 0 ? !nav.canPrev : !nav.canNext) return;
        this.day = t;
      },
      stepToday() { this.day = this.dayBounds.max; },
      /* 日历里只允许选最早一条记录 ~ 今天 */
      dayDisabled(d) {
        const b = this.dayBounds;
        const k = dayKey(d.getTime());
        return k < b.min || k > b.max;
      },

      openProj(pi) { this.tipOff(); this.drillProj = pi; this.drillSess = null; },
      openSess(sid) { this.tipOff(); this.drillSess = sid; },
      backProj() { this.tipOff(); this.drillSess = null; },
      backRoot() { this.tipOff(); this.drillProj = null; this.drillSess = null; },
      setProjSort(s) { this.projSort = s; },
      onModelPick(e) {
        const el = e.target.closest('[data-dm]');
        if (!el) return;
        const v = +el.getAttribute('data-dm');
        this.selModel = this.selModel === v ? null : v;
      },
      tsText(d) {
        const p = n => String(n).padStart(2, '0');
        return p(d.getMonth() + 1) + '-' + p(d.getDate()) + ' ' + p(d.getHours()) + ':' + p(d.getMinutes());
      },
      ratio(a, b) { return b ? Math.min(100, a / b * 100).toFixed(1) + '%' : '0%'; },

      /* 详情页会话点击 → 请求明细（复用 drillSess，但按会话 id 直查） */
      openAgentSess(sid) { this.tipOff(); this.drillSess = sid; this.drillProj = null; },
      agentSessReqs() {
        if (this.drillSess === null) return [];
        const dd = this.d;
        const out = [];
        for (const s of D.sess) {
          if (s.a !== this.curAgent || s.id !== this.drillSess) continue;
          for (const r of s.r) {
            if (r[0] < dd.lo || r[0] >= dd.hi) continue;
            out.push({
              ts: new Date(r[0] * 6e4), model: D.models[r[1] || 0] || '未知',
              tt: r[2], it: r[3], ot: r[4], ch: r[5], cr: r[7], dur: r[8], ok: r[9],
              hit: r[3] ? (r[5] / r[3] * 100).toFixed(1) + '%' : '—',
            });
          }
        }
        out.sort((a, b) => b.ts - a.ts);
        return this.fsOpen === 'sess' ? out : out.slice(0, 80);
      },
      curSessTitle() {
        if (this.drillSess === null) return '';
        const s = D.sess.find(x => x.a === this.curAgent && x.id === this.drillSess);
        return s ? s.t : this.drillSess;
      },

      notesText() { return D._notes || '—'; },
      multSrcText() { return D._multSrc || '—'; },
      priceSrcText() { return D._priceSrc || '—'; },
      membSrc() { return (D._memb || {}).src || '内置默认'; },
      metaList() {
        return Object.keys(D._meta || {}).map(k => ({ key: k, ...D._meta[k] }));
      },
      /* --- 列表悬停浮层：显示精确数值，跟随鼠标并自动避开视口边缘 --- */
      tipOn(e, title, rows) {
        this.tip.title = title || '';
        this.tip.rows = rows || [];
        this.tip.on = this.tip.rows.length > 0;
        if (this.tip.on) this.tipMove(e);
      },
      tipMove(e) {
        if (!this.tip.on) return;
        const w = 268, h = 40 + this.tip.rows.length * 22;
        let x = e.clientX + 14, y = e.clientY + 14;
        if (x + w > window.innerWidth) x = Math.max(8, e.clientX - w - 14);
        if (y + h > window.innerHeight) y = Math.max(8, e.clientY - h - 14);
        this.tip.x = x;
        this.tip.y = y;
      },
      tipOff() { this.tip.on = false; },
      /* 趋势图：按鼠标横向位置吸附最近的数据点，显示该点数值与竖参考线。 */
      trendMove(e) {
        const t = this.trend, s = this.series;
        if (!s.length || !t.dots.length) return;
        const r = e.currentTarget.getBoundingClientRect();
        const x = (e.clientX - r.left) / (r.width || 1) * t.W;
        if (x < t.L || x > t.W - t.R) { this.trendLeave(); return; }
        let best = t.dots[0], bd = Infinity;
        for (const p of t.dots) {
          const d = Math.abs(+p.x - x);
          if (d < bd) { bd = d; best = p; }
        }
        const row = s[best.i];
        if (!row) return;
        this.trendHover = best.i;
        this.tipOn(e, this.isDayMode ? row.lab : row.day,
          [[this.kpiMetric.name, this.kpiFmt(best.v)]]);
      },
      trendLeave() { this.trendHover = null; this.tipOff(); },
      /* 图表是 v-html 拼出来的，逐个元素绑事件成本高；
         在容器上委托：命中带 data-tip 的元素就转成自绘浮层。 */
      hvOn(e) {
        let el = e.target;
        while (el && el !== e.currentTarget) {
          if (el.getAttribute && el.getAttribute('data-tip')) break;
          el = el.parentNode;
        }
        if (!el || el === e.currentTarget) { this.tipOff(); return; }
        let rows;
        try { rows = JSON.parse(el.getAttribute('data-tip')); } catch (_) { this.tipOff(); return; }
        if (!rows || !rows.length) { this.tipOff(); return; }
        this.tipOn(e, '', rows);
      },

      agentIndex(k) {
        const i = AG.findIndex(x => x.k === k);
        return i < 0 ? 0 : i;
      },
      agentName(i) { return (i >= 0 && AG[i]) ? AG[i].l : '未知'; },
      skTime(ts) {
        if (!ts) return '—';
        const d = new Date(ts * 1000);
        const p = n => String(n).padStart(2, '0');
        return (d.getMonth() + 1) + '-' + p(d.getDate()) + ' ' + p(d.getHours()) + ':' + p(d.getMinutes());
      },
      /* 悬停介绍用 Skill 自身信息（名称 / 简介 / 版本 / 安装时间 / 来源），
         不再混入调用统计；调用量在榜单行右侧与详情弹窗里看。 */
      skillTip(s) {
        const info = this.skillInfo(s.name);
        if (!info) {
          return [['名称', s.name], ['简介', '本机未找到该 Skill 的定义文件'], ['Agent', this.agentName(s.a)]];
        }
        const desc = info.desc || info.descEn || '该 Skill 未提供描述';
        const rows = [
          ['名称', info.name || s.name],
          ['简介', desc.length > 90 ? desc.slice(0, 90) + '…' : desc],
        ];
        if (info.ver) rows.push(['版本', info.ver]);
        if (info.inst) rows.push(['安装时间', info.inst]);
        if (info.src) rows.push(['来源', info.src]);
        return rows;
      },
      /* 按调用名查本机 Skill 元信息；`superpowers:brainstorming` 这类降级取冒号后的短名 */
      skillInfo(name) {
        const idx = D._skillInfo || {};
        const k = String(name || '').toLowerCase();
        if (idx[k]) return idx[k];
        const short = k.split(':').pop();
        return idx[short] || null;
      },
      openSkill(s) {
        this.tipOff();
        this.skDlg = { show: true, name: s.name, row: s, info: this.skillInfo(s.name) };
      },
      toolsText(t) {
        if (!t) return '';
        return Array.isArray(t) ? t.join('、') : String(t);
      },
    },
    template: `
<div class="tk-app">

  <!-- ============ 左侧边栏：总览 + 已装 Agent ============ -->
  <aside class="tk-side">
    <div class="tk-side__brand">
      <span class="tk-side__mark"></span>
      <div>
        <div class="tk-side__title">Token 看板</div>
        <div class="tk-side__sub">本机日志 · 不外发</div>
      </div>
    </div>

    <nav class="tk-side__nav">
      <button class="tk-side__item" :class="{ 'is-on': view === 'overview' }" @click="openOverview()"
        @mouseenter="tipOn($event, '总览', [['合计 Token', nxf(allD.tt)], ['请求次数', nxf(allD.n) + ' 次'],
          ['缓存命中率', pct(allD.ch, allD.it)]])"
        @mousemove="tipMove" @mouseleave="tipOff">
        <i class="el-icon tk-side__ico"><svg viewBox="0 0 24 24" width="15" height="15"><path d="M3 13h8V3H3v10zm0 8h8v-6H3v6zm10 0h8V11h-8v10zm0-18v6h8V3h-8z" fill="currentColor"/></svg></i>
        <span class="tk-side__name">总览</span>
        <span class="tk-side__val">{{ fmt(allD.tt) }}</span>
      </button>

      <div class="tk-side__group">
        <span>已安装 Agent</span>
        <span class="tk-side__count">{{ installed.length }}</span>
      </div>

      <button v-for="s in sideItems" :key="s.k" class="tk-side__item" :class="{ 'is-on': s.on }"
        @click="openAgent(s.i)"
        @mouseenter="tipOn($event, s.name, s.has
          ? [['Token', nxf(s.tt)], ['请求次数', nxf(s.n) + ' 次'], ['缓存命中率', s.hit], ['状态', statusText(s.status)]]
          : [['状态', statusText(s.status)], ['用量', '无本地 token 数据']])"
        @mousemove="tipMove" @mouseleave="tipOff">
        <span class="tk-side__dot" :style="{ background: s.color }"></span>
        <span class="tk-side__name" :title="s.name">{{ s.name }}</span>
        <span class="tk-side__val" :class="{ 'is-dim': !s.has }">{{ s.ttText }}</span>
      </button>

      <button v-if="absentItems.length" class="tk-side__more" @click="showAbsent = !showAbsent">
        {{ showAbsent ? '收起' : '未安装 ' + absentItems.length + ' 个' }}
      </button>
      <div v-if="showAbsent" class="tk-side__absent">
        <div v-for="a in absentItems" :key="a.name" class="tk-side__absent-row">
          <span class="tk-side__dot is-off"></span>
          <span class="tk-side__name">{{ a.name }}</span>
          <span class="tk-side__val is-dim">{{ a.text }}</span>
        </div>
      </div>
    </nav>

    <div class="tk-side__foot">
      <span>{{ genAt }}</span>
      <div class="tk-side__credit">
        界面由 workdesktop-ai 提供
        <a href="https://github.com/wordyhuang/workdesktop-ai" target="_blank" rel="noopener noreferrer">https://github.com/wordyhuang/workdesktop-ai</a>
      </div>
    </div>
  </aside>

  <!-- ============ 右侧内容区 ============ -->
  <main class="tk-main">

    <!-- 顶部条：范围切换 -->
    <div class="tk-bar">
      <div class="tk-bar__left">
        <h1 v-if="view === 'overview'">Token 消耗总览</h1>
        <h1 v-else>
          <span class="tk-bar__dot" :style="{ background: palColor(curAgent) }"></span>{{ curAgentObj ? curAgentObj.l : '' }}
        </h1>
        <p v-if="view === 'overview'">{{ agentBar }} 　|　 {{ winText }}</p>
        <p v-else>
          <wd-tag size="mini" :type="statusType(curAgentObj ? curAgentObj.status : 'ok')" effect="light">{{ statusText(curAgentObj ? curAgentObj.status : 'ok') }}</wd-tag>
          <span class="tk-bar__src">{{ curAgentMeta.src || '本机日志' }}</span>
        </p>
      </div>
      <div class="tk-bar__right">
        <wd-radio-list :model-value="range" :data-source="rangeOptions" button-style @update:model-value="pickRange" />
        <!-- 单日：日期选择 + 前后翻页（键盘 ←/→ 同样可用） -->
        <div v-if="isDayMode" class="tk-daynav">
          <button class="tk-daynav__btn" :disabled="!dayNav.canPrev" :title="'前一天（← 键）' + dayNav.prev"
            @click="stepDay(-1)">
            <span aria-hidden="true">‹</span><span class="tk-daynav__hint">{{ dayNav.prev.slice(5) }}</span>
          </button>
          <el-date-picker :model-value="day" type="date" size="small" value-format="YYYY-MM-DD"
            format="YYYY-MM-DD" :clearable="false" placeholder="选日期"
            :disabled-date="dayDisabled" style="width:132px"
            @update:model-value="pickDay" />
          <button class="tk-daynav__btn" :disabled="!dayNav.canNext" :title="'后一天（→ 键）' + dayNav.next"
            @click="stepDay(1)">
            <span class="tk-daynav__hint">{{ dayNav.next.slice(5) }}</span><span aria-hidden="true">›</span>
          </button>
          <button class="tk-daynav__btn is-today" :disabled="dayNav.isLatest" title="跳到今天" @click="stepToday()">今天</button>
        </div>
        <!-- 自定义区间：双日历 + 本月/上月/下月快捷选项 -->
        <div v-if="isCustomMode" class="tk-daterange">
          <el-date-picker :model-value="customRange" type="daterange" size="small"
            value-format="YYYY-MM-DD" format="YYYY-MM-DD" range-separator="至"
            start-placeholder="开始日期" end-placeholder="结束日期"
            :clearable="false" :shortcuts="dateShortcuts" style="width:248px"
            @update:model-value="pickCustomRange" />
        </div>
      </div>
    </div>

    <!-- ==================== 总览 ==================== -->
    <div v-if="view === 'overview'" class="token-page">
      <wd-tips type="box" bg-type="auto" icon="InfoFilled"
        tips="跨 Agent 汇总本机 AI 编码工具的 Token 消耗。数字来自各工具本机日志，采不到的一律显示「—」而非 0；官方积分仅 WorkBuddy 逐请求回传。点左侧 Agent 或下方对比卡进入该 Agent 的详情页。">
      </wd-tips>

      <wd-panel fullscreenable icon="Odometer">
        <template #title>
          <span class="tk-panel-head">
            <span class="wd-panel__title">关键指标</span>
            <wd-tips type="word" icon="QuestionFilled"
              tips="当前范围全部 Agent 的汇总指标；点卡片切换上方趋势口径，再点一次取消。" />
          </span>
          <span class="wd-panel__description">{{ rangeLabel + ' · 全部 Agent' }}</span>
        </template>
        <div class="tk-kpi">
          <div v-for="k in kpis" :key="k.key" class="tk-kpi__card"
            :class="{ 'is-sel': kpiSel === k.key, 'is-off': !k.hasSeries }"
            :style="{ '--kpi-c': k.color, '--kpi-tint': k.tint, '--kpi-bd': k.bd }"
            @click="pickKpi(k)"
            @mouseenter="tipOn($event, k.label, k.tip)" @mousemove="tipMove" @mouseleave="tipOff">
            <span class="tk-kpi__label">{{ k.label }}</span>
            <span class="tk-kpi__value">{{ k.value }}</span>
            <div class="tk-kpi__sub">
              <wd-tag v-if="k.delta !== null && k.delta !== undefined" size="small" round effect="light"
                :type="deltaMeta(k.delta).type" :icon="deltaMeta(k.delta).icon">{{ Math.abs(k.delta).toFixed(0) }}%</wd-tag>
              <span class="tk-mu">{{ k.sub }}</span>
            </div>
            <svg v-if="k.spark && k.spark.length" class="tk-kpi__spark" viewBox="0 0 100 24"
              preserveAspectRatio="none" aria-hidden="true">
              <polygon :points="sparkArea(k.spark)" :fill="k.tint" />
              <polyline :points="sparkPoints(k.spark)" fill="none" :stroke="k.color"
                stroke-width="1.5" vector-effect="non-scaling-stroke" />
            </svg>
            <i v-if="kpiSel === k.key" class="tk-kpi__mark"></i>
          </div>
        </div>
      </wd-panel>

      <section class="tk-row">
        <wd-panel fullscreenable icon="TrendCharts"
          @fullscreen-change="v => onFs('trend', v)"
          >
          <template #title>
            <span class="tk-panel-head">
              <span class="wd-panel__title">消耗趋势</span>
              <wd-tips type="word" icon="QuestionFilled"
                tips="所选指标随时间的变化曲线；点上方关键指标卡片可切换指标，悬停可看逐点数值。" />
            </span>
            <span class="wd-panel__description">{{ trendCap }}</span>
          </template>
          <svg v-if="series.length" class="tk-chart" :viewBox="'0 0 ' + trend.W + ' ' + trend.H" role="img" :aria-label="kpiMetric.name + ' 趋势'"
            @mousemove="trendMove($event)" @mouseleave="trendLeave">
            <g v-for="g in trend.grid" :key="'g' + g.y">
              <line :x1="trend.L" :y1="g.y" :x2="trend.W - trend.R" :y2="g.y"
                stroke="var(--el-border-color-lighter)" stroke-width="1" />
              <text :x="trend.L - 8" :y="(+g.y) + 4" text-anchor="end" class="tk-tick">{{ g.label }}</text>
            </g>
            <polygon :points="trend.pts + ' ' + (trend.W - trend.R) + ',' + (trend.H - trend.B) + ' ' + trend.L + ',' + (trend.H - trend.B)"
              fill="url(#tkFill)" />
            <polyline :points="trend.pts" fill="none" :stroke="kpiColor" stroke-width="2" />
            <line v-if="trendHover !== null && trend.dots[trendHover]"
              :x1="trend.dots[trendHover].x" :y1="trend.T" :x2="trend.dots[trendHover].x" :y2="trend.H - trend.B"
              stroke="var(--el-border-color-dark)" stroke-width="1" stroke-dasharray="3 3" />
            <g v-for="p in trend.dots" :key="'d' + p.i">
              <circle :cx="p.x" :cy="p.y" :r="trendHover === p.i ? 4 : 2.2" :fill="kpiColor"
                :stroke="trendHover === p.i ? '#fff' : 'none'" :stroke-width="trendHover === p.i ? 1.5 : 0" />
            </g>
            <g v-for="l in trend.xlabels" :key="'x' + l.x">
              <text :x="l.x" :y="trend.H - 8" text-anchor="middle" class="tk-tick">{{ l.text }}</text>
            </g>
            <defs>
              <linearGradient id="tkFill" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" :stop-color="kpiColor" stop-opacity="0.16" />
                <stop offset="100%" :stop-color="kpiColor" stop-opacity="0" />
              </linearGradient>
            </defs>
          </svg>
          <el-empty v-else description="当前窗口无数据" :image-size="72" />
        </wd-panel>

        <wd-panel fullscreenable icon="Cpu">
        <template #title>
          <span class="tk-panel-head">
            <span class="wd-panel__title">Agent 分布</span>
            <wd-tips type="word" icon="QuestionFilled"
              tips="各 Agent 的 Token 与占比；点击进入该 Agent 的独立统计页。" />
          </span>
          <span class="wd-panel__description">点击进入该 Agent 详情</span>
        </template>
          <ul class="tk-agent">
            <li v-for="c in agentCards" :key="c.a.k" class="tk-agent__row" :class="{ 'is-on': c.on }" @click="openAgent(c.i)"
              @mouseenter="tipOn($event, c.a.l, c.a.status === 'ok'
                ? [['窗口 Token', nxf(c.w ? c.w.tt : 0)], ['请求次数', nxf(c.w ? c.w.n : 0) + ' 次'],
                   ['会话数', (c.w ? c.w.sess : 0) + ' 个'], ['缓存命中率', c.hit === null ? '无数据' : c.hit + '%']]
                : [['状态', statusText(c.a.status)], ['本地会话', nxf(c.a.sess) + ' 个'], ['用量', '无本地 token 数据']])"
              @mousemove="tipMove" @mouseleave="tipOff">
              <span class="tk-agent__dot" :style="{ background: palColor(c.i) }"></span>
              <div class="tk-agent__body">
                <div class="tk-agent__name">{{ c.a.l }}</div>
                <div class="tk-agent__meta">
                  <template v-if="c.a.status === 'ok'">
                    {{ fmt(c.w ? c.w.tt : 0) }} · {{ nf0(c.w ? c.w.n : 0) }} 次<span v-if="c.hit !== null"> · {{ c.hit }}% 命中</span>
                  </template>
                  <template v-else>{{ c.a.sess }} 个本地会话 · 无本地用量</template>
                </div>
              </div>
              <wd-tag size="mini" effect="plain" :type="statusType(c.a.status)">{{ statusText(c.a.status) }}</wd-tag>
            </li>
          </ul>
        </wd-panel>
      </section>

      <section class="tk-row">
        <wd-panel fullscreenable
          @fullscreen-change="v => onFs('drill', v)"
          :icon="drillProj === null ? 'Folder' : (drillSess === null ? 'ChatDotSquare' : 'Tickets')"
          >
          <template #title>
            <span class="tk-panel-head">
              <span class="wd-panel__title">{{ drillProj === null ? '项目消耗排行' : (drillSess === null ? '会话明细' : '请求明细') }}</span>
              <wd-tips type="word" icon="QuestionFilled"
                tips="按项目 → 会话 → 请求三级下钻：先看项目消耗排行，点击项目看会话，再点会话看每条请求的明细。" />
            </span>
            <span class="wd-panel__description">{{ drillProj === null ? '按 Token 降序 · 点击进入会话' : (drillProjName + (drillSess === null ? ' · ' + drillSessions.length + ' 个会话' : ' · ' + drillReqs.length + ' 条请求')) }}</span>
          </template>

          <!-- 一级：项目排行 -->
          <template v-if="drillProj === null">
            <div class="tk-tools">
              <el-input v-model="projQ" size="small" placeholder="搜索项目…" clearable style="width:180px" />
              <el-radio-group :model-value="projSort" size="small" @update:model-value="setProjSort">
                <el-radio-button value="tt">按 Token</el-radio-button>
                <el-radio-button value="n">按请求数</el-radio-button>
              </el-radio-group>
            </div>
            <ul class="tk-rank tk-rank--proj">
              <li class="tk-rank__row tk-rank__head" aria-hidden="true">
                <span class="tk-rank__idx"></span>
                <span class="tk-rank__name">项目</span>
                <span class="tk-rank__bar"></span>
                <span class="tk-rank__val">Token</span>
                <span class="tk-rank__pct">缓存率</span>
                <span class="tk-rank__pct">占比</span>
              </li>
              <li v-for="(p, i) in projRank" :key="p.i" class="tk-rank__row" @click="openProj(p.i)"
                @mouseenter="tipOn($event, p.name, [['总 Token', nxf(p.tt)], ['请求次数', nxf(p.n) + ' 次'],
                  ['缓存命中率', p.hit], ['占榜单合计', pct(p.tt, projTotal)], ['Agent', p.ag.map(a => agentName(a)).join(' / ') || '—']])"
                @mousemove="tipMove" @mouseleave="tipOff">
                <span class="tk-rank__idx" :class="{ 'is-top': i < 3 }">{{ i + 1 }}</span>
                <span class="tk-rank__name" :title="p.name">{{ p.name }}</span>
                <span v-if="p.ag.length > 1" class="tk-badge">{{ p.ag.length }} agent</span>
                <span class="tk-rank__bar">
                  <i :style="{ width: ratio(p.tt, projMax), background: p.ag.length === 1 ? palColor(p.ag[0]) : 'var(--el-color-info)' }"></i>
                </span>
                <span class="tk-rank__val">{{ fmt(p.tt) }}</span>
                <span class="tk-rank__pct">{{ p.hit }}</span>
                <span class="tk-rank__pct">{{ pct(p.tt, projTotal) }}</span>
              </li>
            </ul>
            <el-empty v-if="!projRank.length" description="当前筛选条件无数据" :image-size="56" />
          </template>

          <!-- 二级：该项目的会话列表 -->
          <template v-else-if="drillSess === null">
            <div class="tk-crumb">
              <a @click="backRoot()">← 项目排行</a>
              <span class="tk-sep">/</span>
              <span class="tk-cur" :title="drillProjName">{{ drillProjName }}</span>
            </div>
            <ul class="tk-rank tk-rank--sess">
              <li class="tk-rank__row tk-rank__head" aria-hidden="true">
                <span class="tk-rank__name">会话</span>
                <span class="tk-rank__bar"></span>
                <span class="tk-rank__val">请求</span>
                <span class="tk-rank__val">Token</span>
                <span class="tk-rank__pct">缓存率</span>
              </li>
              <li v-for="s in drillSessions" :key="s.sid" class="tk-rank__row" @click="openSess(s.sid)"
                @mouseenter="tipOn($event, s.t, [['Token', nxf(s.tt)], ['请求次数', nxf(s.n) + ' 次'],
                  ['缓存命中率', s.hit], ['Agent', agentName(s.a)], ['会话 ID', s.sid]])"
                @mousemove="tipMove" @mouseleave="tipOff">
                <span class="tk-rank__name" :title="s.t">{{ s.t }}</span>
                <span class="tk-badge">{{ agentName(s.a) }}</span>
                <span class="tk-rank__bar"><i :style="{ width: ratio(s.tt, drillSessMax) }"></i></span>
                <span class="tk-rank__val">{{ nf0(s.n) }} 次</span>
                <span class="tk-rank__val">{{ fmt(s.tt) }}</span>
                <span class="tk-rank__pct">{{ s.hit }}</span>
              </li>
            </ul>
            <el-empty v-if="!drillSessions.length" description="该窗口无会话" :image-size="56" />
          </template>

          <!-- 三级：该会话的请求明细 -->
          <template v-else>
            <div class="tk-crumb">
              <a @click="backRoot()">← 项目排行</a>
              <span class="tk-sep">/</span>
              <a @click="backProj()">{{ drillProjName }}</a>
              <span class="tk-sep">/</span>
              <span class="tk-cur" :title="drillSessTitle">{{ drillSessTitle }}</span>
            </div>
            <el-table :data="drillReqs" size="small" :max-height="fsOn('drill') ? null : 420" style="width:100%">
              <el-table-column label="时间" width="92">
                <template #default="{ row }"><span class="tk-num tk-mu">{{ tsText(row.ts) }}</span></template>
              </el-table-column>
              <el-table-column label="模型" min-width="140" show-overflow-tooltip prop="model" />
              <el-table-column label="合计" width="78" align="right">
                <template #default="{ row }"><span class="tk-num" :title="nxf(row.tt) + ' tokens'">{{ fmt(row.tt) }}</span></template>
              </el-table-column>
              <el-table-column label="入" width="72" align="right">
                <template #default="{ row }"><span class="tk-num" :title="nxf(row.it) + ' tokens'">{{ fmt(row.it) }}</span></template>
              </el-table-column>
              <el-table-column label="出" width="62" align="right">
                <template #default="{ row }"><span class="tk-num" :title="nxf(row.ot) + ' tokens'">{{ fmt(row.ot) }}</span></template>
              </el-table-column>
              <el-table-column label="缓存" width="66" align="right">
                <template #default="{ row }"><span class="tk-num" :title="nxf(row.ch) + ' tokens'">{{ fmt(row.ch) }}</span></template>
              </el-table-column>
              <el-table-column label="缓存率" width="62" align="right">
                <template #default="{ row }"><span class="tk-num" :title="nxf(row.ch) + ' / ' + nxf(row.it) + ' tokens'">{{ row.hit }}</span></template>
              </el-table-column>
              <el-table-column label="积分" width="60" align="right">
                <template #default="{ row }"><span class="tk-num" :title="row.cr == null ? '该来源无积分字段' : nxf(row.cr) + ' 积分'">{{ row.cr == null ? '—' : row.cr }}</span></template>
              </el-table-column>
              <el-table-column label="耗时" width="64" align="right">
                <template #default="{ row }"><span class="tk-num tk-mu" :title="row.dur ? nxf(row.dur) + ' 秒' : '该请求无耗时字段'">{{ row.dur ? row.dur.toFixed(1) + 's' : '—' }}</span></template>
              </el-table-column>
              <el-table-column label="状态" width="64" align="center">
                <template #default="{ row }">
                  <wd-tag size="mini" :type="row.ok ? 'success' : 'danger'" effect="plain">{{ row.ok ? 'OK' : '失败' }}</wd-tag>
                </template>
              </el-table-column>
            </el-table>
            <el-empty v-if="!drillReqs.length" description="该会话在当前窗口无请求" :image-size="56" />
          </template>
        </wd-panel>

        <wd-panel fullscreenable icon="Clock"
          @fullscreen-change="v => onFs('hours', v)"
          >
          <template #title>
            <span class="tk-panel-head">
              <span class="wd-panel__title">时段分布</span>
              <wd-tips type="word" icon="QuestionFilled"
                tips="按 0–24 时统计请求与 Token，用来识别使用高峰时段；柱子按模型堆叠。" />
            </span>
            <span class="wd-panel__description">{{ '0-24 时 · 峰值 ' + (hourStack.cols[hourStack.peak] ? hourStack.cols[hourStack.peak].h : 0) + ':00' }}</span>
          </template>
          <div class="tk-hours">
            <div v-for="c in hourStack.cols" :key="'h' + c.h" class="tk-hours__col"
              @mouseenter="tipOn($event, String(c.h).padStart(2, '0') + ':00 – ' + String(c.h).padStart(2, '0') + ':59', c.tip)"
              @mousemove="tipMove" @mouseleave="tipOff">
              <div class="tk-hours__bar">
                <div class="tk-hours__stack" :style="{ height: c.hp + '%' }">
                  <span v-for="(s, si) in c.segs" :key="si" :style="{ height: s.pct + '%', background: s.color }"></span>
                </div>
              </div>
              <span class="tk-hours__lbl">{{ c.showLbl ? c.h : '' }}</span>
            </div>
          </div>
          <div class="tk-legend">
            <span v-for="l in hourStack.legend" :key="l.mi"><i :style="{ background: l.color }"></i>{{ l.name }}</span>
          </div>
        </wd-panel>
      </section>

      <section class="tk-row tk-row--full">
        <wd-panel fullscreenable icon="Histogram"
          @fullscreen-change="v => onFs('dist', v)">
          <template #title>
            <span class="tk-panel-head">
              <span class="wd-panel__title">单次请求分布</span>
              <wd-tips type="word" icon="QuestionFilled"
                tips="按模型展示单次请求 Token 的分布：曲线越靠右请求越大，标注 50% / 90% 分位，便于识别大请求与长尾。" />
            </span>
            <span class="wd-panel__description">{{ distCap }}</span>
          </template>
          <div class="tk-svgwrap" v-html="distHtml" @mouseover="hvOn" @mousemove="tipMove" @mouseleave="tipOff"></div>
        </wd-panel>
      </section>

      <section class="tk-row tk-row--full">
        <wd-panel fullscreenable icon="Calendar">
          <template #title>
            <span class="tk-panel-head">
              <span class="wd-panel__title">活跃热力图</span>
              <wd-tips type="word" icon="QuestionFilled"
                tips="按「周期 × 时段」统计请求次数，颜色越深代表该时段请求越密集，可发现稳定的使用节律。" />
            </span>
            <span class="wd-panel__description">{{ isDayMode ? '小时 × 20 分钟 · 颜色越深请求越多' : '周几 × 小时 · 颜色越深请求越多' }}</span>
          </template>
          <div class="tk-heatbox" v-html="heatHtml" @mouseover="hvOn" @mousemove="tipMove" @mouseleave="tipOff"></div>
        </wd-panel>
      </section>

      <section class="tk-row">
        <wd-panel fullscreenable icon="DataLine"
          @fullscreen-change="v => onFs('daily', v)">
          <template #title>
            <span class="tk-panel-head">
              <span class="wd-panel__title">{{ isDayMode ? '小时用量构成' : '每日用量构成' }}</span>
              <wd-tips type="word" icon="QuestionFilled"
                tips="堆叠展示各模型的 Token 用量（单日模式按小时、其他按天），可看出模型占比随时间的变化；点下方卡片高亮单个模型。" />
            </span>
            <span class="wd-panel__description">堆叠=模型 · 点下方卡片高亮单模型</span>
          </template>
          <div class="tk-svgwrap" v-html="dailyHtml" @mouseover="hvOn" @mousemove="tipMove" @mouseleave="tipOff"></div>
          <div class="tk-top5">
            <span v-for="m in dailyTop5" :key="m.i" class="tk-top5__item" :class="{ 'is-on': m.on }" :data-dm="m.i"
              @click="onModelPick($event)"
              @mouseenter="tipOn($event, m.name, [['Token', nxf(m.tt)], ['缓存命中率', m.hit], ['占本视图', pct(m.tt, d.tt)]])"
              @mousemove="tipMove" @mouseleave="tipOff">
              <i :style="{ background: m.color }"></i>
              <em :title="m.name">{{ m.name }}</em>
              <b>{{ fmt(m.tt) }}</b>
            </span>
          </div>
        </wd-panel>
        <wd-panel fullscreenable icon="Grid">
        <template #title>
          <span class="tk-panel-head">
            <span class="wd-panel__title">上下文构成</span>
            <wd-tips type="word" icon="QuestionFilled"
              tips="上报的上下文分类占用量：对话历史、MCP 服务、工具定义、系统提示、Skill 描述。" />
          </span>
          <span class="wd-panel__description">{{ 'WorkBuddy 全量 · 合计 ' + fmt(ctxTotal) }}</span>
        </template>
          <ul class="tk-ctx">
            <li v-for="c in ctxBars" :key="c.key" class="tk-ctx__row"
              @mouseenter="tipOn($event, c.label, [['Token', nxf(c.v)], ['占比', c.pct + '%'], ['合计', nxf(ctxTotal)]])"
              @mousemove="tipMove" @mouseleave="tipOff">
              <span class="tk-ctx__label">{{ c.label }}</span>
              <span class="tk-ctx__bar"><i :style="{ width: c.pct + '%', background: c.color }"></i></span>
              <span class="tk-ctx__val">{{ c.txt }}</span>
              <span class="tk-ctx__pct">{{ c.pct }}%</span>
            </li>
          </ul>
          <el-empty v-if="!ctxBars.length" description="未上报上下文分类" :image-size="56" />
          <p class="tk-mu" style="margin:8px 0 0">只统计上报 usageByCategory 的样本，不随窗口变化。</p>
        </wd-panel>
      </section>

      <wd-panel fullscreenable icon="Histogram"
        @fullscreen-change="v => onFs('model', v)">
        <template #title>
          <span class="tk-panel-head">
            <span class="wd-panel__title">模型消耗</span>
            <wd-tips type="word" icon="QuestionFilled"
              tips="各模型 Token、缓存率与占比；缓存率 = 缓存命中 / 总输入。" />
          </span>
          <span class="wd-panel__description">{{ '按 Token 降序 · 共 ' + modelCount + ' 个模型' }}</span>
        </template>
        <ul class="tk-rank tk-rank--model">
          <li class="tk-rank__row tk-rank__head" aria-hidden="true">
            <span class="tk-rank__idx"></span>
            <span class="tk-rank__name">模型</span>
            <span class="tk-rank__bar"></span>
            <span class="tk-rank__val">Token</span>
            <span class="tk-rank__pct">缓存率</span>
            <span class="tk-rank__pct">占比</span>
          </li>
          <li v-for="(m, i) in modelRank" :key="'md' + m.i" class="tk-rank__row"
            @mouseenter="tipOn($event, m.name, [['Token', nxf(m.tt)], ['请求次数', nxf(m.n) + ' 次'],
              ['单均 Token', nxf(m.n ? m.tt / m.n : 0)], ['占本窗口', m.share], ['缓存命中率', m.hit]])"
            @mousemove="tipMove" @mouseleave="tipOff">
            <span class="tk-rank__idx" :class="{ 'is-top': i < 3 }">{{ i + 1 }}</span>
            <span class="tk-rank__name">{{ m.name }}</span>
            <span class="tk-rank__bar"><i :style="{ width: ratio(m.tt, modelMax), background: palColor(m.i) }"></i></span>
            <span class="tk-rank__val">{{ fmt(m.tt) }}</span>
            <span class="tk-rank__pct">{{ m.hit }}</span>
            <span class="tk-rank__pct">{{ m.share }}</span>
          </li>
        </ul>
        <el-empty v-if="!modelRank.length" description="当前窗口无模型数据" :image-size="56" />
      </wd-panel>

      <wd-panel fullscreenable icon="MagicStick"
        @fullscreen-change="v => onFs('skill', v)">
        <template #title>
          <span class="tk-panel-head">
            <span class="wd-panel__title">Skill 使用</span>
            <wd-tips type="word" icon="QuestionFilled"
              tips="按调用次数排序；Token 为整请求总量，仅供参照，不可跨 Skill 相加。" />
          </span>
          <span class="wd-panel__description">{{ skillRank.all ? '共 ' + skillRank.total + ' 次调用 · ' + skillRank.all + ' 个 Skill' : '当前窗口无 Skill 调用记录' }}</span>
        </template>
        <ul v-if="skillRank.rows.length" class="tk-rank tk-rank--skill">
          <li v-for="(s, i) in skillRank.rows" :key="s.name" class="tk-rank__row"
            @mouseenter="tipOn($event, s.name, skillTip(s))" @mousemove="tipMove" @mouseleave="tipOff">
            <span class="tk-rank__idx" :class="{ 'is-top': i < 3 }">{{ i + 1 }}</span>
            <span class="tk-rank__name tk-rank__name--link" role="button" tabindex="0"
              @click.stop="openSkill(s)" @keydown.enter.prevent="openSkill(s)">{{ s.name }}</span>
            <span class="tk-rank__bar"><i :style="{ width: ratio(s.n, skillRank.max) }"></i></span>
            <span class="tk-rank__val">{{ s.n }} 次</span>
            <span class="tk-rank__tok">{{ s.tokN ? fmt(s.tok) : '—' }}</span>
          </li>
        </ul>
        <el-empty v-else description="当前窗口无 Skill 调用记录" :image-size="56" />
        <p class="tk-mu" style="margin:8px 0 0">
          按调用次数降序；右侧为该 Skill 被调用请求的整请求 Token，仅参考，同一请求含多个 Skill 会重复计，不可相加。
          <template v-if="skillRank.all > skillRank.rows.length">（全屏查看全部 {{ skillRank.all }} 个）</template>
        </p>
      </wd-panel>

      <wd-panel fullscreenable icon="Coin"
        @fullscreen-change="v => onFs('cred', v)"
        >
        <template #title>
          <span class="tk-panel-head">
            <span class="wd-panel__title">积分消耗 TOP</span>
            <wd-tips type="word" icon="QuestionFilled"
              tips="官方积分按模型汇总；仅回传积分的 Agent 有数据。" />
          </span>
          <span class="wd-panel__description">{{ credTop.tot ? '窗口内合计 ' + fmt(credTop.tot) + ' 积分' : '当前窗口无积分数据' }}</span>
        </template>
        <div v-if="credTop.tot" class="tk-cred">
          <div>
            <p class="tk-cred__cap">按模型</p>
            <ul class="tk-rank">
              <li v-for="(m, i) in credTop.models" :key="'m' + m.k" class="tk-rank__row"
                @mouseenter="tipOn($event, m.name, [['积分', nxf(m.v)], ['占比', pct(m.v, credTop.tot)]])"
                @mousemove="tipMove" @mouseleave="tipOff">
                <span class="tk-rank__idx" :class="{ 'is-top': i < 3 }">{{ i + 1 }}</span>
                <span class="tk-rank__name">{{ m.name }}</span>
                <span class="tk-rank__bar"><i :style="{ width: ratio(m.v, credTop.mmax), background: palColor(m.k) }"></i></span>
                <span class="tk-rank__val">{{ fmt(m.v) }}</span>
                <span class="tk-rank__pct">{{ pct(m.v, credTop.tot) }}</span>
              </li>
            </ul>
          </div>
          <div>
            <p class="tk-cred__cap">按项目</p>
            <ul class="tk-rank">
              <li v-for="(p, i) in credTop.projs" :key="'p' + p.k" class="tk-rank__row"
                @mouseenter="tipOn($event, p.name, [['积分', nxf(p.v)], ['占比', pct(p.v, credTop.tot)]])"
                @mousemove="tipMove" @mouseleave="tipOff">
                <span class="tk-rank__idx" :class="{ 'is-top': i < 3 }">{{ i + 1 }}</span>
                <span class="tk-rank__name">{{ p.name }}</span>
                <span class="tk-rank__bar"><i :style="{ width: ratio(p.v, credTop.pmax), background: palColor(p.k) }"></i></span>
                <span class="tk-rank__val">{{ fmt(p.v) }}</span>
                <span class="tk-rank__pct">{{ pct(p.v, credTop.tot) }}</span>
              </li>
            </ul>
          </div>
        </div>
        <div v-else class="tk-mu">
          当前窗口内没有可用的官方积分数据 —— 只有 WorkBuddy 逐请求回传 credit，其他 Agent 均无该字段。
        </div>
      </wd-panel>

      <p class="tk-foot">
        <b>口径</b>：usage 统一为「总输入含缓存」，输入 = prompt，缓存命中单独列。积分单价 ¥{{ mb.hi || 0.029 }}/积分（{{ membSrc() }}）。
        <b>覆盖</b>：{{ notesText() }}
      </p>
    </div>

    <!-- ==================== 单 Agent 详情 ==================== -->
    <div v-else class="token-page">
      <wd-panel fullscreenable icon="Odometer">
        <template #title>
          <span class="tk-panel-head">
            <span class="wd-panel__title">关键指标</span>
            <wd-tips type="word" icon="QuestionFilled"
              tips="当前 Agent 在所选范围内的汇总指标；点卡片可把上方趋势切换成该指标。" />
          </span>
          <span class="wd-panel__description">{{ rangeLabel + ' · 仅 ' + (curAgentObj ? curAgentObj.l : '') }}</span>
        </template>
        <div class="tk-kpi tk-kpi--detail">
          <div v-for="k in kpis" :key="k.key" class="tk-kpi__card"
            :class="{ 'is-sel': kpiSel === k.key, 'is-off': !k.hasSeries }"
            :style="{ '--kpi-c': k.color, '--kpi-tint': k.tint, '--kpi-bd': k.bd }"
            @click="pickKpi(k)"
            @mouseenter="tipOn($event, k.label, k.tip)" @mousemove="tipMove" @mouseleave="tipOff">
            <span class="tk-kpi__label">{{ k.label }}</span>
            <span class="tk-kpi__value">{{ k.value }}</span>
            <div class="tk-kpi__sub">
              <wd-tag v-if="k.delta !== null && k.delta !== undefined" size="small" round effect="light"
                :type="deltaMeta(k.delta).type" :icon="deltaMeta(k.delta).icon">{{ Math.abs(k.delta).toFixed(0) }}%</wd-tag>
              <span class="tk-mu">{{ k.sub }}</span>
            </div>
            <svg v-if="k.spark && k.spark.length" class="tk-kpi__spark" viewBox="0 0 100 24"
              preserveAspectRatio="none" aria-hidden="true">
              <polygon :points="sparkArea(k.spark)" :fill="k.tint" />
              <polyline :points="sparkPoints(k.spark)" fill="none" :stroke="k.color"
                stroke-width="1.5" vector-effect="non-scaling-stroke" />
            </svg>
            <i v-if="kpiSel === k.key" class="tk-kpi__mark"></i>
          </div>
        </div>
      </wd-panel>

      <section class="tk-row">
        <wd-panel fullscreenable icon="TrendCharts"
          @fullscreen-change="v => onFs('trend', v)"
          >
          <template #title>
            <span class="tk-panel-head">
              <span class="wd-panel__title">消耗趋势</span>
              <wd-tips type="word" icon="QuestionFilled"
                tips="所选指标随时间的变化曲线；点上方关键指标卡片可切换指标，悬停可看逐点数值。" />
            </span>
            <span class="wd-panel__description">{{ trendCap }}</span>
          </template>
          <svg v-if="series.length" class="tk-chart" :viewBox="'0 0 ' + trend.W + ' ' + trend.H" role="img" :aria-label="kpiMetric.name + ' 趋势'"
            @mousemove="trendMove($event)" @mouseleave="trendLeave">
            <g v-for="g in trend.grid" :key="'g' + g.y">
              <line :x1="trend.L" :y1="g.y" :x2="trend.W - trend.R" :y2="g.y"
                stroke="var(--el-border-color-lighter)" stroke-width="1" />
              <text :x="trend.L - 8" :y="(+g.y) + 4" text-anchor="end" class="tk-tick">{{ g.label }}</text>
            </g>
            <polygon :points="trend.pts + ' ' + (trend.W - trend.R) + ',' + (trend.H - trend.B) + ' ' + trend.L + ',' + (trend.H - trend.B)"
              fill="url(#tkFill2)" />
            <polyline :points="trend.pts" fill="none" :stroke="kpiColor" stroke-width="2" />
            <line v-if="trendHover !== null && trend.dots[trendHover]"
              :x1="trend.dots[trendHover].x" :y1="trend.T" :x2="trend.dots[trendHover].x" :y2="trend.H - trend.B"
              stroke="var(--el-border-color-dark)" stroke-width="1" stroke-dasharray="3 3" />
            <g v-for="p in trend.dots" :key="'d' + p.i">
              <circle :cx="p.x" :cy="p.y" :r="trendHover === p.i ? 4 : 2.2" :fill="kpiColor"
                :stroke="trendHover === p.i ? '#fff' : 'none'" :stroke-width="trendHover === p.i ? 1.5 : 0" />
            </g>
            <g v-for="l in trend.xlabels" :key="'x' + l.x">
              <text :x="l.x" :y="trend.H - 8" text-anchor="middle" class="tk-tick">{{ l.text }}</text>
            </g>
            <defs>
              <linearGradient id="tkFill2" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" :stop-color="kpiColor" stop-opacity="0.16" />
                <stop offset="100%" :stop-color="kpiColor" stop-opacity="0" />
              </linearGradient>
            </defs>
          </svg>
          <el-empty v-else description="当前窗口无数据" :image-size="72" />
        </wd-panel>

        <wd-panel fullscreenable icon="Histogram"
          @fullscreen-change="v => onFs('model', v)">
          <template #title>
            <span class="tk-panel-head">
              <span class="wd-panel__title">模型排行</span>
              <wd-tips type="word" icon="QuestionFilled"
                tips="该 Agent 各模型的 Token 排行与缓存率；缓存率 = 缓存命中 Token / 总输入 Token。" />
            </span>
            <span class="wd-panel__description">{{ '按 Token 降序 Top ' + modelRank.length }}</span>
          </template>
          <ul class="tk-rank">
            <li class="tk-rank__row tk-rank__head" aria-hidden="true">
              <span class="tk-rank__idx"></span>
              <span class="tk-rank__name" style="flex:0 0 128px">模型</span>
              <span class="tk-rank__bar"></span>
              <span class="tk-rank__val">Token</span>
              <span class="tk-rank__pct">缓存率</span>
            </li>
            <li v-for="(m, i) in modelRank" :key="m.i" class="tk-rank__row"
              @mouseenter="tipOn($event, m.name, [['Token', nxf(m.tt)], ['请求次数', nxf(m.n) + ' 次'],
                ['缓存命中率', m.hit], ['单均 Token', nxf(m.n ? m.tt / m.n : 0)], ['占本视图', m.share]])"
              @mousemove="tipMove" @mouseleave="tipOff">
              <span class="tk-rank__idx" :class="{ 'is-top': i < 3 }">{{ i + 1 }}</span>
              <span class="tk-rank__name" :title="m.name" style="flex:0 0 128px">{{ m.name }}</span>
              <span class="tk-rank__bar"><i :style="{ width: ratio(m.tt, modelMax), background: palColor(m.i) }"></i></span>
              <span class="tk-rank__val">{{ fmt(m.tt) }}</span>
              <span class="tk-rank__pct">{{ m.hit }}</span>
            </li>
          </ul>
          <el-empty v-if="!modelRank.length" description="无数据" :image-size="56" />
        </wd-panel>
      </section>

      <wd-panel fullscreenable icon="Grid"
        >
        <template #title>
          <span class="tk-panel-head">
            <span class="wd-panel__title">上下文构成</span>
            <wd-tips type="word" icon="QuestionFilled"
              tips="该 Agent 上报的上下文分类占用量：对话历史、MCP 服务、工具定义、系统提示、Skill 描述。" />
          </span>
          <span class="wd-panel__description">{{ ctxBars.length ? '合计 ' + fmt(ctxTotal) + ' · 该 Agent 上报的上下文分类' : '无上下文分类数据' }}</span>
        </template>
        <ul v-if="ctxBars.length" class="tk-ctx">
          <li v-for="c in ctxBars" :key="c.key" class="tk-ctx__row"
            @mouseenter="tipOn($event, c.label, [['Token', nxf(c.v)], ['占比', c.pct + '%'], ['合计', nxf(ctxTotal)]])"
            @mousemove="tipMove" @mouseleave="tipOff">
            <span class="tk-ctx__label">{{ c.label }}</span>
            <span class="tk-ctx__bar"><i :style="{ width: c.pct + '%', background: c.color }"></i></span>
            <span class="tk-ctx__val">{{ c.txt }}</span>
            <span class="tk-ctx__pct">{{ c.pct }}%</span>
          </li>
        </ul>
        <el-empty v-else description="该 Agent 未上报上下文分类" :image-size="56" />
      </wd-panel>

      <section class="tk-row">
        <wd-panel fullscreenable icon="Folder"
          @fullscreen-change="v => onFs('proj', v)">
          <template #title>
            <span class="tk-panel-head">
              <span class="wd-panel__title">项目分布</span>
              <wd-tips type="word" icon="QuestionFilled"
                tips="该 Agent 在各项目的 Token 用量、缓存量与占比，按用量排序。" />
            </span>
            <span class="wd-panel__description">该 Agent 在各项目的用量</span>
          </template>
          <ul class="tk-rank">
            <li class="tk-rank__row tk-rank__head" aria-hidden="true">
              <span class="tk-rank__idx"></span>
              <span class="tk-rank__name">项目</span>
              <span class="tk-rank__bar"></span>
              <span class="tk-rank__val">Token</span>
              <span class="tk-rank__val">缓存量</span>
              <span class="tk-rank__pct">缓存率</span>
              <span class="tk-rank__pct">占比</span>
            </li>
            <li v-for="(p, i) in projRank" :key="p.i" class="tk-rank__row"
              @mouseenter="tipOn($event, p.name, [['Token', nxf(p.tt)], ['缓存量', nxf(p.ch)],
                ['请求次数', nxf(p.n) + ' 次'], ['缓存命中率', p.hit], ['占比', pct(p.tt, projTotal)]])"
              @mousemove="tipMove" @mouseleave="tipOff">
              <span class="tk-rank__idx" :class="{ 'is-top': i < 3 }">{{ i + 1 }}</span>
              <span class="tk-rank__name" :title="p.name">{{ p.name }}</span>
              <span class="tk-rank__bar"><i :style="{ width: ratio(p.tt, projMax) }"></i></span>
              <span class="tk-rank__val">{{ fmt(p.tt) }}</span>
              <span class="tk-rank__val">{{ fmt(p.ch) }}</span>
              <span class="tk-rank__pct">{{ p.hit }}</span>
              <span class="tk-rank__pct">{{ pct(p.tt, projTotal) }}</span>
            </li>
          </ul>
          <el-empty v-if="!projRank.length" description="当前窗口无数据" :image-size="56" />
        </wd-panel>

        <wd-panel fullscreenable icon="Clock"
          @fullscreen-change="v => onFs('hours', v)"
          >
          <template #title>
            <span class="tk-panel-head">
              <span class="wd-panel__title">时段分布</span>
              <wd-tips type="word" icon="QuestionFilled"
                tips="按 0–24 时统计请求与 Token，用来识别使用高峰时段；柱子按模型堆叠。" />
            </span>
            <span class="wd-panel__description">{{ '0-24 时 · 峰值 ' + (hourStack.cols[hourStack.peak] ? hourStack.cols[hourStack.peak].h : 0) + ':00' }}</span>
          </template>
          <div class="tk-hours">
            <div v-for="c in hourStack.cols" :key="'h' + c.h" class="tk-hours__col"
              @mouseenter="tipOn($event, String(c.h).padStart(2, '0') + ':00 – ' + String(c.h).padStart(2, '0') + ':59', c.tip)"
              @mousemove="tipMove" @mouseleave="tipOff">
              <div class="tk-hours__bar">
                <div class="tk-hours__stack" :style="{ height: c.hp + '%' }">
                  <span v-for="(s, si) in c.segs" :key="si" :style="{ height: s.pct + '%', background: s.color }"></span>
                </div>
              </div>
              <span class="tk-hours__lbl">{{ c.showLbl ? c.h : '' }}</span>
            </div>
          </div>
          <div class="tk-legend">
            <span v-for="l in hourStack.legend" :key="l.mi"><i :style="{ background: l.color }"></i>{{ l.name }}</span>
          </div>
        </wd-panel>
      </section>

      <section class="tk-row tk-row--full">
        <wd-panel fullscreenable icon="ChatDotSquare"
          @fullscreen-change="v => onFs('sess', v)"
          >
          <template #title>
            <span class="tk-panel-head">
              <span class="wd-panel__title">会话明细</span>
              <wd-tips type="word" icon="QuestionFilled"
                tips="该 Agent 的会话排行；点击会话进入请求明细，可查看每条请求的模型、Token、缓存与状态。" />
            </span>
            <span class="wd-panel__description">{{ drillSess === null ? (agentSessions.length + ' 个会话 · 点击看单条请求') : '请求明细 · 点返回' }}</span>
          </template>
          <div v-if="drillSess !== null" class="tk-crumb">
            <a @click="drillSess = null">← 返回会话列表</a>
            <span class="tk-sep">/</span>
            <span class="tk-cur" :title="curSessTitle()">{{ curSessTitle() }}</span>
          </div>

          <ul v-if="drillSess === null" class="tk-rank tk-rank--sess">
            <li class="tk-rank__row tk-rank__head" aria-hidden="true">
              <span class="tk-rank__name">会话</span>
              <span class="tk-rank__bar"></span>
              <span class="tk-rank__val">请求</span>
              <span class="tk-rank__val">Token</span>
              <span class="tk-rank__pct">缓存率</span>
            </li>
            <li v-for="s in agentSessions" :key="s.sid" class="tk-rank__row" @click="openAgentSess(s.sid)"
              @mouseenter="tipOn($event, s.t, [['Token', nxf(s.tt)], ['请求次数', nxf(s.n) + ' 次'],
                ['缓存命中率', s.hit], ['失败请求', nxf(s.fail) + ' 次'], ['项目', s.pname]])"
              @mousemove="tipMove" @mouseleave="tipOff">
              <span class="tk-rank__name" :title="s.t" style="flex:1">{{ s.t }}</span>
              <span class="tk-badge tk-badge--ag" :title="s.pname">{{ s.pname }}</span>
              <span class="tk-rank__bar"><i :style="{ width: ratio(s.tt, agentSessMax) }"></i></span>
              <span class="tk-rank__val">{{ nf0(s.n) }} 次</span>
              <span class="tk-rank__val">{{ fmt(s.tt) }}</span>
              <span class="tk-rank__pct">{{ s.hit }}</span>
            </li>
          </ul>
          <el-empty v-if="drillSess === null && !agentSessions.length" description="当前窗口无会话" :image-size="56" />

          <el-table v-if="drillSess !== null" :data="agentSessReqs()" size="small" :max-height="fsOn('sess') ? null : 420" style="width:100%">
            <el-table-column label="时间" width="92">
              <template #default="{ row }"><span class="tk-num tk-mu">{{ tsText(row.ts) }}</span></template>
            </el-table-column>
            <el-table-column label="模型" min-width="150" show-overflow-tooltip prop="model" />
            <el-table-column label="合计" width="80" align="right">
              <template #default="{ row }"><span class="tk-num" :title="nxf(row.tt) + ' tokens'">{{ fmt(row.tt) }}</span></template>
            </el-table-column>
            <el-table-column label="入" width="72" align="right">
              <template #default="{ row }"><span class="tk-num" :title="nxf(row.it) + ' tokens'">{{ fmt(row.it) }}</span></template>
            </el-table-column>
            <el-table-column label="出" width="62" align="right">
              <template #default="{ row }"><span class="tk-num" :title="nxf(row.ot) + ' tokens'">{{ fmt(row.ot) }}</span></template>
            </el-table-column>
            <el-table-column label="缓存" width="66" align="right">
              <template #default="{ row }"><span class="tk-num" :title="nxf(row.ch) + ' tokens'">{{ fmt(row.ch) }}</span></template>
            </el-table-column>
            <el-table-column label="缓存率" width="62" align="right">
              <template #default="{ row }"><span class="tk-num" :title="nxf(row.ch) + ' / ' + nxf(row.it) + ' tokens'">{{ row.hit }}</span></template>
            </el-table-column>
            <el-table-column label="积分" width="62" align="right">
              <template #default="{ row }"><span class="tk-num" :title="row.cr == null ? '该来源无积分字段' : nxf(row.cr) + ' 积分'">{{ row.cr == null ? '—' : row.cr }}</span></template>
            </el-table-column>
            <el-table-column label="耗时" width="66" align="right">
              <template #default="{ row }"><span class="tk-num tk-mu" :title="row.dur ? nxf(row.dur) + ' 秒' : '该请求无耗时字段'">{{ row.dur ? row.dur.toFixed(1) + 's' : '—' }}</span></template>
            </el-table-column>
            <el-table-column label="状态" width="66" align="center">
              <template #default="{ row }">
                <wd-tag size="mini" :type="row.ok ? 'success' : 'danger'" effect="plain">{{ row.ok ? 'OK' : '失败' }}</wd-tag>
              </template>
            </el-table-column>
          </el-table>
          <el-empty v-if="drillSess !== null && !agentSessReqs().length" description="该会话在当前窗口无请求" :image-size="56" />
        </wd-panel>
      </section>

      <section class="tk-row tk-row--full">
        <wd-panel fullscreenable icon="Calendar">
          <template #title>
            <span class="tk-panel-head">
              <span class="wd-panel__title">活跃热力图</span>
              <wd-tips type="word" icon="QuestionFilled"
                tips="按「周期 × 时段」统计请求次数，颜色越深代表该时段请求越密集，可发现稳定的使用节律。" />
            </span>
            <span class="wd-panel__description">{{ isDayMode ? '小时 × 20 分钟 · 颜色越深请求越多' : '周几 × 小时 · 颜色越深请求越多' }}</span>
          </template>
          <div class="tk-heatbox" v-html="heatHtml" @mouseover="hvOn" @mousemove="tipMove" @mouseleave="tipOff"></div>
        </wd-panel>
      </section>

      <section class="tk-row">
        <wd-panel fullscreenable icon="DataLine"
          @fullscreen-change="v => onFs('daily', v)">
          <template #title>
            <span class="tk-panel-head">
              <span class="wd-panel__title">{{ isDayMode ? '小时用量构成' : '每日用量构成' }}</span>
              <wd-tips type="word" icon="QuestionFilled"
                tips="堆叠展示各模型的 Token 用量（单日模式按小时、其他按天），可看出模型占比随时间的变化；点下方卡片高亮单个模型。" />
            </span>
            <span class="wd-panel__description">堆叠=模型 · 点下方卡片高亮单模型</span>
          </template>
          <div class="tk-svgwrap" v-html="dailyHtml" @mouseover="hvOn" @mousemove="tipMove" @mouseleave="tipOff"></div>
          <div class="tk-top5">
            <span v-for="m in dailyTop5" :key="m.i" class="tk-top5__item" :class="{ 'is-on': m.on }" :data-dm="m.i"
              @click="onModelPick($event)"
              @mouseenter="tipOn($event, m.name, [['Token', nxf(m.tt)], ['缓存命中率', m.hit], ['占本视图', pct(m.tt, d.tt)]])"
              @mousemove="tipMove" @mouseleave="tipOff">
              <i :style="{ background: m.color }"></i>
              <em :title="m.name">{{ m.name }}</em>
              <b>{{ fmt(m.tt) }}</b>
            </span>
          </div>
        </wd-panel>

        <wd-panel fullscreenable icon="Coin"
          @fullscreen-change="v => onFs('cred', v)"
          >
          <template #title>
            <span class="tk-panel-head">
              <span class="wd-panel__title">积分消耗 TOP</span>
              <wd-tips type="word" icon="QuestionFilled"
                tips="官方积分按模型汇总；仅回传积分的 Agent 有数据。" />
            </span>
            <span class="wd-panel__description">{{ credTop.tot ? '合计 ' + fmt(credTop.tot) + ' 积分' : '当前窗口无积分数据' }}</span>
          </template>
          <div v-if="credTop.tot">
            <ul class="tk-rank">
              <li v-for="(m, i) in credTop.models" :key="'m' + m.k" class="tk-rank__row"
                @mouseenter="tipOn($event, m.name, [['积分', nxf(m.v)], ['占比', pct(m.v, credTop.tot)]])"
                @mousemove="tipMove" @mouseleave="tipOff">
                <span class="tk-rank__idx" :class="{ 'is-top': i < 3 }">{{ i + 1 }}</span>
                <span class="tk-rank__name">{{ m.name }}</span>
                <span class="tk-rank__bar"><i :style="{ width: ratio(m.v, credTop.mmax), background: palColor(m.k) }"></i></span>
                <span class="tk-rank__val">{{ fmt(m.v) }}</span>
                <span class="tk-rank__pct">{{ pct(m.v, credTop.tot) }}</span>
              </li>
            </ul>
          </div>
          <el-empty v-else description="当前窗口内没有可用的官方积分数据" :image-size="56" />
        </wd-panel>
      </section>

      <wd-panel fullscreenable icon="MagicStick"
        @fullscreen-change="v => onFs('skill', v)"
        >
        <template #title>
          <span class="tk-panel-head">
            <span class="wd-panel__title">Skill 使用</span>
            <wd-tips type="word" icon="QuestionFilled"
              tips="按 Skill 调用次数排序；右侧 Token 为被调用请求的整请求总量，仅作参考，同一请求含多个 Skill 会重复计，不能相加。" />
          </span>
          <span class="wd-panel__description">{{ skillRank.all ? '共 ' + skillRank.total + ' 次调用 · ' + skillRank.all + ' 个 Skill' : '该 Agent 未记录 Skill 调用' }}</span>
        </template>
        <ul v-if="skillRank.rows.length" class="tk-rank tk-rank--skill">
          <li v-for="(s, i) in skillRank.rows" :key="s.name" class="tk-rank__row"
            @mouseenter="tipOn($event, s.name, skillTip(s))" @mousemove="tipMove" @mouseleave="tipOff">
            <span class="tk-rank__idx" :class="{ 'is-top': i < 3 }">{{ i + 1 }}</span>
            <span class="tk-rank__name tk-rank__name--link" role="button" tabindex="0"
              @click.stop="openSkill(s)" @keydown.enter.prevent="openSkill(s)">{{ s.name }}</span>
            <span class="tk-rank__bar"><i :style="{ width: ratio(s.n, skillRank.max) }"></i></span>
            <span class="tk-rank__val">{{ s.n }} 次</span>
            <span class="tk-rank__tok">{{ s.tokN ? fmt(s.tok) : '—' }}</span>
          </li>
        </ul>
        <el-empty v-else description="该 Agent 日志未记录 Skill 调用" :image-size="56" />
        <p class="tk-mu" style="margin:8px 0 0">
          按调用次数降序；右侧为该 Skill 被调用请求的整请求 Token，仅参考，同一请求含多个 Skill 会重复计，不可相加。
          <template v-if="skillRank.all > skillRank.rows.length">（全屏查看全部 {{ skillRank.all }} 个）</template>
        </p>
      </wd-panel>

      <wd-panel fullscreenable icon="Histogram"
          @fullscreen-change="v => onFs('dist', v)">
          <template #title>
            <span class="tk-panel-head">
              <span class="wd-panel__title">单次请求分布</span>
              <wd-tips type="word" icon="QuestionFilled"
                tips="按模型展示单次请求 Token 的分布：曲线越靠右请求越大，标注 50% / 90% 分位，便于识别大请求与长尾。" />
            </span>
            <span class="wd-panel__description">{{ distCap }}</span>
          </template>
        <div class="tk-svgwrap" v-html="distHtml"></div>
      </wd-panel>

      <wd-panel fullscreenable icon="Document">
        <template #title>
          <span class="tk-panel-head">
            <span class="wd-panel__title">Adapter 信息</span>
            <wd-tips type="word" icon="QuestionFilled"
              tips="该 Agent 的数据来源路径、采集状态与能力支持情况。" />
          </span>
          <span class="wd-panel__description">采集口径与能力</span>
        </template>
        <div class="tk-meta">
          <div class="tk-meta__row"><span>来源路径</span><b>{{ curAgentMeta.src || '—' }}</b></div>
          <div class="tk-meta__row"><span>采集状态</span><b>{{ statusText(curAgentObj ? curAgentObj.status : 'ok') }}</b></div>
          <div class="tk-meta__row"><span>会话 / 记录</span><b>{{ nf0(curAgentMeta.sessions || 0) }} / {{ nf0(curAgentMeta.records || 0) }}</b></div>
          <div class="tk-meta__row"><span>token 能力</span><b>{{ curAgentMeta.caps && curAgentMeta.caps.token ? '支持' : '不支持' }}</b></div>
          <div class="tk-meta__row"><span>积分能力</span><b>{{ curAgentMeta.caps && curAgentMeta.caps.credit ? '支持（逐请求）' : '不支持' }}</b></div>
          <div class="tk-meta__row"><span>会话 ID 语义</span><b>{{ curAgentObj && curAgentObj.sidIsSession === false ? '聚合桶（非真实会话）' : '真实会话' }}</b></div>
        </div>
      </wd-panel>

      <p class="tk-foot">
        <b>口径</b>：usage 统一为「总输入含缓存」。该 Agent {{ curAgentMeta.caps && curAgentMeta.caps.credit ? '有逐请求积分回传' : '无 credit 字段，积分一律显示「—」' }}。
      </p>
    </div>
  </main>

  <!-- Skill 介绍弹窗：点排行里的 Skill 名打开，信息取自本机定义文件 -->
  <el-dialog v-model="skDlg.show" :title="skDlg.name" width="560px" align-center
    append-to-body class="tk-sk-dialog">
    <template v-if="skDlg.row">
      <p class="tk-sk-dialog__desc" v-if="skDlg.info">
        {{ skDlg.info.desc || skDlg.info.descEn || '该 Skill 未提供描述' }}
      </p>
      <p class="tk-sk-dialog__en"
        v-if="skDlg.info && skDlg.info.descEn && skDlg.info.descEn !== skDlg.info.desc">
        {{ skDlg.info.descEn }}
      </p>
      <div class="tk-sk-dialog__tags" v-if="skDlg.info">
        <span class="tk-sk-dialog__tag" v-if="skDlg.info.ver">版本 {{ skDlg.info.ver }}</span>
        <span class="tk-sk-dialog__tag" v-if="skDlg.info.inst">安装时间 {{ skDlg.info.inst }}</span>
        <span class="tk-sk-dialog__tag" v-if="skDlg.info.src">来源 {{ skDlg.info.src }}</span>
        <span class="tk-sk-dialog__tag" v-if="skDlg.info.off">已禁用</span>
        <span class="tk-sk-dialog__tag" v-if="skDlg.info.tools">允许工具 {{ toolsText(skDlg.info.tools) }}</span>
      </div>
      <p class="tk-mu" style="margin:10px 0 0" v-else>
        本机未找到该 Skill 的定义文件，仅能展示调用记录。
      </p>

      <div class="tk-sk-dialog__grid">
        <div class="tk-sk-dialog__cell">
          <div class="tk-sk-dialog__k">调用次数</div>
          <div class="tk-sk-dialog__v">{{ skDlg.row.n }} 次</div>
        </div>
        <div class="tk-sk-dialog__cell">
          <div class="tk-sk-dialog__k">覆盖会话</div>
          <div class="tk-sk-dialog__v">{{ skDlg.row.sess }} 个</div>
        </div>
        <div class="tk-sk-dialog__cell">
          <div class="tk-sk-dialog__k">涉及请求</div>
          <div class="tk-sk-dialog__v">{{ skDlg.row.req }} 次</div>
        </div>
        <div class="tk-sk-dialog__cell">
          <div class="tk-sk-dialog__k">涉及请求 Token（参考）</div>
          <div class="tk-sk-dialog__v">{{ skDlg.row.tokN ? fmt(skDlg.row.tok) : '无数据' }}</div>
        </div>
        <div class="tk-sk-dialog__cell">
          <div class="tk-sk-dialog__k">最近使用</div>
          <div class="tk-sk-dialog__v">{{ skTime(skDlg.row.last) }}</div>
        </div>
        <div class="tk-sk-dialog__cell">
          <div class="tk-sk-dialog__k">所属 Agent</div>
          <div class="tk-sk-dialog__v">
            {{ (skDlg.row.ags && skDlg.row.ags.length ? skDlg.row.ags : [skDlg.row.a])
              .map(i => agentName(i)).join('、') }}
          </div>
        </div>
      </div>

      <p class="tk-sk-dialog__path" v-if="skDlg.info && skDlg.info.path">
        本地定义：{{ skDlg.info.path }}
      </p>
    </template>
  </el-dialog>

  <!-- 列表悬停浮层：鼠标跟随，显示列表项的精确数值 -->
  <div v-if="tip.on" class="tk-tip" :style="{ left: tip.x + 'px', top: tip.y + 'px' }">
    <p v-if="tip.title" class="tk-tip__title">{{ tip.title }}</p>
    <ul class="tk-tip__rows">
      <li v-for="(r, i) in tip.rows" :key="i">
        <span class="tk-tip__k">{{ r[0] }}</span>
        <b class="tk-tip__v">{{ r[1] }}</b>
      </li>
    </ul>
  </div>
</div>`,
  });

  app.use(ElementPlus);
  app.use(WorkDesktop.WorkDesktop);
  const vm = app.mount('#app');

  /* 键盘：单日模式下 ← / → 翻前后一天（输入框、日历弹层里不抢键） */
  const pickerOpen = () => {
    // Element Plus 的日期弹层常驻 DOM（只是 visibility:hidden），必须按可见性判断；
    // 否则这个守卫永远成立，键盘翻页直接失效。
    const p = document.querySelector('.el-picker-panel');
    if (!p) return false;
    if (p.offsetParent === null) return false;
    const r = p.getBoundingClientRect();
    if (!r.width || !r.height) return false;
    return getComputedStyle(p).visibility !== 'hidden';
  };
  window.addEventListener('keydown', function (e) {
    if (vm.range !== 'day') return;
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
    if (e.altKey || e.ctrlKey || e.metaKey) return;
    const t = e.target;
    // 点过日期框后焦点会留在输入框里；那不是文本编辑（只读日历框），方向键仍该翻页，
    // 否则用户点完日期再按 → 会毫无反应。真正的文本输入（项目搜索）继续放行给输入框。
    const inDayNav = t && t.closest && t.closest('.tk-daynav');
    if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable) && !inDayNav) return;
    if (pickerOpen()) return;
    e.preventDefault();
    if (inDayNav && t.blur) t.blur();
    vm.stepDay(e.key === 'ArrowLeft' ? -1 : 1);
  });
})();