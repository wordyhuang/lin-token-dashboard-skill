# -*- coding: utf-8 -*-
"""Codex CLI 采集器：~/.codex/sessions/**/rollout-*.jsonl

日志结构（Codex CLI 公开格式，按官方与社区实测）：
- 目录按 YYYY/MM/DD 分层：~/.codex/sessions/2026/12/02/rollout-<ts>-<uuid>.jsonl
- 每行一个 JSON 对象，type 字段区分事件类型：
    {"type":"session_meta","payload":{"id","timestamp","cwd","originator","cli_version"}}
    {"type":"turn_context","payload":{"model","effort","cwd",...}}
    {"type":"event_msg","payload":{"type":"token_count","info":{"total_token_usage":{...}}}}
    {"type":"response_item","payload":{"type":"function_call","name":...}}
- token 字段在 payload.info.total_token_usage，是**累计值**，不是单次增量：
    {"input_tokens","cached_input_tokens","output_tokens","reasoning_output_tokens","total_tokens"}
  因此本采集器必须做差分（本次累计 - 上次累计）才能得到请求级增量。这是最关键的一处。

兜底：部分版本的 token_count 直接带 payload.info.last_token_usage（单次增量），优先用它。
"""
import glob
import os

from .base import Collector, jline, norm_model, parse_ts

# 默认日志根目录，运行时可用 --projects 覆盖
CODEX_ROOT = os.path.join(os.path.expanduser('~'), '.codex', 'sessions')


class Codex(Collector):
    name = 'codex'
    label = 'Codex'
    root = None

    def detect(self):
        # 探测要快：只查目录是否存在且有子目录，不扫全量文件
        if not self.root or not os.path.isdir(self.root):
            return False
        return any(glob.glob(os.path.join(self.root, '*', ''))) or any(
            glob.glob(os.path.join(self.root, '*.jsonl')))

    def collect(self):
        recs, sessions = [], []
        pats = [os.path.join(self.root, '**', 'rollout-*.jsonl'),
                os.path.join(self.root, '*.jsonl')]
        files = sorted({f for p in pats for f in glob.glob(p, recursive=True)})
        for f in files:
            got = self._read(f)
            if got:
                recs.extend(got[0])
                sessions.append(got[1])
        return recs, sessions, {}

    def _read(self, path):
        meta, model, cwd = {}, None, None
        prev_total = {'it': 0, 'ot': 0, 'ch': 0}   # 从 0 起算，首次请求的累计值本身就是增量
        pending_usage = []      # 每条请求增量 (ts, it, ot, ch, tt)
        tools, events = {}, []

        for o in jline(path):
            t = o.get('type')
            p = o.get('payload') or {}
            if t == 'session_meta':
                meta = p
                cwd = p.get('cwd') or cwd
            elif t == 'turn_context':
                model = p.get('model') or model
                cwd = p.get('cwd') or cwd
            elif t == 'event_msg' and p.get('type') == 'token_count':
                info = p.get('info') or {}
                last = info.get('last_token_usage')
                tot = info.get('total_token_usage')
                ts = parse_ts(o.get('timestamp')) or parse_ts(p.get('timestamp'))
                if last:
                    pending_usage.append((ts, last))
                elif tot:
                    cur = {
                        'it': int(tot.get('input_tokens') or 0),
                        'ot': int(tot.get('output_tokens') or 0),
                        'ch': int(tot.get('cached_input_tokens') or 0),
                    }
                    if prev_total is not None:
                        d = {k: max(0, cur[k] - prev_total[k]) for k in cur}
                        pending_usage.append((ts, {
                            'input_tokens': d['it'], 'output_tokens': d['ot'],
                            'cached_input_tokens': d['ch'],
                        }))
                    prev_total = cur
            elif t == 'response_item':
                if p.get('type') == 'function_call' and p.get('name'):
                    tools[p['name']] = tools.get(p['name'], 0) + 1
                ts = parse_ts(o.get('timestamp'))
                if ts:
                    events.append(ts)

        sid = meta.get('id') or os.path.splitext(os.path.basename(path))[0]
        out = []
        for ts, u in pending_usage:
            if not ts:
                continue
            it = int(u.get('input_tokens') or 0)
            ot = int(u.get('output_tokens') or 0)
            ch = int(u.get('cached_input_tokens') or 0)
            tt = int(u.get('total_tokens') or (it + ot))
            if tt <= 0:
                continue
            # Codex 的 input_tokens 是总输入含缓存（与 WorkBuddy 同口径），ch 是其中命中部分
            out.append({
                'agent': self.name, 'model': norm_model(model or meta.get('model') or 'gpt-5'),
                'tt': tt, 'it': it, 'ot': ot, 'ch': ch, 'cw': 0,
                'th': int(u.get('reasoning_output_tokens') or 0),
                # Codex 订阅制无逐请求 credit，诚实留空
                'credit': None, 'ts': ts, 'sid': sid,
                'ws': os.path.basename((cwd or '').rstrip('/')) or 'Codex 默认',
                'dur': None, 'ok': True,
            })
        if not out:
            return None
        ev = sorted(set(events))
        busy = sum(ev[i + 1] - ev[i] for i in range(len(ev) - 1) if ev[i + 1] - ev[i] <= 300)
        sess = {
            'agent': self.name, 'id': str(sid)[-8:],
            'title': meta.get('originator') or 'Codex 会话',
            'ws': os.path.basename((cwd or '').rstrip('/')) or 'Codex 默认',
            'start': min(r['ts'] for r in out), 'busy': int(busy), 'tools': tools,
        }
        return out, sess
