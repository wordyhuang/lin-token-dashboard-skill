# -*- coding: utf-8 -*-
"""聚合层：把多 agent 的请求记录汇总成看板需要的结构。

输出结构与旧版 scan.py 兼容（ws / models / sess / daily），并在其上新增：
- agents: 各 agent 的元信息与汇总（跨 agent 对比用）
- projects: 按「工作空间/仓库」维度聚合（跨 agent 打通，同名项目会合并）
- dims: 新增维度（耗时、失败率、思考 token、缓存写入成本等）
"""
import datetime


def _hkey(ts):
    """小时桶键，用于 0-24 时分布。"""
    return datetime.datetime.fromtimestamp(ts).hour if ts else 0


def build(raw_records, raw_sessions, agents_meta, membership=None):
    # ---- 维度索引：agent / model / workspace / project 全部压成整数索引，HTML 体积敏感 ----
    agents = []
    aidx = {}
    for a in agents_meta:
        if agents_meta[a]['status'] in ('ok', 'no_token'):
            aidx[a] = len(agents)
            agents.append(a)

    models, midx = [], {}
    projects, pidx = [], {}
    for r in raw_records:
        if r['model'] not in midx:
            midx[r['model']] = len(models)
            models.append(r['model'])
        p = r.get('ws') or '未知'
        if p not in pidx:
            pidx[p] = len(projects)
            projects.append(p)

    # ---- 会话打包 ----
    # id 截断长度必须统一：各采集器都把 session id 截成 8 位，这里也必须用 8，
    # 否则 meta 用 8 位键、records 用 10 位键，工具统计永远匹配不上（旧版 bug）。
    sess_by_id = {}
    for s in raw_sessions:
        sess_by_id[(s['agent'], str(s.get('id'))[:8])] = s

    sess_out = {}
    for r in raw_records:
        key = (r['agent'], str(r.get('sid'))[:8])
        d = sess_out.setdefault(key, {'a': aidx.get(r['agent'], 0), 'id': str(r.get('sid'))[:8],
                                      'r': [], 'ev': [], 'tk': {}, 't': None, 'p': pidx.get(r.get('ws') or '未知', 0)})
        d['r'].append(r)
        if r.get('ts'):
            d['ev'].append(r['ts'])
        if r.get('tool'):
            d['tk'][r['tool']] = d['tk'].get(r['tool'], 0) + 1

    for key, d in sess_out.items():
        meta = sess_by_id.get(key) or {}
        d['t'] = meta.get('title') or '(无标题会话)'
        for name, n in (meta.get('tools') or {}).items():
            d['tk'][name] = max(d['tk'].get(name, 0), n)
        d['busy'] = meta.get('busy') or 0

    sessions = []
    for key, d in sess_out.items():
        reqs = sorted(d['r'], key=lambda x: x.get('ts') or 0)
        if not reqs:
            continue
        packed = []
        for r in reqs:
            # 请求元组：分钟时间戳, 模型, 总token, 输入, 输出, 缓存命中, 缓存写, 积分, 耗时, 成功, 思考token, 桶内会话数
            # 末位 cc 只有聚合型来源（Trae）有；其他 agent 该桶为 0，前端按窗口累加得会话数。
            packed.append([
                int((r.get('ts') or 0) // 60),
                midx.get(r['model'], 0),
                r.get('tt') or 0, r.get('it') or 0, r.get('ot') or 0,
                r.get('ch') or 0, r.get('cw') or 0,
                r.get('credit'),
                round(r['dur'], 2) if r.get('dur') else None,
                1 if r.get('ok', True) else 0,
                r.get('th') or 0,
                r.get('cc') or 0,
            ])
        sessions.append({
            'a': d['a'],
            'id': d['id'] or '?',
            't': d['t'],
            'p': d['p'],
            'st': packed[0][0],
            'r': packed,
            'by': d.get('busy') or 0,
            'tk': d['tk'],
        })

    # 未产生请求但有会话的 agent（Trae）也要进 sessions，让看板能显示"存在但无用量"
    have = {(s['a'], s['id']) for s in sessions}
    for s in raw_sessions:
        a = aidx.get(s['agent'])
        if a is None:
            continue
        if (a, str(s.get('id'))[:8]) in have:
            continue
        sessions.append({
            'a': a, 'id': str(s.get('id'))[:10] or '?',
            't': s.get('title') or '(无 token 数据)',
            'p': pidx.get(s.get('ws') or '未知', 0),
            'st': None, 'r': [], 'by': 0, 'tk': {},
        })

    sessions.sort(key=lambda s: (s['st'] is None, s['st'] or 0))

    # ---- 日聚合（环比与热力图用，从请求现算）----
    daily = {}
    for s in sessions:
        days = set()
        for rec in s['r']:
            dt = datetime.datetime.fromtimestamp(rec[0] * 60)
            dk = dt.strftime('%Y-%m-%d')
            da = daily.setdefault(dk, {
                'm': int(dt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()) * 1000,
                'ocred': 0.0, 'tot': 0, 'turns': 0, 'nsess': 0,
                'in': 0, 'out': 0, 'cache': 0,
            })
            da['tot'] += rec[2]
            da['turns'] += 1
            da['in'] += rec[3]
            da['out'] += rec[4]
            da['cache'] += rec[5]
            if rec[7] is not None:
                da['ocred'] += rec[7]
            days.add(dk)
        for dk in days:
            daily[dk]['nsess'] += 1

    # ---- 跨 agent 汇总 ----
    agent_agg = []
    for i, a in enumerate(agents):
        rs = [r for r in raw_records if aidx.get(r['agent']) == i]
        m = agents_meta[a]
        tt = sum(r.get('tt') or 0 for r in rs)
        it = sum(r.get('it') or 0 for r in rs)
        ot = sum(r.get('ot') or 0 for r in rs)
        ch = sum(r.get('ch') or 0 for r in rs)
        cw = sum(r.get('cw') or 0 for r in rs)
        cr = [r['credit'] for r in rs if r.get('credit') is not None]
        dur = [r['dur'] for r in rs if r.get('dur')]
        agent_agg.append({
            'k': a, 'l': m['label'], 'status': m['status'],
            'sidIsSession': m.get('sidIsSession', True),
            'tt': tt, 'it': it, 'ot': ot, 'ch': ch, 'cw': cw, 'n': len(rs),
            # 聚合型来源（如 Trae 走小时桶）sid 不是真实会话，必须用采集器提供的真实会话数
            'sess': (len({r.get('sid') for r in rs})
                     if rs and m.get('sidIsSession', True) else m['sessions']),
            'credit': round(sum(cr), 2) if cr else None,
            'dur': round(sum(dur), 1) if dur else None,
            'durN': len(dur),
        })

    # ---- 项目维度（跨 agent 打通）----
    proj_agg = []
    for i, p in enumerate(projects):
        rs = [r for r in raw_records if pidx.get(r.get('ws') or '未知') == i]
        proj_agg.append({
            'n': p, 'tt': sum(r.get('tt') or 0 for r in rs),
            'n_req': len(rs), 'agents': sorted({aidx[r['agent']] for r in rs if r['agent'] in aidx}),
        })

    return {
        'agents': agent_agg,
        'agentNames': [agents_meta[a]['label'] for a in agents],
        'models': models,
        'projects': proj_agg,
        'sess': sessions,
        'daily': sorted(daily.values(), key=lambda x: x['m']),
    }


def coverage_notes(agents_meta):
    """生成「哪些 agent 有数据、哪些没有、为什么」的说明，直接展示给用户。
    诚实是这类成本审计工具的第一要求。"""
    ok = [v['label'] for v in agents_meta.values() if v['status'] == 'ok']
    no_tok = [v['label'] for v in agents_meta.values() if v['status'] == 'no_token']
    absent = [v['label'] for v in agents_meta.values() if v['status'] == 'absent']
    notes = []
    if ok:
        notes.append('已采集 token：' + '、'.join(ok))
    if no_tok:
        notes.append('仅有会话、无本地 token（用量在厂商服务端）：' + '、'.join(no_tok))
    if absent:
        notes.append('本机未安装或未产生日志：' + '、'.join(absent))
    return notes
