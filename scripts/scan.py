# -*- coding: utf-8 -*-
"""会话日志扫描：把 WorkBuddy 的 jsonl 会话日志抽成请求级 usage 记录。

数据源：<projects>/**/*.jsonl
- 二级文件（<工作空间>/<会话>.jsonl）= 一个会话
- 三级及更深（<工作空间>/<会话>/subagents/agent-*.jsonl）= 子代理，归属父会话

产出结构（供 render 消费，字段名保持极简以压缩 HTML 体积）：
    ws     : [工作空间显示名]
    models : [模型名]
    sess   : [{w: ws索引, id, t: 标题, st: 起始分钟, r: [请求元组], by: 忙时秒数, tk: 工具统计}]
             请求元组 = (分钟时间戳, 模型索引, 总token, 输入, 输出, 缓存命中, 缓存写入, 官方积分)
    daily  : [{m: 当日零点毫秒, ocred, tot, turns, nsess}]
"""
import datetime
import glob
import json
import os
import re

MODEL_MERGE = {'glm-5.2-x': 'glm-5.2'}


def norm_model(name):
    """模型名归一化：同一模型在日志里有多种写法（glm-5-3-flash / glm-5.3-flash）。
    把「数字-数字」之间的连字符改成点，与官方价目/倍率表的命名对齐，只改这一种模式，不误伤其他分隔符。"""
    return re.sub(r'(\d)-(\d)', r'\1.\2', name.lower())


def parse_ts(v):
    """时间戳归一化为 epoch 秒。兼容毫秒/秒数值与多种 ISO 字符串。"""
    if isinstance(v, (int, float)):
        if v > 1e12:
            return v / 1000.0
        if v > 1e9:
            return float(v)
    if isinstance(v, str):
        s = v.strip()
        for fmt in ('%Y-%m-%dT%H:%M:%S.%fZ', '%Y-%m-%dT%H:%M:%SZ',
                    '%Y-%m-%d %H:%M:%S', '%Y-%m-%dT%H:%M:%S.%f'):
            try:
                import calendar
                return calendar.timegm(datetime.datetime.strptime(s, fmt).timetuple())
            except Exception:
                pass
        try:
            return float(s) / 1000.0
        except Exception:
            return None
    return None


def extract_usage(o):
    """从单条日志记录里取请求级真实 usage。无 usage 返回 None。

    缓存字段兜底顺序：DeepSeek 风格顶层 prompt_cache_hit_tokens
                  → OpenAI 风格 prompt_tokens_details.cached_tokens（Claude/Qwen/GLM）
    """
    pd = o.get('providerData')
    if not isinstance(pd, dict):
        return None
    ru = pd.get('rawUsage') or {}
    u = pd.get('usage') or {}
    tt = ru.get('total_tokens') or u.get('totalTokens')
    if not tt:
        return None
    model = pd.get('model') or pd.get('requestModelId') or pd.get('requestModelName') or 'unknown'
    ptd = ru.get('prompt_tokens_details') or {}
    ch = ru.get('prompt_cache_hit_tokens')
    if ch is None:
        ch = ptd.get('cached_tokens') or 0
    cw = ptd.get('cached_creation_tokens') or ptd.get('cache_write_tokens') or 0
    return {
        'tt': int(tt),
        'it': int(ru.get('prompt_tokens') or u.get('inputTokens') or 0),
        'ot': int(ru.get('completion_tokens') or u.get('outputTokens') or 0),
        'ch': int(ch or 0),
        'cw': int(cw or 0),
        'model': model,
        'credit': float(ru['credit']) if ru.get('credit') is not None else None,
    }


def session_title(o):
    """从用户消息提取标题候选（前 42 字）。三级策略：
    ① 剥掉 <system-reminder> 包装块后取内文；
    ② 标签包装消息（如 teammate-message）取 summary 属性；
    ③ 剥首层标签取内文。
    旧版"遇 < 开头即放弃"会掉大量标题，已废弃。"""
    if o.get('role') != 'user':
        return None
    c = o.get('content')
    texts = []
    if isinstance(c, str):
        texts = [c]
    elif isinstance(c, list):
        for seg in c:
            if isinstance(seg, dict) and seg.get('type') in ('input_text', 'text'):
                texts.append(seg.get('text') or '')
    for t in texts:
        if not t.strip():
            continue
        t = re.sub(r'<system-reminder[\s\S]*?</system-reminder>', '', t).strip()
        if not t:
            continue
        if t.startswith('<'):
            m = re.match(r'<(\w+)([^>]*)>', t)
            if not m:
                continue
            sm = re.search(r'summary="([^"]+)"', m.group(2))
            if sm:
                return sm.group(1).strip()[:42]
            inner = re.sub(r'^<[^>]*>', '', t).strip()
            if inner and not inner.startswith('<'):
                inner = ' '.join(inner.split())
                if inner:
                    return inner[:42]
            continue
        t = ' '.join(t.split())
        if t:
            return t[:42]
    return None


def short_ws(name):
    """工作空间目录名是路径 slug（c-Users-foo-WorkBuddy-2026-08-01-10-00-00），
    取 -WorkBuddy- 之后的部分；非 WorkBuddy 目录原样返回。"""
    for tag in ('-WorkBuddy-', '-workbuddy-'):
        i = name.rfind(tag)
        if i >= 0 and name[i + len(tag):]:
            return name[i + len(tag):]
    return name


def ws_display(folder, cwd):
    """优先用日志 cwd 的真实路径基名；临时实例空间显示为「临时空间 MM-DD HH:MM」，
    automation-* 显示为「自动化 MM-DD HH:MM」。"""
    base = os.path.basename((cwd or '').rstrip('/')) if cwd else ''
    if base:
        m = re.match(r'(automation-)?(\d{4})-(\d{2})-(\d{2})-(\d{2})-(\d{2})-(\d{2})$', base)
        if m:
            kind = '自动化 ' if m.group(1) else '临时空间 '
            return kind + '%s-%s %s:%s' % (m.group(3), m.group(4), m.group(5), m.group(6))
        return base
    return short_ws(folder)


def scan(projects_dir):
    """扫描整个 projects 目录，返回渲染所需的数据包。"""
    if not os.path.isdir(projects_dir):
        raise SystemExit(
            '会话日志目录不存在：%s\n本机可能未使用过 WorkBuddy，或用 --projects 指定其他目录。' % projects_dir)

    ws_names, ws_idx, cwd_by_folder = {}, {}, {}
    models, model_idx = [], {}
    sessions = {}

    for fp in glob.glob(os.path.join(projects_dir, '**', '*.jsonl'), recursive=True):
        rel = os.path.relpath(fp, projects_dir)
        parts = rel.split(os.sep)
        folder = parts[0]
        sid = os.path.splitext(parts[1])[0] if len(parts) == 2 else parts[1]
        if folder not in ws_idx:
            ws_names[folder] = short_ws(folder)
            ws_idx[folder] = len(ws_idx)

        recs, evs, tks = [], [], {}
        title = title_ai = None
        with open(fp, encoding='utf-8', errors='ignore') as fh:
            for line in fh:
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                if not isinstance(o, dict):
                    continue
                if o.get('sessionId') and len(parts) == 2:
                    sid = o['sessionId']  # 子代理文件保持归属父会话
                cwd = o.get('cwd')
                if cwd:
                    cc = cwd_by_folder.setdefault(folder, {})
                    cc[cwd] = cc.get(cwd, 0) + 1
                if o.get('type') == 'ai-title' and o.get('aiTitle'):
                    title_ai = str(o['aiTitle']).strip() or title_ai
                if title is None:
                    t = session_title(o)
                    if t:
                        title = t
                ts = parse_ts(o.get('timestamp'))
                if not ts:
                    continue
                evs.append(ts)
                if o.get('type') == 'function_call' and o.get('name'):
                    tks[o['name']] = tks.get(o['name'], 0) + 1
                r = extract_usage(o)
                if not r:
                    continue
                r['model'] = MODEL_MERGE.get(r['model'], r['model'])
                r['model'] = norm_model(r['model'])
                if r['model'] not in model_idx:
                    model_idx[r['model']] = len(models)
                    models.append(r['model'])
                recs.append((int(ts // 60), model_idx[r['model']], r['tt'], r['it'], r['ot'],
                             r['ch'], r['cw'], r.get('credit')))

        if not recs and not evs:
            continue
        recs.sort(key=lambda x: x[0])
        d = sessions.setdefault(sid, {'w': ws_idx[folder], 'id': sid, 't': None, 'tai': None,
                                      'r': [], 'ev': [], 'tk': {}})
        if title and not d['t']:
            d['t'] = title
        if title_ai and not d['tai']:
            d['tai'] = title_ai
        d['r'].extend(recs)
        d['ev'].extend(evs)
        for k, v in tks.items():
            d['tk'][k] = d['tk'].get(k, 0) + v

    # 用 cwd 还原工作空间真实显示名（覆盖扫描阶段的 slug 短名）
    for folder, cc in cwd_by_folder.items():
        if folder in ws_names and cc:
            ws_names[folder] = ws_display(folder, max(cc, key=cc.get))

    sess_list = []
    for sid, d in sessions.items():
        if not d['r']:
            continue
        # AI 耗时：会话内事件时间戳（秒）排序，相邻间隔 ≤5 分钟视为连续工作累计，超 5 分钟视为空闲不计
        ev = sorted(set(d['ev']))
        busy_s = sum(ev[i + 1] - ev[i] for i in range(len(ev) - 1) if ev[i + 1] - ev[i] <= 300)
        sess_list.append({
            'w': d['w'], 'id': sid[:8], 't': d.get('tai') or d.get('t') or '(无标题会话)',
            'st': d['r'][0][0], 'r': d['r'], 'by': int(busy_s), 'tk': d['tk'],
        })
    sess_list.sort(key=lambda s: s['st'])

    # 日/月聚合：环比趋势与套餐判定用，从请求现算，无需历史快照
    daily_agg = {}
    for d in sessions.values():
        days_seen = set()
        for rec in d['r']:
            dt = datetime.datetime.fromtimestamp(rec[0] * 60)
            dk = dt.strftime('%Y-%m-%d')
            da = daily_agg.setdefault(dk, {
                'm': int(dt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()) * 1000,
                'ocred': 0.0, 'tot': 0, 'turns': 0, 'nsess': 0})
            da['tot'] += rec[2]
            da['turns'] += 1
            if rec[7] is not None:
                da['ocred'] += rec[7]
            days_seen.add(dk)
        for dk in days_seen:
            daily_agg[dk]['nsess'] += 1

    return {
        'ws': list(ws_names.values()),
        'models': models,
        'sess': sess_list,
        'daily': sorted(daily_agg.values(), key=lambda x: x['m']),
    }
