"""MoviePilot V3 native form and data views. No scripts or external UI assets."""
from datetime import date, timedelta
from urllib.parse import urlsplit


def node(component, children=None, text=None, cls='', **props):
    result = {'component': component}
    if cls:
        props['class'] = cls
    if props:
        result['props'] = props
    if children is not None:
        result['content'] = children
    if text is not None:
        result['text'] = str(text)
    return result


def label(text, cls='text-body-2', **props):
    return node('div', text=text, cls=cls, **props)


def icon(name, color='primary', size=20):
    return node('VIcon', icon='mdi-' + name, color=color, size=size)


def chip(text, color='primary'):
    return node('VChip', text=text, color=color, variant='tonal', size='small')


def line(children, cls='', **props):
    return node('div', children, cls='d-flex align-center ' + cls, **props)


def panel(children, cls='', tint=None):
    style='border-color:rgba(var(--v-theme-on-surface),.13);min-width:0'
    if tint:
        style += f';background:linear-gradient(108deg,rgba(var(--v-theme-{tint}),.105),transparent 78%)'
    return node('VCard', children, variant='outlined', rounded='lg', cls='pa-4 ' + cls,
                style=style)


def heading(symbol, title, color='primary', end=None):
    children = [icon(symbol, color), label(title, 'text-subtitle-1 font-weight-bold')]
    if end:
        children.extend([node('VSpacer'), end])
    return line(children, 'mb-3', style='gap:9px;flex-wrap:wrap')


def col(children, **props):
    return node('VCol', children, cols=12, **props)


def settings(features):
    def switch(key, name, **props):
        return node('VSwitch', model=key, label=name, inset=True, color='primary',
                    density='compact', hideDetails=True, **props)

    def field(key, name, **props):
        return col([node('VTextField', model=key, label=name, variant='outlined',
                         density='comfortable', hideDetails='auto', **props)], sm=6)

    def option(key, title, note, **props):
        control_id = 'sf-bridge-' + key
        copy = node('label', [
            label(title, 'text-body-1 font-weight-medium'),
            label(note, 'text-caption text-medium-emphasis mt-1'),
        ], style='cursor:pointer;min-width:0', **{'for': control_id})
        toggle = switch(key, '', id=control_id, cls='flex-grow-0 flex-shrink-0', **{'aria-label': title})
        return node('div', [line([copy, toggle], 'justify-space-between py-2', style='gap:12px')], **props)

    connection = panel([
        line([icon('connection'), label('连接设置', 'text-subtitle-1 font-weight-bold'),
              node('VSpacer'), switch('enabled', '启用联动')], 'mb-3', style='gap:8px;flex-wrap:wrap'),
        node('VRow', [
            field('url', 'StrmFlow 后台地址', placeholder='http://NAS_IP:18766', prependInnerIcon='mdi-link-variant'),
            field('token', '专用联动密钥', type='password', autocomplete='new-password', prependInnerIcon='mdi-key-outline'),
        ], dense=True),
        label('在 StrmFlow「发现与订阅 → 订阅设置」获取密钥。关闭总开关时保留所有设置。', 'text-caption text-medium-emphasis mt-2'),
    ], tint='primary')
    send = panel([
        heading('arrow-top-right', 'MP → StrmFlow', end=chip('发出通知')),
        option('notify_upload', '整理后通知上传', '唤醒 StrmFlow 绑定的本地上传任务。'),
        node('div', [node('VCheckbox', model='test_upload_once', label='保存后试扫一次绑定目录',
                          color='primary', density='compact', hideDetails=True)],
             show='{{ model.notify_upload && model.enabled }}', cls='mb-1'),
        option('sync_subscriptions', '同步订阅变更', '同步新增、修改和主动删除的订阅。'),
        option('mp_to_strmflow', '回传下载与入库', '下载时暂留季集，入库后确认完成。'),
    ], 'h-100')
    receive = panel([
        heading('arrow-bottom-left', 'StrmFlow → MP', 'info', chip('接收状态', 'info')),
        option('strmflow_to_mp', '下载前去重', '检查已入库和正在获取的电影或单集。'),
        option('complete_subscriptions', '自动更新 MP 订阅进度', '全部入库后完成订阅，关闭时仅去重。',
               show='{{ model.strmflow_to_mp }}'),
        option('scrape_metadata', '接收 STRM 刮削任务', '由 MP 为共享目录生成 NFO 和图片。'),
    ], 'h-100')
    paths = panel([
        heading('folder-sync-outline', '共享目录映射'),
        node('VRow', [field('sf_scrape_root', 'StrmFlow 中的路径', placeholder='/media'),
                      field('mp_scrape_root', 'MoviePilot 中的路径', placeholder='/library/strm')], dense=True),
        label('两端应指向同一份 STRM 文件。请在 StrmFlow 同时开启 MP 刮削。', 'text-caption text-medium-emphasis mt-2'),
    ])
    defaults = dict.fromkeys(features, False)
    defaults.update(enabled=False, url='', token='', test_upload_once=False, sf_scrape_root='', mp_scrape_root='')
    return [node('VForm', [node('VRow', [
        col([connection]), col([send], sm=6), col([receive], sm=6),
        col([paths], show='{{ model.scrape_metadata }}'),
    ], dense=True)])], defaults


def trend(rows):
    days = [(date.today() - timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
    counts = {day: [0, 0] for day in days}
    for row in rows:
        day = str(row.get('at', ''))[:10]
        if day in counts:
            counts[day][0 if row.get('ok') else 1] += 1
    peak = max(1, max(map(sum, counts.values())))
    bars = []
    for day, (ok, failed) in counts.items():
        bars.append(node('div', [
            label(ok + failed, 'text-caption font-weight-bold'),
            node('div', [
                node('div', cls='bg-error', style=f'height:{failed/peak:.2%}'),
                node('div', cls='bg-primary', style=f'height:{ok/peak:.2%}'),
            ], cls='d-flex flex-column justify-end rounded-lg overflow-hidden',
                style='height:76px;width:48%;max-width:24px;background:rgba(var(--v-theme-on-surface),.05)'),
            label('今天' if day == days[-1] else day[5:].replace('-', '/'), 'text-caption mt-1'),
        ], cls='d-flex flex-column align-center', title=f'{day} · 成功 {ok} · 异常 {failed}'))
    return panel([
        heading('chart-bar', '近 7 天活动', end=label('● 成功', 'text-caption text-primary')),
        node('div', bars, style='display:grid;grid-template-columns:repeat(7,1fr)'),
        line([label('基于最近 100 条记录', 'text-caption text-medium-emphasis'),
              node('VSpacer'), label(f'● 异常 {sum(c[1] for c in counts.values())}', 'text-caption text-error')], 'mt-2'),
    ], 'h-100')


def posters(subs):
    tiles = []
    has_art = False
    for sub in subs[:12]:
        src = sub.get('poster_path', '')
        if src.startswith('/') and not src.startswith('//'):
            src = 'https://image.tmdb.org/t/p/w342' + src
        try:
            url = urlsplit(src)
            safe = url.scheme == 'https' and url.netloc == 'image.tmdb.org' and not url.query and not url.fragment
        except ValueError:
            safe = False
        kind = '电影' if sub['media_type'] == 'movie' else (f"第 {sub['season']} 季" if sub['season'] else '剧集')
        has_art |= safe
        fallback = node('div', [icon('movie-open-outline', size=26)],
                        cls='d-flex align-center justify-center', style='position:absolute;inset:0')
        cover = node('div', [fallback] + ([node('VImg', src=src, cover=True, height='100%', alt=sub['title'])] if safe else []),
                     cls='rounded-lg overflow-hidden', style='position:relative;aspect-ratio:2/3;background:rgba(var(--v-theme-primary),.09)')
        tiles.append(node('div', [
            cover, label(sub['title'], 'text-body-2 font-weight-medium text-truncate mt-2', title=sub['title']),
            label(' · '.join(filter(None, [kind, sub.get('year')])), 'text-caption text-medium-emphasis'),
        ], style='flex:0 0 clamp(96px,12vw,126px);min-width:0;scroll-snap-align:start'))
    if not has_art:
        tiles = [line([icon('movie-outline' if sub['media_type']=='movie' else 'television', size=18),
                       label(sub['title'], 'text-body-2 font-weight-medium text-truncate'),
                       label(f"S{sub['season']:02d}" if sub.get('season') else sub.get('year',''), 'text-caption text-medium-emphasis')],
                      'rounded-lg py-2 px-3', style='gap:8px;max-width:240px;flex:none;background:rgba(var(--v-theme-primary),.07)')
                 for sub in subs[:12]]
    return node('div', [
        heading('bookmark-multiple-outline', '同步订阅', end=chip(f'共 {len(subs)} 条')),
        node('div', tiles, cls='d-flex pb-2', style='gap:12px;overflow-x:auto;scroll-snap-type:x proximity'),
    ], cls='mt-5')


def history(rows):
    def record(row):
        ok = row.get('ok')
        return node('div', [
            line([icon('check-circle-outline' if ok else 'alert-circle-outline', 'success' if ok else 'error', 17),
                  label(row.get('action', '通信'), 'text-body-2 font-weight-medium'),
                  node('VSpacer'), label(str(row.get('at',''))[5:], 'text-caption text-medium-emphasis')],
                 style='gap:8px;flex-wrap:wrap'),
            label(row.get('detail',''), 'text-caption text-medium-emphasis ms-6', style='overflow-wrap:anywhere'),
        ], cls='py-2')
    recent = []
    for item in reversed(rows[-30:]):
        if recent and all(item.get(k)==recent[-1].get(k) for k in ('action','detail','ok')) and str(item.get('at'))[:10] == str(recent[-1].get('at'))[:10]:
            recent[-1]['repeat'] += 1
        else:
            recent.append(dict(item, repeat=1))
    for item in recent:
        if item['repeat'] > 1:
            item['action'] = f"{item['action']} × {item['repeat']}"
    items = [record(row) for row in recent[:4]]
    if not items:
        items = [label('暂时没有记录。联动触发后可在这里查看结果。', 'text-body-2 text-medium-emphasis')]
    if len(recent) > 4:
        items.append(node('details', [
            node('summary', text=f'展开更早的 {len(recent)-4} 条记录', cls='text-primary text-body-2 py-2', style='cursor:pointer'),
            *map(record, recent[4:]),
        ]))
    return panel([heading('history', '最近通信'), *items], 'mt-4')


def dashboard(enabled, configured, features, rows, pending, acks, listener, last_event, error, times, subs, uploads=0):
    reverse = features['strmflow_to_mp'] or features['scrape_metadata']
    if not enabled:
        state, tone = '联动已关闭', 'secondary'
    elif not configured:
        state, tone = '待配置地址与密钥', 'warning'
    elif not any(v for k,v in features.items() if k != 'complete_subscriptions'):
        state, tone = '请选择联动功能', 'warning'
    elif error or (reverse and not listener.startswith(('已连接', '旧版', '正在连接'))):
        state, tone = '需要检查', 'error'
    elif reverse:
        state, tone = ('事件已连接', 'success') if listener.startswith('已连接') else (listener or '正在连接', 'warning')
    else:
        state, tone = '已启用 · 单向通知', 'primary'
    metrics = []
    for symbol, name, value, color in [
        ('bookmark-outline', '同步订阅', len(subs) if features['sync_subscriptions'] and subs is not None else '—', 'primary'),
        ('send-clock-outline', '待发事件', pending, 'warning' if pending else 'info'),
        ('check-all', '待确认回执', acks, 'warning' if acks else 'success'),
        ('alert-circle-outline', '今日异常', sum(not r.get('ok') and str(r.get('at','')).startswith(date.today().isoformat()) for r in rows), 'error'),
    ]:
        metrics.append(line([node('VAvatar', [icon(symbol, color)], color=color, variant='tonal', size=38),
                             node('div', [label(name, 'text-caption text-medium-emphasis'),
                                          label(value, 'text-h6 font-weight-bold')])], style='gap:10px'))
    status = panel([
        line([icon('lan-connect', tone), label(state, 'text-subtitle-1 font-weight-bold'),
              node('VSpacer'), label('最近事件 · ' + (last_event or '—'), 'text-caption text-medium-emphasis')],
             style='gap:8px;flex-wrap:wrap'),
        node('div', metrics, cls='mt-4',
             style='display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,130px),1fr));gap:14px'),
    ], tint=tone)
    page = [status]
    if uploads:
        page.append(label(f'待发事件中有 {uploads} 条上传通知', 'mt-2 text-body-2 text-medium-emphasis'))
    for issue in dict.fromkeys([error, listener if reverse and listener.startswith(('授权失败','连接中断')) else '', '订阅读取失败' if subs is None else '']):
        if issue:
            page.append(node('VAlert', text=issue, type='warning', variant='tonal', density='compact', cls='mt-3'))
    traces = [line([label(name, 'text-body-2'), node('VSpacer'), label(str(value)[5:] if value else '—', 'text-body-2 text-medium-emphasis')],
                   cls='py-1', style='gap:6px;flex-wrap:wrap')
              for name, value in zip(['最近通信成功', 'MP 整理完成', '上传通知受理', '库存回执'], times)]
    badges = [chip(name) for name, key in [('上传通知','notify_upload'),('订阅同步','sync_subscriptions'),
              ('入库回传','mp_to_strmflow'),('下载去重','strmflow_to_mp'),('自动完成','complete_subscriptions'),('STRM 刮削','scrape_metadata')]
              if features[key] and (key != 'complete_subscriptions' or features['strmflow_to_mp'])]
    page.append(node('VRow', [
        col([panel([heading('clock-outline', '联动时间线'), *traces,
                    line(badges, 'flex-wrap mt-3', style='gap:6px')], 'h-100')], sm=6),
        col([trend(rows)], sm=6),
    ], dense=True, cls='mt-2'))
    if subs:
        page.append(posters(subs))
    elif features['sync_subscriptions'] and subs is not None:
        page.append(label('暂无可同步的电影或剧集订阅。', 'mt-4 text-body-2 text-medium-emphasis'))
    page.append(history(rows))
    return page
