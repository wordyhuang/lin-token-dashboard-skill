# -*- coding: utf-8 -*-
"""统一采集记录：所有 agent 的日志最终都归一化成这同一个结构。

设计要点：
- 只保留渲染需要的字段，且字段名压到最短（HTML 体积敏感，几万条请求差几十 KB）
- 无法采集的字段必须是 None，绝不用 0 或估算值冒充。0 会被渲染成"真实为 0"，
  而 None 会被渲染成"—"，这是两回事。成本审计场景下这个区别是致命的。
"""
import datetime
import os
import re
import sys

# ---- 各 agent 的日志根目录，按优先级排序（同时装多个时都可读）----
# 只列真实存在的路径；探测见 probe.py。这里是"该去哪找"，不是"一定存在"。
WORKBUDDY_ROOT = os.path.join(os.path.expanduser('~'), '.workbuddy', 'projects')
DSH_ROOT = os.path.join(os.path.expanduser('~'), '.dsh', 'sessions')
CODEX_ROOT = os.path.join(os.path.expanduser('~'), '.codex', 'sessions')
CLAUDE_ROOT = os.path.join(os.path.expanduser('~'), '.claude', 'projects')

# Trae 的 token 在本地 SQLCipher 库（ModularData/ai-agent/database.db），由 trae_native 直读；
# 下面这些 workspaceStorage 目录只用于纯会话统计的降级读取。
TRAE_DBS = [
    ('Trae CN', os.path.join(os.path.expanduser('~'), 'AppData', 'Roaming', 'Trae CN',
                             'User', 'workspaceStorage')),
    ('Trae', os.path.join(os.path.expanduser('~'), 'AppData', 'Roaming', 'Trae', 'User', 'workspaceStorage')),
]

# 模型名归一化：同一模型在日志里有多种写法（glm-5-3-flash / glm-5.3-flash /
# deepseek_deepseek//deepseek-v4-flash）。统一成点号版本号形式。
def norm_model(name):
    n = str(name or 'unknown').lower().strip()
    n = n.split('//')[-1]          # Trae 的 "3_deepseek_deepseek//deepseek-v4-flash"
    # Trae DB 里的内部别名后缀：kimi-k2.5__dev / doubao-seed-code__dev。
    # 同一个模型在队列里写作 kimi-k2.5，不去掉会分裂成两个模型条目。
    n = re.sub(r'__dev$', '', n)
    n = re.sub(r'^\d+_', '', n)    # Trae 的渠道前缀 "3_"
    n = re.sub(r'^\w+_', '', n, count=1) if n.count('_') and not re.match(r'^(deepseek|glm|kimi|hy|qwen|doubao)', n) else n
    return re.sub(r'(\d)-(\d)', r'\1.\2', n)


def parse_ts(v):
    """时间戳归一化为 epoch 秒。各家格式不同，这里统一吃掉。"""
    if isinstance(v, (int, float)):
        if v > 1e15:   # 纳秒（DSH 部分字段）
            return v / 1e9
        if v > 1e12:   # 毫秒
            return v / 1000.0
        if v > 1e9:
            return float(v)
        return float(v)
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return None
        # Z 结尾 = UTC。strptime 解析出 naive datetime 后 .timestamp() 会按本机时区解释，
        # GMT+8 机器上整体偏移 -8 小时，日聚合/小时分布/会话时间全错。必须显式带 +00:00。
        # TokenTracker 队列（Trae）就是这种格式：2026-04-24T09:30:00.000Z。
        if s.endswith('Z'):
            iso = s[:-1] + '+00:00'
            for fmt in ('%Y-%m-%dT%H:%M:%S.%f%z', '%Y-%m-%dT%H:%M:%S%z'):
                try:
                    return datetime.datetime.strptime(iso, fmt).timestamp()
                except Exception:
                    pass
        # Codex 用 RFC3339 带时区偏移；无时区的按本机时间解析（WorkBuddy/DSH 本地日志）
        for fmt in ('%Y-%m-%dT%H:%M:%S.%f%z', '%Y-%m-%dT%H:%M:%S%z',
                    '%Y-%m-%d %H:%M:%S', '%Y-%m-%dT%H:%M:%S.%f', '%Y-%m-%d'):
            try:
                return datetime.datetime.strptime(s, fmt).timestamp()
            except Exception:
                pass
        try:
            f = float(s)
            return parse_ts(f)
        except Exception:
            return None
    return None


def skill_name(args):
    """从 Skill 工具调用参数里取 skill 名称。兼容 JSON 字符串与 dict，以及常见字段名。"""
    import json
    obj = args
    if isinstance(obj, str):
        try:
            obj = json.loads(obj)
        except Exception:
            return None
    if not isinstance(obj, dict):
        return None
    for k in ('skill', 'name', 'command', 'skill_name', 'skillName'):
        v = obj.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


def jline(path):
    """逐行读 jsonl，坏行跳过。日志写到一半被读是常态，不能因此整体失败。"""
    import json
    with open(path, encoding='utf-8', errors='ignore') as fh:
        for line in fh:
            line = line.strip()
            if not line or line[0] != '{':
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            if isinstance(o, dict):
                yield o


def jzstd(path):
    """DSH 的会话是 zstd 压缩的 jsonl（session.v4.jsonl.zstd）。
    Python 3.14+ 标准库自带 compression.zstd；3.8-3.13 需 pip install zstandard，
    缺失时返回空——不静默吞掉，由调用方打印明确提示。"""
    import json
    try:
        from compression import zstd  # py3.14+
        raw = zstd.decompress(open(path, 'rb').read()).decode('utf-8', 'ignore')
    except ImportError:
        try:
            import zstandard
            raw = zstandard.ZstdDecompressor().decompress(open(path, 'rb').read()).decode('utf-8', 'ignore')
        except ImportError:
            return
    except Exception:
        return
    for line in raw.splitlines():
        line = line.strip()
        if not line or line[0] != '{':
            continue
        try:
            o = json.loads(line)
        except Exception:
            continue
        if isinstance(o, dict):
            yield o


class UsageAdapter:
    """数据源适配器（Adapter 模式）。

    每个 agent 的日志格式各异。适配器负责把某一种源格式翻译成统一记录
    schema（见本文件开头），上层聚合/渲染只认统一 schema，不认识任何具体格式。

    子类约定：
    - 类属性 name / label：标识与展示名
    - detect()：快速探测本机是否存在该数据源，不能扫全量文件
    - collect()：返回 (records, sessions, notes)，records 为统一请求记录
    - 可选输出：实例属性 ctx（上下文构成）、sessions_total（权威会话数）、
      sid_is_session=False（sid 非会话，阻止聚合层按 sid 去重）

    Adapter 与 Collector 是同一个角色：Collector 保留为向后兼容别名。
    """
    name = 'unknown'
    label = '未知'

    def detect(self):
        """返回 True 表示本机存在该 agent 的日志。探测必须快，不能扫全量文件。"""
        raise NotImplementedError

    def collect(self):
        """返回 (records, sessions, notes)。records 是统一请求记录列表。"""
        raise NotImplementedError

    def capabilities(self):
        """声明该适配器能提供哪些数据维度，供工厂/上层查询，不硬编码 instanceof。"""
        return {'token': True, 'credit': False, 'sessions': True}

    def source(self):
        """返回数据源位置（供看板展示「这块数字从哪来」）。默认取 root，子类可覆写。"""
        p = getattr(self, 'root', None) or getattr(self, 'path', None) or getattr(self, 'db_path', None)
        return p or None

    def note(self, msg):
        print('[%s] %s' % (self.name, msg), file=sys.stderr)


# 向后兼容：现有 provider 全部继承 Collector，别名保证不改一行子类代码
Collector = UsageAdapter
