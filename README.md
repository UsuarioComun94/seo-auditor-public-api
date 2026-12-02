# SEO Auditor — Public Backend · versión estable del portfolio v1.0

Backend independiente para una demostración del portfolio. No modifica `seo.auditor`, MarketingAudit API, HMA ni Google Sites. La interfaz web incluida consume el endpoint real; no contiene resultados pregrabados. El servicio no inicia sin los archivos originales del motor verificados.

## Alcance P0

- FastAPI + Python 3.11 o superior (entorno de prueba: Python 3.13.5).
- Utiliza directamente `parse_html`, `run_checks`, `PageRecord`, `CrawlResult`, catálogo y recomendaciones del repositorio `UsuarioComun94/seo.auditor` fijado en `d08f015ed813b827c33df9f7cc5d7575490a01d2`. No se sustituye el motor por un algoritmo alternativo. `install_engine.py` obtiene nueve archivos y comprueba su SHA de blob Git según `engine.lock.json`. Se requiere acceso a GitHub en la preparación, no para cargar los módulos durante una auditoría.
- Capa HTTP específica: DNS validado, conexión a IPv4 pública fijada con TLS/SNI del dominio, sin proxies ni redirecciones automáticas, solo mismo origen y alcance de ruta. Sin ejecución de JS, sin consultas a otros dominios. Se respetan las prohibiciones de robots.txt; la política conservadora no aplica excepciones Allow (puede excluir páginas permitidas). No se rastrea si robots.txt no se puede comprobar de forma fiable. Se comprueba un sitemap simple (sin índices anidados).
- Hasta 5 páginas, 2 niveles, 12 solicitudes HTTP, 512 KiB por respuesta, 2 segundos mínimos entre solicitudes, 7 s por solicitud y 30 s por auditoría. Dos auditorías simultáneas, una por host, 10 s de descanso por host. 3 por cliente/hora y 30 globales/hora, en memoria y por proceso. El servidor debe funcionar con un solo worker. No se confía en X-Forwarded-For; detrás de un proxy los clientes podrían compartir una cuota. No guarda auditorías ni credenciales. Los registros de acceso de Uvicorn se desactivan; el proveedor de hosting puede conservar registros propios.
- `PUBLIC_AUDIT_ENABLED=0` es el valor seguro predeterminado del código local: solo el fixture. En Render se configuró `1` tras la revisión de seguridad y se validó el acceso a dominios públicos compatibles. Para desactivar ese acceso, volver a `0` en Render.
- Reglas seleccionadas: ONP-001..006, SCH-001, INT-001, TECH-001/003/004/005/006/008/009/010/011, RSK-001/002/004. Son las reglas originales ejecutadas en modo `competitor`; el adaptador descarta señales fuera del alcance y no declara roturas por errores de red o HTTP 403/429. El análisis de duplicados y retornos hreflang se limita a páginas realmente consultadas. `noindex` también se presenta como observación; no siempre es un error.
- Sin puntuación global, Search Console, Core Web Vitals, enlaces externos comprobados, JavaScript, persistencia histórica ni entrenamiento neuronal. El puntaje global sería engañoso para una muestra pequeña. No se auditan parámetros de consulta, IP literales, puertos no estándar ni dominios exclusivamente IPv6. No es un crawler de producción multicliente.

## Preparación local (Windows)

Extraer el ZIP en `D:\Descargas` (crea la carpeta `SEO_Auditor_Public_Backend`). Desde PowerShell:

```powershell
Set-Location 'D:\Descargas\SEO_Auditor_Public_Backend'
powershell -NoProfile -ExecutionPolicy Bypass -File .\Preparar.ps1
```

La preparación crea un entorno virtual, instala dependencias, obtiene y verifica los nueve blobs originales, ejecuta la prueba de siete hallazgos esperados y las pruebas del backend. El resultado queda en `preparacion.log` y en el portapapeles. Si falla alguna comprobación, no iniciar el servicio. Python 3.11+ debe estar instalado; usar preferentemente 3.13.

Si termina con `PREPARACION_OK`:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Iniciar.ps1
```

Abrir http://127.0.0.1:8000. El formulario permitirá analizar el sitio de prueba. `Ctrl+C` detiene el servicio.

Linux/macOS, alternativa:

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
python install_engine.py
python smoke_engine.py
python -m pytest -q
PUBLIC_AUDIT_ENABLED=0 python -m uvicorn app:app --host 127.0.0.1 --port 8000 --workers 1 --no-proxy-headers --no-access-log
```

## API

- `GET /` interfaz real del mini auditor.
- `GET /healthz` estado, commit y modalidad habilitada.
- `POST /api/v1/audit` JSON con un único campo `url`.

```json
{"url":"https://usuariocomun94.github.io/seo.auditor/about.html"}
```

El éxito devuelve `engine`, `url`, `coverage`, `pages`, `issues`, `errors` y `notes`. Cada hallazgo incluye regla, categoría, severidad, URL, evidencia, recomendación. No se almacenan datos del sitio. El motor se ejecuta en un proceso separado, con límite de CPU y memoria en Linux; el servidor cancela procesos que excedan el tiempo. El frontend usa `textContent` para representar los datos sin interpretarlos como HTML. Los errores devuelven `{"error":{"code":"...","message":"..."}}` y el código HTTP correspondiente. No hay CORS abierto: el widget utiliza su propio origen. La incrustación en Google Sites se deberá validar después del despliegue.

## Despliegue en Render (referencia histórica)

1. Crear un repositorio nuevo (por ejemplo `seo-auditor-portfolio-backend`) y subir los archivos de esta carpeta, sin `.venv`, `vendor` ni secretos. No usar el repositorio principal del auditor.
2. Crear un Web Service Python en Render conectado al nuevo repositorio; `render.yaml` declara la configuración de referencia para un Blueprint.
3. Build: `pip install -r requirements.txt && python install_engine.py && python smoke_engine.py`.
4. Start: `uvicorn app:app --host 0.0.0.0 --port $PORT --workers 1 --no-proxy-headers --no-access-log --limit-concurrency 12 --timeout-keep-alive 5`.
5. Health check: `/healthz`; `PUBLIC_AUDIT_ENABLED=0`. Revisar el plan y los recursos disponibles antes de crear el servicio.
6. Verificar `/healthz`, ejecutar las cuatro URLs del fixture de ejemplo, confirmar que las reglas devuelven hallazgos reales y validar latencia y bloqueos. Solo después, integrar en el HTML del portfolio mediante iframe con la URL del servicio. La integración de Google Sites, traducciones y Neural Atlas es posterior.

**Estado actual:** servicio existente en https://seo-auditor-portfolio-demo.onrender.com, plan free, modo público habilitado. La configuración de `render.yaml` es una referencia; el servicio se creó directamente, no mediante Blueprint. No crear otro servicio para aplicar este archivo. La ruta `/healthz` responde correctamente, pero el health check personalizado no está configurado en Render (se usa la comprobación TCP por defecto). El backend es una demostración limitada, no está certificado para uso público ilimitado.

## Estado de QA y cierre — 2026-12-02

- Versión funcional de referencia: commit `1fe42e146a52961747725920ac871176a9661001`. API conserva su versión interna 0.1.0; v1.0 identifica el hito estable del backend para el portfolio, sin alterar el contrato de API.
- 46 pruebas automatizadas originales superadas en Windows; 3 pruebas adicionales de robots.txt superadas en la revisión local (49 en total).
- Motor original verificado en Windows y en Render; smoke test 7/7.
- Despliegue de configuración pública en Render confirmado live, ID dep-dc7ulemc6qcc73dmsgrg.
- Validación remota aportada por el propietario: salud OK; tres auditorías HTTP 200; IP literal rechazada con 422; cuarta consulta limitada con 429; UTF-8 correcto. Ver VALIDACION.md.
- No se ha realizado una prueba de carga, una certificación de seguridad ni una comprobación independiente de todos los hallazgos externos.
- Alcance congelado. Solo corregir defectos que afecten seguridad o funcionamiento. Integración visual, idiomas y Google Sites quedan fuera del cierre del backend.
