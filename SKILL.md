---
name: lin-token-dashboard
display_name: Token 消耗看板（Lin）
description: 扫描本机所有主流 AI Agent（WorkBuddy / CodeBuddy / DSH / Codex / Claude Code / Trae）的日志与本地用量队列，生成跨 Agent Token 消耗看板（单文件离线 HTML，含跨 Agent 对比、KPI / 热力图 / 0-24 时分布 / 项目排行 / 三级下钻，桌面与手机自适应）。Trae 直接解密本地 SQLCipher 库读取逐请求用量（无需 TokenTracker）。当用户想查看自己的 token 用量、消耗统计、成本审计、多 Agent 用量对比时使用，例如"看看我的 token 用量""token 审计""生成本月消耗看板""各个 agent 用了多少"。
agent_created: true
version: 2.1.0
author: wordyhuang
---

# Token 消耗看板（Lin）

扫描本机所有主流 AI Agent 的会话日志，生成一张请求级真实 usage 的 Token 消耗看板。单文件自包含 HTML，离线可看，无外部依赖，桌面与手机自适应。

**支持范围（真实能力，不是承诺）**：WorkBuddy、DSH 请求级 token 实测可读；CodeBuddy 与 WorkBuddy 同属一条 CLI 产品线，按官方目录与转录格式实现（复用 WorkBuddy 解析，本机尚未产生会话，待实机验证）；Codex CLI、Claude Code 按公开格式实现（本机未装，模拟数据验证）；Qoder / Qoder CN 的 IDE 数据库有完整 token（`chat_message.token_info`，prompt 含缓存），CLI 与桌面端转录按 credits 计费、token 全 0 只贡献会话（本机未装，模拟数据验证）；Trae 的 token 存在本地 SQLCipher 库 `ModularData/ai-agent/database.db`，由 `trae_native.py` 按 B-tree 页级解密直读（请求级，6.2 亿 token / 621 会话），不依赖 TokenTracker。详细格式与口径见 `references/providers.md`。

## 执行步骤

1. **运行生成脚本**（`scripts/` 与 SKILL.md 同目录，用绝对路径调用）：

   ```
   python <skill目录>/scripts/gen_dashboard.py --out <工作区>/token-dashboard.html
   ```

   - 默认输出 `token-dashboard.html` 到当前目录。脚本自动探测本机装了哪些 agent，逐个采集；探测到会话但无 token 的 agent 会标注「无 token 数据」，不拿 0 冒充。
   - Python 3.8+，默认仅标准库。DSH 的 zstd 日志在 Python 3.14+ 用标准库 `compression.zstd`；3.8–3.13 需 `pip install zstandard`，否则跳过 DSH 并提示。
   - 一个 agent 都没找到时脚本报错退出，告知用户本机可能未使用过任何受支持的 agent。

2. **展示结果**：打开生成的 HTML，口头汇报关键数字：合计 token、日均、会话/轮次、输入输出比、缓存命中率、**官方实际积分**、TOP 模型。

3. **首次使用建立固定入口 + 每日自动刷新（标准交付物，勿遗漏）**：客户端左侧导航栏无法加自定义入口（官方无此机制），"随时一键看最新看板"靠**资料库固定页面 + 定时自动化**实现：
   - **固定入口**：首次生成后，用内置「资料库」skill 的 `page/import_html.py` 把 HTML 导入为在线页面（`--file-name "Token看板 <YYYY-MM-DD>.html"`，默认落「我的文档」），**记录返回的 `node_block_id`**。此后每次刷新对**同一节点**做两步：① `import_html.py --node-block-id <该id>` 重导入覆盖（同一节点新版本，链接不变；实测**重导入传 `--file-name` 不会改节点标题**）；② `space_api.py space.workspace.rename-node --node-id <该id> --title "Token看板 <当天YYYY-MM-DD>"` 更新日期标题。
   - **日期标题即健康信号**：标题日期 = 最近一次成功刷新日。日期落后说明当天自动化没跑成，用户一眼可判断。固定入口即「资料库 → 我的文档 → Token看板 <日期>」。
   - **每日自动刷新自动化**：固定入口建好后**主动创建**循环自动化（无需再问用户）：
     - **名称**：`Token看板每日刷新`
     - **计划**：每天 09:00
     - **内容**：① 重跑 `gen_dashboard.py` 输出到同一固定路径；② 走资料库 skill 鉴权后对固定节点做"重导入覆盖 + `rename-node` 更新日期标题"；③ 打开本地看板并汇报关键数字（合计 token、官方实际积分、TOP 模型），附固定入口链接；失败时报错并最多重试 2 次，不要用旧文件冒充新看板，**失败当天不改标题日期**。
     - **防重复**：创建前先列出已有自动化，已存在同功能刷新任务就改用它，不要建第二个。
   - **防堆积（硬规则）**：整个生命周期**只允许存在一个**「Token看板」page 节点。每日同步一律"重导入覆盖 + rename-node"，**绝不新建节点**。重导入失败或 `node_block_id` 失效（节点被用户手动删除）时，**禁止**用"新建节点"兜底（会一天一个越堆越多，资料库无删除节点的正式 Agent API，堆了无法自动清理）——必须报告用户等指示。每次同步成功后可 `space.searcher.search-nodes` 搜"Token看板"自查，发现多个同名节点须提醒用户清理。
   - **注意**：`node_block_id` 按用户隔离，必须用**该用户本人**首次导入返回的 id；自动化 prompt 里要写全脚本绝对路径、输出路径、`node_block_id` 与资料库命令，保证无人值守可执行。

## 脚本结构

```
scripts/gen_dashboard.py   主入口：多 agent 采集 → 定价 → 聚合 → 注入模板 → 写 HTML
scripts/providers/         适配器目录，一个 agent 一个适配器（Adapter 模式）
  base.py                  UsageAdapter 抽象基类 + 统一记录结构 + 工具函数（口径/时间/zstd）
  workbuddy.py             WorkBuddy（实测）
  codebuddy.py             CodeBuddy（官方文档格式，复用 WorkBuddy 解析，本机未产生会话）
  dsh.py                   DSH（实测，zstd 解压）
  codex.py                 Codex CLI（公开格式，累计值差分）
  claude.py                Claude Code（公开格式，缓存三字段）
  qoder.py                 Qoder / Qoder CN（IDE 的 SQLite 有真实 token；CLI 转录仅会话）
  trae_native.py           Trae（本地 SQLCipher 库直读，请求级，零第三方依赖）
  trae.py                  Trae 降级版（仅会话数，可选）
  factory.py               AdapterFactory 工厂：注册 / 造实例 / only 过滤（Factory 模式）
  __init__.py              build_factory() 内置注册 + collect_all() 编排（探测/采集/meta）
scripts/aggregate.py       聚合层：跨 agent 汇总、会话打包、项目维度、覆盖说明
scripts/pricing.py         计费口径：倍率、积分单价、模型牌价、逐模型回归
scripts/scan.py            旧版单 agent 扫描器（保留兼容，非主链路）
assets/dashboard_template.html    原单页看板模板（legacy，占位符 __DATA__）
assets/dashboard_template_v2.html 工作台页模板（wd，占位符 __CSS__ / __JS_VENDOR__ / __DATA__ / __APP_JS__）
assets/dashboard_app.js           工作台版应用层：数据派生 derive() + 侧边栏 + Vue 组件 + 全部图表
assets/vendor/                    Vue3 / Element Plus / Icons / WorkDesktop UMD 与主题 CSS（2.2MB，构建时内嵌进 HTML）
references/providers.md    各家日志格式与采集能力矩阵
scripts/*.json             离线缓存（倍率 / 牌价 / 会员单价）
```

改工作台界面只动 `assets/dashboard_app.js` + `assets/dashboard_template_v2.html`；改原版看板动 `dashboard_template.html`；改某家数据口径动对应 `scripts/providers/<agent>.py`；改跨 agent 汇总动 `aggregate.py`。模板与数据彻底分离。

**新增一个 agent 的接入（两步）**：① 在 `providers/` 新建适配器类，继承 `UsageAdapter`（旧名 `Collector` 仍兼容），实现 `detect()` 与 `collect()`，把源格式翻译成统一记录；② 在 `providers/__init__.py` 的 `build_factory()` 里加一行 `f.register('<name>', XxxAdapter, {'root': ...})`。不用改 `collect_all()`、入口或看板——工厂按注册顺序自动纳入采集与筛选。

## 常用参数

| 参数 | 作用 |
|---|---|
| `--out <路径>` | 输出 HTML 路径 |
| `--archive` | 生成后按日期另存一份快照到 `history/` 目录（默认在输出文件同级），同日多次运行自动加 `-2`、`-3` 后缀不覆盖。想留历史趋势用这个 |
| `--archive-dir <目录>` | 自定义快照目录（默认 `<输出文件所在目录>/history`） |
| `--projects <目录>` | 覆盖 WorkBuddy 日志目录（默认 `~/.workbuddy/projects`） |
| `--only <agent列表>` | 只采指定 agent，逗号分隔，如 `workbuddy,codebuddy,dsh` |
| `--offline` | 跳过全部联网抓取，只用本地缓存/内置表（断网或不想等抓取时用） |
| `--json-data <路径>` | 只导出采集数据 JSON，不渲染 HTML（排查数据问题用） |
| `--template <路径>` | 指定其他模板文件 |
| `--ui <wd\|legacy>` | 界面风格。默认 `wd` = WorkDesktop-AI 工作台（左侧自建侧边栏：总览 + 每个已装 Agent，点 Agent 进详情页）；`legacy` = 原单页看板。依赖全部内嵌，仍是单文件离线可用 |
| `--quiet` | 只输出结果数字，不打印逐 agent 采集过程 |

## 看板能力

默认界面（`--ui wd`）是 WorkDesktop-AI 工作台页：`wd-panel` 作内容容器，左侧是自建侧边栏（不套 `wd-station` 外框架），两个视图。

**侧边栏**：顶部品牌 + 「总览」项（带全量 Token 数）+ 「已安装 Agent」分组（每行一个 Agent，带语义色点与窗口内 Token 数，点击进该 Agent 详情页）+ 可折叠的「未安装 N 个」列表（读 `_absent`，来自 meta 而非 `agents`）+ 底部生成时间。

**总览视图**（11 个 `wd-panel`，主列 + 340px 侧列四行配对）

- KPI 12 卡（6 列 2 行）：合计 Token（含环比）/ 日均 / 调用与会话 / 输入输出比 / 缓存命中率 / 思考 Token / AI 耗时 / 失败请求 / 官方积分（含环比）/ 积分折算 / 同量 API 直购 / 使用工具
- 消耗趋势折线（原生 SVG，日粒度）+ Agent 分布卡（点行进详情，**卡上数字恒为全量口径**，不随视图归零）
- 项目消耗排行（Top 8，可搜索 / 按 Token 或请求数排序）→ 点项目进会话列表 → 点会话进请求明细表（三级下钻，面包屑返回）
- 时段分布：24 根按模型堆叠柱（HTML 实现，窄栏也可读）+ 6 条图例
- 单次请求分布：每模型一条密度曲线，标 50% / 90% 分位 + 底部占比条
- 每日用量构成：模型堆叠柱 + Top5 模型卡（点击高亮单模型，其余变灰）
- 活跃热力图：日 × 20 分钟（45 天，超出高度滚动）
- 上下文构成：systemPrompt / conversation / tools / mcp / skills 占比
- Skill 使用：按 Skill 调用次数排行（Top 12，全屏看全部），附覆盖会话 / 涉及请求 / 最近使用 / Agent；名称可点击，弹出介绍弹窗（中文/英文描述、版本、来源、本地路径、允许工具 + 该 Skill 的调用统计）
- 积分消耗 TOP：按模型 / 按项目双栏

**Agent 详情视图**（该 Agent 独立口径，8 段面板）

- KPI 10 卡（5 列 2 行）：去掉「积分折算」「使用工具」（单 Agent 口径下无意义），其余同总览
- 消耗趋势 + 模型排行 Top 10
- Skill 使用（该 Agent 的 Skill 调用排行，口径与窗口同步）
- 项目分布（该 Agent 在各项目的用量）+ 时段分布
- 会话明细（限高 356px 滚动，点会话进请求明细表，含耗时列）+ 活跃热力图
- 每日用量构成 + 积分 TOP（该 Agent 无积分时自动降级为上下文构成）
- 单次请求分布
- Adapter 信息表：来源路径（`src`，采集器 `source()` 上报）、采集状态、会话 / 记录、token 能力、积分能力、会话 ID 语义

**筛选与范围**：近 7 / 30 / 90 天 / 全部 / **单日** / **自定义区间**（右上角 `el-date-picker` 双日历，含本月 / 上月 / 下月快捷选项）。范围变化时总览与所有详情页同步刷新（派生数据一次遍历算完并按 `range|day|agent` 缓存，自定义区间的 day 为 `开始~结束`，无模块级可变 state）。

**单日模式**：切到「单日」后在顶栏出现 `‹ 前一天 | 日期选择 | 后一天 › | 今天`，键盘 `←` / `→` 同样可翻日（项目搜索框内不抢键；日历弹层打开时方向键归日历，关闭后焦点仍留在日期框也能翻页）。默认落点是最近一个有数据的日期，翻页边界自动限定在「最早一条记录 ~ 今天」，到头即禁用；切走再切回会保留上次选中的日期；环比自动对比前一日。该模式下趋势图按 24 小时铺开（X 轴固定 00/06/12/18）、每日构成改为「小时用量构成」、热力图改为「小时 × 20 分钟」（24 行 × 3 列，避免单行 72 格被拉成一条细线）、「日均」卡换成「当小时峰值」。

**行内等高**：同一行左右两块面板用 `align-items:stretch` 强制等高（早期用 `start` 会让短面板底边悬空、下方留白，例如「模型排行」比「消耗趋势」矮 85px）。等高只对齐边框，内容仍贴顶自然排布。≤1180px 降为单列后不再强求等高。

**响应式**：≥1180px 侧栏 236px + KPI 6 列；≤1180px 内容单栏 + KPI 4 列；≤1000px 顶栏右区块换行占满整行；≤900px 侧栏收窄 176px 并隐藏数值；≤800px 详情 KPI 降 2 列（5 列会把 100px 宽卡片的数值裁掉）；≤640px 改上下布局，侧栏转成一行横向滚动条目（不吃屏高）、KPI 2 列、隐藏占比列，单日翻页另起一行；≤420px 收紧范围按钮内边距防顶穿。

`--ui legacy` 保留原单页看板：11 卡 KPI + 跨 Agent 对比条 + 项目/会话/请求下钻 + 热力图 + 0-24 时山脊 + 每日堆叠 + 分布图 + 积分双榜 + 深浅色切换 + 自定义日期区间。功能完全保留，未受新版影响。

## 数据与口径说明

- **数据源**：自动探测所有受支持 agent 的日志（位置与格式见 `references/providers.md`）。WorkBuddy 取 `providerData.rawUsage / usage`；深层子代理日志自动归属父会话。CodeBuddy 与 WorkBuddy 同格式，复用同一套解析。DSH 解压 zstd 取 `data.usage`；Codex 对累计 token 做差分；Claude Code 汇总缓存三字段。
- **统一口径**：`it` = 总输入含缓存，`ch` 是其中命中部分（不额外加到 `tt`）。DSH 的 `inputTokens` 是未命中部分，Claude Code 的 `input_tokens` 不含缓存，两者都在采集器里归一化；漏掉这步缓存命中率必错。
- **积分口径**：只有 WorkBuddy 有逐请求真实 `credit`；其他 agent 一律 `None`，看板显示「—」，不用估算值冒充（CodeBuddy 复用该解析，若日志带 `credit` 会照实采集，本机暂无样本）。这是成本审计的底线。
- **模型名归一化**：日志里同一模型存在多种写法（`glm-5-3-flash` 与 `glm-5.3-flash`），`base.norm_model` 把「数字-数字」之间的连字符改成点，与官方价目/倍率表对齐。不做这步会导致同一模型被拆成多行、且倍率/牌价全部落到兜底值。
- **使用工具**：统计 `function_call` / `tool_use` / `tool/call` 的工具名去重数，随窗口过滤。旧版因 session id 截断长度不一致（采集器截 8 位、聚合层按 10 位匹配）导致工具统计永远为 0，已修。
- **Skill 使用**：采集器把 `Skill` 工具调用（WorkBuddy `function_call`、Claude `tool_use`、DSH `tool/call`）的参数解析成 Skill 名称，产出 `_skills` 事件（含秒级时间、会话、请求 ID、Agent 索引）。聚合在前端按窗口与 Agent 过滤后排行，口径为调用次数；面板右侧「涉及请求 Token」是该 Skill 被调用请求的整请求消耗，同一请求含多个 Skill 会重复计，**仅供参考、不可相加**。Claude Code 若安装同样统计；Trae 的 SQLCipher 库只投影 token/模型/时间，不含 Skill 明细。
- **Skill 介绍**：`scripts/skill_catalog.py` 汇总本机 Skill 元信息并注入 `DATA._skillInfo`——首选 WorkBuddy 的 `.skill-list-cache.json`（含 `description_zh` / `description_en` / `version` / `filePath` / `source` / `allowedTools`），再以固定根目录（`~/.workbuddy/skills`、`~/.workbuddy/plugins`、`~/.claude/skills`、`~/.dsh/skills`、`~/.trae-cn/builtin_skills`）下 `SKILL.md` 的 frontmatter 兜底。索引键同时登记 name / slug / overrideKey / 目录名，尽量匹配日志里的调用名；匹配不到时弹窗如实说明「本机未找到该 Skill 的定义文件」，不编造描述。
- **思考 token**：WorkBuddy `completion_thinking_tokens`、Claude `reasoning_tokens`、Codex `reasoning_output_tokens`，单独列出用于分析，通常已并入输出 token，不重复计入总量。
- **失败请求**：WorkBuddy `acp-terminal-state.stopReason` 为 `error` / `cancelled` 的请求标记失败，按 `conversation_request_id` 回填到该请求全部 LLM 调用。
- **AI 耗时**：优先用真实端到端数据——WorkBuddy 从 baggage `client_send_time` 到该 cid 最后一条记录的时间差（一个用户请求可能含多条 LLM 调用，只挂末条避免重复计时），DSH 用 `step/start → step/end`。实测只有少数请求带完整时间字段，所以采样数少，看板显示真实秒/分而非伪造的小时数。
- **上下文构成**：WorkBuddy `context-usage` 的 `usageByCategory` 累加，回答 token 花在 systemPrompt / conversation / tools / mcp / skills 哪一块，注入 `DATA._ctx`。
- **会话标题三级优先级**：① 平台 `ai-title` 的 `aiTitle`；② 用户消息提取（先剥 `<system-reminder>` 包装块，标签包装消息取 `summary` 属性，再剥首层标签取内文，取 42 字）；③ 兜底"(无标题会话)"。实测覆盖率 100%，勿回退到旧的"遇 `<` 开头即放弃"逻辑。
- **官方实际积分（主口径，最准）**：日志 `rawUsage.credit` 是平台逐请求回传的真实积分消耗，与 App 账单同源，直接汇总，无需估算。免费模型（Hy3/Hy4 限时免费期）该字段为 0，属正常。
- **官方计费公式（逐模型回归）**：`credit = a×未命中输入 + b×输出 + g×命中缓存`，每模型独立求系数（样本 ≥30 才回归），同模型内无倍率假设误差，实测 R² 普遍 ≥0.99。旧版"倍率 × 全局系数"单公式 R²≈0.47（受倍率表误差与促销时段污染），已废弃。结果注入 `DATA._fitModels`，注脚展示 TOP 模型实测积分率。**网上流传的"积分 = 总 Token ÷ 1M × 倍率"刻度偏小数十倍，不要采用。**
- **倍率来源（三级回退）**：① 生成时实时抓官方文档《选择模型》页（HTML 提取内容 JS 文件名 → 解析表格）；② 失败读 `scripts/multipliers.json`；③ 再失败用脚本内 `MULT_FALLBACK`。官方文档表常滞后于 App 内模型列表，用内置表补齐缺失项（官方值优先）。
- **积分价值锚点（实时抓取）**：从官方营销站抓会员套餐，折三档积分单价。**注意官网结构已变（2026-12）**：过去是 `personal-plans-*.js` chunk + `prices:{monthly:{price}}` 结构，现已改成路由 chunk 里平铺的 `plans:{pro:{title,price,priceUnit}}`，chunk 名变成 `index-*.js`。因此抓取**不靠文件名硬匹配**，而是扫路由 chunk 列表按内容特征定位（`pro:{title:"...",price:"¥N"`），命中后把 chunk 名写进缓存 `_chunk` 下次优先试。当前口径：¥58/月 / 2000 基础积分 = **0.029 元/积分**；年付按「省 20%」折为 0.0232。三级回退：实时抓取 → `scripts/membership.json` → 内置默认。
- **同用量 API 直购价（辅口径，三级价格源）**：口径为元/百万 token [输入, 输出, 缓存命中]。解析顺序：① 内置 `PRICE_DOM` 官方牌价表（国产 GLM/DeepSeek/Kimi/Qwen/豆包/混元/MiniMax/ERNIE/Yi + 常用国际 GPT/Claude/Gemini/Grok 档位）；② 未覆盖的第三方模型每次生成实时抓 LiteLLM 社区价目表（BerriAI/litellm，jsdelivr 镜像优先，覆盖 3900+ 模型，USD 按 `USD_CNY=7.2` 折算，key 需去提供商前缀归一化）；③ 失败回退 `prices.json` → 内置兜底价。

## 注意

- **想"随时看最新"？** 左侧导航栏是原生界面，无法加自定义入口。标准方案即第 3 步：资料库固定页面 + 每日 09:00 自动化。重导入需管理员及以上权限（本人名下页面默认满足，遇错误码 56161 见资料库 skill 引导）。需要秒级实时（每次打开现算）则需另装本地常驻服务（launchd + localhost HTTP），本脚本不负责这层。
- Windows 控制台为 GBK 时脚本已内置 UTF-8 输出保护，乱码不影响 HTML 生成。
- 数据完全来自本机日志，不外发；生成的是本地文件，不会自动上传。唯一联网动作是生成时抓官方倍率页/套餐页与 LiteLLM 价目表，失败自动回退，全程离线也可用（加 `--offline` 直接跳过）。
- 抓取链路随官网改版会失效，失效时脚本自动降级到缓存/内置表，看板仍可用，只是单价/倍率标注会显示"本地缓存"来源。看到来源变成缓存且日期很旧，说明需要更新 `pricing.py` 的抓取正则。
