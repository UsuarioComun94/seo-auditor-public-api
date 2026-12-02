"""Prueba del motor real fijado; se ejecuta sin red después de install_engine.py."""
from engine_worker import analyze

ROOT='https://usuariocomun94.github.io/seo.auditor/'

def page(name,html):
    return {'url':ROOT+name,'status':200,'headers':{'content-type':'text/html'},'html':html,'depth':1,'source':ROOT,'elapsed_ms':1}

def sample():
    return {'root':ROOT,'pages':[
        page('about.html','<!doctype html><html lang="es"><head><title>Servicios | Fixture SEO</title></head><body><h1>Nuestros servicios</h1></body></html>'),
        page('products.html','<!doctype html><html lang="es"><head><title>Servicios | Fixture SEO</title><meta name="description" content="Catálogo ficticio"></head><body><h1>Productos</h1><h1>Catálogo completo</h1></body></html>'),
        page('media.html','<!doctype html><html lang="es"><head><title>Multimedia</title><meta name="description" content="Medios"><script type="application/ld+json">{"@type":"Organization",}</script></head><body><h1>Medios</h1><img src="img/pixel.svg"><img src="http://example.com/logo.png" alt="Logo"></body></html>')], 'sitemap_urls':[], 'blocked_links':{},'notes':[],'errors':[],'requests':3,'truncated':True}

if __name__=='__main__':
    result=analyze(sample());hits={(i['rule_id'],i['url']) for i in result['issues']}
    expected={(rid,ROOT+name) for rid,name in [('ONP-003','about.html'),('ONP-002','about.html'),('ONP-002','products.html'),('ONP-005','products.html'),('ONP-006','media.html'),('SCH-001','media.html'),('TECH-011','media.html')]}
    missing=expected-hits
    if missing:raise SystemExit(f'FALLO: hallazgos esperados no detectados: {sorted(missing)}')
    assert result['coverage']['html_analyzed']==3
    print(f'OK: {len(expected)}/{len(expected)} hallazgos esperados detectados por el motor original.')
