# -*- coding: utf-8 -*-
"""lin-token-dashboard —— 把本机多个 AI agent 的真实 token 消耗渲染成单文件离线看板。

支持自动探测的 agent：
    WorkBuddy   ~/.workbuddy/projects/**/*.jsonl        （请求级 usage + 真实积分）
    CodeBuddy   ~/.codebuddy/projects/**/*.jsonl        （与 WorkBuddy 同格式；按官方文档实现，待实机验证）
    DSH         ~/.dsh/sessions/**/session.v4.jsonl.zstd （请求级 usage，无积分字段）
    Codex       ~/.codex/sessions/**/rollout-*.jsonl     （累计 usage，差分后得请求级）
    Claude Code ~/.claude/projects/**/*.jsonl            （请求级 usage，缓存独立字段）
    Qoder       %APPDATA%/Qoder/SharedClientCache/cache/db/local.db
                                                          （IDE 真实 token；CLI 转录仅会话）
    Qoder CN    %APPDATA%/QoderCN/SharedClientCache/cache/db/local.db
                                                          （国内版，账号与目录独立）
    Trae        %APPDATA%/Trae CN/ModularData/ai-agent/database.db
                                                          （本地 SQLCipher 库直读，请求级）

用法：
    python gen_dashboard.py                        # 输出 ./token-dashboard.html
    python gen_dashboard.py --out 看板.html         # 自定义输出路径
    python gen_dashboard.py --archive               # 生成后按日期另存一份到 history/ 目录
    python gen_dashboard.py --offline               # 跳过联网抓价，只用本地缓存/内置表
    python gen_dashboard.py --json-data data.json   # 只导出采集数据，不渲染
    python gen_dashboard.py --only workbuddy,qoder  # 只采指定 agent
    python gen_dashboard.py --projects <目录>        # 覆盖 WorkBuddy 日志目录

仅依赖 Python 标准库（3.8+）。数据全部来自本机日志，不外发。
"""
import argparse
import datetime
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import aggregate           # noqa: E402
import pricing             # noqa: E402
import providers           # noqa: E402
import skill_catalog       # noqa: E402

TEMPLATE_NAME = 'dashboard_template.html'

# WorkDesktop-AI 版模板：外框架 wd-station + 内页 wd-panel，依赖内嵌成单文件
VENDOR_DIR = os.path.join(os.path.dirname(HERE), 'assets', 'vendor')
TEMPLATE_V2 = 'dashboard_template_v2.html'
APP_JS = 'dashboard_app.js'


def _read(p):
    with open(p, encoding='utf-8') as fh:
        return fh.read()


def build_v2_html(assets_dir, payload_js):
    """把依赖（Vue/EP/Icons/WorkDesktop 的 JS+CSS）和应用代码内嵌进单文件模板。

    单文件离线是硬要求：不联网、不依赖相对路径，双击即可用。
    """
    tpl = _read(os.path.join(assets_dir, TEMPLATE_V2))
    css = '\n'.join(_read(os.path.join(VENDOR_DIR, n)) for n in
                    ('index.css', 'workdesktop.css'))
    vendor_js = '\n'.join(
        '<script>%s</script>' % _read(os.path.join(VENDOR_DIR, n))
        for n in ('vue.global.prod.js', 'index.full.min.js',
                  'index.iife.min.js', 'workdesktop.umd.js'))
    app_js = _read(os.path.join(assets_dir, APP_JS))
    return (tpl.replace('<!--__CSS__-->', '<style>%s</style>' % css)
               .replace('<!--__JS_VENDOR__-->', vendor_js)
               .replace('__DATA__', payload_js)
               .replace('__APP_JS__', app_js))


def main():
    ap = argparse.ArgumentParser(description='多 agent Token 消耗看板生成器')
    ap.add_argument('--out', default='token-dashboard.html', help='输出 HTML 路径')
    ap.add_argument('--archive', action='store_true',
                    help='生成后按日期另存一份到 history/ 目录（默认在输出文件同级），保留历史快照')
    ap.add_argument('--archive-dir', default=None,
                    help='另存目录（默认 <输出文件所在目录>/history）')
    ap.add_argument('--projects', default=None, help='覆盖 WorkBuddy 日志目录（默认 ~/.workbuddy/projects）')
    ap.add_argument('--only', default=None,
                    help='只采集指定 agent，逗号分隔：workbuddy,codebuddy,dsh,codex,claude,qoder,qoder-cn,trae')
    ap.add_argument('--template', default=os.path.join(os.path.dirname(HERE), 'assets', TEMPLATE_NAME),
                    help='HTML 模板路径（默认 ../assets/%s）' % TEMPLATE_NAME)
    ap.add_argument('--offline', action='store_true', help='跳过联网抓价，只用本地缓存与内置表')
    ap.add_argument('--json-data', default=None, help='只导出采集数据为 JSON，不渲染 HTML')
    ap.add_argument('--ui', choices=('legacy', 'wd'), default='wd',
                    help='界面风格：wd=WorkDesktop-AI 工作台（默认），legacy=原单页看板')
    ap.add_argument('--quiet', action='store_true', help='不打印每个 agent 的采集进度')
    args = ap.parse_args()

    if args.offline:
        pricing.OFFLINE = True

    overrides = {}
    if args.projects:
        overrides['workbuddy'] = {'root': args.projects}

    only = None
    if args.only:
        only = {s.strip() for s in args.only.split(',') if s.strip()}
        unknown = only - set(providers.default_factory.names())
        if unknown:
            print('未注册的 agent：%s（可选：%s）'
                  % (', '.join(sorted(unknown)), ', '.join(providers.default_factory.names())),
                  file=sys.stderr)
            raise SystemExit(2)

    records, sessions, meta = providers.collect_all(overrides, verbose=not args.quiet, only=only)

    if not records and not sessions:
        print('未发现任何 agent 日志。已尝试：%s\n'
              '请确认本机至少使用过 WorkBuddy / CodeBuddy / DSH / Codex / Claude Code / Qoder / Trae 之一。'
              % '、'.join(m['label'] for m in meta.values()), file=sys.stderr)
        raise SystemExit(2)

    # 定价：倍率、积分单价、模型牌价、逐模型回归
    models = sorted({r['model'] for r in records})
    mult, mult_src = pricing.multipliers()
    mem = pricing.membership()
    price_map, price_src = pricing.prices(models)
    midx = {m: i for i, m in enumerate(models)}
    fit, fit_models = pricing.fit_credit(
        [(midx[r['model']], r['it'], r['ot'], r['ch'], r['credit']) for r in records], models, mult)

    data = aggregate.build(records, sessions, meta, mem)
    notes = aggregate.coverage_notes(meta)

    # Skill 调用事件：agent 名 → agents 索引，时间窗口过滤与排行交给前端
    skill_events = []
    aidx = {a['k']: i for i, a in enumerate(data['agents'])}
    for k, m in meta.items():
        for e in (m.pop('skills', None) or []):
            i = aidx.get(k)
            if i is not None:
                e['a'] = i
                skill_events.append(e)

    now = datetime.datetime.now()
    # Skill 介绍：本机定义文件的描述/版本/来源，供排行弹窗展示；读不到就留空
    try:
        skill_info = skill_catalog.build()
    except Exception:
        skill_info = {}
    payload = {
        'gen': now.strftime('%Y-%m-%d %H:%M'),
        'genMs': int(now.timestamp() * 1000),
        'agents': data['agents'],
        'agentNames': data['agentNames'],
        'models': data['models'],
        'projects': data['projects'],
        'sess': data['sess'],
        'daily': data['daily'],
        '_memb': mem,
        '_prices': price_map,
        '_priceSrc': price_src,
        '_multSrc': mult_src,
        '_fit': fit,
        '_fitModels': fit_models,
        '_meta': meta,
        '_ctx': next((m['ctx'] for m in meta.values() if m.get('ctx')), {}),
        '_skills': skill_events,
        '_skillInfo': skill_info,
        # 未装/无数据的 agent 单独一份，看板侧栏折叠区用它列出「本机还扫到哪些工具」
        '_absent': [{'k': k, 'l': m['label'], 'status': m['status']}
                    for k, m in meta.items() if m['status'] not in ('ok', 'no_token')],
        '_notes': '　'.join(notes),
    }

    if args.json_data:
        with open(args.json_data, 'w', encoding='utf-8') as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=1)
        print('data:', args.json_data)
        return

    js = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')

    if args.ui == 'wd':
        # WorkDesktop-AI 工作台版：依赖内嵌，单文件离线
        assets_dir = os.path.dirname(os.path.abspath(args.template))
        html = build_v2_html(assets_dir, js)
    else:
        with open(args.template, encoding='utf-8') as fh:
            tpl = fh.read()
        html = tpl.replace('__DATA__', js)

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, 'w', encoding='utf-8') as fh:
        fh.write(html)

    print('written: %s (%.1f MB)' % (args.out, os.path.getsize(args.out) / 1e6))

    if args.archive:
        out_abs = os.path.abspath(args.out)
        hist_dir = os.path.abspath(args.archive_dir) if args.archive_dir else \
            os.path.join(os.path.dirname(out_abs), 'history')
        os.makedirs(hist_dir, exist_ok=True)
        stem = os.path.splitext(os.path.basename(out_abs))[0]
        day = now.strftime('%Y-%m-%d')
        arc = os.path.join(hist_dir, '%s-%s.html' % (stem, day))
        n = 2
        while os.path.exists(arc):
            arc = os.path.join(hist_dir, '%s-%s-%d.html' % (stem, day, n))
            n += 1
        shutil.copyfile(out_abs, arc)
        print('archived: %s' % arc)

    for name, m in meta.items():
        if m['status'] in ('ok', 'no_token'):
            print('  %-10s %-6s %5d 会话 / %6d 请求' % (m['label'], m['status'], m['sessions'], m['records']))
    tx = sum(r['tt'] for r in records)
    print('total: %.2f 亿 tokens across %d agents | membership: %s'
          % (tx / 1e8, len([m for m in meta.values() if m['status'] == 'ok']), mem.get('src')))


if __name__ == '__main__':
    main()
