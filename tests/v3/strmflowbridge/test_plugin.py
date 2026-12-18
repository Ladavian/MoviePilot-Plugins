"""Exercise plugin lifecycle and progress semantics with a fake V3 host contract."""
import importlib.util
from pathlib import Path
import sys
import types
import unittest


def module(name, **values):
    obj=types.ModuleType(name)
    for key,value in values.items():setattr(obj,key,value)
    sys.modules[name]=obj
    return obj


class HostBase:
    def update_config(self,config):self.updated_config=dict(config)
    def get_data(self,key):return None
    def save_data(self,key,data):self.saved=data


class Oper:
    rows=[]
    def list(self):return self.rows
    def update(self,sid,payload):
        row=next(r for r in self.rows if r.id==sid)
        for key,value in payload.items():setattr(row,key,value)
        return row


class Chain:
    finished=[]
    def finish_subscribe_or_not(self,**args):self.finished.append(args)


def load_plugin():
    module('app');module('app.sdk');module('app.sdk.plugin',_PluginBase=HostBase)
    event_manager=types.SimpleNamespace(register=lambda *_:lambda fn:fn)
    module('app.sdk.events',Event=object,eventmanager=event_manager)
    module('app.sdk.logging',logger=types.SimpleNamespace(warning=lambda *_:None,info=lambda *_:None))
    module('app.sdk.media',MetaInfo=lambda name:types.SimpleNamespace(name=name),MetaInfoPath=lambda name:None,MediaInfo=lambda **kw:types.SimpleNamespace(**kw))
    module('app.sdk.scheduler',add_plugin_once_job=lambda *a,**kw:True,remove_plugin_once_job=lambda *a:None)
    module('app.schemas');module('app.schemas.types',EventType=types.SimpleNamespace(DownloadAdded='download_added',TransferComplete='transfer',SubscribeAdded='added',SubscribeModified='modified',SubscribeDeleted='deleted'),ChainEventType=types.SimpleNamespace(ResourceSelection='selection',ResourceSubmit='submit',ResourceDownload='download'),MediaType=types.SimpleNamespace(MOVIE='电影',TV='电视剧'))
    module('app.db');module('app.db.oper');module('app.db.oper.subscribe',SubscribeOper=Oper)
    module('app.chain');module('app.chain.subscribe',SubscribeChain=Chain)
    module('apscheduler');module('apscheduler.triggers');module('apscheduler.triggers.cron',CronTrigger=lambda **kw:kw)
    path=Path(__file__).parents[3]/'plugins.v3/strmflowbridge/__init__.py'
    spec=importlib.util.spec_from_file_location('test_strmflow_plugin',path,submodule_search_locations=[str(path.parent)])
    plugin=importlib.util.module_from_spec(spec);sys.modules[spec.name]=plugin;spec.loader.exec_module(plugin)
    return plugin.StrmFlowBridge


class PluginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.plugin_class=load_plugin()
    def setUp(self):
        Oper.rows=[];Chain.finished=[];self.plugin=self.plugin_class();self.plugin.init_plugin({'enabled':True,**{key:True for key in self.plugin.FEATURES},'notify_upload':False})

    def test_outbox_survives_failure_and_acknowledges_once(self):
        fact={'tmdb_id':42,'media_type':'movie','season':0,'episodes':[],'event_id':'event1'}
        self.plugin._state['outbox']['event1']={'completed':fact}
        def failure(*a,**kw):raise OSError('temporary connection failure')
        self.plugin._request=failure;self.plugin.refresh();self.assertIn('event1',self.plugin._state['outbox'])
        self.plugin._request=lambda *a,**kw:{'available':[],'accepted':True,'protocol':1}
        self.plugin.refresh();self.plugin.refresh()
        self.assertEqual(self.plugin._state['outbox'],{});self.assertEqual(self.plugin._state['confirmed'],[fact])

    def test_partial_episode_never_completes_entire_subscription(self):
        row=types.SimpleNamespace(id=7,media_source='tmdb',media_id='42',type='电视剧',episode_group=None,best_version=False,state='R',name='Series',season=1,start_episode=1,total_episode=3,note=[1],year='2026')
        Oper.rows=[row]
        self.plugin._available={(42,'tv'):{'episodes':{'1':[2]}}}
        self.plugin._state['confirmed']=[{'tmdb_id':42,'media_type':'tv','season':1,'episodes':[1]}]
        self.plugin._apply_progress()
        self.assertEqual(row.note,[1,2]);self.assertEqual(Chain.finished,[])
        self.plugin._available={(42,'tv'):{'episodes':{'1':[2,3]}}};self.plugin._apply_progress()
        self.assertEqual(len(Chain.finished),1);self.assertTrue(Chain.finished[0]['force']);self.assertEqual(Chain.finished[0]['subscribe'].id,7)

    def test_pause_and_custom_episode_groups_are_preserved(self):
        for paused,group in [('P',None),('R','custom-group')]:
            row=types.SimpleNamespace(id=8,media_source='tmdb',media_id='42',type='电影',episode_group=group,best_version=False,state=paused,name='Movie')
            Oper.rows=[row];self.plugin._available={(42,'movie'):{'movie':True}};self.plugin._apply_progress()
        self.assertEqual(Chain.finished,[])

    def test_pending_is_not_a_remote_pause_command(self):
        Oper.rows=[types.SimpleNamespace(id=8,media_source='tmdb',media_id='42',type='电视剧',episode_group=None,best_version=False,state='P',name='Series')]
        rows=self.plugin._subscriptions()
        self.assertEqual(len(rows),1)
        self.assertNotIn('paused',rows[0])

    def test_stop_prevents_queued_network_work(self):
        self.plugin.stop_service();self.plugin._request=lambda *a,**kw:self.fail('network work after stop');self.plugin.refresh()


class AdditionalPluginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.plugin_class=load_plugin()
    setUp=PluginTests.setUp
    def test_upload_failure_keeps_path_notification(self):
        self.plugin._state['outbox']['event1']={'paths':['/media/Movie.mkv'],'completed':{'tmdb_id':42,'media_type':'movie','season':0,'episodes':[]}}
        self.plugin._request=lambda *a,**kw:{'available':[],'accepted':True,'protocol':1,'upload_accepted':False,'upload_error':'mapping'}
        self.plugin.refresh();self.assertIn('event1',self.plugin._state['outbox']);self.assertEqual(len(self.plugin._state['confirmed']),1)

    def test_unknown_media_still_notifies_successful_upload(self):
        self.plugin._notify_upload=True;self.plugin._features['notify_upload']=True
        event=types.SimpleNamespace(event_data={'mediainfo':{'media_source':'douban','media_id':'42','type':'电影'},'transferinfo':{'success':True,'file_list_new':['/media/Unknown.mkv']},'idempotency_key':'unknown1'})
        self.plugin.transfer_complete(event)
        self.assertEqual(self.plugin._state['outbox']['unknown1'],{'paths':['/media/Unknown.mkv']})

if __name__=='__main__':unittest.main()

class ControlsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.plugin_class=load_plugin()
    def setUp(self):Oper.rows=[];Chain.finished=[]
    def configured(self,**features):
        plugin=self.plugin_class();plugin.init_plugin({'enabled':True,**{key:False for key in plugin.FEATURES},**features});return plugin
    def test_defaults_and_old_config_stop_all_features(self):
        plugin=self.plugin_class();plugin.init_plugin({'enabled':True,'notify_upload':True,'url':'http://example.test','token':'saved-token'})
        self.assertFalse(plugin.get_state());self.assertEqual(plugin.get_service(),[]);self.assertEqual(plugin._token,'saved-token');self.assertTrue(all(not value for value in plugin._features.values()))
        form,defaults=plugin.get_form();self.assertFalse(defaults['enabled']);self.assertTrue(all(not defaults[key] for key in plugin.FEATURES));self.assertEqual(form[0]['content'][0]['component'],'VRow')
        plugin._request=lambda *a,**kw:self.fail('disabled configuration sent a request');plugin.refresh()
    def test_master_on_with_no_features_does_not_connect(self):
        plugin=self.configured();plugin._request=lambda *a,**kw:self.fail('idle master switch sent a request');plugin.refresh();self.assertEqual(plugin.get_service(),[])
    def test_upload_only_never_sends_subscriptions_or_acquired_facts(self):
        plugin=self.configured(notify_upload=True);captured=[]
        plugin._request=lambda body,**kw:(captured.append(body) or {'available':[],'accepted':True,'protocol':1})
        plugin._state['outbox']['one']={'paths':['/media/Movie.mkv'],'completed':{'tmdb_id':42,'media_type':'movie'}}
        plugin.refresh();self.assertEqual(set(captured[0]),{'paths','upload_ready'});self.assertIn('completed',plugin._state['outbox']['one']);self.assertNotIn('paths',plugin._state['outbox']['one'])
    def test_dedup_only_does_not_mirror_or_modify_subscriptions(self):
        plugin=self.configured(strmflow_to_mp=True);Oper.rows=[types.SimpleNamespace(id=1,media_source='tmdb',media_id='42',type='电影',episode_group=None,best_version=False,name='Movie',state='R')];captured=[]
        plugin._request=lambda body,**kw:(captured.append(body) or {'available':[{'tmdb_id':42,'media_type':'movie','movie':True,'episodes':{}}],'accepted':True,'protocol':1})
        plugin.refresh();self.assertEqual(set(captured[0]),{'lookup'});self.assertEqual(Chain.finished,[])
    def test_disabled_notification_does_not_enqueue(self):
        plugin=self.configured(sync_subscriptions=True)
        plugin.transfer_complete(types.SimpleNamespace(event_data={'mediainfo':{'media_source':'tmdb','media_id':'42','type':'电影'},'transferinfo':{'success':True,'file_list_new':['/media/Movie.mkv']}}))
        self.assertEqual(plugin._state['outbox'],{})

class V3CommunicationTests(ControlsTests):
    def test_real_v3_subscription_fields_reach_exchange(self):
        plugin=self.configured(sync_subscriptions=True)
        Oper.rows=[types.SimpleNamespace(id=8,media_source='themoviedb',media_id='297253',type='电视剧',episode_group=None,best_version=False,name='Series',state='R',season=1,total_episode=40)]
        captured=[]
        plugin._request=lambda body,**kw:(captured.append(body) or {'available':[],'accepted':True,'protocol':1})
        plugin.refresh()
        self.assertEqual(captured[0]['subscriptions'][0]['tmdb_id'],297253)
        self.assertEqual(plugin._subscription_count,1)
        self.assertTrue(plugin._last_exchange)
        self.assertIn('最近通信成功',str(plugin.get_page()))
    def test_error_panel_explains_rejected_token_without_leaking(self):
        import urllib.error
        plugin=self.configured(sync_subscriptions=True)
        def fail(*a,**kw):raise urllib.error.HTTPError('http://private/token-secret',401,'secret',{},None)
        plugin._request=fail;plugin.refresh()
        self.assertIn('401',str(plugin.get_page()))
        self.assertNotIn('token-secret',str(plugin.get_page()))

class BusyEventTests(unittest.TestCase):
    def test_busy_events_do_not_keep_replacing_pending_job(self):
        cls=load_plugin();plugin=cls();plugin.init_plugin({'enabled':False,**{key:True for key in cls.FEATURES}})
        calls=[];runtime=sys.modules[cls.__module__];original=runtime.scheduler_sdk.add_plugin_once_job
        runtime.scheduler_sdk.add_plugin_once_job=lambda *a,**kw:(calls.append(kw) or True)
        try:
            plugin._enabled=True
            for _ in range(100):plugin.subscription_changed(types.SimpleNamespace(event_data={}))
            self.assertEqual(len(calls),1)
            self.assertEqual(calls[0]['delay_seconds'],1)
        finally:runtime.scheduler_sdk.add_plugin_once_job=original

class UploadFallbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.plugin_class=load_plugin()
    def plugin(self):
        plugin=self.plugin_class();plugin.init_plugin({'enabled':True,**{k:(k=='notify_upload') for k in plugin.FEATURES}});return plugin
    def test_completed_legacy_event_without_paths_wakes_only_bound_task(self):
        plugin=self.plugin();plugin.transfer_complete(types.SimpleNamespace(event_data={'mediainfo':{'media_source':'themoviedb','media_id':'42','type':'电影'}}))
        captured=[];plugin._request=lambda body,**kw:(captured.append(body) or {'protocol':1,'accepted':True,'upload_accepted':True,'available':[]})
        plugin.refresh();self.assertTrue(captured[0]['upload_ready']);self.assertEqual(captured[0]['paths'],[]);self.assertNotIn('completed',captured[0]);self.assertEqual(plugin._state['outbox'],{});self.assertTrue(plugin._last_upload_ack)
    def test_explicit_failed_event_never_wakes_upload(self):
        plugin=self.plugin();plugin.transfer_complete(types.SimpleNamespace(event_data={'transferinfo':{'success':False}}));self.assertEqual(plugin._state['outbox'],{})
    def test_failed_ack_preserves_generic_ready_notification(self):
        plugin=self.plugin();plugin._queue_upload_ready();plugin._request=lambda *a,**kw:{'protocol':1,'accepted':True,'upload_accepted':False,'upload_error':'plan','available':[]};plugin.refresh();self.assertIn('upload:scan',plugin._state['outbox'])

class CanonicalDownloadGuardTests(ControlsTests):
    def test_current_v3_final_guard_refreshes_even_recent_inventory(self):
        import time
        plugin=self.configured(strmflow_to_mp=True)
        plugin._last_ok=time.monotonic()
        plugin._subscriptions=lambda:[]
        requests=[]
        def request(body,**kwargs):
            requests.append(body)
            return {'protocol':1,'accepted':True,'available':[{'tmdb_id':42,'media_type':'movie','movie':True,'episodes':{}}]}
        plugin._request=request
        event=types.SimpleNamespace(event_data={'context':{'media_info':{'media_source':'themoviedb','media_id':'42','type':'电影'},'meta_info':{}}})
        plugin.prevent_duplicate_download(event)
        self.assertTrue(event.event_data['cancel'])
        self.assertEqual(requests[0]['lookup'],[{'tmdb_id':42,'media_type':'movie'}])
        self.assertEqual(plugin._state['communications'][-1]['action'],'拦截重复下载')
    def test_communication_history_is_bounded_and_visible(self):
        plugin=self.configured()
        for n in range(105):plugin._record_communication('测试',True,str(n))
        self.assertEqual(len(plugin._state['communications']),100)
        self.assertEqual(plugin._state['communications'][0]['detail'],'5')
        self.assertIn('104',str(plugin.get_page()))

class EventDrivenTests(ControlsTests):
    def test_upload_only_has_no_idle_event_listener(self):
        plugin=self.configured(notify_upload=True)
        jobs=plugin.get_service()
        self.assertEqual(len(jobs),1)
        self.assertEqual(jobs[0]['trigger'],{'minute':'*/30','second':0})

    def test_idle_recovery_does_not_exchange(self):
        plugin=self.configured(strmflow_to_mp=True)
        jobs=plugin.get_service()
        self.assertEqual([j['func'] for j in jobs],[plugin.recover])
        plugin._dirty=False
        plugin._schedule_refresh=lambda *a: self.fail("idle job")
        plugin.recover()

    def test_stream_ignores_keepalive_and_repeats(self):
        import io
        plugin=self.configured(strmflow_to_mp=True)
        listener=sys.modules[plugin.__module__].ChangeListener('http://localhost','token',plugin._on_change)
        plugin._listener=listener
        calls=[]
        plugin._schedule_refresh=lambda *a:calls.append(a)
        listener.consume(io.BytesIO(b": keepalive\n\ndata: rev1\n\ndata: rev1\n\ndata: rev2\n\n"))
        self.assertEqual(len(calls),2)
        plugin.stop_service()
        listener.notify("rev3")
        self.assertEqual(len(calls),2)

    def test_scrape_without_subscription_or_upload(self):
        plugin=self.configured(scrape_metadata=True)
        calls=[]
        plugin._schedule_scrape=lambda:calls.append(True)
        plugin._request=lambda *a:self.fail("unexpected inventory")
        plugin.refresh()
        self.assertEqual(calls,[True])

    def test_retry_does_not_hold_back_new_event(self):
        from unittest.mock import patch
        plugin=self.configured(notify_upload=True)
        plugin._refresh_scheduled=False
        with patch.object(sys.modules[plugin.__module__].scheduler_sdk,'add_plugin_once_job',return_value=True) as job:
            plugin._schedule_refresh('retry',300)
            plugin._queue_upload_ready()
            plugin._schedule_refresh('burst')
            self.assertEqual([c.kwargs['delay_seconds'] for c in job.call_args_list],[300,1])

    def test_submit_checks_only_requested_episodes(self):
        plugin=self.configured(strmflow_to_mp=True)
        plugin._request=lambda *a,**kw:dict(available=[dict(tmdb_id=42,media_type='tv',episodes={'1':[2]})])
        context={'media_info':{'tmdb_id':42,'type':'tv'},'meta_info':{'season_list':[1],'episode_list':[1,2,3]}}
        for eps,blocked in [({2},True),({1},False),({1,2},False)]:
            data=dict(context=context,episodes=eps)
            plugin.before_submit(types.SimpleNamespace(event_data=data))
            self.assertEqual(bool(data.get('cancel')),blocked)

    def test_subscription_only_failure_is_retried(self):
        plugin=self.configured(sync_subscriptions=True)
        plugin._request=lambda *a:(_ for _ in ()).throw(OSError())
        jobs=[]
        plugin._schedule_refresh=lambda *a:jobs.append(a)
        plugin.refresh()
        self.assertEqual(jobs[0][1],15)

    def test_change_does_not_resend_unchanged_subscriptions(self):
        plugin=self.configured(sync_subscriptions=True,strmflow_to_mp=True)
        requests=[]
        plugin._request=lambda body,**k:(requests.append(body) or dict(available=[]))
        plugin.refresh()
        plugin.refresh()
        self.assertIn('subscriptions',requests[0])
        self.assertNotIn('subscriptions',requests[1])

class UploadSchedulingRegressionTests(unittest.TestCase):
    def test_busy_exchange_does_not_leave_scheduled_flag_stuck(self):
        cls=load_plugin();p=cls();p.init_plugin({'enabled':True,**{k:True for k in cls.FEATURES}})
        calls=[]
        sys.modules[cls.__module__].scheduler_sdk.add_plugin_once_job=lambda *a,**kw:(calls.append(kw) or True)
        p._refresh_scheduled=True;p._exchange_lock.acquire()
        try:p.refresh()
        finally:p._exchange_lock.release()
        self.assertEqual(len(calls),1);self.assertEqual(calls[0]['delay_seconds'],3)

    def test_failed_upload_retries_without_half_hour_wait(self):
        cls=load_plugin();p=cls();p.init_plugin({'enabled':True,**{k:True for k in cls.FEATURES}})
        calls=[]
        sys.modules[cls.__module__].scheduler_sdk.add_plugin_once_job=lambda *a,**kw:(calls.append(kw) or True)
        p._state['outbox']['upload']={'paths':['/media/Movie.mkv']}
        p._request=lambda *_: (_ for _ in ()).throw(OSError('network failure'))
        p.refresh()
        self.assertIn('upload',p._state['outbox']);self.assertEqual(calls[-1]['delay_seconds'],15)

    def test_upload_persisted_even_when_episode_parser_fails(self):
        cls=load_plugin();p=cls();p.init_plugin({'enabled':True,**{k:True for k in cls.FEATURES}})
        runtime=sys.modules[cls.__module__]
        runtime.MetaInfoPath=lambda _: (_ for _ in ()).throw(ValueError('metadata error'))
        event=types.SimpleNamespace(event_data={'mediainfo':{'tmdb_id':42,'type':'电视剧'},'transferinfo':{'success':True,'file_list_new':['/media/Show.S01E01.mkv']}})
        p.transfer_complete(event)
        self.assertTrue(p._state['outbox']['upload:scan']['upload_ready'])

class ReliableInventoryRegressionTests(unittest.TestCase):
    def plugin(self):
        cls=load_plugin();p=cls();p.init_plugin({'enabled':True,**{key:True for key in cls.FEATURES}});return p

    def test_real_path_contract_reports_cangyuan_episode_103(self):
        p=self.plugin();runtime=sys.modules[p.__class__.__module__]
        paths=[]
        def parse(path):
            self.assertIsInstance(path,Path)
            self.assertEqual(path.suffix,'.mkv')
            paths.append(path)
            return types.SimpleNamespace(season_list=[1],episode_list=[103])
        runtime.MetaInfoPath=parse
        p.transfer_complete(types.SimpleNamespace(event_data={'mediainfo':{'media_source':'themoviedb','media_id':'229192','type':'电视剧'},'transferinfo':{'success':True,'file_list_new':['/media/沧元图 (2023)/Season 1/沧元图 - S01E103.mkv']},'idempotency_key':'episode-103'}))
        facts=[row['completed'] for row in p._state['outbox'].values() if row.get('completed')]
        self.assertEqual(len(paths),1);self.assertEqual(facts[0]['tmdb_id'],229192);self.assertEqual(facts[0]['episodes'],[103])

    def test_download_added_is_reserved_but_not_completed(self):
        p=self.plugin();event=types.SimpleNamespace(event_data={'hash':'download-103','context':{'media_info':{'media_source':'themoviedb','media_id':'229192','type':'电视剧'},'meta_info':{'season_list':[1],'episode_list':[103]}},'episodes':[103]})
        p.download_added(event)
        pending=[row for row in p._state['outbox'].values() if row.get('downloading')]
        self.assertEqual(pending[0]['downloading']['episodes'],[103]);self.assertFalse(any(row.get('completed') for row in pending))
        captured=[]
        p._request=lambda body,**kw:(captured.append(body) or {'available':[],'accepted':True,'protocol':1,'downloading_accepted':True})
        p.refresh();self.assertEqual(captured[0]['downloading'][0]['tmdb_id'],229192);self.assertEqual(p._state['outbox'],{})

    def test_old_main_does_not_falsely_accept_download_reservation(self):
        p=self.plugin();p._state['outbox']['download:test']={'downloading':{'tmdb_id':42,'media_type':'movie','season':0,'episodes':[]}}
        p._request=lambda body,**kw:{'available':[],'accepted':True,'protocol':1}
        p.refresh();self.assertIn('download:test',p._state['outbox'])

    def test_inventory_ack_is_durable_and_retries(self):
        p=self.plugin();delivery='a'*64
        p._request=lambda body,**kw:(_ for _ in ()).throw(OSError('offline'))
        with self.assertRaises(OSError):p._ack_inventory({'delivery_id':delivery})
        self.assertEqual(p._state['pending_acks'],[delivery])
        calls=[];p._request=lambda body,**kw:(calls.append(body) or {'accepted':True,'protocol':1,'available':[]})
        p._ack_inventory({});self.assertEqual(calls[0]['acknowledged'],[delivery]);self.assertEqual(p._state['pending_acks'],[])

    def test_progress_only_subscription_event_does_not_echo(self):
        p=self.plugin();Oper.rows=[types.SimpleNamespace(id=4,media_source='themoviedb',media_id='229192',type='电视剧',name='沧元图',season=1,total_episode=121,state='R')]
        p._state['subscription_signature']=p._subscription_signature(p._subscriptions())
        calls=[];p._schedule_refresh=lambda *args,**kwargs:calls.append(args)
        Oper.rows[0].note=[103]
        p.subscription_changed(types.SimpleNamespace(event_data={}))
        self.assertEqual(calls,[])
        Oper.rows[0].total_episode=122
        p.subscription_changed(types.SimpleNamespace(event_data={}))
        self.assertEqual(len(calls),1)

class ScrapeUpgradeTests(unittest.TestCase):
    def test_new_feature_does_not_disable_existing_bridge_switches(self):
        cls=load_plugin();plugin=cls()
        config={'enabled':True,'url':'http://example.invalid','token':'x',**{key:False for key in cls.FEATURES if key!='scrape_metadata'},'notify_upload':True}
        plugin.init_plugin(config)
        self.assertTrue(plugin._feature('notify_upload'))
        self.assertFalse(plugin._feature('scrape_metadata'))
        self.assertTrue(plugin._enabled)

    def test_repeated_schedule_does_not_postpone_pending_scrape(self):
        cls=load_plugin();plugin=cls();plugin.init_plugin({'enabled':True,**{key:False for key in cls.FEATURES},'scrape_metadata':True})
        calls=[]
        from unittest.mock import patch
        with patch.object(sys.modules['app.sdk.scheduler'],'add_plugin_once_job',side_effect=lambda *a,**k:calls.append((a,k)) or True):
            plugin._schedule_scrape();plugin._schedule_scrape()
        self.assertEqual(len(calls),1)


class PresentationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plugin_class = load_plugin()

    def setUp(self):
        self.plugin = self.plugin_class()
        self.plugin.init_plugin({**dict.fromkeys(self.plugin.FEATURES, False), 'enabled': True, 'notify_upload': True, 'sync_subscriptions': True})
        self.plugin._subscriptions = lambda: []

    def page(self):
        import json
        return json.dumps(self.plugin.get_page(), ensure_ascii=False)

    def test_conditional_form_keeps_secret_out_of_schema(self):
        self.plugin._token = 'private-test-value'
        form, defaults = self.plugin.get_form()
        self.assertNotIn(self.plugin._token, str((form, defaults)))
        for field in ('scrape_metadata', 'strmflow_to_mp', 'notify_upload'):
            self.assertIn('model.' + field, str(form))
        self.assertIn('待配置地址与密钥', self.page())

    def test_communication_groups_are_display_only(self):
        rows = [dict(at='2026-12-17 01:00:00', action='收到通知', detail='已处理', ok=True)] * 2
        self.plugin._state['communications'] = rows
        self.assertIn('收到通知 × 2', self.page())
        self.assertNotIn('repeat', rows[0])
        self.assertEqual(len(rows), 2)

    def test_subscription_cover_host_and_fallback(self):
        self.plugin._subscriptions = lambda: [
            dict(title='剧集', media_type='tv', season=1, poster_path='/test.jpg'),
            dict(title='电影', media_type='movie', season=0, poster_path='https://example.test/secret')]
        page = self.page()
        self.assertIn('https://image.tmdb.org/t/p/w342/test.jpg', page)
        self.assertNotIn('example.test', page)
        self.assertIn('电影', page)

    def test_show_pending_upload_and_subscription_read_error(self):
        self.plugin._state['outbox'] = {'id': {'paths': ['/private/movie.mkv']}}
        self.plugin._subscriptions = lambda: 1 / 0
        page = self.page()
        self.assertIn('1 条上传通知', page)
        self.assertIn('订阅读取失败', page)
        self.assertNotIn('/private/', page)


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        cls = load_plugin()
        self.plugin = cls()
        self.plugin.init_plugin({'enabled': True, **dict.fromkeys(cls.FEATURES, False),
                                 'scrape_metadata': True, 'strmflow_to_mp': True})

    def test_scrape_event_bypasses_blocked_exchange(self):
        from unittest.mock import Mock
        p = self.plugin
        p._listener = Mock()
        p._listener.stopped.is_set.return_value = False
        calls = []
        p._schedule_scrape = lambda: calls.append('scrape')
        p._schedule_refresh = lambda *_: calls.append('refresh')
        with p._exchange_lock:
            p._on_change(p._listener, 'rev1')
        self.assertEqual(calls, ['scrape', 'refresh'])

    def test_missing_scheduler_callback_can_be_replaced(self):
        from unittest.mock import patch
        p = self.plugin
        with patch.object(sys.modules['app.sdk.scheduler'], 'add_plugin_once_job', return_value=True) as add:
            with patch('time.monotonic', return_value=100):
                p._schedule_scrape()
                p._schedule_scrape()
                self.assertEqual(add.call_count, 1)
            with patch('time.monotonic', return_value=116):
                p._schedule_scrape()
                self.assertEqual(add.call_count, 2)
