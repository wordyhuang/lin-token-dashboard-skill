# -*- coding: utf-8 -*-
"""计费口径：官方积分倍率、积分→人民币锚点、同用量 API 直购价，以及本机逐模型计费回归。

三条独立链路，全部"实时抓取 → 本地缓存 → 内置表"三级回退，离线也能用：
1. multipliers() 官方文档《选择模型》页 → 模型积分倍率
2. membership()  官方营销站套餐页 → 1 积分的元单价
3. prices()      内置国产牌价 + LiteLLM 社区价目表 → 同用量 API 直购价
"""
import datetime
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
UA = {'User-Agent': 'Mozilla/5.0'}
OFFLINE = False  # True 时跳过全部联网抓取，只读缓存/内置表


def norm_model(name):
    """模型名归一化：日志里同一模型有多种写法，价格/倍率表用点号版本号，日志里常出现连字符版本。
    glm-5-3-flash → glm-5.3-flash；deepseek-v4-1-flash → deepseek-v4.1-flash。
    只把「数字-数字」中间那个连字符改点，不动其它分隔符（避免误伤 deepseek-v4-flash 这类）。"""
    return re.sub(r'(\d)-(\d)', r'\1.\2', name.lower())


def _get(url, timeout):
    """统一联网出口；OFFLINE 模式直接返回 None，让调用方走缓存/内置表回退。"""
    if OFFLINE:
        return None
    from urllib.request import urlopen, Request
    return urlopen(Request(url, headers=UA), timeout=timeout).read().decode('utf-8', 'ignore')

# ---- 官方模型积分倍率（内置兜底表）----
MULT_FALLBACK = {
    'glm-5.3': 0.79, 'glm-5.3-flash': 0.06, 'glm-5.2': 0.79, 'glm-5.1': 0.79,
    'glm-5v-turbo': 0.95, 'kimi-k3': 1.62, 'kimi-k2.8': 0.77, 'kimi-k2.7': 0.57,
    'kimi-k2.6': 0.52, 'minimax-m3': 0.25, 'hy4': 0.29, 'hy3': 0.0,
    'deepseek-v4.1-flash': 0.03, 'deepseek-v4-flash': 0.06, 'deepseek-v4-pro': 0.16,
}


def multipliers():
    """抓官方文档《选择模型》页，返回 {模型: 倍率} 与来源字符串。

    两步：文档 HTML 里提取内容 JS 文件名（哈希随构建变化）→ 从内容 JS 的表格解析模型→倍率。
    官方文档常滞后于 App 内模型列表，用内置表补齐缺失项（官方值优先）。
    """
    cache = os.path.join(HERE, 'multipliers.json')
    src = '内置表（未联网）'
    try:
        base = 'https://www.workbuddy.cn'
        page = _get(base + '/docs/workbuddymini/features/Select-Model', 8)
        if page:
            m = re.search(r'(workbuddymini_features_Select-Model\.md\.[A-Za-z0-9_-]+)((?:\.lean)?\.js)', page)
            if m:
                stem, suffix = m.group(1), m.group(2)
                mult = {}
                # lean.js 是精简版（不含表格正文），优先抓去掉 .lean 的完整内容文件
                for path in (stem + suffix.replace('.lean', ''), stem + suffix):
                    cj = None
                    try:
                        cj = _get(base + '/docs/static/' + path, 8)
                    except Exception:
                        continue
                    if not cj:
                        continue
                    pairs = re.findall(r'<strong>([^<]+)</strong></td><td>[^<]*</td><td>(x[0-9.]+|限时免费)', cj)
                    for name, v in pairs:
                        mult[name.lower()] = 0.0 if '免费' in v else float(v.lstrip('x'))
                    if len(mult) >= 3:
                        break
                if len(mult) >= 3:
                    for k, v in MULT_FALLBACK.items():
                        mult.setdefault(k, v)
                    mult['_fetched_at'] = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
                    _write_cache(cache, mult)
                    return mult, '官方文档实时抓取 ' + mult['_fetched_at']
    except Exception:
        pass
    cached = _read_cache(cache)
    if cached:
        return cached, '本地缓存 ' + str(cached.get('_fetched_at', '(时间未知)'))
    return dict(MULT_FALLBACK), src


# ---- 官方积分单价锚点（元/积分）----
MEMB_FALLBACK = {'hi': 0.05, 'mo': 0.035, 'yr': 0.028, 'src': '内置默认锚点',
                 'bases': {'standard': 2000, 'advanced': 4000, 'flagship': 20000}}


def membership():
    """抓官方营销站会员套餐，折算三档积分单价（元/积分）。

    链路：workbuddy.cn 首页 → 版本号/主 JS → 定价路由 chunk → 解析 plan 价格与基础积分。
    官网构建哈希每次发版都变，chunk 文件名也变（曾是 personal-plans-*.js，现为 index-*.js），
    因此不靠文件名硬匹配：先扫路由 chunk 列表按内容特征定位，命中后把 chunk 名写进缓存下次优先试。
    单价 = 月价 / 基础积分；连续包年按「省 20%」折年价再折月。
    """
    cache = os.path.join(HERE, 'membership.json')
    try:
        page = _get('https://workbuddy.cn/', 15)
        if not page:
            raise RuntimeError('offline')
        mver = re.search(r'web/workbuddy/([a-f0-9]{32,40})/assets/(index-[A-Za-z0-9_-]+\.js)', page)
        if not mver:
            raise RuntimeError('no bundle version')
        base = 'https://download.codebuddy.cn/web/workbuddy/%s/assets/' % mver.group(1)

        cached = _read_cache(cache) or {}
        # 上次命中的 chunk 优先，避免每次全量扫描
        order = []
        if cached.get('_chunk'):
            order.append(cached['_chunk'])
        idx_js = _get(base + mver.group(2), 15) or ''
        chunks = [c for c in re.findall(r'([A-Za-z0-9_-]+-[A-Za-z0-9_-]+\.js)', idx_js) if c not in order]
        order.extend(chunks)

        for chunk in order[:40]:
            js = _get(base + chunk, 15)
            if not js:
                continue
            plans = _parse_plans(js)
            if not plans:
                plans = _parse_plans_legacy(js)
            if not plans:
                continue
            out = _collapse_plans(plans)
            if out:
                out['_chunk'] = chunk
                _write_cache(cache, out)
                return out
    except Exception:
        pass
    cached = _read_cache(cache)
    if cached and cached.get('hi'):
        cached['src'] = '本地缓存（%s 抓取）' % str(cached.get('src', '?')).replace('官方定价页实时抓取 ', '')
        return cached
    return dict(MEMB_FALLBACK)


def _parse_plans(js):
    """新结构（2026-12 起）：pricing.plans 里每个档位是 title/price/priceUnit 平铺对象，
    积分额度在 features 的 creditsN 文案里。以"个人专业版"为主口径。

    返回统一结构 {pid: {base, hi, mo, yr}}，积分为该档每月基础积分。
    """
    pro = re.search(r'pro:\{title:"([^"]+)",price:"¥\s*(\d+)"', js)
    if not pro:
        return {}
    price = float(pro.group(2))
    # 该档月基础积分：文案形如「每月 2000 Credit 积分」/「每月2000积分」
    base_c = None
    pro_block = js[pro.end():pro.end() + 400]
    m = re.search(r'(\d+)\s*(?:Credit\s*)?积分', pro_block)
    if m:
        base_c = float(m.group(1))
    if not base_c:
        # 退到 features 里的 creditsN 键名（credits2000 → 2000 = 专业档）
        cands = [int(x) for x in re.findall(r'credits(\d{3,})[A-Za-z]*:"', js, re.I)]
        if not cands:
            return {}
        base_c = float(sorted(set(cands))[-1])
    # 年付折扣：yearlyDiscount:"省 20%" / 或 intl 文案 Save up to 20%
    ym = re.search(r'yearlyDiscount:"[^"]*?(\d+)%"', js)
    year_disc = 1 - (float(ym.group(1)) / 100 if ym else 0.2)

    return {'pro': {'base': base_c, 'price': price, 'mo_ratio': 1.0, 'yr_ratio': year_disc}}


def _parse_plans_legacy(js):
    """旧结构（2026-09 及更早）：personal-plans chunk 里的
    id:"standard|advanced|flagship", prices:{monthly:{price}, "monthly-auto":{price}, "yearly-auto":{price}}"""
    def num(s):
        m = re.search(r'([\d.]+)', s or '')
        return float(m.group(1)) if m else None

    plans = {}
    pat = r'id:"(standard|advanced|flagship)",title:"([^"]+)".*?prices:\{(.*?)\},highlights:\[(.*?)\]'
    for pid, title, prices_raw, hl_raw in re.findall(pat, js, re.S):
        hm = re.search(r'每月基础(\d+)积分', hl_raw)
        if not hm:
            continue
        mm = re.search(r'monthly:\{price:"([^"]+)"', prices_raw)
        if not mm:
            continue
        moa = re.search(r'"monthly-auto":\{price:"([^"]+)"', prices_raw)
        yra = re.search(r'"yearly-auto":\{price:"([^"]+)"', prices_raw)
        plans[pid] = {
            'base': float(hm.group(1)), 'price': num(mm.group(1)),
            'mo': num(moa.group(1)) if moa else None,
            'yr': num(yra.group(1)) if yra else None,
        }
    return plans


def _collapse_plans(plans):
    """折算三档积分单价（元/积分），多档取中位数。
    校验：月度 > 包月 > 包年 的递减关系不成立则视为脏数据丢弃。"""
    def med(vals):
        vs = sorted(v for v in vals if v)
        return vs[len(vs) // 2] if vs else None

    def per_month(p):
        """该档月付原价、连续包月价、连续包年折月价（元/月）"""
        hi = p.get('price')
        mo = p.get('mo')
        yr = p.get('yr')
        if 'mo_ratio' in p:
            mo = p['price'] * p['mo_ratio']
            yr = p['price'] * 12 * p['yr_ratio'] / 12
        return hi, mo, yr

    rows = [(*per_month(p), p['base']) for p in plans.values()]
    hi = med([r[0] / r[3] for r in rows if r[0]])
    mo = med([r[1] / r[3] for r in rows if r[1]])
    yr = med([r[2] / r[3] for r in rows if r[2]])
    if not (hi and mo and yr and 0.7 * hi <= mo <= hi and 0.7 * mo <= yr <= mo):
        return None
    return {
        'hi': round(hi, 4), 'mo': round(mo, 4), 'yr': round(yr, 4),
        'src': '官方定价页实时抓取 %s' % datetime.datetime.now().strftime('%Y-%m-%d %H:%M'),
        'bases': {pid: int(p['base']) for pid, p in plans.items()},
    }


# ---- 模型牌价（同用量 API 直购价）----
# 口径：元/百万 token [输入, 输出, 缓存命中]。国产模型用各厂商开放平台官方牌价（2026-09 核实）；
# 第三方自定义模型（GPT/Claude/Gemini/Grok 等）每次生成从 LiteLLM 价目表抓取，USD 按 USD_CNY 折算。
USD_CNY = 7.2
PRICE_DOM = {
    'deepseek-v4.1-flash': [2, 8, 0.04], 'deepseek-v4-flash': [2, 8, 0.04],
    'deepseek-v4-pro': [9, 27, 0.3], 'deepseek': [9, 27, 0.3],
    'glm-5.3-flash': [0.8, 2.8, 0.23], 'glm-5.3': [8, 28, 2], 'glm-5.2-x': [8, 28, 2],
    'glm-5.2': [8, 28, 2], 'glm-5.1': [8, 28, 2],
    'glm-5v-turbo': [7, 26, 1.8], 'glm-5-turbo': [7, 26, 1.8], 'glm': [6, 22, 1.5],
    'kimi-k3': [20, 100, 2], 'kimi-k2.8': [6.5, 27, 1.1], 'kimi-k2.7': [6.5, 27, 1.3],
    'kimi-k2.6': [6.5, 27, 1.1], 'kimi': [6.5, 27, 1.1], 'moonshot': [6.5, 27, 1.1],
    'hy4': [6, 18, 0.3], 'hy3': [1, 4, 0.25], 'hy': [1, 4, 0.25], 'hunyuan': [1, 4, 0.25],
    'minimax-m3': [2.1, 8.4, 0.42], 'minimax': [2.1, 8.4, 0.42], 'm3': [2.1, 8.4, 0.42],
    'qwen3.8-max': [12, 36, 1.2], 'qwen3.7': [2, 8, 0.2], 'qwen3.6-flash': [0.37, 2.94, 0.04],
    'qwen-max': [12, 36, 1.2], 'qwen-plus': [2, 8, 0.2], 'qwen-turbo': [0.3, 0.6, 0.03],
    'qwen': [2, 8, 0.2],
    'doubao-seed-2.1-pro': [6, 30, 0.3], 'doubao-seed-2.0-pro': [3.2, 16, 0.64],
    'doubao-seed-2.0-lite': [1.2, 3.6, 0.24], 'doubao-seed': [1.2, 3.6, 0.24],
    'doubao': [6, 30, 0.3],
    'ernie-5': [4, 18, 0.4], 'ernie': [4, 18, 0.4],
    'yi-lightning': [0.99, 0.99, 0.1], 'yi': [0.99, 0.99, 0.1],
    'claude-opus-5': [150, 750, 15], 'claude-opus-4-8': [110, 550, 11],
    'claude-opus-4': [36, 180, 3.6], 'claude-sonnet-4': [21.6, 108, 2.16],
    'claude-haiku-4': [7.2, 36, 0.72], 'claude': [36, 180, 3.6],
    'gpt-5.2-pro': [151, 1210, 15.1], 'gpt-5.2': [12.6, 100.8, 1.26],
    'gpt-5-mini': [1.8, 14.4, 0.18], 'gpt-5': [9, 72, 0.9],
    'gpt-4o': [18, 72, 1.8], 'gpt-4.1': [14.4, 57.6, 1.44], 'gpt': [9, 72, 0.9],
    'o3-pro': [144, 576, 14.4], 'o4-mini': [7.9, 31.7, 0.79],
    'o3': [14.4, 57.6, 1.44], 'o1': [108, 432, 10.8],
    'gemini-3-pro': [14.4, 86.4, 1.44], 'gemini-3-flash': [3.6, 21.6, 0.36],
    'gemini-2.5-pro': [9, 72, 0.9], 'gemini-2.5-flash': [1.08, 4.32, 0.11], 'gemini': [9, 72, 0.9],
    'grok-4': [21.6, 108, 2.16], 'grok': [21.6, 108, 2.16],
    'mistral-large': [3.6, 10.8, 0.36], 'mistral': [3.6, 10.8, 0.36],
    'llama-4': [1.94, 6.12, 0.19], 'llama': [1.94, 6.12, 0.19],
}
_DOM_KEYS = sorted(PRICE_DOM, key=len, reverse=True)
PRICE_INTL_FALLBACK = {'gpt': [9, 72, 0.9], 'claude': [36, 180, 3.6], 'gemini': [9, 72, 0.9],
                       'grok': [21.6, 108, 2.16], 'mistral': [3.6, 10.8, 0.36], 'llama': [1.94, 6.12, 0.19]}
LITELLM_URLS = (
    'https://cdn.jsdelivr.net/gh/BerriAI/litellm@main/model_prices_and_context_window.json',
    'https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json',
)


def prices(model_names):
    """逐模型解析同用量 API 直购价，返回 ({模型: [输入, 输出, 缓存]}, 来源字符串)。"""
    intl, psrc = _intl_prices(model_names)
    res, used_intl = {}, 0
    for mn in model_names:
        n = norm_model(mn)
        hit = next((k for k in _DOM_KEYS if n.startswith(k)), None)
        if hit:
            res[mn] = PRICE_DOM[hit]
            continue
        if mn in intl:
            res[mn] = intl[mn]
            used_intl += 1
            continue
        hit = next((k for k in sorted(PRICE_INTL_FALLBACK, key=len, reverse=True) if n.startswith(k)), None)
        res[mn] = PRICE_INTL_FALLBACK[hit] if hit else [2, 8, 0.4]
    if model_names and used_intl == 0:
        psrc = '国产官方牌价（LiteLLM 备用）'
    return res, psrc


def _intl_prices(model_names):
    """从 LiteLLM 社区价目表抓取内置国产表未覆盖的模型价（USD/token → 元/百万），成功写缓存。"""
    cache = os.path.join(HERE, 'prices.json')
    urlmap, src = {}, None
    for u in LITELLM_URLS:
        try:
            data = json.loads(_get(u, 20) or '{}')
            if isinstance(data, dict) and len(data) > 100:
                urlmap = data
                src = 'jsdelivr' if 'jsdelivr' in u else 'github'
                break
        except Exception:
            continue

    if urlmap:
        # 字段为 input_cost_per_token / output_cost_per_token（USD/token）；
        # 很多 key 带提供商前缀（gemini/gemini-3-pro、azure/command-r-plus），先归一化成基名
        base = {}
        for k, e in urlmap.items():
            if not isinstance(e, dict):
                continue
            if not isinstance(e.get('input_cost_per_token'), (int, float)):
                continue
            if not isinstance(e.get('output_cost_per_token'), (int, float)):
                continue
            bk = k.split('/')[-1].split('.')[-1].lower()
            base.setdefault(bk, e)
        bkeys = sorted(base, key=len, reverse=True)
        intl = {}
        for mn in model_names:
            n = norm_model(mn)
            hit = next((k for k in bkeys if n.startswith(k)), None)
            if not hit:
                continue
            e = base[hit]
            pc = e.get('cache_read_input_token_cost') or 0
            intl[mn] = [round(e['input_cost_per_token'] * 1e6 * USD_CNY, 2),
                        round(e['output_cost_per_token'] * 1e6 * USD_CNY, 2),
                        round(pc * 1e6 * USD_CNY, 2)]
        if not intl:
            return {}, 'LiteLLM 价目表已连通（本次模型均在国产官方表内）'
        intl['_fetched_at'] = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
        intl['_src'] = 'LiteLLM 价目表实时抓取（%s，USD 按 %.1f 折算）' % (src, USD_CNY)
        _write_cache(cache, intl)
        return {k: v for k, v in intl.items() if not k.startswith('_')}, intl['_src']

    cached = _read_cache(cache)
    if cached:
        return ({k: v for k, v in cached.items() if not k.startswith('_')},
                'LiteLLM 本地缓存 %s' % cached.get('_fetched_at', '?'))
    return {}, '内置表（未联网）'


# ---- 本机逐模型计费回归：credit = a×未命中输入 + b×输出 + g×命中缓存（每 1M token）----
# 归因说明：旧版"倍率 × 全局系数"单公式 R²≈0.47，受倍率表误差与促销时段污染；
# 逐模型直接回归同模型内无倍率假设误差，实测 R² 普遍 ≥0.99。
def fit_credit(records, models, mult):
    """records: [(model_idx, 输入, 输出, 缓存, credit)]。
    返回 (全局拟合(倍率折算口径, 供对照), {模型: {n, a, b, g, r2}})。"""
    mkeys = sorted((k for k in mult if not k.startswith('_')), key=len, reverse=True)
    by_model, pts_all = {}, []
    for mi, it, ot, ch, credit in records:
        if not credit or credit <= 0:
            continue
        x1, x2, x3 = max(0, it - ch) / 1e6, ot / 1e6, ch / 1e6
        mname = models[mi]
        by_model.setdefault(mname, []).append((x1, x2, x3, float(credit)))
        ml = mname.lower()
        mu = next((mult[k] for k in mkeys if ml.startswith(k)), None)
        if mu and mu > 0:
            pts_all.append((x1, x2, x3, float(credit) / mu))

    fit_models = {}
    for mn, pts in by_model.items():
        r = _solve3(pts)
        if r:
            a, b, g, r2 = r
            fit_models[mn] = {'n': len(pts), 'a': round(a, 1), 'b': round(b, 1),
                              'g': round(g, 2), 'r2': round(r2, 2)}
    glob = None
    if len(pts_all) >= 100:
        r = _solve3(pts_all)
        if r:
            a, b, g, r2 = r
            glob = {'n': len(pts_all), 'a': round(a, 1), 'b': round(b, 1),
                    'g': round(g, 2), 'r2': round(r2, 2)}
    return glob, fit_models


def _solve3(pts):
    """三元线性最小二乘（正规方程 + 高斯消元，纯标准库）。样本 <30 视为不足，返回 None。
    返回 (a, b, g, r2) 或 None。"""
    if len(pts) < 30:
        return None
    M = [[0.0] * 3 for _ in range(3)]
    v = [0.0] * 3
    for x1, x2, x3, y in pts:
        xs = (x1, x2, x3)
        for i in range(3):
            v[i] += xs[i] * y
            for j in range(3):
                M[i][j] += xs[i] * xs[j]
    for col in range(3):
        p = max(range(col, 3), key=lambda r: abs(M[r][col]))
        if abs(M[p][col]) < 1e-12:
            return None
        M[col], M[p] = M[p], M[col]
        v[col], v[p] = v[p], v[col]
        for r in range(col + 1, 3):
            f = M[r][col] / M[col][col]
            for k in range(col, 3):
                M[r][k] -= f * M[col][k]
            v[r] -= f * v[col]
    x = [0.0] * 3
    for r in (2, 1, 0):
        x[r] = (v[r] - sum(M[r][k] * x[k] for k in range(r + 1, 3))) / M[r][r]
    a, b, g = x
    if a <= 0 or b <= 0 or g < 0:
        return None
    mean = sum(p[3] for p in pts) / len(pts)
    ss_tot = sum((p[3] - mean) ** 2 for p in pts)
    if ss_tot <= 0:
        return None
    ss_res = sum((p[3] - (a * p[0] + b * p[1] + g * p[2])) ** 2 for p in pts)
    return a, b, g, 1 - ss_res / ss_tot


def _read_cache(path):
    try:
        return json.loads(open(path, encoding='utf-8').read())
    except Exception:
        return None


def _write_cache(path, data):
    try:
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write(json.dumps(data, ensure_ascii=False))
    except Exception:
        pass
