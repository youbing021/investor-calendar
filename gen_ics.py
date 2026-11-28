#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
从 index.html 的 EVENTS 数据生成 iCalendar(.ics) 订阅文件。
用法: python3 gen_ics.py <index.html> <输出.ics>
所有时间视为北京时间 (Asia/Shanghai)。
"""
import re
import sys
import os
import json
import html as htmlmod
from datetime import datetime, timedelta

CAL_NAME = "投资日历 · 每日更新市场大事"
PRODID = "-//TouziRili//InvestorCalendar//CN"
TIMEZONE = "Asia/Shanghai"

CATS = {'cn': '国内/政策', 'gl': '海外宏观', 'ai': 'AI/科技', 'ne': '新能源/电池'}


def esc_text(s):
    """RFC 5545 文本转义"""
    return (s.replace('\\', '\\\\')
             .replace(';', '\\;')
             .replace(',', '\\,')
             .replace('\r\n', '\\n')
             .replace('\n', '\\n'))


def esc_param(s):
    """参数值转义（引号包裹）"""
    return '"' + s.replace('\\', '\\\\').replace('"', '\\"').replace(',', '\\,') + '"'


def load_events_json(html_path):
    """优先读取外置 data/events/*.json 合并；返回空则回退内联解析"""
    ev_dir = os.path.join(os.path.dirname(os.path.abspath(html_path)), 'data', 'events')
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
    return merged


def extract_events(html_src):
    """从 index.html 源码中提取 var EVENTS = {...}; 并解析为 dict[date][list[ev]]"""
    m = re.search(r'var EVENTS = \{', html_src)
    if not m:
        raise RuntimeError('未找到 var EVENTS 定义')
    start = m.end() - 1
    depth = 0; instr = False; q = None; i = start
    while i < len(html_src):
        c = html_src[i]
        if instr:
            if c == '\\':
                i += 2; continue
            if c == q:
                instr = False
        elif c in ('"', "'"):
            instr = True; q = c
        elif c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
            if depth == 0:
                break
        i += 1
    block = html_src[start + 1:i]

    events = {}
    # 按日期键切分（用括号配对定位每个键的数组区间，不依赖键在文件中的顺序）
    date_re = re.compile(r"'(\d{4}-\d{2}-\d{2})'\s*:\s*\[")
    pos = 0
    for dm in date_re.finditer(block):
        date_key = dm.group(1)
        arr_start = dm.end() - 1  # 指向 '['
        depth = 0; instr = False; q = None; arr_end = None; i = arr_start
        while i < len(block):
            c = block[i]
            if instr:
                if c == '\\':
                    i += 2; continue
                if c == q:
                    instr = False
            elif c in ('"', "'"):
                instr = True; q = c
            elif c == '[':
                depth += 1
            elif c == ']':
                depth -= 1
                if depth == 0:
                    arr_end = i; break
            i += 1
        if arr_end is None:
            continue
        seg = block[arr_start+1:arr_end]
        # 解析该日期下的事件对象数组
        objs = re.findall(r"\{([^{}]*?)\}", seg, re.S)
        lst = []
        for o in objs:
            def field(name, default=None):
                # 字段值统一用单/双引号包裹；time/key 可能为 null/true/false 无引号
                fm = re.search(r"\"?" + name + r"\"?\s*:\s*(?:\'([^\']*?)\'|\"([^\"]*?)\"|([^,\s}]+))", o, re.S)
                if not fm:
                    return default
                return (fm.group(1) if fm.group(1) is not None else
                        fm.group(2) if fm.group(2) is not None else fm.group(3))
            time_v = field('time')
            title = field('title')
            cat = field('cat')
            key = field('key')
            desc = field('desc', '')
            source = field('source')
            if title is None:
                continue
            lst.append({
                'date': date_key,
                'time': time_v if time_v and time_v != 'null' else None,
                'title': htmlmod.unescape(title),
                'cat': cat or 'gl',
                'key': (key == 'true'),
                'desc': htmlmod.unescape(desc),
                'source': htmlmod.unescape(source) if source else None,
            })
        events[date_key] = lst
    return events


def merge_descs(events, html_path):
    """详情已外置到 data/desc/<日期>.json，这里回填 desc（按标题匹配）"""
    ddir = os.path.join(os.path.dirname(os.path.abspath(html_path)), 'data', 'desc')
    if not os.path.isdir(ddir):
        return 0
    filled = 0
    for d, lst in events.items():
        p = os.path.join(ddir, d + '.json')
        if not os.path.exists(p):
            continue
        try:
            with open(p, encoding='utf-8') as f:
                mp = json.load(f)
        except Exception:
            continue
        for ev in lst:
            if not ev.get('desc') and mp.get(ev['title']):
                ev['desc'] = mp[ev['title']]
                filled += 1
    return filled


def build_ics(events, now_dt):
    lines = []
    lines.append('BEGIN:VCALENDAR')
    lines.append('VERSION:2.0')
    lines.append('PRODID:' + PRODID)
    lines.append('CALSCALE:GREGORIAN')
    lines.append('METHOD:PUBLISH')
    lines.append('X-WR-CALNAME:' + esc_text(CAL_NAME))
    lines.append('X-WR-TIMEZONE:' + TIMEZONE)
    lines.append('X-APPLE-CALENDAR-COLOR:#E8A33D')

    uid_seq = 0
    for date_key in sorted(events.keys()):
        for ev in events[date_key]:
            uid_seq += 1
            lines.append('BEGIN:VEVENT')
            lines.append('UID:tzr-' + date_key.replace('-', '') + '-' + str(uid_seq) + '@touzirili.com')
            lines.append('DTSTAMP:' + now_dt.strftime('%Y%m%dT%H%M%SZ'))

            title = ev['title']
            if ev.get('key'):
                title = '【重点】' + title
            cat_label = CATS.get(ev.get('cat'), '市场事件')
            summary = title + ' · ' + cat_label

            ev_time = ev.get('time')
            if ev_time and ':' in ev_time:
                # 定时事件：按北京时间 TZID 写入，默认时长1小时
                hh, mm = ev_time.split(':')[:2]
                start = datetime(int(date_key[0:4]), int(date_key[5:7]), int(date_key[8:10]),
                                 int(hh), int(mm))
                end = start + timedelta(hours=1)
                lines.append('DTSTART;TZID=' + TIMEZONE + ':' + start.strftime('%Y%m%dT%H%M%S'))
                lines.append('DTEND;TZID=' + TIMEZONE + ':' + end.strftime('%Y%m%dT%H%M%S'))
            else:
                # 全天事件
                y, mo, d = int(date_key[0:4]), int(date_key[5:7]), int(date_key[8:10])
                end_d = datetime(y, mo, d) + timedelta(days=1)
                lines.append('DTSTART;VALUE=DATE:' + date_key.replace('-', ''))
                lines.append('DTEND;VALUE=DATE:' + end_d.strftime('%Y%m%d'))

            lines.append('SUMMARY:' + esc_text(summary))
            lines.append('CATEGORIES:' + esc_text(cat_label))
            desc_ics = ev.get('desc') or ''
            if ev.get('source'):
                desc_ics = (desc_ics + '\n' if desc_ics else '') + '来源：' + ev['source']
            if desc_ics:
                lines.append('DESCRIPTION:' + esc_text(desc_ics))
            lines.append('END:VEVENT')
    lines.append('END:VCALENDAR')
    return '\r\n'.join(lines) + '\r\n'


def main():
    if len(sys.argv) < 3:
        print('用法: python3 gen_ics.py <index.html> <输出.ics>', file=sys.stderr)
        sys.exit(1)
    html_path, out_path = sys.argv[1], sys.argv[2]
    with open(html_path, 'r', encoding='utf-8') as f:
        src = f.read()
    events = load_events_json(html_path)
    if not events:
        events = extract_events(src)
    filled = merge_descs(events, html_path)
    ics = build_ics(events, datetime.utcnow())
    with open(out_path, 'w', encoding='utf-8') as f:
        f.write(ics)
    total = sum(len(v) for v in events.values())
    print(f'OK: 解析 {len(events)} 个日期, 共 {total} 条事件（回填详情 {filled} 条） → {out_path}')


if __name__ == '__main__':
    main()
