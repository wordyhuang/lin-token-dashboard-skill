# -*- coding: utf-8 -*-
"""Trae 本地库直读适配器（不依赖 TokenTracker 等任何第三方）。

数据来源：%APPDATA%\\Trae CN\\ModularData\\ai-agent\\database.db（SQLCipher 4 加密）。
思路：只按 B-tree 页级解密需要的三张表（project / chat_session / chat_turn），
叠加 -wal 里的新页，全程内存中完成，不生成 3.5 GB 明文副本。

AES-256-CBC 用 Windows 系统自带 CNG（bcrypt.dll，ctypes 调用），零第三方依赖；
非 Windows 环境退回 cryptography（若已安装），两者都没有时本适配器不启用。

加密参数（已实测）：page=4096、reserved=80、IV 位于页尾 [4016:4032]；
page1 跳过前 16 字节 salt，解密 [16:4016]，其余页解密 [0:4016]。

口径（token_usage 已逐条校验）：
  total_tokens = prompt_tokens + completion_tokens
  prompt_tokens 已包含 cache_read_input_tokens 与 cache_creation_input_tokens
  reasoning_tokens 包含在 completion_tokens 内
逐请求 credit 在库中为空（fee_usage=null），一律 None，不估算。
"""
import ctypes
import json
import os
import struct
import sys

from .base import Collector, norm_model, parse_ts

PAGE = 4096
RESERVED = 80
IVOFF = PAGE - RESERVED          # 4016
SQLITE_HDR = b'SQLite format 3\x00'
# Trae 的 SQLCipher 主密钥（与 TokenTracker 内置的共享密钥一致，已用 AES 首块常量校验）
DB_KEY = bytes.fromhex('3605f6691095a993f03d5009c918352ef5be31ae31e8f000212b81ff058da773')

APP_NAMES = ('Trae CN', 'TRAE SOLO CN', 'Trae')  # SOLO 库与 CN 数据重叠，只作兜底路径
DB_REL = ('ModularData', 'ai-agent', 'database.db')


def default_db_path():
    """按候选应用目录找第一个存在的库；都不存在时返回 Trae CN 的标准路径。"""
    home = os.path.expanduser('~')
    for app in APP_NAMES:
        p = os.path.join(home, 'AppData', 'Roaming', app, *DB_REL)
        if os.path.isfile(p):
            return p
    return os.path.join(home, 'AppData', 'Roaming', APP_NAMES[0], *DB_REL)


# ---------------- AES-256-CBC 解密（CNG 优先） ----------------

class _CngAes:
    """Windows CNG 对称加密：一次建句柄，逐页解密。"""

    def __init__(self, key):
        self._b = ctypes.WinDLL('bcrypt.dll', use_last_error=True)
        self._alg = ctypes.c_void_p()
        st = self._b.BCryptOpenAlgorithmProvider(
            ctypes.byref(self._alg), ctypes.c_wchar_p('AES'), None, 0)
        if st:
            raise OSError('BCryptOpenAlgorithmProvider %#x' % st)
        mode = 'ChainingModeCBC'
        st = self._b.BCryptSetProperty(
            self._alg, ctypes.c_wchar_p('ChainingMode'), ctypes.c_wchar_p(mode),
            ctypes.c_ulong(ctypes.sizeof(ctypes.c_wchar) * (len(mode) + 1)), 0)
        if st:
            raise OSError('BCryptSetProperty %#x' % st)
        self._key = ctypes.c_void_p()
        kb = ctypes.create_string_buffer(key, len(key))
        st = self._b.BCryptGenerateSymmetricKey(
            self._alg, ctypes.byref(self._key), None, 0, kb, len(key), 0)
        if st:
            raise OSError('BCryptGenerateSymmetricKey %#x' % st)

    def decrypt(self, iv, data):
        out = ctypes.create_string_buffer(len(data))
        n = ctypes.c_ulong(0)
        st = self._b.BCryptDecrypt(
            self._key, data, len(data), None, ctypes.create_string_buffer(iv, 16), 16,
            out, len(data), ctypes.byref(n), 0)
        if st:
            raise OSError('BCryptDecrypt %#x' % st)
        return out.raw[:n.value]

    def close(self):
        try:
            self._b.BCryptDestroyKey(self._key)
        finally:
            self._b.BCryptCloseAlgorithmProvider(self._alg, 0)


def _make_aes(key):
    """返回可逐页 decrypt(iv, data) 的对象；都不可用时抛 RuntimeError。"""
    try:
        return _CngAes(key)
    except Exception as e:
        last = e
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

        class _Cbc:
            def __init__(self, k):
                self._k = k

            def decrypt(self, iv, data):
                d = Cipher(algorithms.AES(self._k), modes.CBC(iv)).decryptor()
                return d.update(data) + d.finalize()

            def close(self):
                pass

        return _Cbc(key)
    except Exception:
        raise RuntimeError('无可用 AES 实现（Windows CNG 不可用，也未安装 cryptography）：%s' % last)


_cng_checked = None


def _aes_available():
    global _cng_checked
    if _cng_checked is None:
        try:
            ctypes.WinDLL('bcrypt.dll')
            _cng_checked = True
        except Exception:
            try:
                import cryptography  # noqa: F401
                _cng_checked = True
            except Exception:
                _cng_checked = False
    return _cng_checked


# ---------------- SQLite 页内结构解析 ----------------

def _varint(buf, pos):
    """SQLite varint：最多 9 字节，前 8 字节各 7 位，第 9 字节 8 位。"""
    val = 0
    for i in range(9):
        b = buf[pos + i]
        if i == 8:
            return (val << 8) | b, pos + 9
        val = (val << 7) | (b & 0x7F)
        if b < 0x80:
            return val, pos + i + 1
    return val, pos + 9


def _decode_record(payload):
    """把 SQLite 记录（record）解码成 Python 值列表。"""
    hsize, pos = _varint(payload, 0)
    types = []
    h = pos
    while h < hsize:
        t, h = _varint(payload, h)
        types.append(t)
    body = hsize
    vals = []
    for t in types:
        if t == 0:
            vals.append(None)
        elif t <= 6:
            n = (1, 2, 3, 4, 6, 8)[t - 1]
            vals.append(int.from_bytes(payload[body:body + n], 'big', signed=True))
            body += n
        elif t == 7:
            vals.append(struct.unpack('>d', payload[body:body + 8])[0])
            body += 8
        elif t == 8:
            vals.append(0)
        elif t == 9:
            vals.append(1)
        elif t >= 12:
            n = (t - 12) // 2 if t % 2 == 0 else (t - 13) // 2
            if t % 2:
                vals.append(payload[body:body + n].decode('utf-8', 'ignore'))
            else:
                vals.append(payload[body:body + n])
            body += n
        else:
            vals.append(None)
    return vals


class _DbReader:
    """按需解密页面，WAL 帧覆盖主库同号页。"""

    def __init__(self, path, aes):
        self.path = path
        self.aes = aes
        self.f = open(path, 'rb')
        self.wal = {}
        self._load_wal()

    def close(self):
        try:
            self.f.close()
        finally:
            self.wal.clear()

    def _load_wal(self):
        wp = self.path + '-wal'
        if not os.path.isfile(wp):
            return
        with open(wp, 'rb') as f:
            data = f.read()
        if len(data) < 32:
            return
        page_size = int.from_bytes(data[8:12], 'big')
        if page_size != PAGE:
            return
        s1, s2 = data[16:20], data[20:24]
        pos = 32
        while pos + 24 + PAGE <= len(data):
            fh = data[pos:pos + 24]
            pgno = int.from_bytes(fh[0:4], 'big')
            if pgno and fh[8:12] == s1 and fh[12:16] == s2:
                self.wal[pgno] = data[pos + 24:pos + 24 + PAGE]
            pos += 24 + PAGE

    def _decrypt(self, raw, pgno):
        start = 16 if pgno == 1 else 0
        iv = raw[IVOFF:IVOFF + 16]
        pt = self.aes.decrypt(iv, raw[start:IVOFF])
        if pgno == 1:
            page = bytearray(raw)
            page[start:IVOFF] = pt
            page[0:16] = SQLITE_HDR
            return bytes(page)
        return pt + raw[IVOFF:]

    def page(self, pgno):
        raw = self.wal.get(pgno)
        if raw is None:
            self.f.seek((pgno - 1) * PAGE)
            raw = self.f.read(PAGE)
        if len(raw) < PAGE:
            raise ValueError('页 %d 超出文件范围' % pgno)
        return self._decrypt(raw, pgno)

    def check_header(self):
        p = self.page(1)
        if int.from_bytes(p[16:18], 'big') != PAGE or p[20] != RESERVED:
            raise RuntimeError('数据库密钥或页面参数不匹配（page=%d reserved=%d）'
                               % (int.from_bytes(p[16:18], 'big'), p[20]))

    def rows(self, root):
        """遍历表 B-tree 的全部行。root 必须是表（rowid）B-tree 的根页。"""
        stack = [root]
        while stack:
            pgno = stack.pop()
            page = self.page(pgno)
            hoff = 100 if pgno == 1 else 0   # 仅 page1 的 B-tree 头在 100 字节数据库头之后
            flags = page[hoff]
            ncell = int.from_bytes(page[hoff + 3:hoff + 5], 'big')
            if flags == 0x05:                     # 内部表页
                base = hoff + 12
                stack.append(int.from_bytes(page[hoff + 8:hoff + 12], 'big'))
                for i in range(ncell):
                    off = int.from_bytes(page[base + 2 * i:base + 2 * i + 2], 'big')
                    stack.append(int.from_bytes(page[off:off + 4], 'big'))
            elif flags == 0x0D:                   # 叶表页
                base = hoff + 8
                for i in range(ncell):
                    off = int.from_bytes(page[base + 2 * i:base + 2 * i + 2], 'big')
                    size, p = _varint(page, off)
                    _rowid, p = _varint(page, p)
                    yield _decode_record(self._payload(page, p, size))

    def _payload(self, page, pos, size):
        usable = PAGE - RESERVED              # 4016
        max_local = usable - 35               # 3981
        min_local = ((usable - 12) * 32 // 255) - 23
        if size <= max_local:
            return page[pos:pos + size]
        k = min_local + ((size - min_local) % (usable - 4))
        local = k if k <= max_local else min_local
        buf = bytearray(page[pos:pos + local])
        nxt = int.from_bytes(page[pos + local:pos + local + 4], 'big')
        remain = size - local
        while remain > 0 and nxt:
            op = self.page(nxt)
            chunk = min(remain, usable - 4)
            buf += op[4:4 + chunk]
            remain -= chunk
            nxt = int.from_bytes(op[0:4], 'big')
        if remain > 0:
            raise ValueError('溢出页链不完整（缺 %d 字节）' % remain)
        return bytes(buf)


# ---------------- 适配器 ----------------

def _int(v):
    try:
        return int(v or 0)
    except Exception:
        return 0


def _json(v):
    if isinstance(v, dict):
        return v
    try:
        o = json.loads(v)
        return o if isinstance(o, dict) else {}
    except Exception:
        return {}


def _ws_of(folders):
    """workspace_folders 可能是字符串或 {path/uri} 对象的列表。"""
    if isinstance(folders, list) and folders:
        f = folders[0]
        if isinstance(f, str):
            p = f
        elif isinstance(f, dict):
            p = f.get('path') or f.get('folder_path') or f.get('uri') or f.get('fs_path') or ''
        else:
            p = ''
        p = str(p or '').rstrip('/\\').replace('file://', '')
        if p:
            return os.path.basename(p.replace('/', '\\'))
    return None


class TraeNative(Collector):
    name = 'trae'
    label = 'Trae（本地直读）'
    db_path = None

    def detect(self):
        p = self.db_path or default_db_path()
        return bool(p) and os.path.isfile(p) and _aes_available()

    def source(self):
        return self.db_path or default_db_path()

    def collect(self):
        path = self.db_path or default_db_path()
        aes = _make_aes(DB_KEY)
        reader = _DbReader(path, aes)
        try:
            reader.check_header()
            roots = self._roots(reader)
            projects = self._projects(reader, roots)
            sessions_meta = self._sessions(reader, roots)
            return self._turns(reader, roots, projects, sessions_meta)
        finally:
            reader.close()
            aes.close()

    # -- 元数据表 --
    def _roots(self, reader):
        roots = {}
        for vals in reader.rows(1):
            if len(vals) >= 4 and vals[0] == 'table':
                roots[str(vals[1])] = int(vals[3] or 0)
        return roots

    def _projects(self, reader, roots):
        proj = {}
        root = roots.get('project')
        if not root:
            return proj
        for v in reader.rows(root):
            if len(v) < 7:
                continue
            pid = str(v[1] or '')
            name = str(v[4] or '').strip()
            path = str(v[6] or '').strip()
            if not name and path:
                name = os.path.basename(path.rstrip('/\\').replace('/', '\\'))
            proj[pid] = name or path or '未知'
        return proj

    def _sessions(self, reader, roots):
        meta = {}
        root = roots.get('chat_session')
        if not root:
            return meta
        for v in reader.rows(root):
            if len(v) < 10:
                continue
            sid = str(v[1] or '')
            if not sid:
                continue
            meta[sid] = {
                'project_id': str(v[2] or ''),
                'title': str(v[8] or '').strip(),
                'created': v[3],
            }
        return meta

    # -- 请求级 token --
    def _turns(self, reader, roots, projects, sessions_meta):
        recs, sess = [], {}
        root = roots.get('chat_turn')
        if not root:
            return recs, [], {}

        for v in reader.rows(root):
            if len(v) < 13:
                continue
            sid = str(v[1] or '')
            ctx = _json(v[9])
            ts = parse_ts(v[10])
            if ts is None or v[12] not in (None, 0):   # deleted_at != 0 跳过
                continue
            tu = ctx.get('token_usage') or {}
            if not isinstance(tu, dict):
                continue
            prompt = _int(tu.get('prompt_tokens'))
            completion = _int(tu.get('completion_tokens'))
            total = _int(tu.get('total_tokens')) or (prompt + completion)
            if prompt + completion <= 0:
                continue
            cached = min(prompt, _int(tu.get('cache_read_input_tokens')))
            cache_write = min(prompt, _int(tu.get('cache_creation_input_tokens')))
            reasoning = min(completion, _int(tu.get('reasoning_tokens')))

            mi = ((ctx.get('persist_user_message_context') or {}).get('model_info') or {})
            if not mi:
                mi = (((ctx.get('turn_record') or {}).get('user_message_context') or {})
                      .get('model_info') or {})
            model = mi.get('model_name') or mi.get('config_name') or 'unknown'

            sm = sessions_meta.get(sid) or {}
            ws = _ws_of(ctx.get('workspace_folders')) or \
                projects.get(sm.get('project_id')) or '未知'

            recs.append({
                'agent': self.name,
                'model': norm_model(model),
                'tt': total,
                'it': prompt,           # 已含 cache_read / cache_creation
                'ot': completion,       # 已含 reasoning
                'ch': cached,
                'cw': cache_write,
                'th': reasoning,
                'credit': None,
                'ts': ts,
                'sid': sid,
                'ws': ws,
                'dur': None,
                'ok': True,
            })

            e = sess.setdefault(sid, {
                'ws': ws,
                'title': sm.get('title') or (self.label + ' 会话'),
                'start': ts,
                'ev': [],
            })
            e['ev'].append(ts)
            if ts < e['start']:
                e['start'] = ts
            if not e['ws'] and ws:
                e['ws'] = ws
            if sm.get('title') and e['title'] != sm['title']:
                e['title'] = sm['title']

        sessions = []
        for sid, e in sess.items():
            ev = sorted(set(e['ev']))
            busy = sum(ev[i + 1] - ev[i] for i in range(len(ev) - 1)
                       if ev[i + 1] - ev[i] <= 300)
            sessions.append({
                'agent': self.name,
                'id': sid[-8:],
                'title': e['title'][:120],
                'ws': e['ws'] or '未知',
                'start': e['start'],
                'busy': int(busy),
                'tools': {},
            })
        return recs, sessions, {}
