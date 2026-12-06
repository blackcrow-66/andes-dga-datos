# Datos de estaciones para Andes Weather

Copia automática de datos públicos de estaciones de la precordillera y la cordillera de Santiago, para la
alerta de quebradas y la tarjeta de cordillera de Andes Weather, una
aplicación Android de uso familiar, sin fines de lucro y sin publicidad.

**Los datos no son nuestros.** Las mediciones pertenecen a la Dirección General de Aguas (DGA, Ministerio
de Obras Públicas) y a quienes las redistribuyen (Centro de Ciencia del Clima y la Resiliencia, CR2). Este
repositorio no es un servicio de datos: existe para que la app del teléfono baje un archivo pequeño en vez
de consultar sitios lentos. Ver [Uso y atribución](#uso-y-atribución).

## Estado (diciembre 2026)

| Fuente | Estado | Archivo |
|---|---|---|
| **CR2 VisMet** (lluvia y temperatura por hora de estaciones DGA) | **Activa**, cada 30 min, en [andes-vismet-datos](https://github.com/blackcrow-66/andes-vismet-datos) | `data/vismet.json` (aquí, congelado) |
| **DGASAT** (snia.mop.gob.cl) | **Pausada** desde el 6-dic-2026 | `data/latest.json` (congelado) |

DGASAT agregó un reCAPTCHA a su formulario y su servicio responde con frecuencia
`500 SOAPFaultException: A timeout occurred`. El recolector **no intenta evadir el CAPTCHA**: la
programación automática (`schedule`) está comentada en `.github/workflows/collect.yml` y solo se puede
lanzar a mano (`workflow_dispatch`). Mientras tanto la app avisa que esos datos no llegan y usa VisMet,
RedMeteo y el pronóstico.

## Recolector de DGASAT (pausado)

| Serie | Estación DGA | Qué mide |
|---|---|---|
| `antupiren_lluvia` | Antupirén 05730013-2 | Lluvia acumulada (mm) |
| `quebrada_macul_lluvia` | Quebrada de Macul 05730039-6 | Lluvia acumulada (mm) |
| `quebrada_ramon_nivel` | Q. de Ramón en recinto EMOS 05730008-6 | Nivel de agua (m) |
| `quebrada_ramon_caudal` | Q. de Ramón en recinto EMOS 05730008-6 | Caudal (m³/s) |
| `parque_arrayan_lluvia` | Parque El Arrayán 05722008-2 | Lluvia acumulada (mm), la más cercana a Quebrada Honda |
| `cerro_calan_lluvia` | Cerro Calán 05730012-4 | Lluvia acumulada (mm) |

Series de cordillera (una lectura por hora; nieve en cm de espesor, viento en m/s, temperatura en °C):

| Estación DGA | Series |
|---|---|
| Laguna Negra 05703009-7 (2.780 m) | nieve, viento, temperatura |
| Farellones 05720005-7 | nieve, viento, temperatura |
| La Parva 05721019-2 | nieve, temperatura |
| Termas del Plomo 05703014-3 | nieve, viento, temperatura |

No hay estación DGA dentro de Quebrada Honda. Parque El Arrayán coincidió con sus dos eventos de
octubre de 2026: 9,1 mm entre 15 y 16 h el 8-oct (aluvión cerca de las 17 h) y 30,8 mm entre 21 y
22 h el 26-oct (desborde en la noche). Estero Arrayán en La Montosa no se incluye: su pluviómetro marca
0 y su caudal oscila sin relación con la lluvia.

## Recolector de VisMet (CR2): se mudó

Desde el 6-dic-2026 vive en su propio repositorio, [andes-vismet-datos](https://github.com/blackcrow-66/andes-vismet-datos). Lo que sigue describe lo mismo, y el archivo y el workflow de este repositorio quedaron pausados (solo manual).

[VisMet](https://vismet.cr2.cl) (Centro de Ciencia del Clima y la Resiliencia, U. de Chile) reúne la lluvia
y la temperatura por hora de unas 1.900 estaciones, entre ellas varias de la DGA, y ofrece un CSV público
sin clave. `collector/vismet_collect.py` (`.github/workflows/vismet.yml`, cada 30 min) lo pide 4 a 6 veces
(~200 KB cada una, con pausa entre ellas, identificándose en el User-Agent) y publica en `data/vismet.json`,
con el mismo formato que `latest.json`, solo las estaciones que sirven:

| Serie | Estación DGA | Qué publica |
|---|---|---|
| `vismet_ramon_1_lluvia` | Quebrada de Ramón 1 05730061-2 (1.110 m) | lluvia última hora y 24 h |
| `vismet_ramon_emos_lluvia` | Q. de Ramón en recinto EMOS 05730008-6 (846 m) | ídem |
| `vismet_calan_lluvia` | Cerro Calán 05730012-4 (848 m) | ídem |
| `vismet_farellones_lluvia`, `vismet_la_parva_lluvia`, `vismet_termas_del_plomo_lluvia` | Farellones, La Parva, Termas del Plomo (`"cordillera": true`) | ídem |
| `vismet_farellones_temp`, `vismet_la_parva_temp`, `vismet_termas_del_plomo_temp` | las mismas | temperatura (°C) |

Antupirén, Q. de Macul, Parque El Arrayán, Laguna Negra y Ramón 2 no tienen datos en VisMet (4-dic-2026).
Formato del CSV: `.../by-measure-type/<1 lluvia|2 temperatura>/by-timestamp/<hora UTC en epoch>/by-interval/<h>/sum/csv`;
la etiqueta es la hora en que **empieza** la medición, el intervalo *n* suma las etiquetas *t-n+1 … t* (en
temperatura eso suma las horas: se usa intervalo 1) y `Confianza` es el % de la hora con datos. La hora en
curso viene a medias, así que la "lluvia de la última hora" es la mayor entre ella y la hora cerrada.

## Archivos

- `data/vismet.json`: lo anterior (solo se reescribe si cambian los valores).

- `data/latest.json`: últimas 48 h. Para la lluvia: mm por hora (la hora marca el **fin** de la hora,
  igual que Open-Meteo), lluvia de la última hora y de las últimas 24 h.
- `data/health.json`: problemas actuales (serie de lluvia sin mediciones en 3 h, o la DGA sin
  responder) y desde cuándo.
- `data/raw/<serie>/<AAAA-MM>.csv`: el recolector de DGASAT los escribe en el computador de quien lo
  ejecuta, pero **ya no se publican** (están en `.gitignore`; el 6-dic-2026 se retiraron del repositorio
  público). Guardan todas las mediciones tal como las entrega la DGA (`hora_local` en hora de Chile,
  `valor`); la lluvia es un contador acumulado y la de un período es la diferencia entre dos lecturas.

## Cómo funciona

GitHub Actions ejecuta `collector/dga_collect.py` (`.github/workflows/collect.yml`; hoy solo a mano, ver
arriba) y guarda los cambios con un commit. La DGA tarda entre 2 y 5 minutos en responder por consulta;
las consultas se hacen una tras otra (en paralelo la DGA responde 500), con la cordillera primero, máximo
3 estaciones y 6 series por consulta (con más, la DGA descarta en silencio la última estación) y un tope
de 33 minutos en total. Si una serie falla se conserva su último valor. Si una consulta conjunta
falla (la DGA a veces responde 500 a una que por separado sí funciona), se pide cada estación por separado.
Cuando un problema de `health.json` sigue en dos ejecuciones seguidas, la ejecución termina en rojo
(paso "Avisar problemas") y GitHub envía un correo; mientras el problema siga, las ejecuciones quedan en
verde para no repetir el aviso cada 30 min. Un fallo que se recupera solo en la ejecución siguiente no avisa.

Para probar en el computador:

```bash
python collector/dga_collect.py data
```

## Uso y atribución

- **Origen:** datos de la Dirección General de Aguas (Ministerio de Obras Públicas de Chile), leídos de
  DGASAT hasta el 6-dic-2026 y, desde entonces, de [CR2 VisMet](https://vismet.cr2.cl) (Centro de Ciencia
  del Clima y la Resiliencia, Universidad de Chile). Se publican sin modificar, salvo el cálculo de lluvia
  por hora y el resumen de las últimas horas.
- **Uso previsto:** alimentar una aplicación familiar sin fines de lucro. No se vende ni se ofrece como
  servicio, y no hay garantía de continuidad ni de exactitud: **no uses estos archivos para decisiones de
  seguridad**; para emergencias, SENAPRED y la DMC.
- **No es para comercializar.** Si reutilizas estos archivos, cita a la DGA y a CR2 como fuente y no los
  revendas ni los presentes como un producto propio. Los archivos de este repositorio **no tienen
  licencia de reutilización**: los derechos sobre los datos originales son de sus titulares.
- **Retiro:** si la DGA, CR2 u otro titular pide retirar o limitar estos datos, se retiran de inmediato
  (abre un *issue* o escribe al autor del repositorio).
- **Trato con las fuentes:** se consulta a VisMet con pocas peticiones (4 a 6 cada 30 min, con pausa) y un
  User-Agent que identifica este repositorio; no se evade ningún CAPTCHA ni control de acceso.
