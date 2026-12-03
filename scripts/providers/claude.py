# -*- coding: utf-8 -*-
"""Claude Code 采集器：~/.claude/projects/**/*.jsonl

日志结构（Claude Code 公开格式）：
- 目录按项目路径编码：~/.claude/projects/-Users-xxx-project/<session-uuid>.jsonl
- 每行一个 JSON 对象，关键字段：
    {"type":"assistant","timestamp":"2026-12-02T15:00:00.000Z","sessionId":"...",
     "message":{"model":"claude-sonnet-4","usage":{
        "input_tokens":123,"output_tokens":456,
        "cache_creation_input_tokens":789,"cache_read_input_tokens":321}}}
    {"type":"user","timestamp":...,"cwd":"/path","message":{"content":...}}
- 关键口径：Claude 的 input_tokens **不含缓存部分**，缓存读写是两个独立字段。
  因此 it 归一化为 input_tokens + cache_creation + cache_read（总输入含缓存），
  与 WorkBuddy 的 prompt_tokens 对齐。
- type=summary 的记录带会话摘要（summary 字段），可作会话标题。
"""
import glob
import os

from .base import Collector, jline, norm_model, parse_ts, skill_name

# 默认日志根目录，运行时可用 --projects 覆盖
CLAUDE_ROOT = os.path.join(os.path.expanduser('~'), '.claude', 'projects')


class ClaudeCode(Collector):
    name = 'claude'
    label = 'Claude Code'
    root = None

    def detect(self):
        if not self.root or not os.path.isdir(self.root):
            return False
        # 只查一级子目录里有没有 jsonl，不扫全量
        for proj in glob.glob(os.path.join(self.root, '*', '')):
            if glob.glob(os.path.join(proj, '*.jsonl')):
                return True
        return False

    def collect(self):
        recs, sessions = [], []
        self.skills = []
        for proj in sorted(glob.glob(os.path.join(self.root, '*', ''))):
            for f in sorted(glob.glob(os.path.join(proj, '*.jsonl'))):
                got = self._read(f, proj)
                if got:
                    recs.extend(got[0])
                    sessions.append(got[1])
        return recs, sessions, {}

    def _read(self, path, projdir):
        out, cwd, sid, summary = [], None, None, None
        tools, events = {}, []
        for o in jline(path):
            t = o.get('type')
            ts = parse_ts(o.get('timestamp'))
            if ts:
                events.append(ts)
            sid = o.get('sessionId') or sid
            cwd = o.get('cwd') or cwd
            if t == 'summary':
                summary = o.get('summary') or summary
                continue
            if t == 'assistant':
                m = o.get('message') or {}
                u = m.get('usage') or {}
                it_raw = int(u.get('input_tokens') or 0)
                ot = int(u.get('output_tokens') or 0)
                cc = int(u.get('cache_creation_input_tokens') or 0)
                cr = int(u.get('cache_read_input_tokens') or 0)
                if not (it_raw or ot or cc or cr):
                    continue
                # 内容里带 tool_use 也算工具调用
                for seg in (m.get('content') or []):
                    if isinstance(seg, dict) and seg.get('type') == 'tool_use' and seg.get('name'):
                        tools[seg['name']] = tools.get(seg['name'], 0) + 1
                        if str(seg['name']).lower() == 'skill':
                            nm = skill_name(seg.get('input'))
                            if nm and ts:
                                self.skills.append({'s': nm, 'ts': ts,
                                    'sid': str(sid or os.path.splitext(os.path.basename(path))[0])[-8:]})
                out.append({
                    'agent': self.name, 'model': norm_model(m.get('model') or 'claude-sonnet-4'),
                    'tt': it_raw + cc + cr + ot,
                    'it': it_raw + cc + cr,   # 归一化为总输入含缓存
                    'ot': ot, 'ch': cr, 'cw': cc,
                    'th': int(u.get('reasoning_tokens') or 0),
                    # Claude Code 订阅制无逐请求 credit，诚实留空
                    'credit': None, 'ts': ts,
                    'sid': sid or os.path.splitext(os.path.basename(path))[0],
                    'ws': self._ws_name(cwd, projdir),
                    'dur': None, 'ok': True,
                })
        if not out:
            return None
        ev = sorted(set(events))
        busy = sum(ev[i + 1] - ev[i] for i in range(len(ev) - 1) if ev[i + 1] - ev[i] <= 300)
        sess = {
            'agent': self.name, 'id': str(sid or '')[-8:] or os.path.splitext(os.path.basename(path))[0][-8:],
            'title': summary or 'Claude Code 会话',
            'ws': self._ws_name(cwd, projdir),
            'start': min(r['ts'] for r in out if r['ts']),
            'busy': int(busy), 'tools': tools,
        }
        return out, sess

    @staticmethod
    def _ws_name(cwd, projdir):
        """优先用日志 cwd 的真实基名；否则解目录编码：-Users-foo-bar → bar"""
        if cwd:
            b = os.path.basename(cwd.rstrip('/'))
            if b:
                return b
        return os.path.basename(projdir.rstrip('/')).replace('-', '/').split('/')[-1] or 'Claude 默认'
