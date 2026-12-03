# -*- coding: utf-8 -*-
"""WorkBuddy 采集器：~/.workbuddy/projects/**/*.jsonl

日志结构（实测）：
- <工作空间目录>/<会话>.jsonl          一个会话
- <工作空间目录>/<会话>/subagents/*.jsonl  子代理，归属父会话
- 每条记录的 providerData.rawUsage / usage 是请求级真实 usage
- rawUsage.credit 是平台逐请求回传的真实积分（与 App 账单同源），这是最准的成本口径
"""
import glob
import os
import re

from .base import Collector, jline, norm_model, parse_ts, skill_name

MODEL_MERGE = {'glm-5.2-x': 'glm-5.2'}

# 默认日志根目录，可在运行时被覆盖
WORKBUDDY_ROOT = os.path.join(os.path.expanduser('~'), '.workbuddy', 'projects')


def extract_usage(o):
    """取单条记录里的请求级 usage。缓存字段兜底顺序：
    DeepSeek 风格顶层 prompt_cache_hit_tokens → OpenAI 风格 prompt_tokens_details.cached_tokens"""
    pd = o.get('providerData')
    if not isinstance(pd, dict):
        return None
    ru = pd.get('rawUsage') or {}
    u = pd.get('usage') or {}
    tt = ru.get('total_tokens') or u.get('totalTokens')
    if not tt:
        return None
    ptd = ru.get('prompt_tokens_details') or {}
    ctd = ru.get('completion_tokens_details') or {}
    ch = ru.get('prompt_cache_hit_tokens')
    if ch is None:
        ch = ptd.get('cached_tokens') or 0
    cw = (ptd.get('cached_creation_tokens') or ptd.get('cache_write_tokens')
          or ru.get('prompt_cache_write_tokens') or ru.get('cache_creation_input_tokens') or 0)
    # 思考 token：顶层 completion_thinking_tokens 优先，其次 completion_tokens_details.reasoning_tokens
    th = ru.get('completion_thinking_tokens')
    if th is None:
        th = ctd.get('reasoning_tokens') or 0
    model = pd.get('model') or pd.get('requestModelId') or pd.get('requestModelName') or 'unknown'
    return {
        'tt': int(tt),
        'it': int(ru.get('prompt_tokens') or u.get('inputTokens') or 0),
        'ot': int(ru.get('completion_tokens') or u.get('outputTokens') or 0),
        'ch': int(ch or 0),
        'cw': int(cw or 0),
        'th': int(th or 0),
        'model': MODEL_MERGE.get(model, model),
        'credit': float(ru['credit']) if ru.get('credit') is not None else None,
    }


def req_meta(o):
    """从 _meta.baggage 里取用户请求级元数据。
    client_send_time 是用户发出请求的时刻，同一 conversationRequestId 的所有 step 共享它；
    max(timestamp) - client_send_time 才是这个请求的真实端到端耗时。
    stopReason（end_turn / cancelled / error）只在 acp-terminal-state 上出现。"""
    b = ((o.get('_meta') or {}).get('baggage')) or ''
    m = re.search(r'client_send_time=(\d+)', b)
    send = int(m.group(1)) if m else None
    # cid 在 providerData 和 baggage 里都可能出现；stopReason 记录只在 baggage 里，必须兜底
    pd = o.get('providerData')
    cid = pd.get('conversationRequestId') if isinstance(pd, dict) else None
    if not cid:
        cm = re.search(r'conversation_request_id=([0-9a-f-]+)', b)
        cid = cm.group(1) if cm else None
    stop = o.get('stopReason') if o.get('type') == 'acp-terminal-state' else None
    return cid, send, stop


def session_title(o):
    """用户消息里提标题（前 42 字）。三级策略：剥 system-reminder 包装 → 取 summary 属性 → 剥首层标签。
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


class WorkBuddy(Collector):
    name = 'workbuddy'
    label = 'WorkBuddy'
    root = None  # 运行时注入

    def capabilities(self):
        # WorkBuddy 是唯一有平台逐请求真实积分的源
        return {'token': True, 'credit': True, 'sessions': True}

    def detect(self):
        return bool(self.root) and os.path.isdir(self.root)

    def collect(self):
        recs, sess = [], {}
        ws_names, ws_idx, cwd_by_folder = {}, {}, {}
        # 上下文构成：context-usage 记录的 usageByCategory，用于回答"token 花在 system / 工具 /
        # MCP / skill 哪一块"。128 条样本，按类别累加成总 token。
        ctx = {}
        # Skill 调用事件：每次 Skill 工具调用的 skill 名、时间、会话、请求；
        # 前端按窗口与 Agent 过滤后统计次数。tk 为同请求整请求 token（仅参考，不可加）。
        skill_events = []
        # 用户请求级元数据：cid → {send, last_ts, stop}。一个用户请求会产生多条 LLM 调用，
        # 耗时按整个请求算（末条 timestamp - client_send_time），只挂在该请求最后一条记录上，
        # 避免多 step 重复计时把总耗时放大 N 倍。
        reqs_meta = {}

        for fp in glob.glob(os.path.join(self.root, '**', '*.jsonl'), recursive=True):
            rel = os.path.relpath(fp, self.root)
            parts = rel.split(os.sep)
            folder = parts[0]
            sid = os.path.splitext(parts[1])[0] if len(parts) == 2 else parts[1]
            if folder not in ws_idx:
                ws_names[folder] = folder
                ws_idx[folder] = len(ws_idx)

            title = title_ai = None
            sub_events = []
            with_sess = sess.setdefault(sid, {'ws': folder, 'r': [], 'ev': [], 'tk': {}})

            for o in jline(fp):
                if o.get('sessionId') and len(parts) == 2:
                    sid = o['sessionId']
                cwd = o.get('cwd')
                if cwd:
                    cc = cwd_by_folder.setdefault(folder, {})
                    cc[cwd] = cc.get(cwd, 0) + 1
                if o.get('type') == 'ai-title' and o.get('aiTitle'):
                    title_ai = str(o['aiTitle']).strip() or title_ai
                if title is None:
                    title = session_title(o) or title
                ts = parse_ts(o.get('timestamp'))
                if not ts:
                    continue
                sub_events.append(ts)
                cid, send, stop = req_meta(o)
                if o.get('type') == 'function_call' and o.get('name'):
                    with_sess['tk'][o['name']] = with_sess['tk'].get(o['name'], 0) + 1
                    if str(o['name']).lower() == 'skill':
                        nm = skill_name(o.get('arguments'))
                        if nm:
                            skill_events.append({'s': nm, 'ts': ts, 'sid': sid[:8],
                                                 'ws': folder, 'c': cid})

                if o.get('type') == 'context-usage':
                    for k, v in (o.get('usageByCategory') or {}).items():
                        if k == 'version' or not isinstance(v, (int, float)):
                            continue
                        ctx[k] = ctx.get(k, 0) + int(v)

                if cid and (send or stop):
                    m = reqs_meta.setdefault(cid, {'send': send, 'last': 0, 'stop': None})
                    if send:
                        m['send'] = send
                    if stop:
                        m['stop'] = stop
                    if ts > m['last']:
                        m['last'] = ts

                u = extract_usage(o)
                if u:
                    recs.append({
                        'agent': self.name, 'model': norm_model(u['model']), 'tt': u['tt'],
                        'it': u['it'], 'ot': u['ot'], 'ch': u['ch'], 'cw': u['cw'],
                        'th': u['th'], 'credit': u['credit'], 'ts': ts, 'sid': sid, 'ws': folder,
                        'cid': cid, 'dur': None, 'ok': True,
                    })
            d = sess.get(sid)
            if d is not None:
                if title and not d.get('t'):
                    d['t'] = title
                if title_ai and not d.get('tai'):
                    d['tai'] = title_ai
                d['ev'].extend(sub_events)

        # 回填请求级耗时与失败标记（单次遍历）
        bad_cids = {c for c, m in reqs_meta.items() if m.get('stop') in ('error', 'cancelled')}
        last_by_cid = {}
        for i, r in enumerate(recs):
            cid = r.get('cid')
            if not cid:
                continue
            if cid in bad_cids:
                r['ok'] = False
            last_by_cid[cid] = i  # 同请求内最后一条 LLM 调用
        for cid, i in last_by_cid.items():
            m = reqs_meta.get(cid) or {}
            if m.get('send') and m['last'] >= m['send']:
                recs[i]['dur'] = m['last'] - m['send']

        # Skill 事件挂上"同请求总 token"：同一 cid 的所有 LLM 调用求和。
        # 只用于展示该次调用所在请求的消耗，多 Skill 同请求会重复计，前端标注为参考值。
        cid_tt = {}
        for r in recs:
            c = r.get('cid')
            if c:
                cid_tt[c] = cid_tt.get(c, 0) + (r.get('tt') or 0)
        for e in skill_events:
            if e.get('c') in cid_tt:
                e['tk'] = cid_tt[e['c']]
        self.skills = skill_events

        for folder, cc in cwd_by_folder.items():
            if folder in ws_names and cc:
                ws_names[folder] = self._ws_display(folder, max(cc, key=cc.get))

        sessions = []
        for sid, d in sess.items():
            reqs = [r for r in recs if r['sid'] == sid]
            if not reqs:
                continue
            ev = sorted(set(d['ev']))
            busy = sum(ev[i + 1] - ev[i] for i in range(len(ev) - 1) if ev[i + 1] - ev[i] <= 300)
            sessions.append({
                'agent': self.name, 'id': sid[:8],
                'title': d.get('tai') or d.get('t') or '(无标题会话)',
                'ws': ws_names.get(d['ws'], d['ws']),
                'start': min(r['ts'] for r in reqs),
                'busy': int(busy), 'tools': d['tk'],
            })
        self.ctx = ctx  # 供聚合层读取上下文构成
        return recs, sessions, ws_names

    @staticmethod
    def _ws_display(folder, cwd):
        """工作空间目录名是路径 slug，优先用日志 cwd 的真实路径基名；
        临时实例空间显示为「临时空间 MM-DD HH:MM」，automation-* 显示为「自动化 MM-DD HH:MM」。"""
        base = os.path.basename((cwd or '').rstrip('/')) if cwd else ''
        if base:
            m = re.match(r'(automation-)?(\d{4})-(\d{2})-(\d{2})-(\d{2})-(\d{2})-(\d{2})$', base)
            if m:
                kind = '自动化 ' if m.group(1) else '临时空间 '
                return kind + '%s-%s %s:%s' % (m.group(3), m.group(4), m.group(5), m.group(6))
            return base
        for tag in ('-WorkBuddy-', '-workbuddy-'):
            i = folder.rfind(tag)
            if i >= 0 and folder[i + len(tag):]:
                return folder[i + len(tag):]
        return folder
