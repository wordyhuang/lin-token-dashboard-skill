# Token 消耗看板（Lin Token Dashboard）

| 项目 | 内容 |
|---|---|
| 创建时间 | 2026-12-03 11:20:18 |
| 最后修改时间 | 2026-12-13 21:13:33 |
| 当前版本 | V_1.9 |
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

## 项目简介

**一张看板，看清你在所有 AI Agent 上的真实消耗。**

一个开发者往往同时在 WorkBuddy、Trae、Codex、Claude Code、Qoder 上消耗 Token。每个工具各记各的账，口径还不一致。到月底想算清总用量、找出最烧钱的项目、定位一次异常请求，通常得翻好几个地方，还得自己换算。

`lin-token-dashboard` 把这些分散的消耗收进同一张看板。

它直接读取本机会话日志里的真实 usage，不做估算，统一归一为输入、输出与缓存命中，再按项目、会话、请求逐级展开。输出是一份自包含的 HTML 文件，双击就能打开，断网也能看，数据始终留在本机。

![看板界面：工作台总览视图（示例数据）](assets/screenshot-dashboard.png)

*工作台总览视图，截图使用示例数据，不含本机真实用量。*

看板回答五类问题：

- 总量：合计 Token、日均、环比变化。
- 分布：Agent、模型、项目、Skill 四个维度的消耗排行。
- 成本：缓存命中率、官方积分、积分折算金额、同量 API 直购价。
- 时间：24 小时时段、周 × 小时热力图、单日 20 分钟粒度。
- 明细：项目 → 会话 → 请求逐级下钻，含模型、Token、缓存率、积分、耗时与成败。

适合按月核算 AI 成本、对比不同 Agent 的性价比、排查异常消耗的个人开发者与小团队。

字段缺失时显示「—」，不用 0 或估算值填补。

## 安装提示词

每个代码块是一段完整提示词，粘贴给 AI Agent 即可完成安装与一次验证。提示词已写明来源地址、目标目录、目录名约束和验证命令。

来源地址（两个仓库内容一致，GitHub 不可达时用 Gitee）：

- 主地址：`https://github.com/wordyhuang/lin-token-dashboard-skill.git`
- 备用地址：`https://gitee.com/wordy_huang/lin-token-dashboard-skill.git`

Trae CN / Trae 国际 / WorkBuddy / DSH：

```text
请把 Skill 安装到本机的全局 skills 目录，步骤：
1. 克隆 https://github.com/wordyhuang/lin-token-dashboard-skill.git 到临时目录；若该地址连不上，改用备用地址 https://gitee.com/wordy_huang/lin-token-dashboard-skill.git（两个仓库内容一致）；
2. 删除克隆产生的 .git 目录，把整个目录搬到本产品的 skills 根目录，目录名固定为 lin-token-dashboard（Trae CN 用 ~/.trae-cn/skills/，Trae 国际用 ~/.trae/skills/，WorkBuddy 用 ~/.workbuddy/skills/，DSH 用 ~/.dsh/skills/）；
3. 校验 SKILL.md 存在、frontmatter 的 name 与目录名一致；
4. 用脚本跑一次冒烟：python <安装目录>/scripts/gen_dashboard.py --out <当前工作区>/token-dashboard.html --quiet，报告合计 Token、会话数与采集到的 Agent 列表；
5. 只搬运文件，不要改写仓库内任何内容；若目标目录已存在，先报告再询问是否覆盖。
```

Claude Code / Codex CLI：

```text
请安装 Skill「lin-token-dashboard」：克隆 https://github.com/wordyhuang/lin-token-dashboard-skill.git 到临时目录（连不上时改用备用地址 https://gitee.com/wordy_huang/lin-token-dashboard-skill.git），去掉 .git 后整体移动到本产品的 skills 目录（Claude Code 默认 ~/.claude/skills/，其他产品用各自的 skills 目录），目录名固定为 lin-token-dashboard。完成后校验 SKILL.md 的 frontmatter name 与目录名一致，并运行 python <安装目录>/scripts/gen_dashboard.py --out token-dashboard.html --quiet 确认能生成看板。不要修改仓库内文件内容；目标目录已存在时先询问是否覆盖。
```

手动安装：

```bash
# 主地址
git clone --depth 1 https://github.com/wordyhuang/lin-token-dashboard-skill.git <本产品 skills 目录>/lin-token-dashboard

# 备用地址（GitHub 不可达时）
git clone --depth 1 https://gitee.com/wordy_huang/lin-token-dashboard-skill.git <本产品 skills 目录>/lin-token-dashboard
```

验证安装：

```bash
python <安装目录>/scripts/gen_dashboard.py --out token-dashboard.html --quiet
```

能输出数字即安装成功。若提示找不到受支持的 Agent，说明本机尚无对应日志，与安装无关。

## 功能特性

- 启动时自动探测已安装的 Agent 并逐个采集。仅探测到会话、没有 Token 的 Agent 标注为「无 token 数据」。
- 提供两种界面：默认工作台（侧边栏、总览、各 Agent 详情页），`--ui legacy` 为原单页看板。
- 图表由原生 SVG 与 HTML 绘制，Vue 及组件库内嵌于 HTML，无外部依赖。
- 桌面、平板、手机分别适配，页面不会横向溢出。
- `--archive` 按日期保存快照；`--offline` 支持断网生成。

## 支持范围

| Agent | 接入方式 | 数据源 | Token 能力 | 积分 |
|---|---|---|---|---|
| WorkBuddy | 内置适配器 | `~/.workbuddy/projects/**/*.jsonl` | 请求级 | 真实 |
| CodeBuddy | 内置适配器（官方文档格式） | `~/.codebuddy/projects/**/*.jsonl` | 请求级（与 WorkBuddy 同格式） | 无 |
| DSH（DeepSeek Harness） | 内置适配器 | `~/.dsh/sessions/**/session.v4.jsonl.zstd` | 请求级 | 无 |
| Trae CN / SOLO | 内置适配器（本地库直读） | `%APPDATA%/Trae CN/ModularData/ai-agent/database.db` | 请求级（SQLCipher 页级解密） | 无 |
| Codex CLI | 内置适配器（公开格式） | `~/.codex/sessions/**/rollout-*.jsonl` | 累计值差分后请求级 | 无 |
| Claude Code | 内置适配器（公开格式） | `~/.claude/projects/**/*.jsonl` | 请求级 | 无 |
| Qoder / Qoder CN | 内置适配器（公开格式） | `%APPDATA%/<Qoder\|QoderCN>/SharedClientCache/cache/db/local.db` | IDE 数据库请求级 | 无 |

补充说明：

- Trae 的 Token 直接读本地 SQLCipher 库（`ModularData/ai-agent/database.db`），按 B-tree 页级解密，请求级，不依赖 TokenTracker。
- CodeBuddy 与 WorkBuddy 同属一条 CLI 产品线，项目目录与转录格式一致，解析逻辑复用 WorkBuddy。该适配器按官方文档实现，本机尚未产生会话，首次实机使用后建议核对数值。
- `scripts/providers/trae_native.py` 是默认注册的 Trae 适配器；`trae_db.py`（Node 桥接）与 `trae.py`（仅会话）为可选降级方案。
- 各 Agent 的日志字段位置与口径细节见 [providers.md](references/providers.md)。

## 环境要求

- Python 3.8 及以上，默认仅使用标准库。
- DSH（可选）：Python 3.14+ 使用标准库 `compression.zstd`；3.8 至 3.13 需 `pip install zstandard`，否则跳过 DSH 并提示。
- Trae（可选）：本机存在 `%APPDATA%/Trae CN/ModularData/ai-agent/database.db` 即可。Windows 使用系统 CNG 做 AES 解密，非 Windows 需 `pip install cryptography`。
- Node.js（仅当启用 `trae_db.py` 请求级读取时）：使用 PATH 中的 `node`。

## 快速开始

在项目根目录执行：

```bash
# 生成看板（默认输出 ./token-dashboard.html，工作台界面）
python scripts/gen_dashboard.py

# 指定输出路径并留存当日快照
python scripts/gen_dashboard.py --out token-dashboard.html --archive
```

生成后用浏览器打开 `token-dashboard.html`，无需启动服务。首次运行会逐个打印探测结果；若一个受支持的 Agent 都没找到，脚本会报错退出并说明原因。

## 常用参数

| 参数 | 作用 |
|---|---|
| `--out <路径>` | 输出 HTML 路径（默认 `token-dashboard.html`） |
| `--archive` | 生成后按日期另存快照到 `history/`，同日多次运行自动加 `-2`、`-3` 后缀 |
| `--archive-dir <目录>` | 自定义快照目录（默认 `<输出文件所在目录>/history`） |
| `--projects <目录>` | 覆盖 WorkBuddy 日志目录（默认 `~/.workbuddy/projects`） |
| `--only <agent列表>` | 只采集指定 Agent，逗号分隔，如 `workbuddy,codebuddy,dsh,trae` |
| `--offline` | 跳过联网抓价，只用本地缓存或内置表 |
| `--json-data <路径>` | 只导出采集数据 JSON，不渲染 HTML，用于排查数据问题 |
| `--template <路径>` | 指定其他模板文件，仅影响 `--ui legacy` |
| `--ui <wd\|legacy>` | 界面风格：`wd` 为工作台（默认），`legacy` 为原单页看板 |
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
│   ├── screenshot-dashboard.png    README 界面截图（示例数据）
│   └── vendor/                     Vue3 / Element Plus / Icons / WorkDesktop UMD 与主题 CSS
├── scripts/
│   ├── gen_dashboard.py            主入口：采集 → 定价 → 聚合 → 注入模板 → 写 HTML
│   ├── aggregate.py                聚合层：跨 Agent 汇总、会话打包、项目维度、覆盖说明
│   ├── pricing.py                  计费口径：倍率、积分单价、模型牌价、逐模型回归
│   ├── scan.py                     旧版单 Agent 扫描器（保留兼容，非主链路）
│   ├── membership.json             会员套餐与积分单价缓存
│   ├── multipliers.json            模型倍率缓存
│   ├── prices.json                 模型牌价缓存
│   └── providers/                  适配器目录，一个 Agent 一个适配器
│       ├── __init__.py             工厂构建与采集编排
│       ├── base.py                 UsageAdapter 抽象基类、统一记录结构、工具函数
│       ├── factory.py              AdapterFactory 工厂：注册、造实例、only 过滤
│       ├── workbuddy.py            WorkBuddy 适配器
│       ├── codebuddy.py            CodeBuddy 适配器（复用 WorkBuddy 解析）
│       ├── dsh.py                  DSH 适配器
│       ├── codex.py                Codex CLI 适配器
│       ├── claude.py               Claude Code 适配器
│       ├── qoder.py                Qoder / Qoder CN 适配器
│       ├── trae_native.py          Trae 适配器（本地 SQLCipher 库直读，默认注册）
│       ├── trae_db.py              Trae 请求级数据库读取器（可选，需 Node）
│       ├── trae_db_reader.js       trae_db.py 的 Node 桥接器
│       └── trae.py                 Trae 降级版（仅会话，可选适配器）
├── references/
│   └── providers.md                各家日志格式与采集能力矩阵
├── history/                        --archive 生成的历史快照
└── _mock/                          模拟日志，供 Codex / Claude 适配器验证
```

修改入口：

- 工作台界面：`assets/dashboard_app.js` 与 `assets/dashboard_template_v2.html`。
- 原版单页看板：`assets/dashboard_template.html`。
- 单家数据口径：`scripts/providers/<agent>.py`。
- 跨 Agent 汇总逻辑：`scripts/aggregate.py`。

模板与数据分离，数据通过占位符注入。

## 数据与口径

- 统一记录字段：`tt` 总量、`it` 总输入（含缓存）、`ot` 输出、`ch` 缓存命中（属于 `it`）、`cw` 缓存写入、`th` 思考 Token、`credit` 平台积分、`dur` 端到端耗时、`ok` 成功标记。
- `None` 与 `0` 严格区分：`None` 渲染为「—」，表示拿不到；`0` 表示真实为 0。
- 积分：只有 WorkBuddy 提供逐请求真实 `credit`，其他 Agent 一律为 `None`，不做估算。
- 模型名归一化：把 `glm-5-3-flash` 这类数字之间的连字符改为点，去重后与官方倍率、价目表对齐。
- 耗时：WorkBuddy 取 baggage `client_send_time` 到最后一条记录的时间差，只挂在末条，避免多 step 重复计时；DSH 取 `step/start` 到 `step/end`。
- 失败请求：WorkBuddy `acp-terminal-state.stopReason` 为 `error` 或 `cancelled` 的请求，按 `conversation_request_id` 回填到该请求的全部 LLM 调用。
- 会话标题：优先取平台 `ai-title`，其次从用户消息提取，最后兜底为「(无标题会话)」。
- 官方积分：直接汇总日志中平台回传的真实 `credit`。免费模型该字段为 0 属正常。
- 积分回归：按模型独立拟合 `credit = a×未命中输入 + b×输出 + g×命中缓存`，样本不少于 30 才执行回归。
- 价格来源按三级回退：实时抓官方文档与套餐页，其次读本地 `scripts/*.json` 缓存，最后用脚本内置兜底表。抓取失败不影响看板可用，只影响单价来源标注。

## 界面说明

### 工作台（默认 `--ui wd`）

侧边栏包含品牌区、总览入口（带全量 Token 数）、已安装 Agent 分组（语义色点与窗口内 Token 数）、可折叠的「未安装 N 个」列表和生成时间。

总览视图包含 12 卡 KPI、消耗趋势与 Agent 分布、项目排行（支持三级下钻）、时段分布、单次请求分布、每日用量构成、活跃热力图、上下文构成和积分消耗排行。

Agent 详情视图按该 Agent 独立口径展示 10 卡 KPI、趋势与模型 Top 10、项目分布与时段分布、会话明细（可下钻请求表）、活跃热力图、每日构成与积分排行（无积分时降级为上下文构成）、单次请求分布，以及 Adapter 信息表（来源路径、状态、会话记录、能力）。

筛选支持近 7 / 30 / 90 天与全部；范围变化时总览和详情页同步刷新。

### 原单页看板（`--ui legacy`）

11 卡 KPI、跨 Agent 对比条、项目/会话/请求下钻、热力图、0-24 时分布、每日堆叠、分布图、积分双榜、深浅色切换、自定义日期区间。

### 响应式断点

- 不小于 1180px：侧栏 236px，KPI 6 列。
- 不大于 1180px：单栏，KPI 4 列。
- 不大于 900px：侧栏收窄并隐藏数值。
- 不大于 800px：详情 KPI 2 列。
- 不大于 640px：改为上下布局，侧栏转为横向滚动条目。

## 扩展新 Agent

采集层采用 Factory + Adapter 模式，新增 Agent 分两步。

第一步，编写适配器，在 `scripts/providers/` 下新建文件，继承 `UsageAdapter`（旧名 `Collector` 为兼容别名），实现：

- `detect()`：判断该 Agent 的数据源是否存在。
- `collect()`：返回 `(records, sessions, notes)`，字段遵循统一口径 `it` / `ot` / `ch` / `cw` / `th` / `credit` / `dur` / `ok`。
- 可选实现 `ctx`（上下文构成）、`sessions_total`（权威会话数）、`sid_is_session=False`（sid 非会话时阻止按 sid 去重），或覆写 `capabilities()` 声明能力。

第二步，注册到工厂，编辑 `scripts/providers/__init__.py`：

```python
def build_factory():
    f = AdapterFactory()
    f.register('workbuddy', workbuddy.WorkBuddy, {'root': workbuddy.WORKBUDDY_ROOT})
    # ...
    f.register('<name>', XxxAdapter, {'root': 默认路径})
    return f
```

注册后即纳入采集、筛选与看板展示，无需修改 `collect_all()`、入口或前端。验证时使用真实日志或格式一致的模拟日志，不要只依据代码判断。

## 隐私与离线能力

- 数据全部来自本地日志，不上传、不外发。生成物是本地 HTML 文件。
- 唯一的联网动作是生成时抓取官方倍率页、套餐页与 LiteLLM 价目表，失败自动回退本地缓存。
- 使用 `--offline` 可完全跳过联网，断网环境同样可用。
- Trae 由 `trae_native.py` 直接读本地加密库：只按需解密相关 B-tree 页并叠加 WAL，全程在内存完成，不生成明文副本，也不上传。

## 已知限制

- KPI 中的「请求」实际是 LLM 调用次数。真实用户请求需按 `conversationRequestId` 去重。
- AI 耗时采样偏少，只有日志中带完整发送与结束时间的请求才计入，属于日志本身的限制。
- `trae_native.py` 为请求级（逐 turn），单次采集约 9 秒；旧 `trae_db.py` 仍可作为可选降级。
- Codex CLI、Claude Code、Qoder / Qoder CN 按公开格式实现，首次在真实环境使用后建议核对数值。CodeBuddy 按官方目录与转录格式实现，本机无会话数据，尚未实机验证。
- 官网结构改版会导致实时抓价失效，脚本会降级到缓存或内置表，此时单价与倍率来源标注显示为「本地缓存」。
- 每次运行全量重采并覆盖写出单个 HTML，没有秒级实时能力。如需打开时现算，需要另建本地常驻服务，不在本脚本范围内。

---

本版本（V_1.9）变化：项目简介新增看板界面截图（示例数据，不含本机真实用量），目录结构补充截图文件说明；其余内容与 V_1.8 一致。

