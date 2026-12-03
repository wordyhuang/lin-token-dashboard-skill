# -*- coding: utf-8 -*-
"""CodeBuddy 采集器：~/.codebuddy/projects/**/*.jsonl

依据官方文档实现（本机尚无会话样本，待实机验证）：
- https://www.codebuddy.ai/docs/zh/cli/codebuddy-dir
  运行时目录由 CodeBuddy CLI 维护：projects/（会话转录 .jsonl + tool-results/）、
  sessions/（活跃会话）、plans/、logs/、traces/（OpenTelemetry）
- https://www.codebuddy.ai/docs/zh/cli/cli-reference
  清理命令会删 ~/.codebuddy/projects 下的项目状态与 history.jsonl

CodeBuddy 与 WorkBuddy 同属一条 CLI 产品线（同一套项目目录与转录格式），
因此解析逻辑直接复用 WorkBuddy：providerData.rawUsage 提供请求级 usage，
providerData.usage 提供 inputTokens/outputTokens 兜底，转录里还有 context-usage、
function_call、ai-title 等记录。

只读 projects/ 下的 jsonl；sessions/ 是活跃会话的运行时副本，与转录重复，不读。
字段口径与 WorkBuddy 一致：it = prompt_tokens（含缓存），ch/cw/th 均为其子集。
"""
import os

from .workbuddy import WorkBuddy

# 官方文档给出的默认根目录；可用 --projects 或运行时常量覆盖
CODEBUDDY_ROOT = os.path.join(os.path.expanduser('~'), '.codebuddy', 'projects')


class CodeBuddy(WorkBuddy):
    name = 'codebuddy'
    label = 'CodeBuddy'
    root = None  # 运行时注入，默认见 CODEBUDDY_ROOT
