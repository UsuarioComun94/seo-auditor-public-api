import asyncio
import sys
import socket
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app import create_app,Limiter
from crawl import collect,Robots
from safe_http import normalize, public_ipv4, resolve_public, LimitedFetcher,Response,AuditError
from install_engine import blob_sha

ROOT='https://usuariocomun94.github.io/seo.auditor/'
BASE='https://usuariocomun94.github.io'
@pytest.mark.parametrize('url',['http://127.0.0.1','http://169.254.169.254','http://[::1]','http://2130706433','http://0x7f000001','http://localhost','https://x.local/','https://a.com:8080','https://a.com@b.com/','file:///etc/passwd','https://a.com/?key=x','https://a.com/%2e%2e/x','https://a.com/%252f','https://a.com/../x','https://a.com/\\x','https://a.com/%0a'])
def test_invalid_urls(url):
    with pytest.raises(AuditError):normalize(url)
@pytest.mark.parametrize('ip',['127.0.0.1','10.1.1.1','169.254.169.254','192.168.1.1','172.16.1.1','100.64.0.1','0.0.0.0','224.0.0.1','240.0.0.1','::1','::ffff:127.0.0.1','8.8.8.8'])
def test_public_ip(ip):assert public_ipv4(ip)==(ip=='8.8.8.8')
def test_normalize():assert normalize('Example.COM/path#abc',add_scheme=True)=='https://example.com/path'
def test_robots():
    r=Robots('User-agent: *\nDisallow: /private/\nDisallow: /secret*.html$\nAllow: /private/public\nCrawl-delay: 3\nUser-agent: other\nDisallow: /')
    assert not r.allows('https://a.com/private/public') # conservative: deny prevails
    assert not r.allows('https://a.com/secret123.html')
    assert r.allows('https://a.com/secret123.html/more') and r.allows('https://a.com/other') and r.delay==3

def test_robots_percent():assert not Robots('User-agent: *\nDisallow: /private').allows('https://a.com/%70rivate')

def test_mixed_dns(monkeypatch):
    async def case():
        loop=asyncio.get_running_loop()
        async def fake(*a,**kw):return [(socket.AF_INET,socket.SOCK_STREAM,6,'',('8.8.8.8',443)),(socket.AF_INET,socket.SOCK_STREAM,6,'',('127.0.0.1',443))]
        monkeypatch.setattr(loop,'getaddrinfo',fake)
        with pytest.raises(AuditError,match='no permitida'):await resolve_public('example.com',443)
    asyncio.run(case())

def test_dns_public(monkeypatch):
    async def case():
        loop=asyncio.get_running_loop()
        async def fake(*a,**kw):return [(socket.AF_INET,socket.SOCK_STREAM,6,'',('8.8.8.8',443))]
        monkeypatch.setattr(loop,'getaddrinfo',fake)
        assert await resolve_public('example.com',443)=='8.8.8.8'
    asyncio.run(case())


def fake_site(overrides=None):
    calls=[]
    html=lambda s:Response(200,{'content-type':'text/html'},s.encode())
    text=lambda s:Response(200,{'content-type':'text/plain'},s.encode())
    routes={BASE+'/robots.txt':Response(404,{}),ROOT+'robots.txt':text('User-agent: *\nDisallow: /seo.auditor/private/\n'),ROOT+'sitemap.xml':Response(404,{}),ROOT:html('<html><a href="about.html">about</a><a href="private/x">private</a><a href="https://else.com/">else</a><a href="https://127.0.0.1/">local</a></html>'),ROOT+'about.html':html('<a href="child.html">child</a>'),ROOT+'child.html':html('<a href="deep.html">deep</a>')}
    routes.update(overrides or {})
    async def transport(url):calls.append(url);return routes.get(url,Response(404,{}))
    return transport,calls

def test_crawl_scope_robots_depth(monkeypatch):
    import crawl
    transport,calls=fake_site();monkeypatch.setattr(crawl.Robots,'__init__',lambda self,text:(setattr(self,'delay',0),setattr(self,'sitemaps',[]),setattr(self,'denials',['/seo.auditor/private/*']))[-1])
    result=asyncio.run(collect(ROOT,LimitedFetcher(ROOT,transport=transport,delay=0)))
    assert [p['url'] for p in result['pages']]==[ROOT,ROOT+'about.html',ROOT+'child.html']
    assert ROOT+'private/x' in result['blocked_links']
    assert not any('else.com' in s or '127.0.0.1' in s or 'deep.html' in s or 'private/x' in s for s in calls)

def test_fail_closed_robots():
    transport,calls=fake_site({BASE+'/robots.txt':Response(503,{})})
    with pytest.raises(AuditError,match='fiable'):asyncio.run(collect(ROOT,LimitedFetcher(ROOT,transport=transport,delay=0)))
    assert calls==[BASE+'/robots.txt']

def test_cross_origin_fetch():
    transport,calls=fake_site()
    with pytest.raises(AuditError,match='fuera'):asyncio.run(LimitedFetcher(ROOT,transport=transport,delay=0).get('https://evil.com/'))
    assert not calls

def test_cross_origin_redirect_not_followed(monkeypatch):
    import crawl
    monkeypatch.setattr(crawl.Robots,'__init__',lambda self,text:(setattr(self,'delay',0),setattr(self,'sitemaps',[]),setattr(self,'denials',[]))[-1])
    transport,calls=fake_site({ROOT:Response(302,{'location':'https://evil.com/'})})
    with pytest.raises(AuditError,match='HTML'):asyncio.run(collect(ROOT,LimitedFetcher(ROOT,transport=transport,delay=0)))
    assert not any('evil.com' in u for u in calls)

def test_page_cap(monkeypatch):
    import crawl
    monkeypatch.setattr(crawl.Robots,'__init__',lambda self,text:(setattr(self,'delay',0),setattr(self,'sitemaps',[]),setattr(self,'denials',[]))[-1])
    links=''.join(f'<a href="{i}.html">x</a>' for i in range(20))
    transport,calls=fake_site({ROOT:Response(200,{'content-type':'text/html'},links.encode())})
    result=asyncio.run(collect(ROOT,LimitedFetcher(ROOT,transport=transport,delay=0)))
    assert len(result['pages'])==5 and len(calls)<=12

async def fake_crawler(url):return {'root':url}
async def fake_engine(data):return {'url':data['root'],'test_engine':True}
def client(public=False):return TestClient(create_app(crawler=fake_crawler,engine=fake_engine,check_engine=False,public_enabled=public))

def test_api():
    with client() as c:
        assert c.get('/').status_code==200 and c.get('/healthz').json()['public_domains_enabled']==False
        r=c.post('/api/v1/audit',json={'url':ROOT});assert r.status_code==200 and r.json()['test_engine']
        assert c.post('/api/v1/audit',json={'url':ROOT}).status_code==429
        assert c.post('/api/v1/audit',json={'url':'https://example.com'}).status_code==403
        assert c.post('/api/v1/audit',json={'url':'http://127.0.0.1'}).status_code==422
        assert c.post('/api/v1/audit',json={'url':ROOT,'x':1}).status_code==422
        assert c.post('/api/v1/audit',content='{}').status_code==415
        assert c.post('/api/v1/audit',content='x'*4097,headers={'content-type':'application/json'}).status_code==413
        assert c.post('/api/v1/audit',json={'url':ROOT},headers={'sec-fetch-site':'cross-site'}).status_code==403

def test_public_flag():
    with client(True) as c:assert c.post('/api/v1/audit',json={'url':'https://example.com'}).status_code==200

def test_limiter():
    l=Limiter();l.acquire('a','a.com');l.acquire('b','b.com')
    with pytest.raises(AuditError):l.acquire('c','c.com')
    l.release('a.com')
    with pytest.raises(AuditError):l.acquire('c','a.com')
    l.acquire('c','c.com');l.release('b.com');l.release('c.com');l.acquire('c','d.com');l.release('d.com');l.acquire('c','e.com');l.release('e.com')
    with pytest.raises(AuditError):l.acquire('c','f.com')

def test_git_blob():assert blob_sha(b'test\n')=='9daeafb9864cf43055ae93beb0afd6c7d144bfa4'

@pytest.mark.parametrize('wire,expected',[(b'HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 2\r\n\r\nOK',200),(b'HTTP/1.1 302 Found\r\nLocation: https://else.com/\r\nContent-Length: 0\r\n\r\n',302),(b'HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 600000\r\n\r\n','body_too_large'),(b'HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Encoding: gzip\r\nContent-Length: 2\r\n\r\nOK','encoding_unsupported')])
def test_pinned_http(monkeypatch,wire,expected):
    import safe_http
    observed={}
    class Reader:
        def __init__(self):self.wire=wire
        async def read(self,n):value,self.wire=self.wire,b'';return value
    class Writer:
        def get_extra_info(self,name):return ('8.8.8.8',443)
        def write(self,data):observed['request']=data
        async def drain(self):pass
        def close(self):observed['closed']=True
    async def fake_resolve(host,port):observed['dns']=(host,port);return '8.8.8.8'
    async def fake_open(host,port,**kw):observed['connect']=(host,port,kw);return Reader(),Writer()
    monkeypatch.setattr(safe_http,'resolve_public',fake_resolve);monkeypatch.setattr(asyncio,'open_connection',fake_open)
    if isinstance(expected,int):assert asyncio.run(safe_http.request_pinned('https://example.com/')).status==expected
    else:
        with pytest.raises(AuditError) as e:asyncio.run(safe_http.request_pinned('https://example.com/'))
        assert e.value.code==expected
    assert observed['dns']==('example.com',443) and observed['connect'][0]=='8.8.8.8' and observed['connect'][2]['server_hostname']=='example.com'
    assert b'Host: example.com' in observed['request'] and observed['closed']


@pytest.mark.parametrize('response',[Response(200,{'content-type':'application/octet-stream'},b''),Response(200,{'content-type':'text/plain'},b'\xff'),Response(200,{'content-type':'text/plain'},b'\xef\xbb\xbfUser-agent: *\nDisallow: /')])
def test_robots_unreliable_or_bom_blocked(response):
    transport,calls=fake_site({BASE+'/robots.txt':response})
    with pytest.raises(AuditError) as e:asyncio.run(collect(ROOT,LimitedFetcher(ROOT,transport=transport,delay=0)))
    assert e.value.code in ('robots_unavailable','robots_blocked')
    assert not any(u==ROOT for u in calls)


def test_portfolio_widget_frame_policy():
    with client(True) as c:
        widget=c.get('/static/portfolio-widget.html')
        assert widget.status_code==200
        policy=widget.headers['content-security-policy']
        assert 'frame-ancestors' not in policy
        for directive in ("default-src 'none'", "script-src 'self'", "connect-src 'self'", "form-action 'self'"):
            assert directive in policy
        for path in ('/','/healthz','/static/index.html'):
            assert 'frame-ancestors' in c.get(path).headers['content-security-policy']
        blocked=c.post('/api/v1/audit',json={'url':ROOT},headers={'sec-fetch-site':'cross-site'})
        assert blocked.status_code==403
        assert 'access-control-allow-origin' not in blocked.headers


@pytest.mark.parametrize('origin',['null','https://sites.google.com','https://a-b.script.googleusercontent.com','https://seo-auditor-portfolio-demo.onrender.com'])
def test_portfolio_direct_cors(origin):
    with client(True) as c:
        h=c.get('/healthz',headers={'Origin':origin})
        assert h.status_code==200 and h.headers['access-control-allow-origin']==origin
        pre=c.options('/api/v1/audit',headers={'Origin':origin,'Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'content-type'})
        assert pre.status_code==204 and pre.headers['access-control-allow-origin']==origin
        r=c.post('/api/v1/audit',json={'url':ROOT},headers={'Origin':origin,'Sec-Fetch-Site':'cross-site'})
        assert r.status_code==200 and r.headers['access-control-allow-origin']==origin
        assert 'access-control-allow-credentials' not in r.headers
        err=c.post('/api/v1/audit',json={'url':'http://127.0.0.1'},headers={'Origin':origin,'Sec-Fetch-Site':'cross-site'})
        assert err.status_code==422 and err.headers['access-control-allow-origin']==origin
        assert 'access-control-allow-origin' not in c.get('/',headers={'Origin':origin}).headers

@pytest.mark.parametrize('origin',['https://evil.example','https://sites.google.com.evil.example','https://foo.googleusercontent.com.evil.example','https://foo.googleusercontent.com:1234'])
def test_portfolio_denied_cors(origin):
    with client(True) as c:
        pre=c.options('/api/v1/audit',headers={'Origin':origin,'Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'content-type'})
        assert pre.status_code==403 and 'access-control-allow-origin' not in pre.headers
        r=c.post('/api/v1/audit',json={'url':ROOT},headers={'Origin':origin,'Sec-Fetch-Site':'cross-site'})
        assert r.status_code==403 and 'access-control-allow-origin' not in r.headers

def test_portfolio_preflight_scope():
    with client(True) as c:
        for method,headers in [('DELETE','content-type'),('POST','authorization')]:
            r=c.options('/api/v1/audit',headers={'Origin':'null','Access-Control-Request-Method':method,'Access-Control-Request-Headers':headers})
            assert r.status_code==403 and 'access-control-allow-origin' not in r.headers
