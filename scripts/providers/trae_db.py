# -*- coding: utf-8 -*-
"""Trae 请求级采集器：直接读 Trae 自己的 SQLCipher 加密数据库。

数据源：
    %APPDATA%/<Trae CN|TRAE SOLO CN>/ModularData/ai-agent/database.db
    （chat_turn 表的 context.token_usage JSON）

为什么不用 Python 直读：库是 SQLCipher 4（AES-256-CBC + HMAC-SHA512），
Python 标准库没有 AES。通过 trae_db_reader.js 复用本机 TokenTracker 已装的
只读快照读取器（wa-sqlite + 逐页解密），明文不落盘、不碰登录态、不外发。

实测口径（6946 turn，2026-12 复核）：
    total_tokens = prompt_tokens + completion_tokens  （6946/6946 成立）
    prompt_tokens 已含 cache_read_input_tokens
    completion_tokens 已含 reasoning_tokens
    与 WorkBuddy 的 it/ot 口径一致：it = prompt, ot = completion,
    ch / th 是各自的子集，cw 单独计。绝不把子集再加一遍。

会话：session_id 是 Trae 真实会话 ID，各 turn 共享；sidIsSession 保持默认 True，
聚合层按 sid 去重即真实会话数（实测 620），不再用 conversation_count 估算。

降级链：本采集器 detect()/collect() 失败时，__init__.py 自动退回
tokentracker_queue（30 分钟聚合），再退回 trae.py（仅会话）。
"""
import json
import os
import subprocess
import sys

from .base import Collector, norm_model

READER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'trae_db_reader.js')


class TraeDB(Collector):
    name = 'trae'
    label = 'Trae'
    reader = READER
    sid_is_session = True  # session_id 是真实会话，与聚合层默认一致

    def _node(self):
        """优先用 PATH 里的 node；没有就找 WorkBuddy 自带的。"""
        import shutil
        p = shutil.which('node')
        if p:
            return p
        base = os.path.join(os.path.expanduser('~'), '.workbuddy', 'binaries', 'node', 'versions')
        if os.path.isdir(base):
            for v in sorted(os.listdir(base), reverse=True):
                exe = os.path.join(base, v, 'node.exe')
                if os.path.isfile(exe):
                    return exe
        return None

    def detect(self):
        if not os.path.isfile(self.reader):
            return False
        return bool(self._node())

    def collect(self):
        node = self._node()
        if not node:
            return [], [], {}
        # TokenTracker 的快照读取要求 Trae 在读取期间不写库；它内部重试 3 次，
        # 但 Trae 连续输出时会全部撞上。重试整个进程 3 次，拿到完整数据即止。
        # 桥接器在任一库失败时返回 rc=3（严格模式），绝不让残缺数据冒充全量。
        rows = None
        last_err = ''
        for attempt in range(3):
            try:
                cp = subprocess.run(
                    [node, self.reader], capture_output=True, text=True,
                    encoding='utf-8', errors='replace', timeout=300,
                )
            except Exception as e:
                last_err = str(e)
                continue
            if cp.returncode != 0 or not cp.stdout.strip():
                last_err = (cp.stderr or '').strip()[:300]
                continue
            try:
                got = json.loads(cp.stdout)
            except Exception as e:
                last_err = str(e)
                continue
            if got and len({r.get('session_id') for r in got} | {r.get('turn_id') for r in got}) < 50:
                last_err = '返回记录过少（%d），疑似快照被截断' % len(got)
                continue
            rows = got
            if cp.stderr and '跳过' in cp.stderr:
                print('[trae_db] 部分库读取跳过（第 %d 次）：%s' % (
                    attempt + 1, cp.stderr.strip().splitlines()[0][:200]), file=sys.stderr)
            break
        if rows is None:
            print('[trae_db] 读取失败（重试 3 次）：%s' % last_err, file=sys.stderr)
            return [], [], {}

        recs, sessions = [], {}
        for r in rows:
            u = r.get('u') or {}
            pr = int(u.get('prompt_tokens') or 0)
            co = int(u.get('completion_tokens') or 0)
            tt = int(u.get('total_tokens') or (pr + co))
            if tt <= 0:
                continue
            ch = int(u.get('cache_read_input_tokens') or 0)
            th = int(u.get('reasoning_tokens') or 0)
            cw = int(u.get('cache_creation_input_tokens') or 0)
            # 实测 total = prompt + completion，缓存/思考都是各自子集。
            # 只在数值确实超出时才按差量补，避免重复累加（与 queue 口径不同）。
            it = pr
            ot = co
            if it + ot != tt:
                # 极少数 turn 的 total 含未归入 prompt/completion 的部分，
                # 补到 ot 保持 it+ot=tt 的恒等式，不猜输入。
                ot = max(ot, tt - it)
            sid = str(r.get('session_id') or 'unknown')
            ts = r.get('ts')
            recs.append({
                'agent': self.name, 'model': norm_model(r.get('model') or 'unknown'),
                'tt': tt, 'it': it, 'ot': ot, 'ch': min(ch, it), 'cw': cw,
                'th': min(th, ot), 'credit': None,
                'ts': float(ts) if ts else None,
                'sid': sid, 'ws': 'Trae',
                'dur': None, 'ok': True,
            })
            d = sessions.setdefault(sid, {
                'agent': self.name, 'id': sid,
                'title': 'Trae 会话 · %s' % sid[-8:],
                'ws': 'Trae', 'start': None, 'busy': 0, 'tools': {},
                'models': [],
            })
            if ts:
                t = float(ts)
                d['start'] = t if d['start'] is None else min(d['start'], t)

        if not recs:
            return [], [], {}
        return recs, list(sessions.values()), {}
