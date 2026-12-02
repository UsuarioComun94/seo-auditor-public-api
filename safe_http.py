from __future__ import annotations
import asyncio
import ipaddress
import re
import socket
import ssl
import time
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit, quote
import h11

UA = 'seo-auditor/0.1 (+https://github.com/UsuarioComun94/seo.auditor)'
MAX_BODY = 512 * 1024
MAX_HEADERS = 16 * 1024
MAX_URL = 2048
MAX_REQUESTS = 12
DELAY = 2.0
TIMEOUT = 7.0
FIXTURE_HOST = 'usuariocomun94.github.io'
FIXTURE_PREFIX = '/seo.auditor/'
HOST_LABEL = re.compile(r'^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$', re.ASCII)

class AuditError(Exception):
    def __init__(self, code, message, status=422):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def normalize(value: str, *, add_scheme=False) -> str:
    value = value.strip()
    if not value or len(value) > MAX_URL or any(ord(c) < 32 or ord(c)==127 for c in value) or '\\' in value:
        raise AuditError('invalid_url','URL inválida.')
    if add_scheme and '://' not in value:
        value = 'https://' + value
    try:
        p = urlsplit(value)
        host = (p.hostname or '').rstrip('.').encode('idna').decode('ascii').lower()
        port = p.port
    except (UnicodeError, ValueError):
        raise AuditError('invalid_url','URL inválida.') from None
    if p.scheme not in ('http','https') or p.username is not None or p.password is not None or not host or len(host)>253:
        raise AuditError('invalid_url','Solo URLs públicas HTTP o HTTPS, sin credenciales.')
    if port is not None and port != (443 if p.scheme == 'https' else 80):
        raise AuditError('invalid_port','Solo puertos web estándar.')
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise AuditError('invalid_host','No se permiten IP literales.')
    if len(host.split('.')) < 2 or not all(HOST_LABEL.fullmatch(x) for x in host.split('.')) or host.split('.')[-1].isdigit() or host.endswith(('.local','.localhost','.internal','.test','.invalid','.onion')):
        raise AuditError('invalid_host','Ingresá un nombre de dominio público.')
    if p.query:
        raise AuditError('query_not_supported','La demo no admite parámetros de URL.')
    path = quote(p.path or '/', safe="/%:@!$&'()*+,;=-._~")
    if re.search(r'%(?![0-9a-fA-F]{2})',path):
        raise AuditError('invalid_url','Codificación de URL inválida.')
    # Bloquear variantes de ruta ambiguas (incluye traversal codificado y barras codificadas).
    if re.search(r'%(?:00|0[ad]|2e|2f|5c|25)', path, re.I) or any(s in ('.','..') for s in path.split('/')):
        raise AuditError('invalid_path','Ruta no admitida por la demo.')
    result = urlunsplit((p.scheme,host,path,'',''))
    if len(result)>MAX_URL:
        raise AuditError('invalid_url','URL demasiado extensa.')
    return result


def origin(url):
    p=urlsplit(url)
    return p.scheme,p.netloc


def public_ipv4(address):
    try:
        ip=ipaddress.ip_address(address)
    except ValueError:
        return False
    return ip.version==4 and ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_unspecified or ip.is_loopback or ip.is_link_local or ip.is_private)


async def resolve_public(host, port):
    loop=asyncio.get_running_loop()
    infos=await loop.getaddrinfo(host,port,type=socket.SOCK_STREAM,proto=socket.IPPROTO_TCP)
    ips=list(dict.fromkeys(info[4][0] for info in infos))
    # El transporte público usa exclusivamente IPv4. Se rechazan también respuestas AAAA privadas.
    for address in ips:
        ip=ipaddress.ip_address(address)
        if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_unspecified or ip.is_loopback or ip.is_link_local or ip.is_private or getattr(ip,'ipv4_mapped',None) is not None:
            raise AuditError('unsafe_dns','El dominio resuelve a una dirección no permitida.')
    available=[address for address in ips if public_ipv4(address)]
    if not available:
        raise AuditError('dns_unavailable','No se encontró una dirección IPv4 pública utilizable.')
    return available[0]


@dataclass(frozen=True)
class Response:
    status:int
    headers:dict[str,str]
    body:bytes=b''
    elapsed_ms:int=0

    @property
    def text(self):
        content_type=self.headers.get('content-type','')
        charset=re.search(r'charset\s*=\s*["\']?([\w.-]+)',content_type,re.I)
        try:
            return self.body.decode(charset.group(1) if charset else 'utf-8',errors='replace')
        except LookupError:
            return self.body.decode('utf-8',errors='replace')


async def request_pinned(url: str) -> Response:
    url=normalize(url)
    p=urlsplit(url)
    port=443 if p.scheme=='https' else 80
    start=time.monotonic()
    writer=None
    try:
        async with asyncio.timeout(TIMEOUT):
            ip=await resolve_public(p.hostname,port)
            ssl_ctx=ssl.create_default_context() if p.scheme=='https' else None
            # Conexión a la IP validada, sin volver a resolver DNS. Host/SNI mantienen el dominio original.
            reader,writer=await asyncio.open_connection(ip,port,ssl=ssl_ctx,server_hostname=p.hostname if ssl_ctx else None,family=socket.AF_INET,limit=MAX_HEADERS)
            peer=writer.get_extra_info('peername')
            if not peer or peer[0]!=ip or not public_ipv4(peer[0]):
                raise AuditError('unsafe_peer','Destino de red no permitido.')
            conn=h11.Connection(h11.CLIENT,max_incomplete_event_size=MAX_HEADERS)
            req=h11.Request(method='GET',target=p.path or '/',headers=[('Host',p.netloc),('User-Agent',UA),('Accept','text/html,application/xhtml+xml,application/xml,text/xml,text/plain;q=0.8'),('Accept-Encoding','identity'),('Connection','close')])
            writer.write(conn.send(req)+conn.send(h11.EndOfMessage())); await writer.drain()
            body=bytearray(); headers={}; status=None
            while True:
                event=conn.next_event()
                if event is h11.NEED_DATA:
                    chunk=await reader.read(8192);conn.receive_data(chunk);continue
                if isinstance(event,h11.InformationalResponse):
                    continue
                if isinstance(event,h11.Response):
                    status=event.status_code
                    if sum(len(k)+len(v)+4 for k,v in event.headers)>MAX_HEADERS:
                        raise AuditError('headers_too_large','Cabeceras HTTP demasiado grandes.')
                    for k,v in event.headers:
                        key=k.decode('ascii').lower();value=v.decode('latin1')
                        headers[key]=headers[key]+', '+value if key in headers else value
                    # No consumir cuerpos de error ni redirecciones. Nunca se siguen automáticamente.
                    if status!=200:
                        return Response(status,headers,elapsed_ms=round((time.monotonic()-start)*1000))
                    if headers.get('content-encoding','identity').strip().lower() not in ('','identity'):
                        raise AuditError('encoding_unsupported','El sitio respondió con compresión no admitida.')
                    length=headers.get('content-length')
                    if length and int(length)>MAX_BODY:
                        raise AuditError('body_too_large','Respuesta mayor al límite de 512 KiB.')
                    mime=headers.get('content-type','').split(';',1)[0].strip().lower()
                    if mime and mime not in ('text/html','application/xhtml+xml','text/xml','application/xml','text/plain'):
                        return Response(status,headers,elapsed_ms=round((time.monotonic()-start)*1000))
                elif isinstance(event,h11.Data):
                    body.extend(event.data)
                    if len(body)>MAX_BODY:
                        raise AuditError('body_too_large','Respuesta mayor al límite de 512 KiB.')
                elif isinstance(event,h11.EndOfMessage):
                    if status is None: raise AuditError('http_error','Respuesta HTTP incompleta.')
                    return Response(status,headers,bytes(body),round((time.monotonic()-start)*1000))
                elif isinstance(event,h11.ConnectionClosed) or event is h11.PAUSED:
                    raise AuditError('http_error','Respuesta HTTP incompleta.')
    except AuditError:
        raise
    except (TimeoutError,OSError,ssl.SSLError,h11.ProtocolError,ValueError):
        raise AuditError('fetch_failed','No fue posible obtener una respuesta HTTP válida.',502) from None
    finally:
        if writer is not None:
            writer.close()


class LimitedFetcher:
    def __init__(self, root, *, transport=request_pinned, delay=DELAY):
        self.root=normalize(root)
        self.transport=transport;self.delay=delay
        self.count=0;self.last=None;self.cache={}

    async def get(self,url):
        url=normalize(url)
        if origin(url)!=origin(self.root):
            raise AuditError('out_of_scope','Destino fuera del origen autorizado.')
        if url in self.cache: return self.cache[url]
        if self.count>=MAX_REQUESTS: raise AuditError('request_limit','Límite de solicitudes alcanzado.')
        if self.last is not None:
            await asyncio.sleep(max(0,self.delay-(time.monotonic()-self.last)))
        self.last=time.monotonic();self.count+=1
        result=await self.transport(url)
        self.cache[url]=result
        return result
