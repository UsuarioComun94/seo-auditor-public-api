from __future__ import annotations
import fnmatch
import re
from collections import deque
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, quote
from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from safe_http import AuditError, FIXTURE_HOST, FIXTURE_PREFIX, LimitedFetcher, normalize, origin

MAX_PAGES = 5
MAX_DEPTH = 2
MAX_LINKS = 150
MAX_SITEMAP_URLS = 250
PRODUCT = 'seo-auditor'


def robots_path(value):
    value=quote(value,safe="/%:@!$&'()*+,;=-._~?[]")
    def canonical(m):
        n=int(m.group(1),16)
        c=chr(n)
        return c if c.isascii() and (c.isalnum() or c in '-._~') else '%'+m.group(1).upper()
    return re.sub(r'%([0-9a-fA-F]{2})',canonical,value)


class Robots:
    """Política deliberadamente conservadora: un Disallow aplicable prevalece.
    No interpreta Allow como excepción; puede bloquear páginas permitidas.
    Soporta * y $ y respeta Crawl-delay; no ejecuta expresiones del sitio.
    """
    def __init__(self,text):
        self.denials=[]; self.sitemaps=[];self.delay=2.0
        agents=[];directives=False
        for raw in text.splitlines():
            line=raw.split('#',1)[0].strip()
            if ':' not in line: continue
            key,val=(part.strip() for part in line.split(':',1));key=key.lower()
            if key=='user-agent':
                if directives: agents=[];directives=False
                agents.append(val.lower())
                continue
            if key=='sitemap':
                if val and len(self.sitemaps)<10:self.sitemaps.append(val)
                continue
            if key not in ('allow','disallow','crawl-delay'):continue
            directives=True
            if not any(a=='*' or (a and a in PRODUCT) for a in agents):continue
            if key=='crawl-delay':
                try:
                    delay=float(val)
                    if not 0<=delay<=30: raise ValueError
                    self.delay=max(self.delay,delay)
                except ValueError:
                    raise AuditError('robots_delay','Crawl-delay no interpretable; rastreo omitido.') from None
            elif key=='disallow' and val:
                if not val.startswith('/') and val!='*':
                    raise AuditError('robots_invalid','Regla robots.txt no interpretable; rastreo omitido.')
                if len(val)>2048 or len(self.denials)>=1000:
                    raise AuditError('robots_limit','robots.txt excede los límites de la demo.')
                exact=val.endswith('$'); val=val[:-1] if exact else val
                pattern=robots_path(val).replace('[','[[]').replace('?','[?]')
                self.denials.append(pattern if exact else pattern+'*')

    def allows(self,url):
        path=robots_path(urlsplit(url).path or '/')
        return not any(fnmatch.fnmatchcase(path,p) for p in self.denials)


def safe_link(base, value):
    if not value or value.strip().startswith('#') or len(value)>2048:return None
    try: return normalize(urljoin(base,value))
    except (AuditError,ValueError): return None


class Links(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True);self.links=[];self.base=None;self.refresh=None;self.ignore=0
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag in ('script','style','template','noscript'):self.ignore+=1
        if self.ignore:return
        if tag=='base' and self.base is None:self.base=a.get('href')
        if tag=='a' and len(self.links)<MAX_LINKS and a.get('href'):self.links.append(a['href'])
        if tag=='link' and len(self.links)<MAX_LINKS and 'canonical' in (a.get('rel') or '').lower().split() and a.get('href'):self.links.append(a['href'])
        if tag=='meta' and (a.get('http-equiv') or '').lower()=='refresh':
            m=re.match(r'^\s*\d+(?:\.\d+)?\s*;\s*url\s*=\s*(.*?)\s*$',a.get('content') or '',re.I)
            if m:self.refresh=m.group(1).strip("\"'")
    def handle_endtag(self,tag):
        if tag in ('script','style','template','noscript') and self.ignore:self.ignore-=1


def scope_prefix(root):
    p=urlsplit(root)
    if p.hostname==FIXTURE_HOST and p.path.startswith(FIXTURE_PREFIX):return FIXTURE_PREFIX
    return p.path if p.path.endswith('/') else p.path.rsplit('/',1)[0]+'/'


async def collect(root,fetcher=None):
    fetcher=fetcher or LimitedFetcher(root)
    scheme,host=origin(root);base=f'{scheme}://{host}'
    prefix=scope_prefix(root)
    def in_scope(url):return url is not None and origin(url)==origin(root) and urlsplit(url).path.startswith(prefix)
    robots=[];notes=[];errors=[];blocked={};sitemap_urls=[];pages=[]
    robots_locations=[base+'/robots.txt']
    if host==FIXTURE_HOST and prefix==FIXTURE_PREFIX:robots_locations.append(base+FIXTURE_PREFIX+'robots.txt')
    for robot_url in robots_locations:
        seen=set();current=robot_url
        for _ in range(3):
            if current in seen:raise AuditError('robots_redirect','Bucle en robots.txt; rastreo omitido.')
            seen.add(current)
            try:res=await fetcher.get(current)
            except AuditError as exc:raise AuditError('robots_unavailable','No se pudo comprobar robots.txt; rastreo omitido.',502) from exc
            if res.status in (301,302,303,307,308):
                current=safe_link(current,res.headers.get('location'))
                if not current or origin(current)!=origin(root):raise AuditError('robots_redirect','Redirección de robots.txt fuera del origen; rastreo omitido.')
                continue
            if res.status in (404,410):break
            mime=res.headers.get('content-type','').split(';',1)[0].strip().lower()
            if res.status!=200 or mime!='text/plain':
                raise AuditError('robots_unavailable','robots.txt no permite una comprobación fiable; rastreo omitido.')
            try:robot_text=res.body.decode('utf-8-sig')
            except UnicodeError:raise AuditError('robots_unavailable','robots.txt no tiene codificación UTF-8 válida; rastreo omitido.') from None
            if robot_text.lstrip().lower().startswith(('<!doctype','<html')):
                raise AuditError('robots_unavailable','robots.txt no permite una comprobación fiable; rastreo omitido.')
            policy=Robots(robot_text);robots.append(policy);fetcher.delay=max(fetcher.delay,policy.delay);break
        else:raise AuditError('robots_redirect','Demasiadas redirecciones de robots.txt; rastreo omitido.')
    def permitted(u):return all(r.allows(u) for r in robots)
    if not permitted(root):raise AuditError('robots_blocked','robots.txt impide rastrear la URL indicada.',403)
    if fetcher.delay>5:raise AuditError('robots_delay','La demora exigida por robots.txt excede el presupuesto de tiempo de la demo.')
    candidates=[safe_link(base+'/',s) for r in robots for s in r.sitemaps]
    candidates.append(base+prefix+'sitemap.xml')
    sitemap=next((u for u in candidates if in_scope(u) and permitted(u)),None)
    if sitemap:
        try:
            sm=await fetcher.get(sitemap)
            if sm.status==200 and sm.body:
                xml=ElementTree.fromstring(sm.body)
                if xml.tag.rsplit('}',1)[-1]!='urlset':notes.append('No se recorren índices de sitemaps en esta demo.')
                else:
                    for element in xml.iter():
                        if element.tag.rsplit('}',1)[-1]=='loc':
                            u=safe_link(sitemap,element.text)
                            if in_scope(u) and u not in sitemap_urls:sitemap_urls.append(u)
                            if len(sitemap_urls)>=MAX_SITEMAP_URLS:break
            else:notes.append('Sitemap sin contenido utilizable o no disponible.')
        except (AuditError,ElementTree.ParseError,DefusedXmlException,ValueError):notes.append('No se pudo interpretar el sitemap dentro de los límites.')
    queue=deque([(root,0,'')]);queued={root}
    def enqueue(u,depth,source):
        if not in_scope(u):return
        if not permitted(u):
            if source:blocked.setdefault(u,[]).append(source)
            return
        if u in queued or depth>MAX_DEPTH or len(queued)>=MAX_LINKS:return
        queued.add(u);queue.append((u,depth,source))
    while len(pages)<MAX_PAGES:
        if not queue:
            for u in sitemap_urls:enqueue(u,1,'')
            if not queue:break
        url,depth,source=queue.popleft()
        try:res=await fetcher.get(url)
        except AuditError as exc:
            if url==root:raise
            errors.append({'url':url,'code':exc.code});pages.append({'url':url,'status':0,'headers':{},'html':None,'depth':depth,'source':source,'elapsed_ms':0});continue
        content=res.headers.get('content-type','').split(';',1)[0].strip().lower()
        html=res.text if res.status==200 and content in ('text/html','application/xhtml+xml') and res.body else None
        item={'url':url,'status':res.status,'headers':{k:v[:2048] for k,v in res.headers.items() if k in ('content-type','x-robots-tag','location')},'html':html,'depth':depth,'source':source,'elapsed_ms':res.elapsed_ms}
        pages.append(item)
        if res.status in (301,302,303,307,308):
            target=safe_link(url,res.headers.get('location'))
            if in_scope(target):enqueue(target,depth,source or url)
            else:notes.append('Redirección fuera del origen o ruta permitida, no seguida. Ingresá la URL final para analizarla.')
        elif html is not None:
            try:
                parser=Links();parser.feed(html);parser.close()
                pagebase=safe_link(url,parser.base) or url
                if parser.refresh:enqueue(safe_link(pagebase,parser.refresh),depth,url)
                for href in parser.links:enqueue(safe_link(pagebase,href),depth+1,url)
            except (ValueError,AssertionError):errors.append({'url':url,'code':'link_parse_failed'})
        elif res.status==200:notes.append('Una respuesta 200 no era HTML analizable.')
    if not any(p['html'] is not None for p in pages):
        raise AuditError('no_html','No se obtuvo HTML analizable. Revisá la URL final, el estado HTTP y las restricciones del sitio.',422)
    return {'root':root,'pages':pages,'sitemap_urls':sitemap_urls,'blocked_links':blocked,'notes':list(dict.fromkeys(notes)),'errors':errors,'requests':fetcher.count,'truncated':True}
