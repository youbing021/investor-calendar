#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
sanitize_mp.py —— 把投资日历事件整理成「公众号脱敏版」文稿草稿

合规定位（重要）：
  站点是个人投研自用；公众号属于国内公域渠道。无证券投资咨询资质时，
  不在公域点名具体个股、不给买卖/价位/涨跌结论。本脚本据此做自动脱敏：
    - 整段删除【3 代表个股】；
    - 去掉“名称（代码）”和个股词表里的裸名称；
    - 把“龙头/受益标的/可对照/个股”等指向性措辞改成板块中性说法；
    - 保留：公开事实、板块梳理、传导节奏、风险提示、跟踪验证点、来源。

用法：
    python3 sanitize_mp.py 2026-11-11                 # 单日
    python3 sanitize_mp.py 2026-11-11 2026-11-13     # 日期区间（含首尾）
    python3 sanitize_mp.py --today                    # 今天
    python3 sanitize_mp.py 2026-11-11 -o 草稿.md     # 指定输出文件
    python3 sanitize_mp.py 2026-11-11 --drop-announce # 直接剔除个股公告/财报类条目

输出：Markdown 草稿，可再人工润色；文末附固定免责声明。
自检：若草稿里仍残留括号内代码 / 词表内个股名，会在结尾告警，需人工再核。
"""
import json
import os
import re
import sys
import glob
from datetime import datetime, date

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, 'data')

# 个股代码：A 股 6 位 / 港股 5 位 .HK，必须挂在括号内，避免把年份/金额/编号误判为代码
SEG_CODE_RE = re.compile(r'[一-龥A-Za-z0-9·]{2,}（(?:\d{6}|\d{5}\.HK)[^）]*）')
MARKER_RE = re.compile(r'【\d\s*[^】]*】')
CODE_RE = re.compile(r'（\s*(?:\d{6}|\d{5}\.HK)\s*）')

# 指向个股的措辞 → 板块中性说法
LABEL_MAP = {
    '龙头股': '板块内主要公司',
    '龙头': '板块内主要公司',
    '受益标的': '相关板块',
    '纯正受益': '相关板块',
    '可对照': '相关板块内主体',
    '对照个股': '相关板块内主体',
    '科技股': '科技板块',
    '概念股': '相关概念板块',
    '次新股': '新股',
    '个股': '相关主体',
    '标的': '相关主体',
    '利好': '有利于',
    '跟涨': '获得关注',
    '翻倍': '增长一倍',
}

# 个股公告类标题识别：命中词表，或“公司名+公告动作”
ANNOUNCE_VERB = (
    '停牌|复牌|增持|减持|回购|三季报|半年报|年报|季报|重组|收购|出售|公告|'
    '涨停|跌停|临停|申购|上市流通|资产购买|澄清|中标|签约|转让|控制权|IPO|'
    '上会|退市|异动|员工持股|净利|营收|业绩|拟投资|扩产|大单|订单|签|获批'
)
ANNOUNCE_SUFFIX = '股份|集团|科技|电子|光电|电气|通信|新材|智能|药业|医药|重工|化学|环境|材料|能源'
ANNOUNCE_RE = re.compile(r'[一-龥A-Za-z]{2,8}(?:' + ANNOUNCE_SUFFIX + r')(?:' + ANNOUNCE_VERB + r')')
ANNOUNCE_CATS = {
    '订单中标', '增持回购', '并购重组', '退市风险', '监管处罚', '资本运作', 'IPO', '解禁',
}

# 六段标记 → 公众号友好小标题；【3 代表个股】整段丢弃
KEEP_HEAD = {
    '1': '事件事实',
    '2': '涉及板块',
    '4': '传导与节奏',
    '5': '风险提示',
    '6': '跟踪验证点',
}
DROP_KEY = '代表个股'

DISCLAIMER = '以上为公开信息整理，不构成投资建议，据此操作风险自担。'


def load_json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def load_events():
    """合并 data/events/*.json -> { 'YYYY-MM-DD': [ev, ...] }"""
    events = {}
    for p in sorted(glob.glob(os.path.join(DATA, 'events', '*.json'))):
        data = load_json(p)
        for d, items in data.items():
            events.setdefault(d, []).extend(items or [])
    return events


def load_desc():
    """合并 data/desc/*.json -> { 标题: desc 正文 }"""
    desc = {}
    for p in sorted(glob.glob(os.path.join(DATA, 'desc', '*.json'))):
        data = load_json(p)
        for t, d in data.items():
            if isinstance(d, str) and d.strip():
                desc[t] = d
    return desc


def load_stocks():
    p = os.path.join(DATA, 'stocks.json')
    if os.path.exists(p):
        return load_json(p)
    return []


def split_sections(desc):
    """按六段标记切分，返回 [(标记, 正文), ...]；开头前言标记为空串。"""
    parts = MARKER_RE.split(desc)
    marks = MARKER_RE.findall(desc)
    seqs = []
    if parts[0].strip():
        seqs.append(('', parts[0]))
    for m, b in zip(marks, parts[1:]):
        seqs.append((m, b))
    return seqs


def clean_text(text, stocks):
    # 1) 去掉“名称（代码…）”整段
    text = SEG_CODE_RE.sub('', text)
    # 2) 去掉个股词表里的裸名称（长名优先，避免短名误删）
    for name in sorted(stocks, key=len, reverse=True):
        if name and name in text:
            text = text.replace(name, '')
    # 3) 指向性措辞中性化
    for a, b in LABEL_MAP.items():
        text = text.replace(a, b)
    # 4) 清理残留标点与空白
    text = re.sub(r'[，、；：]\s*[，、；：]+', '，', text)
    text = re.sub(r'[，、；：]\s*[，、；：]?$', '', text)
    text = re.sub(r'\s+', ' ', text).strip(' ，、；：')
    return text


def sanitize(desc, stocks):
    """返回 [(小标题, 正文), ...]；丢弃个股段。"""
    out = []
    for mark, body in split_sections(desc):
        if DROP_KEY in mark:
            continue
        body = clean_text(body, stocks)
        if not body:
            continue
        num = re.search(r'【(\d)', mark)
        head = KEEP_HEAD.get(num.group(1) if num else '', '')
        out.append((head, body))
    return out


def fmt_date(d):
    try:
        dt = datetime.strptime(d, '%Y-%m-%d')
        return f'{dt.month}/{dt.day}'
    except Exception:
        return d


def clean_title(title, stocks=None):
    """标题层：去括号代码、个股名 + 指向性/风险词中性化；公司名归入公告类告警由人工处理。"""
    title = SEG_CODE_RE.sub('', title)
    if stocks:
        for name in sorted(stocks, key=len, reverse=True):
            if name and name in title:
                title = title.replace(name, '')
    for a, b in LABEL_MAP.items():
        title = title.replace(a, b)
    title = re.sub(r'[（(]\s*公司官方\s*[)）]', '（公司官方）', title)
    title = re.sub(r'[，、；：]\s*[，、；：]+', '，', title)
    return title.strip(' ，、；：')


def is_announcement(title, stocks, cat=None):
    """个股公告/财报/重组类标题：公域不建议点名搬运，需整段改写或剔除。"""
    if cat in ANNOUNCE_CATS:
        return True
    if cat == '行业会议':
        return bool(re.match(r'\s*\*?ST', title))
    if re.match(r'\s*\*?ST', title):
        return True
    if any(name and name in title for name in stocks):
        return True
    if ANNOUNCE_RE.search(title):
        return True
    return False


def build_article(events, desc, stocks, start, end, drop_announce=False):
    lines = []
    title_range = fmt_date(start) if start == end else f'{fmt_date(start)}—{fmt_date(end)}'
    lines.append(f'# 投资日历 · {title_range} 事件梳理')
    lines.append('')
    lines.append('> 仅整理公开政策、数据与行业信息，涉及板块作中性梳理，不针对具体个股，不构成投资建议。')
    lines.append('')

    kept = 0
    announce = []        # 个股公告/财报/重组类
    residual_codes = []  # 脱敏后仍残留括号代码
    residual_names = []  # 脱敏后仍残留词表内个股名

    for d in sorted(events.keys()):
        if start and d < start:
            continue
        if end and d > end:
            continue
        for ev in events[d]:
            t = ev.get('title', '').strip()
            body = desc.get(t, '').strip()
            ann = is_announcement(t, stocks)

            if ann and drop_announce:
                continue

            if not body:
                # 无详情的条目只留事实标题，不补写推演
                if ann:
                    announce.append(t)
                    if drop_announce:
                        continue
                lines.append(f'### {fmt_date(d)} {ev.get("time") or "全天"} {clean_title(t, stocks)}')
                if ev.get('source'):
                    lines.append(f'来源：{ev["source"]}')
                lines.append('')
                kept += 1
                continue

            sections = sanitize(body, stocks)
            if not sections:
                continue

            if ann:
                announce.append(t)

            if not (ann and drop_announce):
                lines.append(f'### {fmt_date(d)} {ev.get("time") or "全天"} {clean_title(t, stocks)}')
                if ev.get('source'):
                    lines.append(f'来源：{ev["source"]}')
                lines.append('')
                for head, text in sections:
                    if head:
                        lines.append(f'**{head}**：{text}')
                    else:
                        lines.append(text)
                lines.append('')

            # 自检：基于脱敏后的最终文本（标题 + 各段正文）；公告类已单列，不再重复告警
            final_text = t + ' ' + ' '.join(x[1] for x in sections)
            if not ann:
                if CODE_RE.search(final_text):
                    residual_codes.append(t)
                for name in stocks:
                    if name and len(name) >= 3 and name in final_text:
                        residual_names.append((t, name))
            kept += 1

    lines.append('---')
    lines.append(DISCLAIMER)

    # 自检告警
    if announce:
        lines.append('')
        lines.append('> ⚠️ 以下为个股公告/财报/重组类标题，公域公众号不建议点名搬运；如要保留，只提炼所属板块与事件性质，去掉公司名：')
        for t in announce:
            lines.append(f'- [公告类] {t}')
    if residual_codes:
        lines.append('')
        lines.append('> ⚠️ 以下条目脱敏后仍残留括号内股票代码，发布前需人工删除：')
        for t in residual_codes:
            lines.append(f'- [代码残留] {t}')
    if residual_names:
        lines.append('')
        lines.append('> ⚠️ 以下条目脱敏后仍残留词表内个股名，发布前需人工再核：')
        for t, n in residual_names:
            lines.append(f'- [个股名残留] {t}（{n}）')

    return '\n'.join(lines), kept


def main():
    argv = sys.argv[1:]
    args, opts = [], {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ('-o', '--out'):
            opts[a] = argv[i + 1]
            i += 2
        elif a.startswith('--') and '=' in a:
            k, v = a.split('=', 1)
            opts[k] = v
            i += 1
        elif a.startswith('--'):
            opts[a] = True
            i += 1
        else:
            args.append(a)
            i += 1

    today = date.today().isoformat()
    if '--today' in opts:
        start = end = today
    elif args:
        start = args[0]
        end = args[1] if len(args) > 1 else start
    else:
        start = end = today

    events = load_events()
    desc = load_desc()
    stocks = load_stocks()

    drop_announce = '--drop-announce' in opts
    article, kept = build_article(events, desc, stocks, start, end, drop_announce=drop_announce)

    out = opts.get('-o') or opts.get('--out')
    if out:
        with open(out, 'w', encoding='utf-8') as f:
            f.write(article)
        print(f'已生成 {out}，共 {kept} 条，个股段已剔除。')
    else:
        print(article)


if __name__ == '__main__':
    main()
