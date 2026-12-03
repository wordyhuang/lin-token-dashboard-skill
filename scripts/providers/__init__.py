# -*- coding: utf-8 -*-
"""多 agent 采集总入口：用工厂造适配器，探测本机所有可读日志并统一聚合。

三层职责：
- factory.py           造实例（Factory 模式）
- base.py 起各适配器   把源格式翻译成统一 schema（Adapter 模式）
- 本文件               编排：探测 → 采集 → 组装 meta，不认识任何具体 agent 格式

设计原则：
- 探测失败的 agent 静默跳过，不报错（用户没装某个工具是常态，不是故障）
- 探测成功但没 token 的 agent 仍出现在报告里，标注「无 token 数据」，绝不用 0 冒充
- 所有 agent 的 usage 口径统一为：it = 总输入含缓存，ch = 其中命中缓存部分，ot = 输出

新增 agent 只需两步：写适配器类 + factory.register()。见 references/providers.md。
"""
import os
import sys

from . import claude, codebuddy, codex, dsh, qoder, trae_native, workbuddy
from .factory import AdapterFactory

# ---- 注册内置适配器（唯一需要改的清单）----
# 顺序即看板 agent 卡顺序。Trae 的 token 存在本地 SQLCipher 库
# （ModularData/ai-agent/database.db），按 B-tree 页级解密直读，不依赖 TokenTracker。
def build_factory():
    """构造一个已注册全部内置适配器的工厂。测试可拿它加/减注册项，不污染全局。"""
    f = AdapterFactory()
    f.register('workbuddy', workbuddy.WorkBuddy, {'root': workbuddy.WORKBUDDY_ROOT})
    # CodeBuddy CLI 与 WorkBuddy 同源，转录格式一致，解析复用 WorkBuddy
    f.register('codebuddy', codebuddy.CodeBuddy, {'root': codebuddy.CODEBUDDY_ROOT})
    f.register('dsh', dsh.DSH, {'root': dsh.DSH_ROOT})
    f.register('codex', codex.Codex, {'root': codex.CODEX_ROOT})
    f.register('claude', claude.ClaudeCode, {'root': claude.CLAUDE_ROOT})
    # Qoder 国际版 / 国内版账号与目录独立，各注册一个；IDE 数据库有真实 token
    f.register('qoder', qoder.Qoder, {'root': qoder.Qoder.root, 'db_path': qoder.Qoder.db_path})
    f.register('qoder-cn', qoder.QoderCN,
               {'root': qoder.QoderCN.root, 'db_path': qoder.QoderCN.db_path})
    f.register('trae', trae_native.TraeNative,
               {'db_path': trae_native.default_db_path()})
    return f


# 全局默认工厂，启动时注册一次
default_factory = build_factory()

# 兼容旧调用方（若有人直接遍历 SPECS）：由工厂派生，不再手写
SPECS = [(name, cls, defaults) for name, (cls, defaults) in default_factory._registry.items()]


def collect_all(overrides=None, verbose=True, only=None, factory=None):
    """返回 (records, sessions, agents_meta)。

    agents_meta: {name: {'label','status','sessions','records','caps'}}
                 status: ok | no_token | empty | absent | error
    overrides:  {name: {root 或 path}}，供 --projects 或测试注入自定义路径
    only:       名字集合，只采指定 agent（对应 --only）
    factory:    可选工厂实例，默认用全局；测试可注入
    """
    overrides = overrides or {}
    fac = factory or default_factory
    records, sessions, meta = [], [], {}

    for name, coll in fac.create_all(overrides, only=only):
        try:
            present = coll.detect()
        except Exception as e:
            present = False
            if verbose:
                print('[%s] detect 失败：%s' % (name, e), file=sys.stderr)

        if not present:
            meta[name] = {'label': coll.label, 'status': 'absent', 'sessions': 0, 'records': 0}
            continue

        try:
            recs, sess, _ = coll.collect()
        except Exception as e:
            if verbose:
                print('[%s] collect 失败：%s' % (name, e), file=sys.stderr)
            meta[name] = {'label': coll.label, 'status': 'error', 'sessions': 0, 'records': 0}
            continue

        records.extend(recs)
        sessions.extend(sess)
        has_token = any((r.get('tt') or 0) > 0 for r in recs)
        meta[name] = {
            'label': coll.label,
            'status': 'ok' if has_token else ('no_token' if sess else 'empty'),
            # 聚合型采集器（如 Trae 走 TokenTracker 队列）能给出真实会话数，优先用它
            'sessions': getattr(coll, 'sessions_total', 0) or len(sess),
            'records': len(recs),
            # 适配器自报能力，上层不必 instanceof 判断具体类型
            'caps': coll.capabilities(),
        }
        # 数据源位置，看板用它回答「这块数字从哪来」
        try:
            src = coll.source()
        except Exception:
            src = None
        if src:
            meta[name]['src'] = os.path.normpath(src)
        # 适配器可能输出额外维度（如 WorkBuddy 的上下文构成 ctx）
        extra = getattr(coll, 'ctx', None)
        if extra:
            meta[name]['ctx'] = extra
        # Skill 调用事件（各 agent 可选）；前端按窗口/Agent 聚合
        extra_sk = getattr(coll, 'skills', None)
        if extra_sk:
            meta[name]['skills'] = extra_sk
        # 聚合型适配器的 sid 不是会话（如 Trae 小时桶），标记聚合层不要按 sid 去重
        if getattr(coll, 'sid_is_session', True) is False:
            meta[name]['sidIsSession'] = False
        if verbose:
            print('[%s] %d 会话 / %d 请求%s' % (
                name, len(sess), len(recs), '' if has_token else '（本地无 token 数据）'), file=sys.stderr)

    return records, sessions, meta


def summarize(records):
    """按 agent 汇总，用于总览与跨 agent 对比。"""
    agg = {}
    for r in records:
        a = agg.setdefault(r['agent'], {'tt': 0, 'it': 0, 'ot': 0, 'ch': 0, 'cw': 0,
                                        'n': 0, 'credit': 0.0, 'credit_n': 0,
                                        'dur': 0.0, 'dur_n': 0})
        a['tt'] += r.get('tt') or 0
        a['it'] += r.get('it') or 0
        a['ot'] += r.get('ot') or 0
        a['ch'] += r.get('ch') or 0
        a['cw'] += r.get('cw') or 0
        a['n'] += 1
        if r.get('credit') is not None:
            a['credit'] += r['credit']
            a['credit_n'] += 1
        if r.get('dur'):
            a['dur'] += r['dur']
            a['dur_n'] += 1
    return agg
