# -*- coding: utf-8 -*-
"""TokenTracker 队列采集器：~/.tokentracker/tracker/queue.jsonl

为什么需要这个采集器：
    Trae 的本地日志（chat_histories.json / state.vscdb / ChatStore / main.log）
    实测没有任何 token 字段，用量只在厂商服务端。本机装的 TokenTracker 已经
    解决了这块——它解密 Trae 的登录态、调官方 usage API，把结果落到本地队列。
    我们直接读它的成果，不重复造轮子，也不碰登录态。

队列记录结构（实测）：
    {"source":"trae","model":"ark-code-latest","hour_start":"2026-04-24T09:30:00.000Z",
     "input_tokens":..., "cached_input_tokens":..., "cache_creation_input_tokens":...,
     "output_tokens":..., "reasoning_output_tokens":..., "total_tokens":...,
     "billable_total_tokens":..., "total_cost_usd":..., "conversation_count":1}

口径与限制（必须在看板上诚实标注）：
- 这是**小时级聚合**，不是请求级。一条记录可能代表一个小时内多次调用。
- 没有会话标题、项目维度、请求耗时、逐请求积分。
- **口径实测（2026-12 复核 2557 条）**：`total_tokens = input + cached + cache_creation
  + output + reasoning`，2557 条全部成立（有 7 条 kimi-k3 多出 cache_creation 也在等式内）。
  reasoning 是 output **之外**的独立字段，不是 output 的子集。归一化时必须
  `ot = output + reasoning`，否则输出 token 少算 135 万（占 output 42%）；
  `th = reasoning` 仅作分析列。这样 `it + ot + cw = tt` 与 WorkBuddy 口径一致。
- **时间桶是 30 分钟不是 1 小时**：hour_start 的分钟位实测只有 00 / 30（1271 / 1286 条）。
  bucket id 必须用 ts // 1800，用 3600 会把相邻两个桶并成一个（2557 → 1977）。
- hour_start 是 UTC（Z 结尾），parse_ts 已按 UTC 解析，不能当本地时间。
- total_cost_usd 是 TokenTracker 按牌价估算，不是实际支出，不写进 credit。
"""
import json
import os

from .base import Collector, norm_model, parse_ts

TOKENTRACKER_QUEUE = os.path.join(os.path.expanduser('~'), '.tokentracker', 'tracker', 'queue.jsonl')


class TokenTrackerQueue(Collector):
    name = 'trae'
    label = 'Trae (via TokenTracker)'
    path = None
    # 只取这些 source；TokenTracker 队列里也有 workbuddy/dsh，但那两家我们有更细的原始日志，
    # 读队列只会重复计数。新增来源时在这里加。
    wanted = ('trae',)

    def detect(self):
        return bool(self.path) and os.path.isfile(self.path)

    sessions_total = 0  # 队列里的 conversation_count 合计，真实会话数
    sid_is_session = False  # sid 是小时桶，不是真实会话，聚合层须用 meta.sessions

    def collect(self):
        recs = []
        self.sessions_total = 0
        if not self.detect():
            return recs, [], {}
        with open(self.path, encoding='utf-8', errors='ignore') as fh:
            for line in fh:
                line = line.strip()
                if not line.startswith('{'):
                    continue
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                if o.get('source') not in self.wanted:
                    continue
                self.sessions_total += int(o.get('conversation_count') or 0)
                ts = parse_ts(o.get('hour_start'))
                if not ts:
                    continue
                it_raw = int(o.get('input_tokens') or 0)
                ch = int(o.get('cached_input_tokens') or 0)
                out_raw = int(o.get('output_tokens') or 0)
                th = int(o.get('reasoning_output_tokens') or 0)
                cw = int(o.get('cache_creation_input_tokens') or 0)
                # reasoning 是 output 之外的独立字段，必须并入 ot 才与其他 agent 同口径。
                # 实测 it + ot + cw == total_tokens（2557/2557 条）。
                ot = out_raw + th
                tt = int(o.get('total_tokens') or (it_raw + ch + cw + ot))
                if tt <= 0:
                    continue
                # 30 分钟桶 id（实测 minute 只有 00/30），同一桶同一模型合并用于下钻展示
                bucket_id = 'b%d-%s' % (ts // 1800, norm_model(o.get('model')))
                recs.append({
                    'agent': self.name, 'model': norm_model(o.get('model') or 'unknown'),
                    'tt': tt, 'it': it_raw + ch, 'ot': ot, 'ch': ch,
                    'cw': cw, 'th': th,
                    'credit': None,  # USD 估算不是真实积分，不冒充
                    'ts': ts, 'sid': bucket_id, 'ws': 'Trae（30 分钟聚合）',
                    'dur': None, 'ok': True,
                    # 该桶内的会话数，随小时桶一起落到请求元组末位，前端按窗口累加。
                    # TokenTracker 自身也是这样算 l7/l30 的（local-api.js sumDays）。
                    'cc': int(o.get('conversation_count') or 0),
                })
        if not recs:
            return recs, [], {}

        # 30 分钟桶不是真实会话。只给每个模型建一条汇总"会话"用于下钻，标题明示聚合性质。
        # 真实会话数（602）由 sessions_total 提供，不把 2556 个桶冒充会话。
        by_model = {}
        for r in recs:
            d = by_model.setdefault(r['model'], {
                'agent': self.name, 'id': 'trae-' + r['model'][-8:],
                'title': 'Trae 汇总 · %s（%d 会话 / 30 分钟级聚合）' % (r['model'], self.sessions_total),
                'ws': 'Trae（30 分钟聚合）', 'start': r['ts'], 'busy': 0, 'tools': {},
            })
            d['start'] = min(d['start'], r['ts'])
        return recs, list(by_model.values()), {}
