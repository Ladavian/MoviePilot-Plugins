"""One authenticated connection. Business operations stay on the MP scheduler."""
import http.client
import json
import socket
import threading
import time
import urllib.parse


class ChangeListener:
    def __init__(self, url, token, on_change):
        self.url = urllib.parse.urlsplit(url)
        self.token = token
        self.on_change = on_change
        self.stopped = threading.Event()
        self.status = '正在连接'
        self.revision = ''
        self.conn = None
        self.thread = threading.Thread(target=self.run, name='StrmFlow-events', daemon=True)

    def close(self):
        self.stopped.set()
        sock = getattr(self.conn, 'sock', None)
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        if self.thread.is_alive():
            self.thread.join(timeout=1)

    def run(self):
        delay = 2
        legacy_until = 0
        while not self.stopped.is_set():
            legacy = time.monotonic() < legacy_until
            try:
                status = self.listen(legacy)
                if status == 404 and not legacy:
                    legacy_until = time.monotonic() + 1800
                    continue
                if status in (401, 403):
                    self.status = '授权失败，请核对联动开关和密钥'
                    delay = 60
                elif status == 200 and legacy:
                    delay = 2
                    self.stopped.wait(1)
                    continue
                else:
                    raise ConnectionError()
            except Exception:
                self.status = '连接中断，正在自动重连'
            if self.stopped.wait(delay):
                return
            delay = min(delay * 2, 60)

    def listen(self, legacy):
        transport = http.client.HTTPSConnection if self.url.scheme == 'https' else http.client.HTTPConnection
        conn = transport(self.url.hostname, self.url.port, timeout=8)
        self.conn = conn
        try:
            conn.connect()
            if self.stopped.is_set():
                return
            conn.sock.settimeout(65 if legacy else 40)
            path = self.url.path.rstrip('/') + '/api/integrations/moviepilot/'
            path += 'wait?' + urllib.parse.urlencode({'revision': self.revision}) if legacy else 'events'
            conn.request('GET', path, headers={'X-StrmFlow-Token': self.token,
                                              'Accept': 'application/json' if legacy else 'text/event-stream'})
            with conn.getresponse() as response:
                if response.status != 200:
                    return response.status
                if legacy:
                    data = json.loads(response.read(16385))
                    if data.get('protocol') != 1 or not isinstance(data.get('revision'), str):
                        raise ValueError('事件协议不匹配')
                    self.status = '旧版主程序，使用兼容等待'
                    if data.get('changed'):
                        self.notify(data['revision'])
                elif response.getheader('Content-Type','').split(';')[0] == 'text/event-stream':
                    self.status = '已连接，等待入库或刮削事件'
                    self.consume(response)
                return response.status
        finally:
            conn.close()
            self.conn = None

    def notify(self, revision):
        if revision and revision != self.revision and not self.stopped.is_set():
            self.on_change(self, revision)
            self.revision = revision

    def consume(self, response):
        while not self.stopped.is_set():
            line = response.readline(256)
            if not line or len(line) >= 256:
                return
            if line.startswith(b'data: '):
                self.notify(line[6:].strip().decode('ascii'))
