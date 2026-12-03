# -*- coding: utf-8 -*-
"""DSH（DeepSeek Harness）采集器：~/.dsh/sessions/**/session.v4.jsonl.zstd

日志结构（实测 v4）：
- <workspace-slug>/<session-id>/session.v4.jsonl.zstd   整个会话一个 zstd 压缩的 jsonl
- 首行 type=session，含 id / createdAt / cwd / agentPreset
- type=request/header 含 data.header.config.{provider,model,maxTokens,reasoningEffort}
- type=assistant/message 含 data.usage.{inputTokens,outputTokens,cacheReadTokens,cacheWriteTokens,totalTokens}
- type=step/start 与 step/end 各有 time（epoch 毫秒），两者之差 = 该步真实耗时
- type=tool/call 含 data.name / data.arguments

与 WorkBuddy 的口径差异（重要，两处必须归一化）：
1. DSH 没有 credit 字段。官方未公开积分换算规则，credit 一律 None，不用估算值冒充。
2. **inputTokens 语义不同**：DSH 的 inputTokens 是「未命中缓存」的输入，cacheReadTokens 单独列出（实测
   inputTokens=1312 + cacheReadTokens=15488 + outputTokens=460 = totalTokens=17260 可验）。
   而 WorkBuddy 的 prompt_tokens 是「总输入含缓存」。本采集器把 DSH 的 it 归一化成
   it = inputTokens + cacheReadTokens，与 WorkBuddy 同口径（统一为总输入），否则缓存命中率会算错。
"""
import glob
import json
import os

from .base import Collector, jzstd, norm_model, parse_ts, skill_name

# 默认日志根目录，运行时可用 --projects 覆盖
DSH_ROOT = os.path.join(os.path.expanduser('~'), '.dsh', 'sessions')


class DSH(Collector):
    name = 'dsh'
    label = 'DSH'
    root = None

    def detect(self):
        return bool(self.root) and os.path.isdir(self.root)

    def collect(self):
        recs, sessions = [], []
        self.skills = []
        # 按 workspace 目录 → session 目录 → session.v4.jsonl.zstd 的层级遍历
        for wsdir in sorted(glob.glob(os.path.join(self.root, '*', ''))):
            ws_name = self._ws_name(wsdir)
            for sdir in sorted(glob.glob(os.path.join(wsdir, 'session-*', ''))):
                f = os.path.join(sdir, 'session.v4.jsonl.zstd')
                if not os.path.exists(f):
                    continue
                got = self._read_session(f, ws_name)
                if got:
                    recs.extend(got[0])
                    sessions.append(got[1])
        return recs, sessions, {}

    def _read_session(self, path, ws_name):
        head, model, provider = {}, None, None
        # step 起始时间按 (turn,step) 记账，遇到 assistant/message 取对应 usage 时把耗时挂上
        step_start = {}
        pending = []          # 待挂耗时的 assistant 记录
        recs, tools, events = [], {}, []

        for o in jzstd(path):
            t = o.get('type')
            d = o.get('data') or {}
            ts = parse_ts(o.get('time'))

            if t == 'session':
                head = o
            elif t == 'request/header':
                cfg = ((d.get('header') or {}).get('config') or {})
                model = model or cfg.get('model')
                provider = provider or cfg.get('provider')
            elif t in ('step/start', 'step/end'):
                key = (d.get('turn'), d.get('step'))
                if ts:
                    if t == 'step/start':
                        step_start[key] = ts
                        events.append(ts)
                    else:
                        s0 = step_start.pop(key, None)
                        if s0 and ts >= s0:
                            # 这一步的耗时归属本条消息之后的 assistant/message
                            pending.append(ts - s0)
            elif t == 'assistant/message':
                u = d.get('usage') or {}
                if not u.get('totalTokens') and not u.get('inputTokens'):
                    continue
                it_raw = int(u.get('inputTokens') or 0)
                cr = int(u.get('cacheReadTokens') or 0)
                ot = int(u.get('outputTokens') or 0)
                # 归一化为「总输入含缓存」，与 WorkBuddy 的 prompt_tokens 同口径
                recs.append({
                    'agent': self.name, 'model': norm_model(model or 'deepseek-flash'),
                    'tt': int(u.get('totalTokens') or (it_raw + cr + ot)),
                    'it': it_raw + cr, 'ot': ot,
                    'ch': cr, 'cw': int(u.get('cacheWriteTokens') or 0),
                    'th': int(u.get('reasoningTokens') or u.get('thinkingTokens') or 0),
                    # DSH 无 credit 口径，诚实留空，不估算
                    'credit': None,
                    'ts': ts, 'sid': (head.get('id') or os.path.basename(os.path.dirname(path))),
                    'ws': ws_name,
                    'dur': pending.pop(0) if pending else None,
                    'ok': True,
                })
            elif t == 'tool/call':
                n = d.get('name')
                if n:
                    tools[n] = tools.get(n, 0) + 1
                    if str(n).lower() == 'skill':
                        nm = skill_name(d.get('arguments'))
                        if nm and ts:
                            self.skills.append({'s': nm, 'ts': ts,
                                'sid': str(head.get('id') or os.path.basename(os.path.dirname(path)))[-8:]})
            elif t in ('user/message', 'turn/start'):
                if ts:
                    events.append(ts)

        if not recs:
            return None
        # 会话标题：DSH 有 session/title 事件
        title = None
        for o in jzstd(path):
            if o.get('type') == 'session/title':
                title = (o.get('data') or {}).get('title') or title
                break

        ev = sorted(set(events))
        busy = sum(ev[i + 1] - ev[i] for i in range(len(ev) - 1) if ev[i + 1] - ev[i] <= 300)
        sess = {
            'agent': self.name, 'id': (head.get('id') or '')[-8:],
            'title': title or '(无标题会话)', 'ws': ws_name,
            'start': min(r['ts'] for r in recs if r['ts']),
            'busy': int(busy), 'tools': tools,
        }
        return recs, sess

    @staticmethod
    def _ws_name(wsdir):
        """目录名是路径编码：--F-~4F7F~7528~4E2D-~6587~6863-deepseek-harness-default-workspace--
        把 ~XXXX~ 这种 Unicode 转义还原成中文，取最后两段作为显示名。"""
        import re
        base = os.path.basename(wsdir.rstrip('/'))
        base = base.strip('-')
        base = re.sub(r'~([0-9A-Fa-f]{4})~', lambda m: chr(int(m.group(1), 16)), base)
        # 去掉盘符段（F-）与过长前缀，保留最后两段
        parts = [p for p in base.split('-') if p]
        if len(parts) >= 2:
            return '/'.join(parts[-2:])
        return base or 'DSH 默认空间'
