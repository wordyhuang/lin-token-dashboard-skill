# -*- coding: utf-8 -*-
"""汇总本机 Skill 的元信息，供看板「Skill 使用」弹窗展示介绍。

来源：
    1. ~/.workbuddy/.skill-list-cache.json —— 字段最全（中文描述、版本、来源、允许工具）
    2. 固定目录下的 SKILL.md frontmatter —— 兜底 App 未缓存的自定义/内置 Skill

输出以「调用名」索引的字典，索引键同时登记 name / slug / overrideKey / 目录名，
调用日志里的 `superpowers:brainstorming` 这类带命名空间的名字由前端降级匹配。
"""
import glob
import json
import os
import re
from datetime import datetime

HOME = os.path.expanduser('~')
CACHE = os.path.join(HOME, '.workbuddy', '.skill-list-cache.json')

SCAN_ROOTS = [
    os.path.join(HOME, '.workbuddy', 'skills'),
    os.path.join(HOME, '.workbuddy', 'plugins'),
    os.path.join(HOME, '.workbuddy', 'buddy-skill-store'),
    os.path.join(HOME, '.claude', 'skills'),
    os.path.join(HOME, '.dsh', 'skills'),
    os.path.join(HOME, '.trae-cn', 'builtin_skills'),
]

MAX_DEPTH = 6          # plugins 目录层级较深，但再深基本是 node_modules
SKIP_DIRS = ('node_modules', '.git', '__pycache__')


def _inst(path):
    """安装时间：优先取文件创建时间（Windows 上 st_ctime 即创建时间），失败退回修改时间。"""
    try:
        st = os.stat(path)
        return datetime.fromtimestamp(st.st_ctime).strftime('%Y-%m-%d')
    except Exception:
        return None


def _info(name, desc='', desc_en='', ver=None, src=None, path=None, tools=None, off=None):
    return {'name': name or '', 'desc': desc or '', 'descEn': desc_en or '',
            'ver': ver, 'src': src, 'path': path, 'tools': tools, 'off': bool(off),
            'inst': _inst(path) if path else None}


def _frontmatter(path):
    """极简 YAML frontmatter 解析：只取单行键值，`>` / `|` 折叠块拼成一段。"""
    try:
        raw = open(path, encoding='utf-8', errors='ignore').read(8000)
    except Exception:
        return {}
    if not raw.lstrip().startswith('---'):
        return {}
    parts = raw.split('---', 2)
    if len(parts) < 3:
        return {}
    meta, lines, i = {}, parts[1].splitlines(), 0
    while i < len(lines):
        m = re.match(r'^([A-Za-z_][A-Za-z0-9_-]*):\s*(.*)$', lines[i])
        i += 1
        if not m:
            continue
        key, val = m.group(1).lower(), m.group(2).strip()
        if val in ('>', '|', '>-', '|-', '>+', '|+'):
            chunk = []
            while i < len(lines) and (not lines[i].strip() or lines[i].startswith(' ')):
                chunk.append(lines[i].strip())
                i += 1
            val = (' ' if val.startswith('>') else '\n').join(x for x in chunk if x).strip()
        else:
            val = val.strip('"\'')
        meta[key] = val
    return meta


def _walk_skill_md(root):
    """限定深度、跳过依赖目录地找 SKILL.md，避免整盘递归拖慢生成。"""
    if not os.path.isdir(root):
        return []
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        depth = dirpath[len(root):].count(os.sep)
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        if depth >= MAX_DEPTH:
            dirnames[:] = []
        if 'SKILL.md' in filenames:
            found.append(os.path.join(dirpath, 'SKILL.md'))
    return found


def build():
    """返回 {小写调用名: 介绍信息}。同名以缓存（信息更全）优先，SKILL.md 只做补充。"""
    idx = {}

    def add(alias, info):
        if alias and str(alias).strip():
            idx.setdefault(str(alias).strip().lower(), info)

    try:
        cache = json.load(open(CACHE, encoding='utf-8')).get('results') or []
    except Exception:
        cache = []

    for x in cache:
        info = _info(x.get('name'), x.get('description_zh') or x.get('description'),
                     x.get('description_en') or '', x.get('version'), x.get('source'),
                     x.get('filePath'), x.get('allowedTools'), x.get('disable'))
        for alias in (x.get('name'), x.get('slug'), x.get('overrideKey')):
            add(alias, info)
        fp = x.get('filePath') or ''
        if fp:
            add(os.path.basename(os.path.dirname(fp)), info)

    for root in SCAN_ROOTS:
        for fp in _walk_skill_md(root):
            meta = _frontmatter(fp)
            dirname = os.path.basename(os.path.dirname(fp))
            info = _info(meta.get('name') or dirname, meta.get('description'),
                         '', meta.get('version'), 'skill.md', fp,
                         meta.get('allowed-tools'))
            add(dirname, info)
            add(meta.get('name'), info)

    return idx
