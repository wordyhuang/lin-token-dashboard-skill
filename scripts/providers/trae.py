# -*- coding: utf-8 -*-
"""Trae 采集器：本地只能拿到「会话数 / 模型 / 项目」，拿不到 token。

本机实测结论（2026-12，Trae CN / Trae SOLO CN 均验证）：
1. state.vscdb 的 ItemTable 有 chat session 索引、globalModelMap（记录了会话用了哪个模型）、
   ChatStore（只有 turnsHeight 这类 UI 状态），**没有 inputTokens / outputTokens / usage / credit**。
2. ~/.trae/chat/<uid>/chat_histories.json 有 userContent / systemContent / selectedModel，
   同样**没有 token 字段**（全文搜索 token=0/usage 仅 18 次且是关键词出现在正文）。
3. 真正的用量在在线接口 https://api.trae.cn/trae/api/v2/pay/ide_user_ent_usage，
   需要登录态与服务端返回，本地日志里只有这条请求的 URL 记录。

因此本采集器只输出「会话级元信息」用于计数与模型分布，token 一律 None。
渲染层必须把 Trae 显示为「仅会话数，无 token 数据」，不能把 0 当成真实用量。
"""
import glob
import json
import os
import sqlite3

from .base import Collector, norm_model, parse_ts


class Trae(Collector):
    name = 'trae'
    label = 'Trae'
    roots = None      # [(label, workspaceStorage 目录)]

    def detect(self):
        if not self.roots:
            return False
        return any(os.path.isdir(r) for _, r in self.roots)

    def collect(self):
        recs, sessions = [], []
        for label, wsd in self.roots:
            if not os.path.isdir(wsd):
                continue
            for db in glob.glob(os.path.join(wsd, '*', 'state.vscdb')):
                got = self._read_db(db, label)
                if got:
                    recs.extend(got[0])
                    sessions.extend(got[1])
        return recs, sessions, {}

    def _read_db(self, db, label):
        """读出每个会话的模型与所属项目。返回 (空记录列表, 会话元信息列表)。
        注意：这里刻意返回 tokens=None 的「占位记录」不参与 token 汇总，
        只用会话列表让看板能显示 Trae 的存在。"""
        url = 'file:%s?mode=ro' % db.replace('\\', '/')
        ws_dir = os.path.basename(os.path.dirname(db))
        try:
            c = sqlite3.connect(url, uri=True)
        except Exception:
            return None

        # 项目名：workspaceStorage/<hash>/workspace.json 里有 folder URI
        proj = None
        wj = os.path.join(os.path.dirname(db), 'workspace.json')
        if os.path.exists(wj):
            try:
                proj = os.path.basename((json.load(open(wj, encoding='utf-8')).get('folder') or '').rstrip('/'))
            except Exception:
                proj = None

        models, turns = {}, {}
        try:
            for k, v in c.execute('select key, value from ItemTable'):
                s = v if isinstance(v, str) else (v.decode('utf-8', 'ignore') if isinstance(v, bytes) else '')
                if not s:
                    continue
                if 'globalModelMap' in k or '_ai-chat:sessionRelation:modelMap' in k:
                    try:
                        obj = json.loads(s)
                    except Exception:
                        continue
                    self._walk_models(obj, models)
                elif k.startswith('ChatStore'):
                    try:
                        obj = json.loads(s)
                        for tid in ((obj.get('state') or {}).get('turnsHeight') or {}):
                            # turnId 形如 <session>-<n>，取前面作为会话 id
                            sid = str(tid).rsplit('-', 1)[0]
                            turns[sid] = turns.get(sid, 0) + 1
                    except Exception:
                        pass
        finally:
            c.close()

        if not turns and not models:
            return None

        sess = []
        # 会话 id 与模型的映射：modelMap 是 {sessionId: {mode: model}}
        for sid, mm in (models.items() if isinstance(models, dict) else []):
            pass
        # 上面 _walk_models 把结构压平成 {sid: [model,...]}，这里统一读
        recs, sess = [], []
        for sid, ms in (models or {}).items():
            m = norm_model(ms[0]) if ms else 'trae'
            sess.append({
                'agent': self.name, 'id': str(sid)[-8:],
                'title': '%s · %d 轮' % (proj or label, turns.get(sid, 0)) if turns.get(sid) else (proj or label),
                'ws': proj or label,
                'start': None, 'busy': 0, 'tools': {},
                'models': ms, 'turns': turns.get(sid, 0),
                'tokens_available': False,
            })
        if not sess and turns:
            sess = [{'agent': self.name, 'id': k[-8:], 'title': proj or label,
                     'ws': proj or label, 'start': None, 'busy': 0, 'tools': {},
                     'models': [], 'turns': n, 'tokens_available': False}
                    for k, n in turns.items()]
        return ([], sess) if sess else None

    def _walk_models(self, obj, out):
        """把 Trae 的几层嵌套 model map 压平成 {sessionId: [modelName, ...]}。
        结构：globalModelMap {mode: "1_-_Doubao-Seed-2.0-Code"}（全局当前选择）
              modelMap {sessionId: {mode: model}}（各会话）"""
        if not isinstance(obj, dict):
            return
        for k, v in obj.items():
            if isinstance(v, dict):
                # 看着像 sessionId（24 位十六进制）且值是 {mode: model}
                if len(str(k)) >= 20 and all(isinstance(x, str) for x in v.values()):
                    names = [x for x in v.values() if x]
                    if names:
                        out.setdefault(k, []).extend(names)
                else:
                    self._walk_models(v, out)
            elif isinstance(v, str) and v:
                # 全局 map：键是 mode（不是 sessionId），归到 __global__
                if len(str(k)) < 20:
                    out.setdefault('__global__', []).append(v)
