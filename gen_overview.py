#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
gen_overview.py —— 把"更新日志"与"近期速览"生成外置 JSON（首屏不内联，页面懒加载）：

  data/updates.json  : { "title": "更新日志 · M/D", "body": "<置顶卡片 + 各批次 HTML>" }
  data/overview.json : { "body": "<ul>...</ul>" }

数据源：
  - 更新日志来自 TODAY_UPDATES（由 gen_updates.py 维护），只保留当天批次，次日自动重置；
  - 速览来自 EVENTS，只展示从本周一（含）起的事件标题。

说明：
  - 页面 index.html 里这两个区块已是占位骨架，本脚本只写 JSON，不再改写骨架 HTML；
  - 页面加载到区块附近时再 fetch 对应 JSON 填充，个股加亮/折叠由前端装饰函数补跑。

用法：
    python3 gen_overview.py [index.html] [out]
"""
import json
import os
import re
import sys
from datetime import datetime, timedelta

SRC = sys.argv[1] if len(sys.argv) > 1 else 'index.html'
OUT = sys.argv[2] if len(sys.argv) > 2 else SRC
DATADIR = os.path.join(os.path.dirname(os.path.abspath(SRC)), 'data')

FIELD_RE = {
    'time': r"time:\s*(null|'((?:[^'\\]|\\.)*)'|\"((?:[^\"\\]|\\.)*)\")",
    'title': r"title:\s*'((?:[^'\\]|\\.)*)'",
    'cat': r"cat:\s*'((?:[^'\\]|\\.)*)'",
    'desc': r"desc:\s*'((?:[^'\\]|\\.)*)'",
    'source': r"source:\s*'((?:[^'\\]|\\.)*)'",
}


def unquote(s):
    if s is None:
        return None
    return s.replace("\\'", "'").replace('\\"', '"').replace('\\\\', '\\')


def parse_events(html):
    """从 html 中提取 EVENTS -> { 'YYYY-MM-DD': [{time,title,cat,desc,source}] }"""
    m = re.search(r'var EVENTS = (\{.*?\});', html, re.S)
    if not m:
        raise SystemExit('未找到 var EVENTS 数据块')
    body = m.group(1)
    events = {}
    keys = [(mm.start(), mm.group(1)) for mm in re.finditer(r"'(\d{4}-\d{2}-\d{2})'\s*:", body)]
    for i, (pos, d) in enumerate(keys):
        end = keys[i + 1][0] if i + 1 < len(keys) else len(body)
        chunk = body[pos:end]
        items = []
        for tm in re.finditer(r"\{\s*(.*?)\s*\}", chunk, re.S):
            raw = tm.group(1)
            f_time = re.search(FIELD_RE['time'], raw)
            f_title = re.search(FIELD_RE['title'], raw)
            if not f_title:
                continue
            if f_time and f_time.group(1) != 'null':
                t = f_time.group(2) or f_time.group(3)
            else:
                t = None
            f_cat = re.search(FIELD_RE['cat'], raw)
            f_desc = re.search(FIELD_RE['desc'], raw)
            f_src = re.search(FIELD_RE['source'], raw)
            items.append({
                'time': unquote(t),
                'title': unquote(f_title.group(1)),
                'cat': unquote(f_cat.group(1)) if f_cat else None,
                'desc': unquote(f_desc.group(1)) if f_desc else None,
                'source': unquote(f_src.group(1)) if f_src else None,
            })
        events[d] = items
    return events


def fmt_date(ymd):
    """YYYY-MM-DD -> M/D，如 2026-09-07 -> 9/7"""
    if not ymd:
        return ''
    d = datetime.strptime(ymd, '%Y-%m-%d')
    return f'{d.month}/{d.day}'


def week_start_key(today=None):
    t = today or datetime.now()
    monday = t - timedelta(days=t.weekday())
    return monday.strftime('%Y-%m-%d')


def esc(s):
    if s is None:
        return ''
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def parse_today_updates(html):
    """解析 TODAY_UPDATES -> {'date':..., 'batches':[...]}，缺省返回空结构"""
    m = re.search(r'const TODAY_UPDATES = (\{.*?\});', html, re.S)
    if not m:
        return {'date': None, 'batches': []}
    try:
        return json.loads(m.group(1))
    except Exception:
        return {'date': None, 'batches': []}


def load_events(html):
    """优先读取外置 data/events/*.json 合并；为空时回退解析内联 EVENTS"""
    ev_dir = os.path.join(DATADIR, 'events')
    merged = {}
    if os.path.isdir(ev_dir):
        for fn in sorted(os.listdir(ev_dir)):
            if not fn.endswith('.json'):
                continue
            try:
                with open(os.path.join(ev_dir, fn), encoding='utf-8') as f:
                    data = json.load(f)
                for d, items in (data or {}).items():
                    merged.setdefault(d, []).extend(items)
            except Exception:
                pass
    if merged:
        return merged
    return parse_events(html)


def build_updates(updates, src_index):
    """按 TODAY_UPDATES 生成更新日志 body：市场复盘置顶 + 批次按 ts 倒序；来源从 EVENTS 反查"""
    date = updates.get('date') or ''
    batches = sorted(updates.get('batches', []), key=lambda b: b.get('ts', ''), reverse=True)
    parts = []

    # 市场复盘置顶卡片（TODAY_UPDATES.us_review，当日有效，跨日保留）
    ur = updates.get('us_review') or {}
    if ur.get('title'):
        label = ur.get('label') or '市场复盘'
        pin = ['<div class="tu-batch tu-pin">',
               f'<div class="tu-ts">📌 {esc(label)} · 置顶</div>',
               f'<div class="tu-pin-title">{esc(ur["title"])}</div>']
        if ur.get('desc'):
            pin.append(f'<div class="tu-desc tu-pin-desc">{esc(ur["desc"])}</div>')
        pin.append('</div>')
        parts.append('\n'.join(pin))

    for b in batches:
        ts = b.get('ts', '')
        items = b.get('items', [])
        if items:
            lis = []
            for it in items:
                d = it.get('date') or date
                if it.get('time'):
                    head = f'<b>{fmt_date(d)} {esc(it["time"])}</b>'
                else:
                    head = f'<b>{fmt_date(d)}</b>'
                src = it.get('source') or src_index.get((d, it.get('title'))) or ''
                src_html = f'<span class="tu-src"> · 来源 · {esc(src)}</span>' if src else ''
                if it.get('desc'):
                    lis.append(f'<li>{head}{esc(it["title"])}{src_html}\n<div class="tu-desc">{esc(it["desc"])}</div></li>')
                else:
                    lis.append(f'<li>{head}{esc(it["title"])}{src_html}</li>')
            ul = '<ul>\n' + '\n'.join(lis) + '\n</ul>'
        else:
            ul = '<p class="tu-none">本次无新增事件。</p>'
        parts.append(f'<div class="tu-batch">\n<div class="tu-ts">{esc(ts)} 更新</div>\n{ul}\n</div>')

    body = '\n'.join(parts)
    if not body:
        body = '<p class="tu-none">今日暂无更新记录。</p>'
    title = '更新日志 · ' + fmt_date(date) if date else '更新日志'
    return {'title': title, 'body': body}


def build_overview(events):
    """速览：本周一（含）起的事件标题列表"""
    week_start = week_start_key()
    lis = []
    for date_key in sorted(events.keys()):
        if date_key < week_start:
            continue
        items = sorted(events[date_key], key=lambda x: (x.get('time') is None, x.get('time') or ''))
        for it in items:
            if it.get('time'):
                head = f'<b>{fmt_date(date_key)} {esc(it["time"])}</b>'
            else:
                head = f'<b>{fmt_date(date_key)}</b>'
            lis.append(f'<li>{head}{esc(it["title"])}</li>')
    body = '<ul>\n' + '\n'.join(lis) + '\n</ul>'
    return {'body': body}


def main():
    html = open(SRC, encoding='utf-8').read()
    events = load_events(html)
    updates = parse_today_updates(html)

    src_index = {}
    for dkey, items in events.items():
        for it in items:
            src_index[(dkey, it['title'])] = it.get('source') or ''

    upd = build_updates(updates, src_index)
    ov = build_overview(events)

    os.makedirs(DATADIR, exist_ok=True)
    with open(os.path.join(DATADIR, 'updates.json'), 'w', encoding='utf-8') as f:
        json.dump(upd, f, ensure_ascii=False, separators=(',', ':'))
    with open(os.path.join(DATADIR, 'overview.json'), 'w', encoding='utf-8') as f:
        json.dump(ov, f, ensure_ascii=False, separators=(',', ':'))

    ws = week_start_key()
    shown = [d for d in events if d >= ws]
    total = sum(len(events[d]) for d in shown)
    n_batch = len(updates.get('batches', []))
    print(f'OK: 更新日志 {n_batch} 批（{updates.get("date") or "未设置"}）· 速览 {total} 条（本周一 {ws} 起，{len(shown)} 个日期）')
    print(f'    → {os.path.join(DATADIR, "updates.json")}')
    print(f'    → {os.path.join(DATADIR, "overview.json")}')


if __name__ == '__main__':
    main()
