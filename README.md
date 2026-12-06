# Datos DGA para Andes Weather

Copia automática de estaciones de la Dirección General de Aguas (DGASAT,
https://snia.mop.gob.cl/dgasat/) en la precordillera y la cordillera de Santiago, para la alerta de
quebradas y la tarjeta de cordillera de Andes Weather.

> **Estado: PAUSADO (diciembre 2026).** DGASAT agregó un reCAPTCHA a su formulario y su servicio
> responde con frecuencia `500 SOAPFaultException: A timeout occurred`. El recolector **no intenta
> evadir el CAPTCHA**: la programación automática (`schedule`) está comentada en
> `.github/workflows/collect.yml` y solo se puede lanzar a mano (`workflow_dispatch`). Se está pidiendo
> a la DGA un acceso programático oficial. Mientras tanto la app avisa que estos datos no llegan.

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

## Archivos

- `data/latest.json`: últimas 48 h. Para la lluvia: mm por hora (la hora marca el **fin** de la hora,
  igual que Open-Meteo), lluvia de la última hora y de las últimas 24 h.
- `data/health.json`: problemas actuales (serie de lluvia sin mediciones en 3 h, o la DGA sin
  responder) y desde cuándo.
- `data/raw/<serie>/<AAAA-MM>.csv`: todas las mediciones tal como las entrega la DGA
  (`hora_local` en hora de Chile, `valor`). La lluvia es un contador acumulado: la lluvia de un
  período es la diferencia entre dos lecturas.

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

Datos de la DGA, Ministerio de Obras Públicas de Chile. Se publican sin modificar, salvo el cálculo de
lluvia por hora.
