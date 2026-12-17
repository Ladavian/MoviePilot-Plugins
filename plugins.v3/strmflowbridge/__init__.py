"""MoviePilot V3 companion: confirmed media facts and durable upload notifications."""
import json
import hashlib
from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from apscheduler.triggers.cron import CronTrigger
from app.sdk.plugin import _PluginBase
from app.sdk.events import Event, eventmanager
from app.sdk.logging import logger
from app.sdk.media import MetaInfo, MetaInfoPath, MediaInfo
from app.sdk import scheduler as scheduler_sdk
from app.schemas.types import EventType, ChainEventType, MediaType
from app.db.oper.subscribe import SubscribeOper
from .scraping import MoviePilotScrapeMixin
from .events import ChangeListener
from .bridge import field, write, value, identity, episode_scope, remaining_context, transfer_paths, download_inventory


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never forward the dedicated integration token to a redirected destination."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class StrmFlowBridge(_PluginBase, MoviePilotScrapeMixin):
    """Sync subscriptions and acquired movie/episode facts through a scoped protocol."""
    plugin_name = 'StrmFlow 联动'
    plugin_desc = '上传通知、订阅联动与逐集去重、共享 STRM 目录刮削（MoviePilot V3）'
    plugin_icon = 'https://raw.githubusercontent.com/Ladavian/MoviePilot-Plugins/main/icons/strmflow.png'
    plugin_version = '1.0.16'
    plugin_author = 'Ladavian'
    author_url = 'https://github.com/Ladavian'
    plugin_config_prefix = 'strmflowbridge_'
    plugin_order = 50
    auth_level = 1
    _enabled = False
    FEATURES = ('notify_upload','sync_subscriptions','mp_to_strmflow','strmflow_to_mp','complete_subscriptions','scrape_metadata')

    def init_plugin(self, config=None):
        """Load configuration and durable pending events; no credentials are logged."""
        if getattr(self, '_listener', None):
            self._listener.close()
        self._listener = None
        self._refresh_delay = 0
        self._dirty = False
        self._last_event = None
        self._initial_sync = True
        self._scrape_scheduled = False
        self._lock = threading.RLock()
        self._exchange_lock = threading.Lock()
        self._scrape_lock = threading.Lock()
        self._config = dict(config or {})
        if config and not all(key in config for key in self.FEATURES if key != 'scrape_metadata'):
            # Old versions had implicit coupling: pause until the user opts into each feature.
            self._config.update({'enabled':False,**{key:False for key in self.FEATURES}})
            self.update_config(self._config)
        self._enabled = bool(self._config.get('enabled'))
        self._features = {key:bool(self._config.get(key,False)) for key in self.FEATURES}
        self._url = str(self._config.get('url') or '').rstrip('/')
        self._token = str(self._config.get('token') or '')
        self._notify_upload = self._features['notify_upload']
        self._state = self.get_data('bridge_state') or {'outbox':{},'confirmed':[]}
        self._state.setdefault('communications',[])
        self._state.setdefault('pending_acks',[])
        self._state.setdefault('last_inventory_ack','')
        self._available = {}
        self._inflight = {}
        self._last_ok = 0
        self._last_error = ''
        self._last_exchange = ''
        self._subscription_count = 0
        self._last_transfer = self._state.get('last_transfer') or '尚未收到成功入库事件'
        self._last_upload_ack = self._state.get('last_upload_ack') or ''
        self._retry_attempts = 0
        self._refresh_scheduled = False
        if self._config.get('test_upload_once'):
            self._config['test_upload_once']=False
            self.update_config(self._config)
            if self._feature('notify_upload'):
                self._queue_upload_ready()
            else:
                self._last_error='测试上传触发需要启用总开关和上传通知'
        if self._enabled and any(self._features.values()):
            self._schedule_refresh('StrmFlow 联动初始化',3)
            self._start_listener()

    def _start_listener(self):
        if not (self._feature('strmflow_to_mp') or self._feature('scrape_metadata')):
            return
        try:
            url = urllib.parse.urlsplit(self._url)
            if (url.scheme not in ('http','https') or not url.hostname or url.username or url.password
                    or url.query or url.fragment or not self._token):
                return
        except ValueError:
            return
        self._listener = ChangeListener(self._url, self._token, self._on_change)
        self._listener.thread.start()

    def _on_change(self, listener, revision):
        with self._lock:
            if listener is not self._listener or not self._enabled or listener.stopped.is_set():
                return
            self._last_event = time.strftime('%m-%d %H:%M:%S')
            self._schedule_refresh('StrmFlow 收到入库或刮削事件')

    def recover(self):
        # No network on a healthy idle installation. Compare only local MP data.
        if not self._enabled:
            return
        changed = self._feature('sync_subscriptions') and self._subscription_signature(self._subscriptions()) != self._state.get('subscription_signature')
        with self._lock:
            pending = any(self._eligible(event) for event in self._state['outbox'].values())
            pending = pending or (self._feature('strmflow_to_mp') and self._state.get('pending_acks'))
        if changed or self._dirty or pending:
            self._schedule_refresh('StrmFlow 补发未确认事件')

    def _schedule_refresh(self, name, delay=1):
        # MP replaces pending jobs with the same ID. Keep the first trigger so
        # a busy RSS subscription stream cannot postpone uploads indefinitely.
        with self._lock:
            if not self._enabled:
                return
            self._dirty=True
            if self._refresh_scheduled and self._refresh_delay<=delay:
                return
            self._refresh_delay=delay
            self._refresh_scheduled=True
            try:
                accepted = scheduler_sdk.add_plugin_once_job(
                    self.__class__.__name__, 'refresh', self.refresh, name, delay_seconds=delay)
            except Exception:
                accepted = False
            if not accepted:
                self._refresh_scheduled = False
                self._last_error = 'MP 调度器未接受联动任务，待下一次事件或本地检查时补发'


    def _feature(self,key):
        """The master switch gates every independent, opt-in feature."""
        return self._enabled and self._features.get(key,False)

    def get_state(self):
        """Report plugin enablement to MoviePilot."""
        return self._enabled

    @staticmethod
    def get_command():
        """This plugin has no chat commands."""
        return []

    def get_api(self):
        """The plugin initiates the event connection. No incoming MP endpoint is required."""
        return []

    def get_service(self):
        """Host events do normal exchanges; a pending wait receives cloud changes."""
        if not self._enabled or not any(self._features.values()):
            return []
        return [{'id': f'{self.__class__.__name__}.Recover', 'name': 'StrmFlow 本地漏报检查',
                 'trigger': CronTrigger(minute='*/30',second=0), 'func': self.recover, 'kwargs': {}}]

    def stop_service(self):
        """Stop accepting work and cancel instance-owned delayed jobs."""
        self._enabled = False
        if self._listener:
            self._listener.close()
            self._listener = None
        scheduler_sdk.remove_plugin_once_job(self.__class__.__name__, 'refresh')
        scheduler_sdk.remove_plugin_once_job(self.__class__.__name__, 'scrape')

    @staticmethod
    def _subscription_signature(rows):
        # Progress/note-only host events do not alter mirrored subscription fields.
        normalized=sorted(rows,key=lambda row:str(row['id']))
        return hashlib.sha256(json.dumps(normalized,ensure_ascii=False,sort_keys=True).encode()).hexdigest()

    def _subscriptions(self):
        """Read host subscriptions through Oper, preserving per-season boundaries."""
        result = []
        for sub in SubscribeOper().list():
            key = identity(sub)
            if not key or field(sub, 'episode_group') or field(sub, 'best_version'):
                continue
            result.append({'id':str(sub.id),'tmdb_id':key[0],'media_type':key[1],'title':sub.name or '', 'poster_path':str(field(sub,'poster') or field(sub,'poster_path') or ''),'year':str(field(sub,'year') or ''),'season':int(field(sub,'season') or 0),'start':int(field(sub,'start_episode') or 0),'end':int(field(sub,'total_episode') or 0)})
        self._subscription_count = len(result)
        return result

    def _record_communication(self, action, ok, detail):
        """Persist bounded, credential-free protocol outcomes for the data panel."""
        with self._lock:
            rows=self._state.setdefault('communications',[])
            rows.append({'at':time.strftime('%Y-%m-%d %H:%M:%S'),'action':action,'ok':ok,'detail':str(detail)[:600]})
            self._state['communications']=rows[-100:]
            self.save_data('bridge_state',self._state)

    def _request(self, payload, timeout=10):
        """Send one bounded POST without automatic replay or credential redirects."""
        parsed = urllib.parse.urlsplit(self._url)
        if parsed.scheme not in ('http','https') or not parsed.netloc or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError('StrmFlow 地址格式不正确')
        if not self._token:
            raise ValueError('请填写 StrmFlow 专用联动密钥')
        data = json.dumps(payload, ensure_ascii=False).encode()
        if len(data) > 4*1024*1024:
            raise ValueError('联动数据超过 4 MiB，请分批处理')
        req = urllib.request.Request(self._url+'/api/integrations/moviepilot/exchange',data=data,headers={'Content-Type':'application/json','X-StrmFlow-Token':self._token},method='POST')
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=timeout) as response:
            raw = response.read(8*1024*1024+1)
        if len(raw)>8*1024*1024:
            raise ValueError('联动响应过大')
        result = json.loads(raw)
        if result.get('protocol') != 1 or not result.get('accepted'):
            raise ValueError('联动协议不匹配')
        if payload.get('ack_only'):
            return result
        inventory=result.get('available',[])
        acquired=sum(1 for row in inventory if row.get('movie') or any(row.get('episodes',{}).values()))
        download_notice=('；下载占用：'+('已接收' if result.get('downloading_accepted') else '主程序需更新')) if payload.get('downloading') else ''
        upload=('已接收' if result.get('upload_accepted') else '未接收') if payload.get('upload_ready') or payload.get('paths') else '本次未发送'
        self._record_communication('通信成功',True,f"同步订阅 {len(payload.get('subscriptions',[]))}；发送入库通知 {len(payload.get('completed',[]))}；查询媒体 {len(inventory)}，已入库 {acquired}；上传通知：{upload}{download_notice}")
        return result

    def _ack_inventory(self, result):
        """Acknowledge facts only after loading/applying them; persist failed receipts."""
        if not self._feature('strmflow_to_mp'):
            return
        delivery = result.get('delivery_id')
        with self._lock:
            pending = self._state.setdefault('pending_acks', [])
            if delivery and delivery not in pending:
                pending.append(delivery)
            self.save_data('bridge_state', self._state)
            ids = list(pending[:100])
        if not ids:
            return
        self._request({'ack_only': True, 'acknowledged': ids})
        with self._lock:
            self._state['pending_acks'] = [key for key in self._state['pending_acks'] if key not in ids]
            self._state['last_inventory_ack'] = time.strftime('%Y-%m-%d %H:%M:%S')
            self.save_data('bridge_state', self._state)
        self._record_communication('入库结果回执', True, '已加载主程序库存并确认接收；不强行取消在途下载')

    @staticmethod
    def _error_message(error):
        if isinstance(error, urllib.error.HTTPError):
            why={401:'专用联动密钥不匹配',403:'联动未启用或被访问控制拒绝',404:'地址或主程序版本不匹配',503:'主程序暂不可用'}.get(error.code,'主程序拒绝请求')
            return f'联动失败：HTTP {error.code}，{why}；通知保留重试'
        if isinstance(error, ValueError):
            return '联动失败：配置或响应格式无效，请检查地址、专用密钥和主程序版本'
        return f'联动失败：{type(error).__name__}，请检查 MP 到 StrmFlow 的网络；通知保留重试'

    def _eligible(self, event):
        return ((self._feature('notify_upload') and (event.get('paths') or event.get('upload_ready')))
                or (self._feature('mp_to_strmflow') and (event.get('completed') or event.get('downloading')))
                or (self._feature('sync_subscriptions') and event.get('removed')))

    def refresh(self):
        """Send only enabled features; never consume disabled features' queued data."""
        with self._lock:
            self._refresh_scheduled=False
        if not self._enabled or not any(self._features.values()):
            return
        if not self._exchange_lock.acquire(blocking=False):
            self._schedule_refresh('StrmFlow 等待正在进行的通信',3)
            return
        failed = False
        try:
            with self._lock:
                self._dirty=False
                pending=deepcopy(self._state['outbox'])
            selected=dict(list((key,event) for key,event in pending.items() if self._eligible(event))[:100])
            self._schedule_scrape()
            if not selected and not self._feature('sync_subscriptions') and not self._feature('strmflow_to_mp'):
                return
            rows=self._subscriptions() if self._feature('sync_subscriptions') or self._feature('strmflow_to_mp') else []
            payload={}
            if self._feature('sync_subscriptions'):
                if self._initial_sync or self._subscription_signature(rows)!=self._state.get('subscription_signature'):
                    payload['subscriptions']=rows
                removed=[event['removed'] for event in selected.values() if event.get('removed')]
                if removed:
                    payload['removed']=removed
                if not selected and 'subscriptions' not in payload and not self._feature('strmflow_to_mp'):
                    return
            if self._feature('strmflow_to_mp'):
                payload['lookup']=[{'tmdb_id':row['tmdb_id'],'media_type':row['media_type']} for row in rows]
            if self._feature('mp_to_strmflow'):
                payload['completed']=[event['completed'] for event in selected.values() if event.get('completed')]
                pending_downloads=[event['downloading'] for event in selected.values() if event.get('downloading')]
                if pending_downloads: payload['downloading']=pending_downloads
            if self._feature('notify_upload'):
                payload['paths']=sorted({path for event in selected.values() for path in event.get('paths',[])})[:1000]
                payload['upload_ready']=bool(payload['paths']) or any(event.get('upload_ready') for event in selected.values())
            result=self._request(payload)
            with self._lock:
                if self._feature('strmflow_to_mp'):
                    self._available={(int(row['tmdb_id']),row['media_type']):row for row in result['available']}
                    self._inflight={(int(row['tmdb_id']),row['media_type']):row for row in result.get('inflight',[])}
                    self._last_ok=time.monotonic()
                for key,event in selected.items():
                    current=self._state['outbox'].get(key,{})
                    for name,flag in (('downloading','mp_to_strmflow'),('completed','mp_to_strmflow'),('removed','sync_subscriptions'),('paths','notify_upload'),('upload_ready','notify_upload')):
                        if not self._feature(flag) or name not in event or current.get(name)!=event[name]:
                            continue
                        if name=='downloading' and not result.get('downloading_accepted',False):
                            continue
                        if name in ('paths','upload_ready') and not result.get('upload_accepted',True):
                            continue
                        if name=='completed' and event[name] not in self._state['confirmed']:
                            self._state['confirmed'].append(event[name])
                        current.pop(name,None)
                    if not any(current.values()):
                        self._state['outbox'].pop(key,None)
                self.save_data('bridge_state',self._state)
            if 'subscriptions' in payload:
                with self._lock:
                    self._initial_sync=False
                    self._state['subscription_signature']=self._subscription_signature(payload['subscriptions'])
                    self.save_data('bridge_state',self._state)
            self._apply_progress()
            self._ack_inventory(result)
            reason='上传通知待接收，请检查 StrmFlow 绑定的上传任务和目录映射' if result.get('upload_error') else ''
            if reason and reason!=self._last_error:
                logger.warning(reason)
            self._last_error=reason
            self._last_exchange=time.strftime('%Y-%m-%d %H:%M:%S')
            if (payload.get('upload_ready') or payload.get('paths')) and result.get('upload_accepted',True):
                self._last_upload_ack=self._last_exchange
                with self._lock:
                    self._state['last_upload_ack']=self._last_upload_ack
                    self.save_data('bridge_state',self._state)
                logger.info('StrmFlow 已接收上传触发，主程序按绑定目录检查稳定文件')
        except Exception as error:
            failed=True
            reason=self._error_message(error)
            self._record_communication('通信失败',False,reason)
            if reason!=self._last_error:
                logger.warning(reason)
                self._last_error=reason
        finally:
            self._exchange_lock.release()
            with self._lock:
                pending_upload = any(self._eligible(event) for event in self._state['outbox'].values())
                pending_upload = pending_upload or (self._feature('strmflow_to_mp') and self._state.get('pending_acks'))
            if pending_upload or failed:
                delay=min(300,15*(2**min(self._retry_attempts,5)))
                self._retry_attempts+=1
                self._schedule_refresh('StrmFlow 未确认事件重试',delay)
            else:
                self._retry_attempts=0

    @eventmanager.register(EventType.DownloadAdded)
    def download_added(self, event: Event):
        """Reserve only the actual movie/episodes submitted to a downloader (6h lease)."""
        if not self._feature('mp_to_strmflow'):
            return
        data=event.event_data
        context=field(data,'context')
        media=field(context,'media_info') or field(context,'mediainfo')
        meta=field(context,'meta_info') or field(context,'meta')
        key=identity(media)
        if not key or field(media,'episode_group') or field(meta,'episode_group'):
            return
        season,eps=episode_scope(meta)
        selected=field(data,'episodes') or eps
        try: selected=sorted({int(ep) for ep in selected if 0<int(ep)<=100000})
        except (ValueError,TypeError): return
        if key[1]=='tv' and (season is None or not selected):return
        fact={'tmdb_id':key[0],'media_type':key[1],'season':season if key[1]=='tv' else 0,'episodes':selected if key[1]=='tv' else [],'event_id':str(field(data,'idempotency_key') or field(data,'hash') or '')[:100]}
        identity_key=hashlib.sha256(json.dumps(fact,sort_keys=True).encode()).hexdigest()
        with self._lock:
            self._state['outbox']['download:'+identity_key]={'downloading':fact}
            self.save_data('bridge_state',self._state)
        self._record_communication('MP 下载已提交',True,f'TMDB {key[0]}；暂时保留 {len(selected) if key[1]=="tv" else 1} 个电影/单集，待入库后转为完成事实')
        self._schedule_refresh('StrmFlow 下载占用通知')

    @eventmanager.register(EventType.TransferComplete)
    def transfer_complete(self, event: Event):
        """Only successful target media files create acquired-resource facts."""
        if not self._feature('notify_upload') and not self._feature('mp_to_strmflow'):
            return
        data = event.event_data
        info=field(data,'transferinfo') or field(data,'transfer_info') or data
        if field(info,'success') is False or field(data,'success') is False:
            return
        paths = transfer_paths(info)
        self._last_transfer=time.strftime('%Y-%m-%d %H:%M:%S')
        with self._lock:
            self._state['last_transfer']=self._last_transfer
        self._record_communication('收到整理完成事件',True,f'目标媒体文件 {len(paths)} 个；上传通知已持久保存后发送')
        # Persist the upload wake-up before optional identity/episode parsing.
        # A metadata parsing failure must never suppress a successful transfer.
        if self._feature('notify_upload'):
            self._queue_upload_ready()
        key = identity(field(data,'mediainfo') or field(data,'media_info'))
        if not paths:
            return
        if field(field(data,'mediainfo'),'episode_group') or field(field(data,'meta'),'episode_group'):
            key=None
        event_id = str(field(data,'idempotency_key') or field(data,'transfer_history_id') or '')
        if not event_id:
            import hashlib
            event_id = hashlib.sha256(json.dumps(paths).encode()).hexdigest()
        if not key or not self._feature('mp_to_strmflow'):
            facts=[]
        elif key[1]=='movie':
            facts=[{'tmdb_id':key[0],'media_type':'movie','season':0,'episodes':[],'event_id':event_id}]
        else:
            grouped={}
            for path in paths:
                try:
                    # MP V3 MetaInfoPath consumes pathlib.Path (uses .suffix/.parent).
                    season,episodes=episode_scope(MetaInfoPath(Path(path)))
                except Exception:
                    self._record_communication('入库季集解析失败',False,'已保留上传通知；目标文件没有可确认的季集，未虚报入库')
                    continue
                if season is not None:
                    grouped.setdefault(season,set()).update(episodes)
            # Ambiguous file names are never guessed from the whole season/pack event.
            facts=[{'tmdb_id':key[0],'media_type':'tv','season':season,'episodes':sorted(eps),'event_id':event_id} for season,eps in grouped.items() if eps]
        if self._feature('mp_to_strmflow'):
            if not key:
                self._record_communication('入库事实未回传',False,'整理事件缺少有效 TMDB 媒体身份；上传通知独立保留')
            elif not facts:
                self._record_communication('入库事实未回传',False,'未识别出目标文件的准确季集；上传通知独立保留')
            else:
                count=sum(len(fact['episodes']) if fact['media_type']=='tv' else 1 for fact in facts)
                self._record_communication('入库事实已入队',True,f'TMDB {key[0]}；电影/单集 {count} 个，等待主程序确认')
        with self._lock:
            if facts:
                for index,fact in enumerate(facts):
                    self._state['outbox'][f'{event_id}:{index}']={'completed':fact,'paths':paths if index==0 and self._feature('notify_upload') else []}
            elif self._feature('notify_upload'):
                self._state['outbox'][event_id]={'paths':paths}
            self.save_data('bridge_state',self._state)
        self._schedule_refresh('StrmFlow 硬链接完成通知')

    def _queue_upload_ready(self):
        # The host emitted TransferComplete, but legacy payloads may omit file
        # details. Only wake the bound task; never invent media completion facts.
        with self._lock:
            import uuid
            self._state['outbox']['upload:scan']={'upload_ready':uuid.uuid4().hex}
            self.save_data('bridge_state',self._state)
        logger.info('StrmFlow 收到成功入库事件：已保存绑定任务扫描通知')
        self._schedule_refresh('StrmFlow 入库上传触发')

    @eventmanager.register(EventType.SubscribeAdded)
    @eventmanager.register(EventType.SubscribeModified)
    def subscription_changed(self, event: Event):
        """Coalesce subscription edits without performing network work on the event thread."""
        if self._feature('sync_subscriptions') or self._feature('strmflow_to_mp'):
            signature=self._subscription_signature(self._subscriptions())
            with self._lock:
                if signature==self._state.get('subscription_signature') and self._feature('sync_subscriptions'):
                    return
            self._schedule_refresh('StrmFlow 订阅同步')

    def _refresh_available(self, force=False, context=None):
        """Read inventory without creating subscriptions when only deduplication is enabled."""
        if not self._feature('strmflow_to_mp') or (not force and time.monotonic()-self._last_ok<3):
            return
        if not self._exchange_lock.acquire(timeout=3 if force else 0):
            self._record_communication('下载前核对等待超时',False,'另一次通信仍在进行，暂未获取最新入库结果')
            return
        try:
            key=identity(field(context,'media_info') or field(context,'mediainfo')) if context is not None else None
            if key:
                query={'lookup_only':True,'lookup':[{'tmdb_id':key[0],'media_type':key[1]}]}
            else:
                query={'lookup':[{'tmdb_id':row['tmdb_id'],'media_type':row['media_type']} for row in self._subscriptions()]}
            result=self._request(query,timeout=3)
            available={(int(row['tmdb_id']),row['media_type']):row for row in result['available']}
            inflight={(int(row['tmdb_id']),row['media_type']):row for row in result.get('inflight',[])}
            if key and not result.get('delivery_id'):
                # Per-title probes must not mark the entire subscription cache as fresh.
                return download_inventory(available,inflight)
            with self._lock:
                self._available=available
                self._inflight=inflight
                self._last_ok=time.monotonic()
            self._ack_inventory(result)
            return download_inventory(available,inflight)
        except Exception as error:
            self._last_error=self._error_message(error)
            self._record_communication('下载前核对失败',False,self._last_error)
        finally:
            self._exchange_lock.release()
            with self._lock:
                pending_upload=any(event.get('paths') or event.get('upload_ready') for event in self._state['outbox'].values()) or bool(self._state.get('pending_acks'))
            if (self._feature('notify_upload') or self._feature('strmflow_to_mp')) and pending_upload:
                self._schedule_refresh('StrmFlow 未确认上传重试',15)

    @eventmanager.register(EventType.SubscribeDeleted)
    def subscription_deleted(self, event: Event):
        """Mirror explicit removals; automatic completion still waits for acquired facts."""
        remote_id=field(event.event_data,'subscribe_id')
        if not self._feature('sync_subscriptions') or remote_id is None:
            return
        with self._lock:
            self._state['outbox'][f'removed:{remote_id}']={'removed':str(remote_id)}
            self.save_data('bridge_state',self._state)
        self._schedule_refresh('StrmFlow 取消订阅同步')

    @eventmanager.register(ChainEventType.ResourceSelection)
    def filter_resources(self, event: Event):
        """Exclude confirmed movies and constrain TV packs to remaining episodes."""
        if not self._feature('strmflow_to_mp'):
            return
        self._refresh_available()
        if time.monotonic()-self._last_ok>60:
            return
        data=event.event_data
        contexts=field(data,'updated_contexts') if field(data,'updated') else field(data,'contexts',[])
        if contexts is None:
            return
        with self._lock:
            available=download_inventory(self._available,self._inflight)
        changed=False;remaining=[]
        for context in contexts:
            item=remaining_context(context,available)
            changed=changed or item is not context
            if item is not None:
                remaining.append(item)
        if changed:
            self._record_communication('资源筛选去重',True,f'候选 {len(contexts)} 条，保留 {len(remaining)} 条；剧集包按缺集约束')
            write(data,'updated',True);write(data,'updated_contexts',remaining);write(data,'source','StrmFlow 入库与在途去重')

    @eventmanager.register(ChainEventType.ResourceSubmit)
    def before_submit(self, event: Event):
        self.prevent_duplicate_download(event)

    @eventmanager.register(ChainEventType.ResourceDownload)
    def prevent_duplicate_download(self,event: Event):
        """Final guard for direct movie/single-episode download paths."""
        if not self._feature('strmflow_to_mp') or field(event.event_data,'cancel'):
            return
        data=event.event_data
        context=field(data,'context')
        if context is None or not identity(field(context,'media_info') or field(context,'mediainfo')):
            return
        inventory=self._refresh_available(force=True,context=context)
        if inventory is None:
            if time.monotonic()-self._last_ok>60:
                return
            with self._lock:
                inventory=download_inventory(self._available,self._inflight)
        item=remaining_context(context,inventory,field(data,'episodes'))
        if item is None:
            self._record_communication('拦截重复下载',True,'对应电影/单集已入库或正在由 StrmFlow 获取，跳过本次下载')
            write(data,'cancel',True);write(data,'source','StrmFlow');write(data,'reason','对应资源已入库或 StrmFlow 正在获取')

    def _apply_progress(self):
        """Preserve MP notes; complete via the public host Chain after exact confirmation."""
        if not self._feature('strmflow_to_mp') or not self._feature('complete_subscriptions'):
            return
        from app.chain.subscribe import SubscribeChain
        for sub in SubscribeOper().list():
            key=identity(sub)
            if not key or field(sub,'episode_group') or field(sub,'best_version') or field(sub,'state')=='P':
                continue
            own=self._available.get(key,{})
            acquired=set(own.get('episodes',{}).get(str(field(sub,'season') or 0),[]))
            for fact in self._state['confirmed']:
                if (fact['tmdb_id'],fact['media_type'])==key and fact['season']==(field(sub,'season') or 0):
                    acquired.update(fact['episodes'])
            complete=bool(own.get('movie')) if key[1]=='movie' else False
            if key[1]=='tv' and acquired:
                start=max(int(field(sub,'start_episode') or 1),1);end=int(field(sub,'total_episode') or 0)
                relevant={e for e in acquired if e>=start and (end<=0 or e<=end)}
                note=sorted(set(field(sub,'note') or [])|relevant)
                if note!=(field(sub,'note') or []):
                    sub=SubscribeOper().update(sub.id,{'note':note}) or sub
                complete=end>=start and set(range(start,end+1))<=acquired
            if complete:
                media=MediaInfo(title=sub.name,year=field(sub,'year'),type=MediaType.MOVIE if key[1]=='movie' else MediaType.TV,media_source='themoviedb',media_id=str(key[0]))
                meta=MetaInfo(sub.name);meta.type=MediaType.MOVIE if key[1]=='movie' else MediaType.TV
                # The public Chain writes completion history and dispatches normal completion effects.
                SubscribeChain().finish_subscribe_or_not(subscribe=sub,meta=meta,mediainfo=media,force=True)

    def get_form(self):
        """Use explicit rows/cards, a master switch, and opt-in switches for every feature."""
        def column(component,props,md=12):
            return {'component':'VCol','props':{'cols':12,'md':md},'content':[{'component':component,'props':props}]}
        def switch(model,label,hint):
            return column('VSwitch',{'model':model,'label':label,'hint':hint,'persistent-hint':True,'inset':True,'color':'primary'})
        def section(title,subtitle,children):
            return {'component':'VCol','props':{'cols':12},'content':[{'component':'VCard','props':{'title':title,'subtitle':subtitle,'variant':'outlined','rounded':'lg'},'content':[{'component':'VCardText','content':[{'component':'VRow','content':children}]}]}]}
        content=[
            section('联动总开关','关闭时不执行任何通知、同步、去重或订阅写入。',[switch('enabled','启用插件总开关','启用总开关后，还需单独打开下面需要的功能。')]),
            section('连接设置','地址与密钥可以先填写，功能开关默认全部关闭。',[
                column('VTextField',{'model':'url','label':'StrmFlow 地址','placeholder':'http://NAS_IP:18766','variant':'outlined'},6),
                column('VTextField',{'model':'token','label':'专用联动密钥','type':'password','autocomplete':'new-password','variant':'outlined'},6)]),
            section('上传通知','仅通知主程序中已经配置好的上传任务。',[switch('notify_upload','硬链接完成后通知上传','主程序需绑定上传任务；未设置外部路径映射时仅唤醒绑定任务扫描。'),switch('test_upload_once','保存后测试一次上传触发','只扫描主程序已绑定目录，发送成功后自动关闭。')]),
            section('STRM 刮削','只写共享 STRM 目录，按 MP 刮削策略生成 NFO 与图片。',[
                switch('scrape_metadata','接收 StrmFlow 刮削任务','需同时打开主程序的 MoviePilot 刮削开关。'),
                column('VTextField',{'model':'sf_scrape_root','label':'StrmFlow 中的 STRM 根目录','variant':'outlined'},6),
                column('VTextField',{'model':'mp_scrape_root','label':'MP 中对应的 STRM 根目录','variant':'outlined'},6)]),
            section('订阅同步','只同步需要交给 StrmFlow 搜索的订阅。',[switch('sync_subscriptions','将 MP 订阅同步到 StrmFlow','新增、修改和主动取消订阅时同步；关闭不会删除媒体。')]),
            section('双向去重与完成','两个方向可以分别开启，自动完成订阅另行授权。',[
                switch('mp_to_strmflow','同步 MP 下载与入库状态','下载提交暂时占用准确季集，成功入库后确认完成。'),
                switch('strmflow_to_mp','采用 StrmFlow 状态进行 MP 去重','已入库与正在获取均核对；在途不提前完成订阅。'),
                switch('complete_subscriptions','自动更新 MP 进度并完成订阅','需同时开启上一项；关闭时不修改 MP 订阅进度或完成状态。')])]
        defaults={'enabled':False,'url':'','token':'','test_upload_once':False,'sf_scrape_root':'','mp_scrape_root':'',**{key:False for key in self.FEATURES}}
        return [{'component':'VForm','content':[{'component':'VRow','content':content}]}],defaults

    def get_page(self):
        """Render bounded communication metrics and current subscriptions."""
        def node(component, content=None, text=None, **props):
            result = {'component': component}
            if props:
                result['props'] = props
            if content is not None:
                result['content'] = content
            if text is not None:
                result['text'] = text
            return result

        def card(title, content, **props):
            return node('VCard', [node('VCardTitle', text=title), node('VCardText', content)], variant='outlined', **props)

        def col(content, **props):
            return node('VCol', content, cols=12, **props)

        labels = {
            'notify_upload': '上传通知', 'sync_subscriptions': '订阅同步',
            'mp_to_strmflow': 'MP 入库同步', 'strmflow_to_mp': 'StrmFlow 入库同步',
            'complete_subscriptions': '订阅自动完成', 'scrape_metadata': 'STRM 刮削',
        }
        with self._lock:
            rows = deepcopy(self._state.get('communications', []))
            pending_upload = sum(bool(item.get('paths') or item.get('upload_ready'))
                                 for item in self._state.get('outbox', {}).values())
            pending_acks = len(self._state.get('pending_acks', []))
            last_inventory = self._state.get('last_inventory_ack')

        try:
            subscriptions = self._subscriptions() if self._feature('sync_subscriptions') else []
            subscription_error = False
        except Exception:
            subscriptions, subscription_error = [], True

        stats = [('待发上传通知', pending_upload), ('待确认库存回执', pending_acks),
                 ('可同步订阅', '—' if subscription_error else len(subscriptions))]
        summary = node('VRow', [col([card(label, [node('div', text=str(value), **{'class': 'text-h4 font-weight-bold'})])],
                                     sm=4) for label, value in stats])
        active = [node('VChip', text=label, color='primary', variant='tonal', size='small', **{'class': 'mr-2 mb-2'})
                  for key, label in labels.items() if self._feature(key)]
        times = [('最近通信成功', self._last_exchange), ('最近入库', self._last_transfer),
                 ('上传确认', self._last_upload_ack), ('库存回执', last_inventory)]
        status = active or [node('div', text='联动未启用')]
        status.extend(node('div', text=f'{label} · {stamp or "暂无"}', **{'class': 'mt-2'}) for label, stamp in times)

        days = [(date.today() - timedelta(days=offset)).isoformat() for offset in range(6, -1, -1)]
        counts = {day: [0, 0] for day in days}
        for row in rows:
            day = str(row.get('at', ''))[:10]
            if day in counts:
                counts[day][0 if row.get('ok') else 1] += 1
        peak = max(1, *(sum(count) for count in counts.values()))
        trend = [node('div', text='最近 7 天 · 基于最近 100 条通信记录', **{'class': 'text-caption mb-3'})]
        for day, (ok, failed) in counts.items():
            trend.extend([
                node('div', text=f'{day[5:]} · {ok} 成功 / {failed} 失败', **{'class': 'text-caption mt-2'}),
                node('div', [node('div', style=f'width:{ok / peak:.2%}', **{'class': 'bg-success'}),
                             node('div', style=f'width:{failed / peak:.2%}', **{'class': 'bg-error'})],
                     style='height:8px', **{'class': 'd-flex rounded-pill overflow-hidden bg-surface-variant'}),
            ])
        overview = node('VRow', [col([card('联动状态', status)], md=5), col([card('通信趋势', trend)], md=7)])
        stream = self._listener.status if self._listener else ('请检查地址和密钥' if self._feature('strmflow_to_mp') or self._feature('scrape_metadata') else '当前功能无需接收推送')
        flow = [node('div', text='反向事件 · ' + stream)]
        if self._last_event:
            flow.append(node('div', text='最近事件信号 · ' + self._last_event))
        flow.append(node('div', text='每 30 分钟检查本地漏报，正常空闲时不交换订阅。'))
        for flag, detail in [
            ('sync_subscriptions','MP 新增、修改、删除订阅 → 同步到 StrmFlow'),
            ('notify_upload','MP 整理成功 → 唤醒绑定上传任务，接收回执不代表已上传'),
            ('mp_to_strmflow','MP 提交下载 → 暂占对应季集，入库成功后才标记完成'),
            ('strmflow_to_mp','StrmFlow 媒体变化 → 刷新库存，MP 下载前再次核对'),
            ('scrape_metadata','StrmFlow 提交刮削 → MP 领取任务并回传结果')]:
            if self._feature(flag):
                flow.append(node('div', text=detail, **{'class':'mt-2 text-body-2'}))
        page = [card('事件联动流程', flow), summary, overview]
        if self._last_error:
            page.append(node('VAlert', type='warning', variant='tonal', text=self._last_error, **{'class': 'my-3'}))

        posters = []
        for sub in subscriptions[:8]:
            poster = sub.get('poster_path', '')
            if poster.startswith('/') and not poster.startswith('//'):
                poster = 'https://image.tmdb.org/t/p/w342' + poster
            try:
                parsed = urllib.parse.urlsplit(poster)
            except ValueError:
                parsed = urllib.parse.urlsplit('')
            image = node('VImg', src=poster, aspectRatio=2 / 3, cover=True, alt=sub['title']) if (
                parsed.scheme == 'https' and parsed.netloc == 'image.tmdb.org' and not parsed.query and not parsed.fragment
            ) else node('div', text='暂无海报', style='aspect-ratio:2/3',
                        **{'class': 'd-flex align-center justify-center text-caption bg-surface-variant'})
            kind = '电影' if sub['media_type'] == 'movie' else (f"第 {sub['season']} 季" if sub['season'] else '剧集')
            posters.append(node('VCol', [node('VCard', [image, node('VCardText', [
                node('div', text=sub['title'], title=sub['title'], **{'class': 'text-truncate font-weight-medium'}),
                node('div', text=' · '.join(filter(None, [kind, sub['year']])), **{'class': 'text-caption'}),
            ])], variant='tonal')], cols=6, sm=4, md=3, lg=2))
        empty_subs = '暂时无法读取 MoviePilot 订阅' if subscription_error else '暂无可展示的同步订阅'
        if self._feature('sync_subscriptions'):
            page.append(card('同步订阅', [node('VRow', posters)] if posters else [node('div', text=empty_subs)],
                             **{'class': 'my-4'}))

        history = []
        for row in reversed(rows[-30:]):
            history.append(node('VListItem', [
                node('div', [
                    node('VChip', text='成功' if row.get('ok') else '失败', color='success' if row.get('ok') else 'error',
                         size='x-small', variant='tonal', **{'class': 'mr-2'}),
                    node('span', text=row.get('action', '通信'), **{'class': 'font-weight-medium mr-3'}),
                    node('span', text=row.get('at', ''), **{'class': 'text-caption'}),
                ], **{'class': 'd-flex flex-wrap align-center mb-1'}),
                node('div', text=row.get('detail', ''), style='overflow-wrap:anywhere', **{'class': 'text-body-2'}),
            ], **{'class': 'py-2 border-b'}))
        page.append(card('最近通信', [node('VList', history, density='compact')] if history else [
            node('div', text='暂无通信记录')
        ], **{'class': 'my-4'}))
        return page
