# Token 消耗看板（Lin Token Dashboard）

| 项目 | 内容 |
|---|---|
| 创建时间 | 2026-12-03 11:20:18 |
| 最后修改时间 | 2026-12-04 07:11:15 |
| 当前版本 | V_1.5 |
| 适用对象 | 使用 AI Agent（WorkBuddy / CodeBuddy / DSH / Trae / Codex / Claude Code / Qoder）的个人开发者与小团队 |
| 核心目标 | 把多个 AI Agent 的真实 Token 消耗汇总成一张可离线查看的单文件看板，用于用量追踪与成本审计 |
| 文档简述 | 说明项目定位、支持范围、运行方式、目录结构、数据口径与扩展方法 |

## 文档大纲

1. [项目简介](#项目简介)
2. [安装提示词](#安装提示词)
3. [功能特性](#功能特性)
4. [支持范围](#支持范围)
5. [环境要求](#环境要求)
6. [快速开始](#快速开始)
7. [常用参数](#常用参数)
8. [目录结构](#目录结构)
9. [数据与口径](#数据与口径)
10. [界面说明](#界面说明)
11. [扩展新 Agent](#扩展新-agent)
12. [隐私与离线能力](#隐私与离线能力)
13. [已知限制](#已知限制)
14. [版本记录](#版本记录)

## 项目简介

本项目（Skill 名 `lin-token-dashboard`）扫描这台机器上 AI Agent 的会话日志，把真实 usage 汇总成一张单文件 HTML 看板。双击就能看，不用联网，数据也不上传。

看板能统计的东西：

- 总量与趋势：合计 Token、日均用量、按天走势、环比变化。
- 调用情况：调用次数、会话数、输入输出比、单次请求大小分布（含 50% / 90% 分位）。
- 缓存与成本：缓存命中率（整体、按模型、单条请求）、官方实际积分、积分折算金额、同量 API 直购价。
- 时间规律：24 小时时段分布、按周几 × 小时的活跃热力图；单日模式可以看 20 分钟粒度。
- 排名：Agent 之间对比、模型消耗排行、项目消耗排行、Skill 调用排行。
- 下钻：项目 → 会话 → 逐条请求，能看到模型、Token、缓存率、积分、耗时和成功失败。
- 其他：思考 Token、失败请求、AI 耗时、上下文构成（系统提示 / 对话 / 工具 / MCP / Skills）。
- 范围筛选：近 7 / 30 / 90 天、全部，或指定某一天。

所有数字都来自日志里的真实 usage。拿不到的字段显示「—」，不估算，也不拿 0 冒充。

## 安装提示词

按下面对应的一整段提示词，直接粘给正在使用的 AI Agent，让它把本 Skill 装进对应目录并跑通一次。提示词里已包含来源地址、目标目录约定与冒烟验证步骤。

来源地址（两个仓库内容一致，GitHub 不可达时用 Gitee 备用）：

- 主地址：`https://github.com/wordyhuang/lin-token-dashboard-skill.git`
- 备用地址：`https://gitee.com/wordy_huang/lin-token-dashboard-skill.git`

**Trae CN / Trae 国际 / WorkBuddy / DSH**

```text
请把 Skill 安装到本机的全局 skills 目录，步骤：
1. 克隆 https://github.com/wordyhuang/lin-token-dashboard-skill.git 到临时目录；若该地址连不上，改用备用地址 https://gitee.com/wordy_huang/lin-token-dashboard-skill.git（两个仓库内容一致）；
2. 删除克隆产生的 .git 目录，把整个目录搬到本产品的 skills 根目录，目录名固定为 lin-token-dashboard（Trae CN 用 ~/.trae-cn/skills/，Trae 国际用 ~/.trae/skills/，WorkBuddy 用 ~/.workbuddy/skills/，DSH 用 ~/.dsh/skills/）；
3. 校验 SKILL.md 存在、frontmatter 的 name 与目录名一致；
4. 用脚本跑一次冒烟：python <安装目录>/scripts/gen_dashboard.py --out <当前工作区>/token-dashboard.html --quiet，报告合计 Token、会话数与采集到的 Agent 列表；
5. 只搬运文件，不要改写仓库内任何内容；若目标目录已存在，先报告再询问是否覆盖。
```

**Claude Code / Codex CLI**

```text
请安装 Skill「lin-token-dashboard」：克隆 https://github.com/wordyhuang/lin-token-dashboard-skill.git 到临时目录（连不上时改用备用地址 https://gitee.com/wordy_huang/lin-token-dashboard-skill.git），去掉 .git 后整体移动到本产品的 skills 目录（Claude Code 默认 ~/.claude/skills/，其他产品用各自的 skills 目录），目录名固定为 lin-token-dashboard。完成后校验 SKILL.md 的 frontmatter name 与目录名一致，并运行 python <安装目录>/scripts/gen_dashboard.py --out token-dashboard.html --quiet 确认能生成看板。不要修改仓库内文件内容；目标目录已存在时先询问是否覆盖。
```

**手动安装（任意环境）**

```bash
# 主地址
git clone --depth 1 https://github.com/wordyhuang/lin-token-dashboard-skill.git <本产品 skills 目录>/lin-token-dashboard

# 备用地址（GitHub 不可达时）
git clone --depth 1 https://gitee.com/wordy_huang/lin-token-dashboard-skill.git <本产品 skills 目录>/lin-token-dashboard
```

验证装好没有：

```bash
python <安装目录>/scripts/gen_dashboard.py --out token-dashboard.html --quiet
```

能正常输出数字即安装成功；若提示一个受支持 Agent 都没找到，说明本机尚未产生任何受支持 Agent 的日志，不是安装问题。

## 功能特性

- 自动探测本机装了哪些 Agent，逐个采集。只找到会话、没有 Token 的 Agent 会标注「无 token 数据」。
- 两种界面：默认是工作台（左侧栏 + 总览 + 每个 Agent 的详情页），也可以用 `--ui legacy` 回到原来的单页看板。
- 总览看跨 Agent 汇总，详情页看单个 Agent 的独立口径，两边共用同一套筛选范围。
- 图表全部用原生 SVG / HTML 画，无外部依赖；Vue 和组件库也内嵌在 HTML 里。
- 桌面、平板、手机都有对应的布局，不会横向溢出。
- `--archive` 按日期留历史快照，`--offline` 断网也能生成。

## 支持范围

| Agent | 接入方式 | 数据源 | Token 能力 | 积分 |
|---|---|---|---|---|
| **WorkBuddy** | 内置适配器 | `~/.workbuddy/projects/**/*.jsonl` | 请求级 | ✅ 真实 |
| **CodeBuddy** | 内置适配器（官方文档格式） | `~/.codebuddy/projects/**/*.jsonl` | 请求级（与 WorkBuddy 同格式） | ❌ |
| **DSH**（DeepSeek Harness） | 内置适配器 | `~/.dsh/sessions/**/session.v4.jsonl.zstd` | 请求级 | ❌ |
| **Trae CN / SOLO** | 内置适配器（本地库直读） | `%APPDATA%/Trae CN/ModularData/ai-agent/database.db` | 请求级（SQLCipher 页级解密） | ❌ |
| **Codex CLI** | 内置适配器（公开格式） | `~/.codex/sessions/**/rollout-*.jsonl` | 累计值差分后请求级 | ❌ |
| **Claude Code** | 内置适配器（公开格式） | `~/.claude/projects/**/*.jsonl` | 请求级 | ❌ |
| **Qoder / Qoder CN** | 内置适配器（公开格式） | `%APPDATA%/<Qoder\|QoderCN>/SharedClientCache/cache/db/local.db` | IDE 数据库请求级 | ❌ |

补充说明：

- Trae 的 token 直接读本地 SQLCipher 库（`ModularData/ai-agent/database.db`），按 B-tree 页级解密，请求级，**不依赖 TokenTracker**。
- CodeBuddy 与 WorkBuddy 同属一条 CLI 产品线，项目目录与转录格式一致，解析逻辑复用 WorkBuddy；按官方文档实现，本机尚未产生会话，首次实机使用后建议核对数值。
- `scripts/providers/trae_native.py` 是默认注册的 Trae 适配器；`trae_db.py`（Node 桥接）与 `trae.py`（仅会话）为可选降级方案。
- 各 Agent 的日志字段位置与口径陷阱详见 [providers.md](references/providers.md)。

## 环境要求

- **Python 3.8+**，默认仅使用标准库。
- **DSH（可选）**：Python 3.14+ 使用标准库 `compression.zstd`；3.8–3.13 需 `pip install zstandard`，否则跳过 DSH 并提示。
- **Trae（可选）**：本机存在 `%APPDATA%/Trae CN/ModularData/ai-agent/database.db` 即可；Windows 用系统 CNG 做 AES 解密，非 Windows 需 `pip install cryptography`。
- **Node.js（仅当启用 `trae_db.py` 请求级读取时）**：使用 PATH 中的 `node`。

## 快速开始

在项目根目录执行：

```bash
# 生成看板（默认输出 ./token-dashboard.html，工作台界面）
python scripts/gen_dashboard.py

# 指定输出路径并留存当日快照
python scripts/gen_dashboard.py --out token-dashboard.html --archive
```

生成后直接用浏览器打开 `token-dashboard.html` 即可，无需服务器。

首次运行会逐个打印探测结果；一个受支持 Agent 都没找到时脚本会报错退出并说明原因。

## 常用参数

| 参数 | 作用 |
|---|---|
| `--out <路径>` | 输出 HTML 路径（默认 `token-dashboard.html`） |
| `--archive` | 生成后按日期另存快照到 `history/`，同日多次运行自动加 `-2`、`-3` 后缀 |
| `--archive-dir <目录>` | 自定义快照目录（默认 `<输出文件所在目录>/history`） |
| `--projects <目录>` | 覆盖 WorkBuddy 日志目录（默认 `~/.workbuddy/projects`） |
| `--only <agent列表>` | 只采集指定 Agent，逗号分隔，如 `workbuddy,codebuddy,dsh,trae` |
| `--offline` | 跳过联网抓价，只用本地缓存/内置表 |
| `--json-data <路径>` | 只导出采集数据 JSON，不渲染 HTML（排查数据问题用） |
| `--template <路径>` | 指定其他模板文件（仅影响 `--ui legacy`） |
| `--ui <wd\|legacy>` | 界面风格：`wd`=工作台（默认），`legacy`=原单页看板 |
| `--quiet` | 只输出结果数字，不打印逐 Agent 采集过程 |

## 目录结构

```text
LinTokenDashboardSkill/
├── SKILL.md                        Skill 主文档：执行步骤、能力说明、口径与注意事项
├── readme.md                       本文件：面向人的项目说明
├── token-dashboard.html            默认生成的看板（单文件，可直接打开）
├── assets/
│   ├── dashboard_template.html     原单页看板模板（legacy，占位符 __DATA__）
│   ├── dashboard_template_v2.html  工作台页骨架与样式（占位符 __CSS__ / __JS_VENDOR__ / __DATA__ / __APP_JS__）
│   ├── dashboard_app.js            工作台应用层：数据派生、侧边栏、Vue 组件与全部图表
│   └── vendor/                     Vue3 / Element Plus / Icons / WorkDesktop UMD 与主题 CSS
├── scripts/
│   ├── gen_dashboard.py            主入口：采集 → 定价 → 聚合 → 注入模板 → 写 HTML
│   ├── aggregate.py                聚合层：跨 Agent 汇总、会话打包、项目维度、覆盖说明
│   ├── pricing.py                  计费口径：倍率、积分单价、模型牌价、逐模型回归
│   ├── scan.py                     旧版单 Agent 扫描器（保留兼容，非主链路）
│   ├── membership.json             会员套餐/积分单价缓存
│   ├── multipliers.json            模型倍率缓存
│   ├── prices.json                 模型牌价缓存
│   └── providers/                  适配器目录（一个 Agent 一个适配器）
│       ├── __init__.py             工厂构建 + 采集编排
│       ├── base.py                 UsageAdapter 抽象基类、统一记录结构、工具函数
│       ├── factory.py              AdapterFactory 工厂（注册 / 造实例 / only 过滤）
│       ├── workbuddy.py            WorkBuddy 适配器
│       ├── codebuddy.py            CodeBuddy 适配器（复用 WorkBuddy 解析，官方文档格式）
│       ├── dsh.py                  DSH 适配器
│       ├── codex.py                Codex CLI 适配器
│       ├── claude.py               Claude Code 适配器
│       ├── qoder.py                Qoder / Qoder CN 适配器
│       ├── trae_native.py          Trae（本地 SQLCipher 库直读，默认注册）
│       ├── trae_db.py              Trae 请求级数据库读取器（可选，需 Node）
│       ├── trae_db_reader.js       trae_db.py 的 Node 桥接器
│       └── trae.py                 Trae 降级版（仅会话，可选适配器）
├── references/
│   └── providers.md                各家日志格式与采集能力矩阵
├── history/                        --archive 生成的历史快照
└── _mock/                          模拟日志，供 Codex / Claude 适配器验证
```

修改建议：

- 改工作台界面：动 `assets/dashboard_app.js` 与 `assets/dashboard_template_v2.html`。
- 改原版单页看板：动 `assets/dashboard_template.html`。
- 改某家数据口径：动 `scripts/providers/<agent>.py`。
- 改跨 Agent 汇总逻辑：动 `scripts/aggregate.py`。
- 模板与数据彻底分离，数据通过占位符注入。

## 数据与口径

- **统一记录字段**：`tt` 总量 / `it` 总输入（含缓存）/ `ot` 输出 / `ch` 缓存命中（`it` 子集）/ `cw` 缓存写入 / `th` 思考 Token / `credit` 平台积分 / `dur` 端到端耗时 / `ok` 成功标记。
- **`None` 与 `0` 严格区分**：`None` 渲染为「—」表示拿不到；`0` 表示真实为 0。
- **积分**：只有 WorkBuddy 有逐请求真实 `credit`；其他 Agent 一律 `None`，不估算。
- **模型名归一化**：把 `glm-5-3-flash` 这类「数字-数字」之间的连字符改为点，去重并与官方倍率/价目表对齐。
- **耗时**：WorkBuddy 用 baggage `client_send_time` 到最后一条记录的时间差（只挂末条，避免多 step 重复计时）；DSH 用 `step/start → step/end`。
- **失败请求**：WorkBuddy `acp-terminal-state.stopReason` 为 `error` / `cancelled` 的请求，按 `conversation_request_id` 回填到该请求的全部 LLM 调用。
- **会话标题**：优先平台 `ai-title`，其次用户消息提取，最后兜底「(无标题会话)」。
- **官方积分**：直接汇总日志中平台回传的真实 `credit`；免费模型该字段为 0 属正常。
- **积分回归**：按模型独立拟合 `credit = a×未命中输入 + b×输出 + g×命中缓存`，样本 ≥30 才回归。
- **价格来源（三级回退）**：实时抓官方文档/套餐页 → 本地 `scripts/*.json` 缓存 → 脚本内置兜底表。抓取失败不影响看板可用，只影响单价标注来源。

## 界面说明

**工作台界面（默认 `--ui wd`）**

- **侧边栏**：品牌区、「总览」（带全量 Token 数）、「已安装 Agent」分组（语义色点 + 窗口内 Token 数）、可折叠的「未安装 N 个」列表、生成时间。
- **总览视图**：12 卡 KPI、消耗趋势 + Agent 分布、项目排行（三级下钻）、时段分布、单次请求分布、每日用量构成、活跃热力图、上下文构成、积分消耗 TOP。
- **Agent 详情视图**：该 Agent 独立口径的 10 卡 KPI、趋势 + 模型 Top 10、项目分布 + 时段分布、会话明细（可下钻请求表）、活跃热力图、每日构成 + 积分 TOP（无积分时降级为上下文构成）、单次请求分布、Adapter 信息表（来源路径 / 状态 / 会话记录 / 能力）。
- **筛选**：近 7 / 30 / 90 天 / 全部；范围变化时总览与详情页同步刷新。

**原版单页看板（`--ui legacy`）**

11 卡 KPI + 跨 Agent 对比条 + 项目/会话/请求下钻 + 热力图 + 0-24 时分布 + 每日堆叠 + 分布图 + 积分双榜 + 深浅色切换 + 自定义日期区间。

**响应式断点**：≥1180px 侧栏 236px + KPI 6 列；≤1180px 单栏 + KPI 4 列；≤900px 侧栏收窄并隐藏数值；≤800px 详情 KPI 2 列；≤640px 改上下布局，侧栏转为横向滚动条目。

## 扩展新 Agent

采集层采用 Factory + Adapter 模式，新增 Agent 只需两步。

**第一步：编写适配器**（`scripts/providers/` 下新建文件）

继承 `UsageAdapter`（旧名 `Collector` 为兼容别名），实现：

- `detect()`：判断该 Agent 的数据源是否存在。
- `collect()`：返回 `(records, sessions, notes)`，字段严格遵守统一口径 `it` / `ot` / `ch` / `cw` / `th` / `credit` / `dur` / `ok`。
- 可选：`ctx`（上下文构成）、`sessions_total`（权威会话数）、`sid_is_session=False`（sid 非会话时阻止按 sid 去重）、覆写 `capabilities()` 声明能力。

**第二步：注册到工厂**（`scripts/providers/__init__.py`）

```python
def build_factory():
    f = AdapterFactory()
    f.register('workbuddy', workbuddy.WorkBuddy, {'root': workbuddy.WORKBUDDY_ROOT})
    # ...
    f.register('<name>', XxxAdapter, {'root': 默认路径})
    return f
```

注册后自动纳入采集、筛选与看板展示，无需修改 `collect_all()`、入口或前端。建议用真实日志或格式一致的模拟日志验证解析结果，不要只凭代码看起来正确。

## 隐私与离线能力

- 数据全部来自本地日志，不上传、不外发，生成物是本地 HTML 文件。
- 唯一联网动作是生成时抓官方倍率页、套餐页与 LiteLLM 价目表；失败自动回退本地缓存。
- 使用 `--offline` 可完全跳过联网，断网环境同样可用。
- Trae 由 `trae_native.py` 直接读本地加密库：只按需解密相关 B-tree 页并叠加 WAL，全程内存完成，不生成明文副本、不上传。

## 已知限制

- **「请求」指标口径**：KPI 中的「请求」实际是 LLM 调用次数；真实用户请求需按 `conversationRequestId` 去重。
- **AI 耗时采样偏少**：只有日志中带完整发送/结束时间的请求才计入，属日志本身限制。
- **Trae 精度**：`trae_native.py` 为请求级（逐 turn），约 9 秒/次；旧 `trae_db.py` 仍可作为可选降级。
- **公开格式适配器**：Codex CLI、Claude Code、Qoder / Qoder CN 按公开格式实现，首次在真实环境使用后建议核对数值；CodeBuddy 按官方目录与转录格式实现（本机无会话数据，未实机验证）。
- **抓取链路脆弱**：官网结构改版会导致实时抓价失效，脚本会降级到缓存/内置表，此时单价/倍率来源标注会显示「本地缓存」。
- **无秒级实时**：每次运行全量重采并覆盖写出单个 HTML；如需每次打开现算，需另建本地常驻服务，不在本脚本范围内。

## 版本记录

### V_1.5（2026-12-04）

- 项目简介改为直接列出看板能统计的内容，覆盖总量、调用、缓存与成本、时间规律、排行、下钻与筛选范围。
- 功能特性去掉与简介重复的指标清单，只保留探测、界面、下钻、响应式、快照与离线这些能力说明。
- 相较 V_1.4：语言更简洁直白，删掉了宣传性表述。

### V_1.4（2026-12-03）

- 在「安装提示词」中补充 Gitee 备用地址，主地址与备用地址并列列出，两仓库内容一致。
- 各 Agent 提示词均加入「主地址连不上时改用备用地址」的回退说明。
- 手动安装命令改为主地址、备用地址两条。

### V_1.3（2026-12-03）

- 新增「安装提示词」章节，置于文档靠前位置（项目简介之后），提供 Trae / WorkBuddy / DSH / Claude Code / Codex 及手动安装的可用提示词。
- 提示词包含来源地址、各产品 skills 目录约定、目录名约束、冒烟验证命令与覆盖冲突处理要求。
- 文档大纲同步调整。

### V_1.2（2026-12-03）

- 新增 CodeBuddy 适配器（`scripts/providers/codebuddy.py`）：读取 `~/.codebuddy/projects/**/*.jsonl`，复用 WorkBuddy 解析；按官方文档实现，本机未产生会话，待实机验证。
- 修正 Trae 支持行：数据源改为本地 SQLCipher 库直读（请求级），移除已废弃的 TokenTracker 队列描述。
- 同步支持表、目录树、已知限制与参数说明。

### V_1.1（2026-12-03）

- README 调整为纯说明性与指导性文档，移除安装状态、实测结论与开发过程产物等状态性内容。
- 支持范围表改为「接入方式 / 数据源 / Token 能力 / 积分」的通用能力说明。

### V_1.0（2026-12-03）

- 首版 README，覆盖项目定位、支持范围、环境要求、快速开始、参数、目录结构、数据口径、界面、扩展方法与已知限制。
- 相较上一版本：此前无 README，本次为首次创建。
