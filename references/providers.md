# Agent 日志格式与采集能力矩阵

本文记录本机实测与各 agent 公开格式。**区分「实测」和「按公开格式实现但本机无数据」**，绝不混为一谈。

## 统一口径

所有采集器归一化为同一条记录：

| 字段 | 含义 | 口径 |
|---|---|---|
| `tt` | 总 token | 含输入（含缓存）+ 输出 |
| `it` | 输入 token | **总输入，含命中缓存部分** |
| `ot` | 输出 token | |
| `ch` | 缓存命中 | 是 `it` 的子集，不额外加到 `tt` |
| `cw` | 缓存写入 | 一次性成本，单独计 |
| `th` | 思考 token | 通常并入 `ot`，单独列出用于分析 |
| `credit` | 平台积分 | **只有 WorkBuddy 有**，其他一律 `None`，不估算 |
| `dur` | 请求端到端耗时 | 只有能拿到发送时间与结束时间的 agent 有 |
| `ok` | 成功标记 | 失败/取消为 False |

`None` 与 `0` 严格区分：`None` 渲染为「—」表示拿不到，`0` 表示真实为 0。成本审计里这是两回事。

## 支持矩阵（2026-12-03 本机实测）

| Agent | 本机 | 日志位置 | token | 积分 | 耗时 | 状态 |
|---|---|---|---|---|---|---|
| **WorkBuddy** | ✅ | `~/.workbuddy/projects/**/*.jsonl` | ✅ 请求级 | ✅ 真实 | ⚠️ 部分 | 实测通过，22,719 条 |
| **CodeBuddy** | ⚠️ 仅登录态 | `~/.codebuddy/projects/**/*.jsonl` | ✅ 请求级（与 WorkBuddy 同格式） | ❌ | — | 按官方文档实现，复用 WorkBuddy 解析；本机未产生会话，待实机验证 |
| **DSH** (DeepSeek Harness) | ✅ | `~/.dsh/sessions/**/session.v4.jsonl.zstd` | ✅ 请求级 | ❌ | ✅ step 级 | 实测通过，13 条 |
| **Trae CN / SOLO** | ✅ | `%APPDATA%/<app>/ModularData/ai-agent/database.db`（SQLCipher） | ✅ 请求级（本地直读） | ❌ | ❌ | 实测：6.2 亿 token / 6942 turn / 621 会话 |
| **Codex CLI** | ❌ 未装 | `~/.codex/sessions/**/rollout-*.jsonl` | ✅ 累计差分 | ❌ | ❌ | 按公开格式实现，模拟数据验证通过 |
| **Claude Code** | ❌ 未装 | `~/.claude/projects/**/*.jsonl` | ✅ 请求级 | ❌ | ❌ | 按公开格式实现，模拟数据验证通过 |
| **Qoder / Qoder CN** | ❌ 未装 | `%APPDATA%/<Qoder\|QoderCN>/SharedClientCache/cache/db/local.db` 表 `chat_message` | ✅ 请求级（IDE） | ❌ | ❌ | 按公开实现 + 模拟库验证通过；CLI 转录 token 全 0 只记会话 |

### Trae 的 token 怎么拿到的（本地直读）

Trae 把每次 turn 的 usage 写进 `%APPDATA%/<Trae CN|TRAE SOLO CN>/ModularData/ai-agent/database.db` 的 `chat_turn.context.token_usage`。这是 **SQLCipher 4 加密库**（page=4096、reserved=80、AES-256-CBC、IV 在页尾 `[4016:4032]`）。

默认适配器 `scripts/providers/trae_native.py`：

- 只按 B-tree 页级解密 project / chat_session / chat_turn 三张表，叠加 `-wal` 新页，全程内存完成，**不生成明文副本**
- AES 用 Windows 系统 CNG（`bcrypt.dll`，ctypes 调用），零第三方依赖；非 Windows 退回已安装的 `cryptography`
- 实测 6942 turn / 621 会话 / 6.2 亿 token；单次约 9 秒，内存峰值约 8.6 MB
- 字段口径：`total = prompt + completion`；`prompt` 已含 `cache_read` 与 `cache_creation`；`completion` 已含 `reasoning`。统一为 `it = prompt, ot = completion, ch/cw/th 是子集`
- 会话是真实 `session_id`，按 sid 聚合忙碌时长
- `fee_usage` 全为 null，`credit` 一律 None，不估算
- 与 TokenTracker 快照的历史区间逐项比对：6891 条，`tt/it/ot/ch/cw/th` 全部相等

可选降级方案（默认不注册）：

- `trae_db.py` + `trae_db_reader.js`：复用 TokenTracker 的只读快照读取器（需 Node）
- `trae.py`：只扫 `state.vscdb` 统计会话数，无 token
- `tokentracker_queue.py`：读 TokenTracker 官方 API 队列（30 分钟级聚合）

### 明确拿不到的

- **Trae 的逐请求 credit**：库中 `fee_usage` 全为 null，无法给出单次成本。
- **Trae 之外的 Cursor / Windsurf / Gemini CLI**：本机未安装，没有实地验证，不写进支持清单冒充可用。TokenTracker 的状态输出里列了 50+ agent 的检测器（`qoder` / `cline` / `roocode` / `gemini` / `opencode` 等），本机全部 `installed: false`。
- **Codex / Claude Code 的积分**：订阅制，没有逐请求积分回传。只能按模型牌价折算成「同量 API 直购价」，那不是实际支出，看板已明确标注。

## 各家格式详情

### WorkBuddy（实测）

```
~/.workbuddy/projects/
  <workspace-slug>/<session-id>.jsonl          一个会话
  <workspace>/<session>/subagents/*.jsonl      子代理，归属父会话
```

关键记录：

| type | 用途 |
|---|---|
| `message` / `model-usage` | `providerData.rawUsage` 请求级 usage（`prompt_tokens` / `completion_tokens` / `credit`） |
| `function_call` | 工具名，用于工具调用统计 |
| `context-usage` | `usageByCategory`：`systemPrompt` / `conversation` / `tools` / `mcp` / `skills` |
| `acp-terminal-state` | `stopReason`：`end_turn` / `cancelled` / `error` |
| `ai-title` | AI 生成的会话标题 |

字段位置：
- cid：`providerData.conversationRequestId` 或 baggage `codebuddy.conversation_request_id`
- 发送时间：baggage `workbuddy.client_send_time`（毫秒）
- 思考 token：`rawUsage.completion_thinking_tokens` 或 `completion_tokens_details.reasoning_tokens`
- 缓存命中：`prompt_cache_hit_tokens` 或 `prompt_tokens_details.cached_tokens`
- 缓存写入：`prompt_cache_write_tokens` / `cache_creation_input_tokens`

**耗时口径**：一个用户请求（cid）会产生多条 LLM 调用（多 step），共享同一个 `client_send_time`。耗时 = 该 cid 最后一条记录 timestamp − client_send_time，只挂在最后一条上，避免多 step 重复计时放大。实测只有 84 个请求带完整时间字段，所以耗时采样偏少——这是日志本身限制，不是 bug。

### CodeBuddy（官方文档格式，本机无会话）

```
~/.codebuddy/
  projects/<workspace-slug>/<session-id>.jsonl   会话转录（token 来源）
  projects/<workspace-slug>/<session-id>/tool-results/
  sessions/     活跃会话运行时副本（与转录重复，不读）
  plans/ logs/ traces/                            计划、日志、OpenTelemetry
```

- 官方文档：`https://www.codebuddy.ai/docs/zh/cli/codebuddy-dir`（目录职责）、`https://www.codebuddy.ai/docs/zh/cli/cli-reference`（清理命令会动 `projects/` 与 `history.jsonl`）。
- CodeBuddy 与 WorkBuddy 同属一条 CLI 产品线，项目目录与转录格式一致，`scripts/providers/codebuddy.py` 直接继承 `WorkBuddy` 的 `detect/collect`，只把根目录换成 `~/.codebuddy/projects`。
- 字段同 WorkBuddy：`providerData.rawUsage` 请求级 usage，`providerData.usage` 的 `inputTokens/outputTokens` 兜底；`context-usage`、`function_call`、`ai-title` 同样可用。口径 `it = prompt_tokens（含缓存）`，`ch/cw/th` 均为其子集。
- 本机状态：`~/.codebuddy` 下只有 `diagnostics/ logs/ skills/ settings.json`，**没有 `projects/`**，因此采集结果为 0 条记录、0 个会话，状态 `absent`。首次在有会话的机器上跑通后需核对数值。

### DSH（实测）

```
~/.dsh/sessions/<workspace-slug>/<session-id>/session.v4.jsonl.zstd
```

- zstd 压缩 jsonl。Python 3.14+ 用标准库 `compression.zstd`；3.8–3.13 需 `pip install zstandard`。
- `request/header` → `data.header.config.{provider,model}`
- `assistant/message` → `data.usage.{inputTokens,outputTokens,cacheReadTokens,cacheWriteTokens,totalTokens}`
- `step/start` / `step/end` → 精确 step 耗时
- `tool/call` → 工具名

**口径陷阱**：DSH 的 `inputTokens` 是**未命中缓存**的输入，`cacheReadTokens` 单独列。必须归一化为 `it = inputTokens + cacheReadTokens`，否则缓存命中率算错。实测换算后命中率 86.4%。

### Codex CLI（公开格式，本机未装）

```
~/.codex/sessions/YYYY/MM/DD/rollout-<ts>-<uuid>.jsonl
```

- `token_count` 的 `total_token_usage` 是**累计值**，必须差分：`本次 − 上次`。这是最易错的一点。
- 部分版本有 `last_token_usage`（单次增量），优先用它。
- 模型来自 `turn_context.payload.model`，cwd 来自 `session_meta.payload.cwd`。

### Claude Code（公开格式，本机未装）

```
~/.claude/projects/<project-slug>/<session-uuid>.jsonl
```

- `message.usage.{input_tokens,output_tokens,cache_creation_input_tokens,cache_read_input_tokens}`
- `input_tokens` **不含缓存**，必须归一化为 `it = input + cache_creation + cache_read`。
- `type=summary` 提供会话标题；`tool_use` 提供工具调用。

### Qoder / Qoder CN（公开实现，本机未装，模拟库验证）

两个版本，账号、计费、模型池、数据目录**完全独立**，各自一个适配器：

| | 国际版 | 国内版 |
|---|---|---|
| source | `qoder` | `qoder-cn` |
| IDE 数据库 | `%APPDATA%\Qoder\SharedClientCache\cache\db\local.db` | `%APPDATA%\QoderCN\SharedClientCache\cache\db\local.db` |
| CLI/桌面转录 | `~/.qoder/projects/**/*.jsonl` | `~/.qoder-cn/projects/**/*.jsonl` |

**IDE 数据库（真实 token，主要来源）**

```
chat_message 表：id, session_id, request_id, role, token_info, model_info, gmt_create
chat_session 表：session_id, project_uri, project_name, preferred_model_info, title
```

- `token_info` = `{prompt_tokens, cached_tokens, completion_tokens, max_input_tokens}`
- **口径：`prompt_tokens` 已经包含 `cached_tokens`**，所以 `it = prompt_tokens`、`ch = min(prompt, cached)`，不要再相加。
- `model_info.model_key` 多数是**路由档**（`auto`/`ultimate`/`performance`/`efficient`/`lite`），不是具体模型。按 `qoder-<档位>` 命名，避免与别家有价模型撞名（不改名会和 Cursor 的 `auto` 混淆）。具体模型名（如 `qmodel_38max`）原样保留。
- 老版本可能没有 `chat_session` 表 → 降级为无归属项目（`ws=未知`）。`chat_message` 也不存在则该版本没写 IDE 用量，返回空，不造数据。
- WAL 模式：把 `local.db` 连同 `-wal`/`-shm` 拷到临时目录再读，既拿到最新内容又不锁住正在运行的 IDE。

**CLI / 桌面转录（仅会话，token 全 0）**

- Claude Code 同构：`message.usage = {input_tokens:0, output_tokens:0, credits, original_credits, billable}`，**所有 token 字段为 0**，按 credits 计费。
- 一条 assistant 消息会写成多行（每个 content block 一行），只有最后一行带 `usage`，按 message id 去重，避免一条调用被算多次。
- token 全 0 时**不产出记录**，只贡献会话数与时间线。若 Qoder 将来把 token 写进来，代码不用改就能算上（已留通路并验证）。
- credits 是账户额度不是成本，**不收进 `credit`**，一律 `None`。

**本机状态**：未装。用构造的 SQLite 模拟库验证了三条路径——正常 token、老版本无 `chat_session` 表、无 `chat_message` 表；另验证 JSONL 零 token 与带 token 两种情况。真实环境首次跑通后需核对数值。

### Trae（实测）

- `~/.trae/chat/<uid>/chat_histories.json`、`state.vscdb`、`main.log`：**零 token 字段**（早期只搜了这几个文件，误判成"本地无 token"）。
- 真正的数据在 `%APPDATA%/Trae CN/ModularData/ai-agent/database.db`（SQLCipher 加密），`chat_turn.context.token_usage` 有 turn 级 usage。
- 另有 TRAE SOLO CN 的库，但 1577 条全部是 CN 库的子集——按 `(session_id, turn_id)` 去重即可，不能按 rowid `id`（两库独立编号）。
- 模型别名带 `__dev` 后缀（`kimi-k2.5__dev`），`norm_model` 已去掉，否则与队列里的 `kimi-k2.5` 分裂成两个条目。

## 扩展新 agent（适配器 + 工厂）

采集层是 Factory + Adapter 两层，扩展只需两步：

1. **写适配器**：`scripts/providers/` 新建文件，类继承 `UsageAdapter`（旧名 `Collector` 是兼容别名），
   实现 `detect()` 与 `collect()`，把源格式翻译成统一记录。
   - `collect()` 返回 `(records, sessions, notes)`，字段严格遵守上面的统一口径。
   - 可选输出实例属性：`ctx`（上下文构成）、`sessions_total`（权威会话数）、
     `sid_is_session=False`（sid 非会话，阻止聚合层按 sid 去重）；可覆写 `capabilities()` 声明能力。
2. **注册到工厂**：在 `scripts/providers/__init__.py` 的 `build_factory()` 里加一行：
   `f.register('<name>', XxxAdapter, {'root': 默认路径})`。

工厂按注册顺序造实例，`collect_all()` 统一跑探测/采集/meta 组装，`--only` 按名字过滤——
都不用改。测试可自建 `AdapterFactory()` 实例注入 `collect_all(factory=...)`，不污染全局注册。

3. 用真实日志或格式一致的模拟日志验证解析，**不要只靠代码看起来对**。
