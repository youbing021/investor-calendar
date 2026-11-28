#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
split_events.py —— 把 index.html 里内联的事件标题库（EVENTS）按月份外置，首屏不再内联全量。

做法：
  - 用 node 权威解析内联 EVENTS（与 gen_lite.py 同一套口径），按月份分组写入
    data/events/YYYY-MM.json：{ "YYYY-MM-DD": [ {time,title,cat,key,source,url,...}, ... ] }
  - 与已有月份 JSON 合并（按标题去重，新条目补进去），不覆盖历史月份；
  - 额外生成 data/stocks.json：从全量事件标题、更新日志、外置 desc 提取的个股名称表，
    供首屏未加载月份的个股加亮兜底；
  - 完成后把内联 EVENTS 重置为空对象，页面运行时再按月份懒加载。

幂等：可反复运行；内联已为空时不删历史月份文件。

用法：
  python3 split_events.py [index.html] [--dry]
"""
import json
import os
import re
import subprocess
import sys

ARGS = [a for a in sys.argv[1:] if not a.startswith('--')]
SRC = ARGS[0] if ARGS else 'index.html'
DRY = '--dry' in sys.argv
BASE = os.path.dirname(os.path.abspath(SRC))
EV_DIR = os.path.join(BASE, 'data', 'events')
DESC_DIR = os.path.join(BASE, 'data', 'desc')

# 名称（代码）配对：与前端 PAIR_RE 对齐
PAIR_RE = re.compile(
    r"(^|[，、。；：！？\s（(【::\"'’])"
    r"([\u4e00-\u9fa5]{2,6})[（(]"
    r"((?:[0-9]{6}(?:\.(?:SH|SZ|BJ))?)|(?:[0-9]{3,5}\.HK)|(?:[A-Z]{2}[0-9]{6}))"
)
NOT_STOCK = {'指数', '板块', '龙头', '权重', '方向', '概念', '行业', '标的', '个股'}
SEED_STOCKS = ['中国银行','交通银行','建设银行','农业银行','邮储银行','兴业银行','浦发银行','民生银行',
    '平安银行','光大银行','中信银行','中国石化','中国神华','中国建筑','中国铁建','中国中铁',
    '中国中车','中国平安','中国人寿','中国太保','中国联通','中国移动','中国核电','中国电建',
    '中国铝业','中国船舶','大秦铁路','京沪高铁','长江电力','三峡能源','紫金矿业','山东黄金',
    '宝钢股份','万华化学','海螺水泥','上汽集团','比亚迪','长城汽车','隆基绿能','通威股份',
    '阳光电源','亿纬锂能','天齐锂业','赣锋锂业','京东方A','中国中免','中国卫通','中国稀土']

# 保留给前端的轻量字段（desc 早已外置，不再带回）
KEEP_FIELDS = ('date', 'time', 'title', 'cat', 'key', 'source', 'url')


def node_dump_events(html):
    """括号配对截取内联 EVENTS，用 node eval 导出为 Python dict"""
    m = re.search(r'var EVENTS = \{', html)
    if not m:
        return {}, None
    start = m.end() - 1
    depth = 0
    instr = False
    q = None
    i = start
    end = None
    while i < len(html):
        c = html[i]
        if instr:
            if c == '\\':
                i += 2
                continue
            if c == q:
                instr = False
        elif c in ('"', "'"):
            instr, q = True, c
        elif c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
            if depth == 0:
                end = i + 1
                break
        i += 1
    if end is None:
        return {}, None
    block = html[start:end]
    js = 'module.exports=' + block + ';'
    tmp = os.path.join(BASE, '.events_tmp.js')
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(js)
    try:
        out = subprocess.check_output(
            ['node', '-e', "process.stdout.write(JSON.stringify(require(process.argv[1])))", tmp],
            cwd=BASE).decode('utf-8')
        events = json.loads(out)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return events, (m.start(), end)


def load_existing_month(mk):
    p = os.path.join(EV_DIR, mk + '.json')
    if os.path.exists(p):
        try:
            with open(p, encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def clean_ev(ev):
    out = {k: ev[k] for k in KEEP_FIELDS if k in ev and ev[k] is not None}
    return out


def merge_month(existing, new_items_by_date):
    out = dict(existing or {})
    for d, items in new_items_by_date.items():
        merged = list(out.get(d, []))
        seen = {(e.get('title'), e.get('time'), e.get('cat')) for e in merged}
        for ev in items:
            k = (ev.get('title'), ev.get('time'), ev.get('cat'))
            if k in seen:
                continue
            seen.add(k)
            merged.append(ev)
        out[d] = merged
    return out


def collect_stocks(events, updates, desc_map):
    names = set(SEED_STOCKS)

    def scan(text):
        if not text:
            return
        for mm in PAIR_RE.finditer(text):
            name = mm.group(2)
            if name and name not in NOT_STOCK and not name.endswith('指数'):
                names.add(name)

    for d, items in events.items():
        for ev in items:
            scan(ev.get('title'))
    for b in updates.get('batches', []) or []:
        for it in b.get('items', []) or []:
            scan(it.get('title'))
            scan(it.get('desc'))
    ur = updates.get('us_review') or {}
    scan(ur.get('title'))
    scan(ur.get('desc'))
    for d, mp in desc_map.items():
        for t, desc in mp.items():
            scan(t)
            scan(desc)
    return sorted(names)


def load_desc_map():
    desc_map = {}
    if os.path.isdir(DESC_DIR):
        for fn in os.listdir(DESC_DIR):
            if fn.endswith('.json'):
                try:
                    with open(os.path.join(DESC_DIR, fn), encoding='utf-8') as f:
                        desc_map[fn[:-5]] = json.load(f)
                except Exception:
                    pass
    return desc_map


def parse_updates(html):
    m = re.search(r'const TODAY_UPDATES = (\{.*?\});', html, re.S)
    if not m:
        return {}
    try:
        return json.loads(m.group(1))
    except Exception:
        return {}


def main():
    html = open(SRC, encoding='utf-8').read()
    events, span = node_dump_events(html)
    events = {d: [clean_ev(ev) for ev in items] for d, items in events.items()}
    updates = parse_updates(html)
    desc_map = load_desc_map()

    by_month = {}
    for d, items in events.items():
        by_month.setdefault(d[:7], {})[d] = items

    total = sum(len(v) for v in events.values())
    os.makedirs(EV_DIR, exist_ok=True)

    for mk, data in by_month.items():
        merged = merge_month(load_existing_month(mk), data)
        if not DRY:
            with open(os.path.join(EV_DIR, mk + '.json'), 'w', encoding='utf-8') as f:
                json.dump(merged, f, ensure_ascii=False, separators=(',', ':'))

    stocks = collect_stocks(events, updates, desc_map)
    if not DRY:
        with open(os.path.join(BASE, 'data', 'stocks.json'), 'w', encoding='utf-8') as f:
            json.dump(stocks, f, ensure_ascii=False, separators=(',', ':'))

    # 内联 EVENTS 重置为空对象（锚点 var EVENTS 保留，便于 gen_updates 定位插入）
    if span and not DRY:
        s, e = span
        new_html = html[:s] + 'var EVENTS = {};' + html[e:]
        new_html = new_html.replace('var EVENTS = {};;', 'var EVENTS = {};')
        open(SRC, 'w', encoding='utf-8').write(new_html)

    print(f'OK: 解析内联事件 {total} 条，拆分到 {len(by_month)} 个月份文件；个股词表 {len(stocks)} 个 → {EV_DIR}')
    if DRY:
        print('dry-run：未写入')


if __name__ == '__main__':
    main()
