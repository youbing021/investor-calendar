#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
gen_mp_drafts.py —— 17:00 轮生成两份「公众号可发布口径」脱敏草稿

栏目口径（与封面定稿一致）：
  - 明日观察：次日日历中的重要事件；
  - 讯息速递：当日日历中的重要事件。

合规处理（复用 sanitize_mp.py）：
  - 整段删除【3 代表个股】，去除个股名称与代码；
  - 自动剔除个股公告/财报/重组/解禁/ST 等公告类条目；
  - 保留政策、数据、会议类事件的事实、板块、节奏、风险与跟踪点；
  - 文末附固定免责声明；草稿不含自检告警块，公告类已在生成时剔除。

用法：
    python3 gen_mp_drafts.py                # 按今天/明天生成
    python3 gen_mp_drafts.py --date 2026-12-28   # 指定“今天”日期（测试用）

输出目录：/home/user/OPC公众号稿/<YYYY-MM-DD>/明日观察.md、讯息速递.md
"""
import os
import re
import sys
from datetime import date, timedelta

import sanitize_mp as S

OUT_BASE = os.environ.get('MP_DRAFT_DIR', '/home/user/OPC公众号稿')

# 公域违禁/风险词（草稿成稿后扫描，命中则在汇报里提示人工复核，不写进免责声明）
BANNED_WORDS = [
    '必涨', '暴涨', '翻倍', '稳赚', '满仓', '抄底', '买点', '卖点', '目标价',
    '龙头', '标的', '受益股', '牛股', '荐股', '带单', '承诺收益',
]


def clean_article(events, desc, stocks, day, column):
    lines = [f'# {column}', '']
    lines.append('> 仅整理公开政策、数据与行业信息，涉及板块作中性梳理，不针对具体个股，不构成投资建议。')
    lines.append('')

    kept = 0
    banned_hits = []

    day_items = sorted(events.get(day, []), key=lambda x: x.get('time') or '')
    for ev in day_items:
        t = ev.get('title', '').strip()
        body = desc.get(t, '').strip()

        # 公告/财报/重组/解禁/ST 类：公域不点名，直接剔除
        if S.is_announcement(t, stocks, ev.get('cat')):
            continue

        clean_t = S.clean_title(t, stocks)
        clean_source = S.clean_text(ev.get('source') or '', stocks) or '公开信息'
        clean_source = re.sub(r'[（(]\s*公司官方\s*[)）]', '公司官方', clean_source)
        if not body:
            lines.append(f'### {S.fmt_date(day)} {ev.get("time") or "全天"} {clean_t}')
            if ev.get('source'):
                lines.append(f'来源：{clean_source}')
            lines.append('')
            kept += 1
            continue

        sections = S.sanitize(body, stocks)
        if not sections:
            continue

        clean_t = S.clean_title(t, stocks)
        clean_source = S.clean_text(ev.get('source') or '', stocks) or '公开信息'
        clean_source = re.sub(r'[（(]\s*公司官方\s*[)）]', '公司官方', clean_source)
        lines.append(f'### {S.fmt_date(day)} {ev.get("time") or "全天"} {clean_t}')
        if ev.get('source'):
            lines.append(f'来源：{clean_source}')
        lines.append('')
        for head, text in sections:
            lines.append(f'**{head}**：{text}' if head else text)
        lines.append('')
        kept += 1

        merged = clean_t + ' ' + ' '.join(x[1] for x in sections)
        for w in BANNED_WORDS:
            if w in merged:
                banned_hits.append((t, w))

    if kept == 0:
        lines.append('今日暂无符合公域发布口径的事件条目。')
        lines.append('')

    lines.append('---')
    lines.append(S.DISCLAIMER)
    return '\n'.join(lines), kept, banned_hits


def main():
    argv = sys.argv[1:]
    today = date.today()
    if '--date' in argv:
        i = argv.index('--date')
        today = date.fromisoformat(argv[i + 1])
    tomorrow = today + timedelta(days=1)

    events = S.load_events()
    desc = S.load_desc()
    stocks = S.load_stocks()

    outdir = os.path.join(OUT_BASE, today.isoformat())
    os.makedirs(outdir, exist_ok=True)

    columns = [
        ('明日观察', tomorrow.isoformat()),
        ('讯息速递', today.isoformat()),
    ]

    report = []
    for name, day in columns:
        article, kept, banned = clean_article(events, desc, stocks, day, name)
        path = os.path.join(outdir, f'{name}.md')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(article)
        report.append((name, day, kept, path, banned))

    for name, day, kept, path, banned in report:
        print(f'[{name}] {day} 共 {kept} 条 -> {path}')
        if banned:
            for t, w in banned:
                print(f'  ⚠️ 违禁词复核：{t}（{w}）')


if __name__ == '__main__':
    main()
