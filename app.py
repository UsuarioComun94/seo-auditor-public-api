from __future__ import annotations
import asyncio
from collections import deque
from contextlib import asynccontextmanager
import json
import os
import re
from pathlib import Path
import sys
import time
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse,FileResponse,Response
from fastapi.staticfiles import StaticFiles
from crawl import collect
from install_engine import LOCK,verify_engine
from safe_http import AuditError, FIXTURE_HOST,FIXTURE_PREFIX,normalize
from urllib.parse import urlsplit

BASE=Path(__file__).resolve().parent
TIME_BUDGET=30
BODY_LIMIT=4096
PORTFOLIO_CORS_PATHS={'/healthz':'GET','/api/v1/audit':'POST'}


def portfolio_origin_allowed(origin):
    # Google Sites embeds may have an opaque origin, as do local HTML files.
    # These public endpoints accept no credentials and retain all audit limits.
    return bool(origin and (origin in ('null','https://sites.google.com','https://seo-auditor-portfolio-demo.onrender.com') or re.fullmatch(r'https://(?:[a-z0-9-]+\.)+googleusercontent\.com',origin)))

class Limiter:
    def __init__(self):self.by_client={};self.global_times=deque();self.active=set();self.host_next={}
    def acquire(self,client,host):
        now=time.monotonic();cut=now-3600
        self.by_client={k:v for k,v in self.by_client.items() if v and v[-1]>cut}
        self.host_next={k:v for k,v in self.host_next.items() if v>now}
        while self.global_times and self.global_times[0]<=cut:self.global_times.popleft()
        times=self.by_client.setdefault(client,deque())
        while times and times[0]<=cut:times.popleft()
        if len(times)>=3 or len(self.global_times)>=30:raise AuditError('rate_limit','Límite de auditorías alcanzado. Volvé a intentar más tarde.',429)
        if len(self.active)>=2 or host in self.active or self.host_next.get(host,0)>now:raise AuditError('busy','El auditor está ocupado. Volvé a intentar en unos segundos.',429)
        times.append(now);self.global_times.append(now);self.active.add(host)
    def release(self,host):
        self.active.discard(host);self.host_next[host]=time.monotonic()+10


async def execute_engine(data):
    # JSON, sin shell ni ejecución de código del sitio. Módulos fijados por hash.
    process=await asyncio.create_subprocess_exec(sys.executable,str(BASE/'engine_worker.py'),cwd=str(BASE),stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
    try:
        payload=json.dumps(data,ensure_ascii=False).encode('utf-8')
        if len(payload)>6*1024*1024:raise AuditError('payload_limit','La muestra excede los límites del motor.')
        async with asyncio.timeout(8):out,err=await process.communicate(payload)
        if process.returncode!=0:raise AuditError('engine_error','El motor SEO no pudo procesar la muestra.',502)
        if len(out)>2*1024*1024:raise AuditError('engine_limit','El informe excede el tamaño permitido.',502)
        return json.loads(out)
    except TimeoutError:raise AuditError('engine_timeout','El motor excedió el tiempo de análisis.',504) from None
    finally:
        if process.returncode is None:
            process.kill();await process.wait()


def create_app(*,crawler=collect,engine=execute_engine,check_engine=True,public_enabled=None):
    public_enabled=(os.environ.get('PUBLIC_AUDIT_ENABLED','0')=='1') if public_enabled is None else public_enabled
    limiter=Limiter()
    @asynccontextmanager
    async def lifespan(app):
        if check_engine:verify_engine()
        yield
    api=FastAPI(title='SEO Auditor · Portfolio API',version='0.1.0',lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
    api.mount('/static',StaticFiles(directory=BASE/'static'),name='static')
    @api.middleware('http')
    async def headers(request,call_next):
        origin=request.headers.get('origin')
        cors_method=PORTFOLIO_CORS_PATHS.get(request.url.path)
        allowed=bool(cors_method and portfolio_origin_allowed(origin))
        if cors_method and request.method=='OPTIONS' and request.headers.get('access-control-request-method'):
            requested_headers={h.strip().lower() for h in request.headers.get('access-control-request-headers','').split(',') if h.strip()}
            if allowed and request.headers['access-control-request-method']==cors_method and requested_headers <= {'content-type'}:
                response=Response(status_code=204,headers={'Access-Control-Allow-Methods':cors_method,'Access-Control-Allow-Headers':'Content-Type','Access-Control-Max-Age':'600'})
            else:
                response=JSONResponse({'error':{'code':'cors_denied','message':'Origen o solicitud no permitidos.'}},status_code=403)
                allowed=False
        else:
            response=await call_next(request)
        if cors_method:
            response.headers['Vary']='Origin'
        if allowed:
            response.headers['Access-Control-Allow-Origin']=origin
        response.headers['Cache-Control']='no-store'
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Referrer-Policy']='no-referrer'
        policy="default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'self'"
        # Only the public, credential-free portfolio widget is intentionally embeddable.
        if request.url.path!='/static/portfolio-widget.html':
            policy+="; frame-ancestors 'self' https://sites.google.com https://*.googleusercontent.com https://*.google.com"
        response.headers['Content-Security-Policy']=policy
        return response
    @api.exception_handler(AuditError)
    async def audit_error(_,exc):return JSONResponse({'error':{'code':exc.code,'message':exc.message}},status_code=exc.status,headers={'Retry-After':'60'} if exc.status==429 else {})
    @api.get('/')
    async def widget():return FileResponse(BASE/'static'/'index.html')
    @api.get('/healthz')
    async def health():return {'status':'ok','engine_commit':LOCK['commit'],'public_domains_enabled':public_enabled}
    @api.post('/api/v1/audit')
    async def audit(request:Request):
        if request.headers.get('content-type','').split(';')[0].strip().lower()!='application/json':raise AuditError('content_type','Se requiere application/json.',415)
        # Permit only the credential-free portfolio contexts for browser cross-site requests.
        fetch_site=request.headers.get('sec-fetch-site')
        if fetch_site=='cross-site' and not portfolio_origin_allowed(request.headers.get('origin')):raise AuditError('cross_site','Usá el formulario de la demostración.',403)
        data=bytearray()
        async for chunk in request.stream():
            data.extend(chunk)
            if len(data)>BODY_LIMIT:raise AuditError('body_limit','Solicitud demasiado grande.',413)
        try:body=json.loads(data)
        except (ValueError,UnicodeError):raise AuditError('invalid_json','JSON inválido.',400) from None
        if not isinstance(body,dict) or set(body)!={'url'} or not isinstance(body['url'],str):raise AuditError('invalid_request','Enviá únicamente el campo url como texto.')
        url=normalize(body['url'],add_scheme=True);p=urlsplit(url)
        # Inicio seguro: únicamente el fixture publicado por el propietario.
        if not public_enabled and not (p.scheme=='https' and p.hostname==FIXTURE_HOST and p.path.startswith(FIXTURE_PREFIX)):
            raise AuditError('demo_only','Esta versión solo permite el sitio de prueba autorizado.',403)
        host=p.hostname;client=request.client.host if request.client else 'unknown'
        limiter.acquire(client,host)
        try:
            async with asyncio.timeout(TIME_BUDGET):
                collected=await crawler(url)
                return await engine(collected)
        except TimeoutError:raise AuditError('audit_timeout','La auditoría excedió el límite de 30 segundos. Probá una URL más sencilla.',504) from None
        finally:limiter.release(host)
    return api

app=create_app()
