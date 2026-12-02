# Cierre del backend del portfolio — v1.0
Fecha: 2026-12-02.

## Evidencias
- Preparación local del propietario: pip check correcto, motor original d08f015ed813b827c33df9f7cc5d7575490a01d2 verificado, 7/7 hallazgos de smoke test y 46/46 pytest (una advertencia de deprecación). Auditoría inicial del fixture: 5 HTML, 5 hallazgos, 8 solicitudes.
- Revisión posterior: 49/49 pruebas locales reportadas tras tres casos adicionales de robots.txt.
- Commit funcional validado: 1fe42e146a52961747725920ac871176a9661001.
- Render: servicio seo-auditor-portfolio-demo, plan free; despliegue dep-dc7ulemc6qcc73dmsgrg live, configuración PUBLIC_AUDIT_ENABLED=1.
- Evidencia de aceptación aportada por el propietario: PRUEBAS_FINALIZADAS, 2026-12-02.

| Control | Resultado |
|---|---|
| GET /healthz | status ok, public_domains_enabled true, commit original correcto |
| IP literal 127.0.0.1 | HTTP 422 invalid_host |
| Fixture about.html | HTTP 200; 5 HTML, 5 hallazgos, 8 solicitudes, 13 URLs observadas en sitemap, errors vacío |
| example.com | HTTP 200; 1 HTML, 2 hallazgos, 3 solicitudes, errors vacío |
| example.org | HTTP 200; 1 HTML, 2 hallazgos, 3 solicitudes, errors vacío |
| Cuarta auditoría | HTTP 429 rate_limit |
| UTF-8 | Acentos correctos en JSON leído mediante HttpClient |

Los controles HTTP y de alcance acordados pasaron. Los hallazgos del fixture coinciden con la prueba inicial. Los resultados de los dominios externos no constituyen una validación independiente de cada regla. Sitios inaccesibles cubiertos por pruebas locales; no se realizó prueba remota adicional. No hay certificación de seguridad ni prueba de carga.

## Cierre
B01–B09 completados según las evidencias anteriores. B10: registro y sincronización de la configuración declarativa con el modo público activo. El servicio directo no aplica automáticamente render.yaml. El endpoint /healthz funciona; Render conserva el health check TCP por defecto. Cuotas en memoria, posiblemente compartidas tras proxy, y límites conservadores de rastreo. La versión interna API permanece 0.1.0. Se congela el alcance funcional v1.0 del portfolio. No se incluyen mejoras de motor, APIs externas ni auditorías ilimitadas. Siguiente etapa independiente: integración del widget y Neural Atlas en el portfolio.
