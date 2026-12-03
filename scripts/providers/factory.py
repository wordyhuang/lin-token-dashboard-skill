# -*- coding: utf-8 -*-
"""适配器工厂（Factory 模式）。

职责单一：按名字创建配置好的 UsageAdapter 实例。
- 注册表集中管理，新增 agent 只需 register() 一行，不改任何循环
- create() 负责实例化 + 注入默认路径 + 运行时覆盖（--projects / 测试注入）
- create_all() 支持 --only 名字过滤

探测、采集、meta 组装不在这里，属于编排层（providers/__init__.py）。
这样 adapter 只管"翻译一种源格式"，factory 只管"造实例"，编排层只管"跑流程"。
"""
from .base import UsageAdapter


class AdapterFactory:
    """数据源适配器工厂。线程安全不是目标——脚本单次运行，注册表启动时建好即冻结。"""

    def __init__(self):
        self._registry = {}   # name -> (adapter_cls, defaults_dict)

    def register(self, name, adapter_cls, defaults=None):
        """注册一个适配器。name 唯一，重复注册覆盖（便于测试替换）。"""
        if not isinstance(adapter_cls, type) or not issubclass(adapter_cls, UsageAdapter):
            raise TypeError('%s 不是 UsageAdapter 子类' % adapter_cls)
        self._registry[name] = (adapter_cls, dict(defaults or {}))
        return self

    def unregister(self, name):
        self._registry.pop(name, None)
        return self

    def names(self):
        """按注册顺序列出全部名字。"""
        return list(self._registry.keys())

    def has(self, name):
        return name in self._registry

    def create(self, name, overrides=None):
        """造一个实例：类默认值 → 注册默认值 → 运行时覆盖，依次 setattr。"""
        if name not in self._registry:
            raise KeyError('未注册的适配器：%s（已注册：%s）' % (name, ', '.join(self.names())))
        cls, defaults = self._registry[name]
        inst = cls()
        for k, v in defaults.items():
            setattr(inst, k, v)
        for k, v in (overrides or {}).items():
            setattr(inst, k, v)
        return inst

    def create_all(self, overrides=None, only=None):
        """按注册顺序造全部（或 only 指定的）实例，返回 [(name, instance)]。

        overrides: {name: {key: value}}
        only:      名字集合/列表；None 表示全部
        """
        overrides = overrides or {}
        out = []
        for name in self.names():
            if only is not None and name not in only:
                continue
            out.append((name, self.create(name, overrides.get(name))))
        return out


# 模块级默认工厂，编排层与入口共用；测试可另建实例互不干扰
default_factory = AdapterFactory()
