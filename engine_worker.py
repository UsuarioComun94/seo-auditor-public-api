from __future__ import annotations
import json
import sys
from pathlib import Path
from dataclasses import asdict
from install_engine import verify_engine, LOCK, VENDOR

ALLOWED_RULES = {'TECH-001','TECH-003','TECH-004','TECH-005','TECH-006','TECH-008','TECH-009','TECH-010','TECH-011','ONP-001','ONP-002','ONP-003','ONP-004','ONP-005','ONP-006','SCH-001','INT-001','RSK-001','RSK-002','RSK-004'}
CONFIRMED_ERRORS={404,410}
MAX_ISSUES=100


def analyze(data):
    verify_engine()
    sys.path.insert(0,str(VENDOR/'src'))
    from seo_auditor.parser import parse_html
    from seo_auditor.models import CrawlResult,PageRecord
    from seo_auditor.checks import run_checks,RECOMMENDATIONS
    from seo_auditor.rules import load_rules
    from seo_auditor.urls import resolve
    from safe_http import normalize, AuditError
    def safe_resolve(base,value):
        try:return resolve(base,value)
        except (ValueError,TypeError):return None
    rules=load_rules(VENDOR/'rules'/'rules.yaml')
    result=CrawlResult(name='portfolio-demo',domain=data['root'],mode='competitor',truncated=True)
    result.sitemap_urls=data['sitemap_urls']; result.blocked_links={k:set(v) for k,v in data['blocked_links'].items()}
    parse_errors=[];observations=[]
    for raw in data['pages']:
        headers=raw['headers'];u=raw['url'];status=raw['status']
        rec=PageRecord(url=u,status=status,content_type=headers.get('content-type',''),x_robots_tag=headers.get('x-robots-tag',''),response_ms=raw['elapsed_ms'],depth=raw['depth'],discovered_from=raw['source'],in_sitemap=u in result.sitemap_urls)
        if status in (301,302,303,307,308):rec.redirect_to=safe_resolve(u,headers.get('location')) or '';rec.redirect_kind='http'
        if raw['html'] is not None:
            try:
                p=parse_html(raw['html'],u)
                rec.is_html=True
                for attr in ('title','meta_description','meta_robots','canonical','h1_count','images','links','resources','hreflang','jsonld','lang','has_viewport','script_flags','js_redirects','js_referrer_redirect','hidden_iframes','affiliate_no_rel','cjk_ratio','spam_words'):
                    setattr(rec,attr,getattr(p,attr))
                # Limitar estructuras generadas por documentos externos; no se ejecuta HTML ni JS.
                rec.images=rec.images[:500];rec.links=rec.links[:500];rec.resources=rec.resources[:500];rec.hreflang=rec.hreflang[:100];rec.jsonld=rec.jsonld[:100]
                rec.hidden_text=p.hidden_text[:5000];rec.anchors=p.anchors[:300];rec.main_word_count=len(p.main_words);rec.main_words=frozenset(p.main_words[:600])
                if p.refresh_url:rec.redirect_to=p.refresh_url;rec.redirect_kind='meta'
            except (ValueError,TypeError,AssertionError,RecursionError):
                rec.is_html=False;parse_errors.append({'url':u,'code':'upstream_parse_failed'})
        result.pages[u]=rec
        observations.append({'url':u,'status':status,'html_analyzed':rec.is_html,'title':(rec.title or '')[:300],'meta_description':(rec.meta_description or '')[:500],'h1_count':rec.h1_count if rec.is_html else None,'canonical':(rec.canonical or '')[:2048],'noindex':rec.noindex if rec.is_html or rec.x_robots_tag else None,'redirect_to':rec.redirect_to[:2048]})
    if not any(p.is_html for p in result.pages.values()):raise ValueError('No se pudo analizar HTML con el motor original.')
    issues=[]
    for issue in run_checks(result,rules):
        rid=issue.rule_id
        if rid not in ALLOWED_RULES:continue
        target=result.pages.get(issue.target)
        # Una falta de respuesta o un 403/429 no demuestran que un enlace esté roto.
        if rid=='TECH-001' and (target is None or target.status not in CONFIRMED_ERRORS):continue
        if rid=='TECH-006':
            page=result.pages.get(issue.url)
            if page is None or (page.status not in CONFIRMED_ERRORS and not page.redirect_to):continue
        if rid=='TECH-008' and (target is None or (target.status not in CONFIRMED_ERRORS and not target.redirect_to)):continue
        rule=rules[rid]
        record=asdict(issue);record['name']=rule.description;record['rule_name']=rule.name;record['recommendation']=RECOMMENDATIONS.get(rid,'Revisar la señal y su contexto.')
        for k,v in record.items():
            if isinstance(v,str):record[k]=v[:2048]
        issues.append(record)
    total=len(issues)
    return {'engine':{'name':'seo-auditor','commit':LOCK['commit'],'mode':'competitor'},'url':data['root'],'coverage':{'sample_only':True,'pages_fetched':len(data['pages']),'html_analyzed':sum(p.is_html for p in result.pages.values()),'http_requests':data['requests'],'sitemap_urls_observed':len(data['sitemap_urls']),'max_pages':5,'max_depth':2,'issues_total':total,'issues_returned':min(total,MAX_ISSUES)},'pages':observations,'issues':issues[:MAX_ISSUES],'errors':data['errors']+parse_errors,'notes':data['notes']+['Muestra limitada: no representa todo el sitio. No se ejecuta JavaScript ni se consultan enlaces externos, Core Web Vitals o Search Console.','No se calcula un puntaje global del sitio a partir de esta muestra. Las señales de riesgo requieren revisión humana.']}


def main():
    # El proceso aislado evita que un documento hostil bloquee el servidor web.
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_CPU,(4,5))
        resource.setrlimit(resource.RLIMIT_AS,(256*1024*1024,256*1024*1024))
    except (ImportError,ValueError,OSError):pass
    try:
        data=json.loads(sys.stdin.buffer.read(6*1024*1024+1)); out=analyze(data)
        sys.stdout.write(json.dumps(out,ensure_ascii=True,allow_nan=False))
    except Exception:
        sys.stderr.write('Error al ejecutar el motor original.\n');sys.exit(1)

if __name__=='__main__':main()
