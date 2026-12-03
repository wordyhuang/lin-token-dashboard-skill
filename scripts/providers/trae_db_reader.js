#!/usr/bin/env node
/*
 * Trae 请求级 token 读取桥接器。
 *
 * 为什么需要 Node：Trae 把每次 turn 的 usage 写进 SQLCipher 4 加密的 SQLite
 * (ModularData/ai-agent/database.db)。Python 标准库没有 AES，解不了。本脚本
 * 直接复用本机 TokenTracker 已安装的只读快照读取器（wa-sqlite + 逐页解密），
 * 不复制代码、不落盘明文、不碰登录态，只把 turn 级 token 投影成 JSON 输出。
 *
 * 依赖（缺任一即退出码 2，由 Python 侧降级到队列采集器）：
 *   - 本机安装 TokenTracker（默认 ~/.tokentracker/tracker/app）
 *   - 该安装内含 node_modules/@journeyapps/wa-sqlite
 *   - 可用 TOKENTRACKER_APP_DIR 覆盖安装路径
 *
 * 输出：JSON 数组到 stdout，每项 {session_id,turn_id,ts,model,u}。
 * u 为原始 token_usage 对象，字段语义见 trae-db.js 的 TOKEN_FIELDS。
 * 隐私：只投影 token / 模型 / 时间戳 / ID，提示词与会话标题不出 SQLite。
 */
'use strict';

const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const TRACKER_APP_DIR = process.env.TOKENTRACKER_APP_DIR
  || path.join(os.homedir(), '.tokentracker', 'tracker', 'app');

function fail(msg, code = 2) {
  process.stderr.write('[trae_db_reader] ' + msg + '\n');
  process.exit(code);
}

let readTraeUsageRows, resolveTraeDbPaths;
try {
  const lib = require(path.join(TRACKER_APP_DIR, 'src', 'lib', 'trae-db.js'));
  readTraeUsageRows = lib.readTraeUsageRows;
  resolveTraeDbPaths = lib.resolveTraeDbPaths;
} catch (err) {
  fail('TokenTracker 读取器不可用: ' + err.message);
}

(async () => {
  let dbPaths;
  try {
    dbPaths = resolveTraeDbPaths();
  } catch (err) {
    fail('探测 Trae 数据库失败: ' + err.message);
  }
  if (!dbPaths.length) fail('未发现 Trae 数据库');

  // 按 (session_id, turn_id) 去重。多个客户端（Trae CN / TRAE SOLO CN）
  // 会写同一批会话，id 是各库独立的 rowid，不能当去重键。
  // 严格模式：任一库读失败就 rc=3 让调用方整体重试。绝不用残缺数据冒充全量——
  // SOLO 库只是 CN 的子集，漏掉 CN 会静默丢 77% 的用量。
  const seen = new Set();
  const out = [];
  for (const dbPath of dbPaths) {
    let rows;
    try {
      rows = await readTraeUsageRows(dbPath);
    } catch (err) {
      process.stderr.write('[trae_db_reader] 库读取失败 ' + dbPath + ': ' + err.message + '\n');
      process.exit(3);
    }
    for (const r of rows) {
      if (!r.usage) continue;
      const key = r.session_id + '|' + r.turn_id;
      if (seen.has(key)) continue;
      seen.add(key);
      out.push({
        session_id: r.session_id,
        turn_id: r.turn_id,
        ts: r.created_at || r.updated_at || null,
        model: r.model,
        u: r.usage,
      });
    }
  }
  process.stdout.write(JSON.stringify(out));
})().catch((err) => fail('读取失败: ' + err.message));
