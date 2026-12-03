# -*- coding: utf-8 -*-
"""Qoder 适配器（阿里 AI IDE）。两个版本，账号与数据目录完全独立：

    qoder      国际版 qoder.com    ~/.qoder      %APPDATA%\\Qoder
    qoder-cn   国内版 qoder.com.cn  ~/.qoder-cn   %APPDATA%\\QoderCN

两种本地记录形状（两者都读，互补）：

1. IDE 的 SQLite：<IDE 数据目录>/SharedClientCache/cache/db/local.db
   表 chat_message，关键列：
     token_info  JSON { prompt_tokens, cached_tokens, completion_tokens, max_input_tokens }
     model_info  JSON { model_key }
     gmt_create  时间；session_id / request_id / role
   **prompt_tokens 已包含 cached_tokens**（与 WorkBuddy 同口径，不需再加）。
   model_key 多数是路由档（auto/ultimate/performance/efficient/lite），不是具体模型，
   按 qoder-<档位> 命名，避免与别家有价模型撞名。
   这条链路有真实 token，是本适配器的主要来源。

2. CLI / 桌面端的 JSONL 转录：<configDir>/projects/<cwd-slug>/<sessionId>.jsonl
   Claude Code 同构，message.usage 里 token 字段全为 0（按 credits 计费），
   只贡献会话数与时间线。若将来 Qoder 把 token 写进来，这里不用改就能算上。

口径：it = prompt_tokens（含缓存）；ch = cached_tokens；ot = completion_tokens。
无逐请求 credit（credits 是账户额度，不是成本），credit 一律 None，不估算。
"""
import glob
import json
import os
import shutil
import sqlite3
import tempfile
import urllib.parse

from .base import Collector, jline, parse_ts

# Qoder 的路由档不是模型，统一加前缀，避免与 Cursor 的 auto 之类撞名
ROUTING_TIERS = {'auto', 'ultimate', 'performance', 'efficient', 'lite'}
DEFAULT_MODEL = 'qoder-agent'

# token_info 里可能出现的字段别名（不同版本写法略有差异）
TOKEN_KEYS = {
    'prompt': ('prompt_tokens', 'promptTokens'),
    'cached': ('cached_tokens', 'cachedTokens', 'cache_read_input_tokens'),
    'completion': ('completion_tokens', 'completionTokens', 'output_tokens'),
    'max_input': ('max_input_tokens', 'maxInputTokens'),
}


def norm_qoder_model(key):
    """路由档加前缀；具体模型名原样保留（小写）。"""
    k = str(key or '').strip()
    if not k:
        return DEFAULT_MODEL
    low = k.lower()
    if low in ROUTING_TIERS:
        return 'qoder-%s' % low
    return low


def _pick(d, names):
    for n in names:
        v = d.get(n)
        if v is not None:
            return v
    return 0


def _jload(v):
    if not v:
        return {}
    if isinstance(v, dict):
        return v
    try:
        o = json.loads(str(v))
        return o if isinstance(o, dict) else {}
    except Exception:
        return {}


def _project_of(uri, name):
    """project_uri 可能是 file:// 或裸路径；'.' 是 Qoder 的「无项目」哨兵。"""
    u = str(uri or '').strip()
    if u:
        if u.startswith('file://'):
            try:
                u = urllib.parse.unquote(u[7:]).split('?')[0]
            except Exception:
                pass
        base = os.path.basename(u.rstrip('/\\').replace('/', os.sep))
        if base:
            return base
    n = str(name or '').strip()
    return n if n and n != '.' else '未知'


class _QoderBase(Collector):
    """两个版本共用逻辑，差异全在下面四个类属性里。"""
    name = 'qoder'
    label = 'Qoder'
    cli_dir_name = '.qoder'
    ide_dir_name = 'Qoder'
    root = None        # CLI/桌面端 projects 目录
    db_path = None     # IDE 的 local.db

    def detect(self):
        return (bool(self.db_path) and os.path.isfile(self.db_path)) or \
               (bool(self.root) and os.path.isdir(self.root))

    def collect(self):
        recs, sess_ids, db_sessions = [], {}, {}
        tools = {}

        # ---- IDE SQLite（真实 token）----
        if self.db_path and os.path.isfile(self.db_path):
            self._collect_db(recs, sess_ids, db_sessions)

        # ---- JSONL 转录（会话数与时间线；token 全 0 时只记会话）----
        if self.root and os.path.isdir(self.root):
            self._collect_jsonl(recs, sess_ids, tools)

        # ---- 会话清单 ----
        sessions = []
        for sid, meta in sess_ids.items():
            sessions.append({
                'agent': self.name,
                'id': str(sid)[-8:],
                'title': db_sessions.get(sid) or meta.get('project') or ('%s 会话' % self.label),
                'ws': meta.get('project') or '未知',
                'start': meta.get('start'),
                'busy': meta.get('busy') or 0,
                'tools': {},
            })
        return recs, sessions, {}

    # -- IDE 数据库 --
    def _collect_db(self, recs, sess_ids, db_sessions):
        """WAL 库：拷到临时目录再读，既拿到最新 WAL 内容，又不锁应用。"""
        tmpdir = None
        try:
            tmpdir = tempfile.mkdtemp(prefix='qoder-db-')
            target = os.path.join(tmpdir, 'local.db')
            shutil.copy2(self.db_path, target)
            for suf in ('-wal', '-shm'):
                src = self.db_path + suf
                if os.path.isfile(src):
                    shutil.copy2(src, target + suf)
            con = sqlite3.connect(target)
            con.row_factory = sqlite3.Row
            try:
                rows = self._query(con)
                if rows is None:
                    return
                # 会话元信息（老版本无 chat_session 表则降级）
                try:
                    for r in con.execute('SELECT session_id, project_uri, project_name, '
                                         'preferred_model_info FROM chat_session'):
                        db_sessions[str(r['session_id'])] = _project_of(
                            r['project_uri'], r['project_name'])
                except sqlite3.Error:
                    pass
                # 会话标题（列可能不存在）
                try:
                    for r in con.execute('SELECT session_id, title FROM chat_session '
                                         'WHERE title IS NOT NULL AND title != ""'):
                        t = str(r['title']).strip()
                        if t:
                            db_sessions[str(r['session_id'])] = t
                except sqlite3.Error:
                    pass
                self._rows_to_recs(rows, recs, sess_ids)
            finally:
                con.close()
        except Exception as e:
            self.note('读 IDE 数据库失败：%s' % e)
        finally:
            if tmpdir:
                shutil.rmtree(tmpdir, ignore_errors=True)

    def _query(self, con):
        cols = ('cm.id, cm.session_id, cm.request_id, cm.role, '
                'cm.token_info, cm.model_info, cm.gmt_create')
        with_session = ('SELECT %s, cs.project_uri, cs.project_name, cs.preferred_model_info '
                        'FROM chat_message cm LEFT JOIN chat_session cs '
                        'ON cs.session_id = cm.session_id '
                        "WHERE cm.role IN ('user','assistant')" % cols)
        plain = ("SELECT %s FROM chat_message cm WHERE cm.role IN ('user','assistant')" % cols)
        for sql in (with_session, plain):
            try:
                return con.execute(sql).fetchall()
            except sqlite3.OperationalError as e:
                msg = str(e).lower()
                if 'no such table' in msg and 'chat_message' in msg:
                    return None      # 没有这张表 = 该版本没写 IDE 用量
                continue                 # 缺 chat_session 就降级成 plain
        return None

    def _rows_to_recs(self, rows, recs, sess_ids):
        for r in rows:
            keys = r.keys()
            sid = str(r['session_id'] or 'unknown')
            ts = parse_ts(r['gmt_create'])
            project = _project_of(r['project_uri'] if 'project_uri' in keys else None,
                                  r['project_name'] if 'project_name' in keys else None)
            role = 'user' if (r['role'] == 'user') else 'assistant'

            sm = sess_ids.setdefault(sid, {'project': project, 'start': ts, 'busy': 0,
                                           'ev': []})
            if ts:
                sm['ev'].append(ts)
                if sm.get('start') is None or ts < sm['start']:
                    sm['start'] = ts

            if role != 'assistant':
                continue
            ti = _jload(r['token_info'])
            if not ti:
                continue
            prompt = int(_pick(ti, TOKEN_KEYS['prompt']) or 0)
            cached = int(_pick(ti, TOKEN_KEYS['cached']) or 0)
            completion = int(_pick(ti, TOKEN_KEYS['completion']) or 0)
            if prompt + completion == 0:
                continue
            cached = min(prompt, cached)   # cached 是 prompt 的子集

            mi = _jload(r['model_info'])
            pmi = _jload(r['preferred_model_info']) if 'preferred_model_info' in keys else {}
            key = (mi.get('model_key') or mi.get('modelKey')
                   or pmi.get('model_key') or pmi.get('modelKey'))

            recs.append({
                'agent': self.name,
                'model': norm_qoder_model(key),
                'tt': prompt + completion,
                'it': prompt,          # prompt_tokens 已含 cached
                'ot': completion,
                'ch': cached,
                'cw': 0,
                'th': 0,
                'credit': None,        # credits 是账户额度，非成本，不估算
                'ts': ts,
                'sid': sid,
                'ws': project,
                'dur': None,
                'ok': True,
            })

        # 会话忙碌时长：相邻事件间隔 ≤5 分钟才计入
        for sm in sess_ids.values():
            ev = sorted(set(sm.pop('ev', []) or []))
            sm['busy'] = int(sum(ev[i + 1] - ev[i]
                                 for i in range(len(ev) - 1) if ev[i + 1] - ev[i] <= 300))

    # -- JSONL 转录 --
    def _collect_jsonl(self, recs, sess_ids, tools):
        for fp in sorted(glob.glob(os.path.join(self.root, '**', '*.jsonl'), recursive=True)):
            sid, cwd, project = None, None, None
            usage_by_msg = {}
            events = []
            for o in jline(fp):
                t = o.get('type')
                if t not in ('user', 'assistant'):
                    continue
                ts = parse_ts(o.get('timestamp'))
                if not ts:
                    continue
                events.append(ts)
                sid = o.get('sessionId') or o.get('session_id') or sid
                cwd = o.get('cwd') or cwd
                m = o.get('message') or {}
                if t != 'assistant':
                    continue
                u = m.get('usage') or {}
                if not isinstance(u, dict):
                    continue
                # 同一条 assistant 消息会写成多行，只留最后带 usage 的那行
                k = '%s|%s' % (sid, m.get('id') or o.get('uuid') or len(usage_by_msg))
                usage_by_msg[k] = (u, m.get('model'), ts)
                for seg in (m.get('content') or []):
                    if isinstance(seg, dict) and seg.get('type') == 'tool_use' and seg.get('name'):
                        tools[seg['name']] = tools.get(seg['name'], 0) + 1

            sid = sid or os.path.splitext(os.path.basename(fp))[0]
            project = _project_of(None, os.path.basename(cwd.rstrip('/\\')) if cwd else None)
            sm = sess_ids.setdefault(sid, {'project': project,
                                           'start': min(events) if events else None,
                                           'busy': 0, 'ev': []})
            sm['ev'].extend(events)

            for u, model, ts in usage_by_msg.values():
                it_raw = int(u.get('input_tokens') or 0)
                cc = int(u.get('cache_creation_input_tokens') or 0)
                cr = int(u.get('cache_read_input_tokens') or u.get('cached_tokens') or 0)
                ot = int(u.get('output_tokens') or 0)
                if it_raw + cc + cr + ot == 0:
                    continue        # credits 计费，token 不上报
                recs.append({
                    'agent': self.name,
                    'model': norm_qoder_model(model),
                    'tt': it_raw + cc + cr + ot,
                    'it': it_raw + cc + cr,
                    'ot': ot, 'ch': cr, 'cw': cc,
                    'th': int(u.get('reasoning_tokens') or 0),
                    'credit': None, 'ts': ts, 'sid': sid,
                    'ws': project, 'dur': None, 'ok': True,
                })


def _ide_paths(ide_dir_name):
    return os.path.join(os.path.expanduser('~'), 'AppData', 'Roaming', ide_dir_name,
                        'SharedClientCache', 'cache', 'db', 'local.db')


class Qoder(_QoderBase):
    name = 'qoder'
    label = 'Qoder'
    cli_dir_name = '.qoder'
    ide_dir_name = 'Qoder'
    root = os.path.join(os.path.expanduser('~'), '.qoder', 'projects')
    db_path = _ide_paths('Qoder')


class QoderCN(_QoderBase):
    name = 'qoder-cn'
    label = 'Qoder CN'
    cli_dir_name = '.qoder-cn'
    ide_dir_name = 'QoderCN'
    root = os.path.join(os.path.expanduser('~'), '.qoder-cn', 'projects')
    db_path = _ide_paths('QoderCN')
