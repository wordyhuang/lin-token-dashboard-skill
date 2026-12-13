# Token Usage Dashboard (Lin Token Dashboard)

| Item | Detail |
|---|---|
| Created | 2026-12-13 19:25:14 |
| Last modified | 2026-12-13 21:13:33 |
| Version | V_1.1 |
| Audience | Individual developers and small teams using AI agents (WorkBuddy / CodeBuddy / DSH / Trae / Codex / Claude Code / Qoder) |
| Core goal | Aggregate the real token consumption of multiple AI agents into one offline, single-file dashboard for usage tracking and cost auditing |
| Summary | Explains positioning, supported agents, how to run it, directory layout, data semantics and how to extend it |

## Table of Contents

1. [Overview](#overview)
2. [Installation Prompts](#installation-prompts)
3. [Features](#features)
4. [Supported Agents](#supported-agents)
5. [Requirements](#requirements)
6. [Quick Start](#quick-start)
7. [CLI Options](#cli-options)
8. [Directory Layout](#directory-layout)
9. [Data Semantics](#data-semantics)
10. [Interface](#interface)
11. [Adding a New Agent](#adding-a-new-agent)
12. [Privacy & Offline Use](#privacy--offline-use)
13. [Known Limitations](#known-limitations)

## Overview

**One dashboard for your real usage across every AI agent.**

Developers usually run several AI agents at once — WorkBuddy, Trae, Codex, Claude Code, Qoder — and each one keeps its own ledger with its own accounting rules. At the end of the month, adding up total usage, finding the most expensive project or locating one abnormal request means jumping across half a dozen tools and converting numbers by hand.

`lin-token-dashboard` pulls all of that into a single dashboard.

It reads the real `usage` records from local session logs instead of estimating, normalizes everything into input, output and cache hits, then drills down by project, session and request. The output is a self-contained HTML file you can double-click to open, works with no network, and keeps all data on your machine.

![Dashboard overview (sample data)](assets/screenshot-dashboard.png)

*The workbench overview. The screenshot uses sample data and contains no real local usage.*

The dashboard answers five kinds of questions:

- **Totals** — total tokens, daily average, period-over-period change.
- **Distribution** — consumption ranking by agent, model, project and skill.
- **Cost** — cache hit rate, official credits, credit-to-money conversion, equivalent API list price.
- **Time** — 24-hour distribution, day-hour heatmap, 20-minute granularity for a single day.
- **Detail** — project → session → request drill-down with model, tokens, cache rate, credits, latency and success/failure.

Built for individual developers and small teams doing monthly AI cost accounting, comparing price/performance across agents, and investigating abnormal consumption. Missing fields render as an em dash (`—`) — never filled with `0` or an estimate.

## Installation Prompts

Copy one prompt block below into your AI agent to install the skill and verify it once. Each prompt already states the source URL, target directory, directory-name constraint and verification command.

Sources (both repositories hold identical content; use Gitee when GitHub is unreachable):

- Primary: `https://github.com/wordyhuang/lin-token-dashboard-skill.git`
- Mirror: `https://gitee.com/wordy_huang/lin-token-dashboard-skill.git`

For Trae CN / Trae International / WorkBuddy / DSH:

```text
Install this skill into this machine's global skills directory:
1. Clone https://github.com/wordyhuang/lin-token-dashboard-skill.git into a temporary directory; if that URL is unreachable, use the mirror https://gitee.com/wordy_huang/lin-token-dashboard-skill.git (both repositories hold identical content).
2. Remove the cloned .git directory, then move the whole directory into this product's skills root and name it exactly lin-token-dashboard (Trae CN uses ~/.trae-cn/skills/, Trae International uses ~/.trae/skills/, WorkBuddy uses ~/.workbuddy/skills/, DSH uses ~/.dsh/skills/).
3. Verify that SKILL.md exists and that the frontmatter name matches the directory name.
4. Run a smoke test: python <install-dir>/scripts/gen_dashboard.py --out <current-workspace>/token-dashboard.html --quiet, then report total tokens, session count and the list of collected agents.
5. Move files only; do not rewrite anything inside the repository. If the target directory already exists, report it and ask before overwriting.
```

For Claude Code / Codex CLI:

```text
Install the skill "lin-token-dashboard": clone https://github.com/wordyhuang/lin-token-dashboard-skill.git into a temporary directory (use the mirror https://gitee.com/wordy_huang/lin-token-dashboard-skill.git if unreachable), drop .git, and move the whole directory into this product's skills directory (Claude Code defaults to ~/.claude/skills/, other products use their own skills directory). Name it exactly lin-token-dashboard. When done, verify that SKILL.md's frontmatter name matches the directory name and run python <install-dir>/scripts/gen_dashboard.py --out token-dashboard.html --quiet to confirm a dashboard is produced. Do not modify repository files; if the target directory already exists, ask before overwriting.
```

Manual installation:

```bash
# Primary source
git clone --depth 1 https://github.com/wordyhuang/lin-token-dashboard-skill.git <product-skills-dir>/lin-token-dashboard

# Mirror (when GitHub is unreachable)
git clone --depth 1 https://gitee.com/wordy_huang/lin-token-dashboard-skill.git <product-skills-dir>/lin-token-dashboard
```

Verify the installation:

```bash
python <install-dir>/scripts/gen_dashboard.py --out token-dashboard.html --quiet
```

Printing numbers means the installation works. If the script reports that no supported agent was found, this machine simply has no matching logs yet — it is not an installation problem.

## Features

- Auto-detects installed agents at startup and collects each one. Agents with sessions but no token data are labelled "no token data" rather than shown as zero.
- Two interfaces: the default workbench (sidebar, overview, per-agent detail pages) and `--ui legacy` for the original single-page dashboard.
- Charts are drawn with native SVG and HTML; Vue and the component library are inlined in the HTML, so there are no external dependencies.
- Responsive layouts for desktop, tablet and mobile with no horizontal overflow.
- `--archive` keeps dated snapshots; `--offline` generates without network access.

## Supported Agents

| Agent | Integration | Data source | Token capability | Credits |
|---|---|---|---|---|
| WorkBuddy | Built-in adapter | `~/.workbuddy/projects/**/*.jsonl` | Per request | Real |
| CodeBuddy | Built-in adapter (official format) | `~/.codebuddy/projects/**/*.jsonl` | Per request (same format as WorkBuddy) | None |
| DSH (DeepSeek Harness) | Built-in adapter | `~/.dsh/sessions/**/session.v4.jsonl.zstd` | Per request | None |
| Trae CN / SOLO | Built-in adapter (direct local DB read) | `%APPDATA%/Trae CN/ModularData/ai-agent/database.db` | Per request (page-level SQLCipher decryption) | None |
| Codex CLI | Built-in adapter (public format) | `~/.codex/sessions/**/rollout-*.jsonl` | Per request after diffing cumulative values | None |
| Claude Code | Built-in adapter (public format) | `~/.claude/projects/**/*.jsonl` | Per request | None |
| Qoder / Qoder CN | Built-in adapter (public format) | `%APPDATA%/<Qoder\|QoderCN>/SharedClientCache/cache/db/local.db` | Per request from IDE database | None |

Notes:

- Trae tokens are read straight from the local SQLCipher database (`ModularData/ai-agent/database.db`) with page-level B-tree decryption, per request, with no dependency on TokenTracker.
- CodeBuddy shares the CLI product line with WorkBuddy: identical project directory and transcript format, so its parser reuses WorkBuddy's. The adapter follows the official documentation; no sessions exist on the development machine yet, so verify the numbers on your first real run.
- `scripts/providers/trae_native.py` is the default Trae adapter. `trae_db.py` (Node bridge) and `trae.py` (session-only) remain available as fallbacks.
- Field locations and accounting details per agent are documented in [providers.md](references/providers.md).

## Requirements

- Python 3.8 or newer; standard library only by default.
- DSH (optional): Python 3.14+ uses the built-in `compression.zstd`; on 3.8–3.13 run `pip install zstandard`, otherwise DSH is skipped with a notice.
- Trae (optional): requires `%APPDATA%/Trae CN/ModularData/ai-agent/database.db`. Windows uses system CNG for AES decryption; on non-Windows platforms run `pip install cryptography`.
- Node.js only if you enable per-request reads through `trae_db.py`; uses `node` from `PATH`.

## Quick Start

From the repository root:

```bash
# Generate the dashboard (defaults to ./token-dashboard.html, workbench UI)
python scripts/gen_dashboard.py

# Custom output path plus a dated snapshot
python scripts/gen_dashboard.py --out token-dashboard.html --archive
```

Open `token-dashboard.html` in a browser — no server needed. The first run prints detection results agent by agent; if no supported agent is found, the script exits with an explanatory error.

## CLI Options

| Option | Description |
|---|---|
| `--out <path>` | Output HTML path (default `token-dashboard.html`) |
| `--archive` | Also save a dated snapshot under `history/`; repeated runs on the same day get `-2`, `-3` suffixes |
| `--archive-dir <dir>` | Custom snapshot directory (default `<output-dir>/history`) |
| `--projects <dir>` | Override the WorkBuddy log directory (default `~/.workbuddy/projects`) |
| `--only <agents>` | Collect only the listed agents, comma separated, e.g. `workbuddy,codebuddy,dsh,trae` |
| `--offline` | Skip online price fetching; use local cache or built-in tables only |
| `--json-data <path>` | Export collected data as JSON without rendering HTML (for data debugging) |
| `--template <path>` | Use another template file; only affects `--ui legacy` |
| `--ui <wd\|legacy>` | Interface style: `wd` for the workbench (default), `legacy` for the original single page |
| `--quiet` | Print only result numbers, not per-agent progress |

## Directory Layout

```text
LinTokenDashboardSkill/
├── SKILL.md                        Skill entry doc: steps, capabilities, semantics and caveats
├── readme.md                       Chinese project description (for humans)
├── README_EN.md                    This file: English project description
├── token-dashboard.html            Default generated dashboard (single file, opens directly)
├── assets/
│   ├── dashboard_template.html      Original single-page template (legacy, placeholder __DATA__)
│   ├── dashboard_template_v2.html  Workbench skeleton and styles (__CSS__ / __JS_VENDOR__ / __DATA__ / __APP_JS__)
│   ├── dashboard_app.js            Workbench app layer: derived data, sidebar, Vue components, all charts
│   ├── screenshot-dashboard.png    README screenshot (sample data)
│   └── vendor/                     Vue3 / Element Plus / Icons / WorkDesktop UMD and theme CSS
├── scripts/
│   ├── gen_dashboard.py            Entry point: collect → price → aggregate → inject template → write HTML
│   ├── aggregate.py                Aggregation: cross-agent totals, session packing, project dimension, coverage
│   ├── pricing.py                  Pricing: multipliers, credit unit price, model list prices, per-model regression
│   ├── scan.py                     Legacy single-agent scanner (kept for compatibility, not on the main path)
│   ├── membership.json             Cached membership plans and credit unit prices
│   ├── multipliers.json            Cached model multipliers
│   ├── prices.json                 Cached model list prices
│   └── providers/                  Adapter directory, one adapter per agent
│       ├── __init__.py             Factory construction and collection orchestration
│       ├── base.py                 UsageAdapter base class, unified record structure, helpers
│       ├── factory.py              AdapterFactory: registration, instantiation, `only` filtering
│       ├── workbuddy.py            WorkBuddy adapter
│       ├── codebuddy.py            CodeBuddy adapter (reuses WorkBuddy parsing)
│       ├── dsh.py                  DSH adapter
│       ├── codex.py                Codex CLI adapter
│       ├── claude.py               Claude Code adapter
│       ├── qoder.py                Qoder / Qoder CN adapter
│       ├── trae_native.py          Trae adapter (direct SQLCipher read, registered by default)
│       ├── trae_db.py              Trae per-request database reader (optional, needs Node)
│       ├── trae_db_reader.js       Node bridge for trae_db.py
│       └── trae.py                 Trae fallback adapter (session only, optional)
├── references/
│   └── providers.md                Log formats and collection capability matrix per agent
├── history/                        Snapshots produced by --archive
└── _mock/                          Mock logs used to validate the Codex / Claude adapters
```

Where to edit:

- Workbench UI: `assets/dashboard_app.js` and `assets/dashboard_template_v2.html`.
- Original single-page dashboard: `assets/dashboard_template.html`.
- Per-agent data semantics: `scripts/providers/<agent>.py`.
- Cross-agent aggregation: `scripts/aggregate.py`.

Templates and data are separated; data is injected through placeholders.

## Data Semantics

- Unified record fields: `tt` total, `it` total input (including cache), `ot` output, `ch` cache hits (subset of `it`), `cw` cache writes, `th` thinking tokens, `credit` platform credits, `dur` end-to-end latency, `ok` success flag.
- `None` and `0` are strictly distinguished: `None` renders as `—` (unavailable); `0` means a real zero.
- Credits: only WorkBuddy exposes real per-request `credit`. Every other agent reports `None`; nothing is estimated.
- Model names are normalized: hyphens between digits in names such as `glm-5-3-flash` become dots, then names are deduplicated and matched against official multipliers and price lists.
- Latency: WorkBuddy computes the delta from the baggage `client_send_time` to the last record and attaches it only to the final record, avoiding double counting across steps; DSH measures `step/start` to `step/end`.
- Failed requests: in WorkBuddy, requests whose `acp-terminal-state.stopReason` is `error` or `cancelled` are backfilled to all LLM calls of that `conversation_request_id`.
- Session titles: the platform `ai-title` first, then text extracted from the user message, falling back to "(untitled session)".
- Official credits: summed straight from the real platform `credit` values in the logs. Zero for free models is expected.
- Credit regression: per model, fit `credit = a × uncached input + b × output + g × cached input`, applied only when there are at least 30 samples.
- Price sources fall back in three tiers: live scrape of official docs and plan pages, then the cached `scripts/*.json`, then built-in tables. A failed scrape never breaks the dashboard; it only changes where the unit price is reported from.

## Interface

### Workbench (default, `--ui wd`)

The sidebar holds the brand block, an overview entry (with total tokens), the installed-agents group (semantic color dot plus windowed token count), a collapsible "not installed (N)" list and the generation timestamp.

The overview view contains 12 KPI cards, consumption trend with agent distribution, project ranking with three-level drill-down, hour-of-day distribution, per-request distribution, daily composition, activity heatmap, context composition and a credit ranking.

The per-agent detail view uses that agent's own semantics: 10 KPI cards, trend with model Top 10, project and hour distributions, session list with request-table drill-down, activity heatmap, daily composition and credit ranking (falling back to context composition when the agent has no credits), per-request distribution, and an adapter info table (source path, status, session/record counts, capabilities).

Filters cover the last 7 / 30 / 90 days and all time; changing the range refreshes both the overview and every detail page.

### Original single page (`--ui legacy`)

11 KPI cards, cross-agent comparison bars, project/session/request drill-down, heatmap, 0–24h distribution, daily stacking, distribution charts, dual credit rankings, light/dark switch and custom date ranges.

### Responsive breakpoints

- ≥1180px: 236px sidebar, 6 KPI columns.
- ≤1180px: single column, 4 KPI columns.
- ≤900px: narrower sidebar with values hidden.
- ≤800px: 2 KPI columns in detail views.
- ≤640px: stacked layout, sidebar becomes a horizontal scroll strip.

## Adding a New Agent

The collection layer uses a Factory + Adapter pattern. Two steps:

**Step 1 — write the adapter.** Create a file under `scripts/providers/` extending `UsageAdapter` (`Collector` remains a compatible alias) and implement:

- `detect()` — whether this agent's data source exists.
- `collect()` — return `(records, sessions, notes)` using the unified fields `it` / `ot` / `ch` / `cw` / `th` / `credit` / `dur` / `ok`.
- Optionally `ctx` (context composition), `sessions_total` (authoritative session count), `sid_is_session=False` (stop deduplicating by `sid` when `sid` is not a session), or override `capabilities()` to declare capabilities.

**Step 2 — register it.** Edit `scripts/providers/__init__.py`:

```python
def build_factory():
    f = AdapterFactory()
    f.register('workbuddy', workbuddy.WorkBuddy, {'root': workbuddy.WORKBUDDY_ROOT})
    # ...
    f.register('<name>', XxxAdapter, {'root': default_path})
    return f
```

A registered adapter is automatically collected, filtered and displayed — no changes to `collect_all()`, the entry point or the frontend. Validate with real logs or mock logs of the same format; do not judge from code alone.

## Privacy & Offline Use

- All data comes from local logs. Nothing is uploaded or sent out; the artifact is a local HTML file.
- The only network activity is fetching official multiplier pages, plan pages and the LiteLLM price list at generation time; failures fall back to local cache.
- `--offline` skips the network entirely, so it also works air-gapped.
- For Trae, `trae_native.py` reads the local encrypted database directly: it decrypts only the relevant B-tree pages on demand, applies the WAL, and does everything in memory — no plaintext copy, no upload.

## Known Limitations

- "Requests" in the KPI cards are LLM calls. Real user requests require deduplication by `conversationRequestId`.
- AI latency has few samples: only requests with complete send and end timestamps in the logs are counted — a limitation of the logs themselves.
- `trae_native.py` works per request (turn by turn) and takes roughly 9 seconds per collection; the older `trae_db.py` remains an optional fallback.
- Codex CLI, Claude Code and Qoder / Qoder CN follow public formats; verify the numbers on your first real run. CodeBuddy follows the official directory and transcript format but has no session data on the development machine and is not yet verified end to end.
- A redesign of official websites breaks live price fetching; the script then falls back to cache or built-in tables and labels the unit price source as "local cache".
- Each run re-collects everything and overwrites a single HTML file. There is no real-time, second-level freshness. Computing at open time would require a long-running local service, which is out of scope for this script.

---

**Changes in this version (V_1.1 vs V_1.0):** added a dashboard screenshot to the Overview section (sample data, no real local usage) and listed the image in the directory layout; the rest matches the Chinese `readme.md` V_1.9.
