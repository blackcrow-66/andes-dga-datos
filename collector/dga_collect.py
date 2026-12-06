"""Recolector de estaciones DGA (DGASAT) para Andes Weather.

Consulta el grafico de DGASAT (trae ~1 mes de mediciones cada 2-30 min en una sola peticion),
agrega las mediciones nuevas a CSV mensuales y publica data/latest.json con las ultimas 48 h.

Uso:
    python collector/dga_collect.py [carpeta_data]

Las horas de la DGA vienen en hora local de Chile (America/Santiago) sin zona horaria.
Nunca desactivar la verificacion TLS: el certificado de snia.mop.gob.cl es valido.
"""
import csv
import datetime as dt
import http.cookiejar
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

BASE = "https://snia.mop.gob.cl/dgasat/pages/dgasat_param/"
TZ = ZoneInfo("America/Santiago")
RAIN = "Pptación Acum. (mm)"
SNOW = "Altura de Nieve (cm)"
WIND = "Velocidad del Vto. (m/s)"
TEMP = "Temp.del Aire (ºC)"

# id, codigo DGA, parametro (id DGA, nombre), tipo de serie
SERIES = [
    ("antupiren_lluvia", "05730013-2", "3", RAIN, "rain"),
    ("quebrada_macul_lluvia", "05730039-6", "3", RAIN, "rain"),
    ("quebrada_ramon_nivel", "05730008-6", "1", "Nivel de Agua (m)", "level"),
    ("quebrada_ramon_caudal", "05730008-6", "12", "Caudal (m3/seg)", "flow"),
    # Lo mas cercano a Quebrada Honda (no hay estacion DGA dentro de la cuenca).
    ("parque_arrayan_lluvia", "05722008-2", "3", RAIN, "rain"),
    ("cerro_calan_lluvia", "05730012-4", "3", RAIN, "rain"),
    # Cordillera (dic-2026): nieve, viento y temperatura, una lectura por hora.
    ("laguna_negra_nieve", "05703009-7", "72", SNOW, "snow"),
    ("laguna_negra_viento", "05703009-7", "82", WIND, "wind"),
    ("laguna_negra_temp", "05703009-7", "5", TEMP, "temp"),
    ("farellones_nieve", "05720005-7", "72", SNOW, "snow"),
    ("farellones_viento", "05720005-7", "82", WIND, "wind"),
    ("farellones_temp", "05720005-7", "5", TEMP, "temp"),
    ("la_parva_nieve", "05721019-2", "72", SNOW, "snow"),
    ("la_parva_temp", "05721019-2", "5", TEMP, "temp"),
    ("termas_del_plomo_nieve", "05703014-3", "72", SNOW, "snow"),
    ("termas_del_plomo_viento", "05703014-3", "82", WIND, "wind"),
    ("termas_del_plomo_temp", "05703014-3", "5", TEMP, "temp"),
]
MOUNTAIN_KINDS = {"snow", "wind", "temp"}
MAX_SERIES_PER_QUERY = 6
UNITS = {"level": "m", "flow": "m3/s", "snow": "cm", "wind": "m/s", "temp": "°C"}
STATIONS = {
    "05730013-2": {"nombre": "Antupirén"},
    "05730039-6": {"nombre": "Quebrada de Macul"},
    "05730008-6": {"nombre": "Quebrada de Ramón en recinto EMOS"},
    "05722008-2": {"nombre": "Parque El Arrayán"},
    "05730012-4": {"nombre": "Cerro Calán"},
    "05703009-7": {"nombre": "Laguna Negra", "altitud_m": 2780},
    "05720005-7": {"nombre": "Farellones"},
    "05721019-2": {"nombre": "La Parva"},
    "05703014-3": {"nombre": "Termas del Plomo"},
}
LATEST_HOURS = 48
# Una serie de lluvia sin mediciones nuevas en este tiempo es un problema (estacion o DGA caida).
STALE_HOURS = 3
# Las de cordillera publican cada hora y sus sensores se congelan o se entierran: se les da mas margen.
MOUNTAIN_STALE_HOURS = 8
# Si aparece un problema nuevo el workflow termina en rojo una vez (GitHub avisa por correo).
ALERT_FILE = ".aviso"
# Cada peticion espera como mucho esto (la mas lenta, Arrayan, tardaba ~200 s en octubre).
TIMEOUT_S = 300
# Tope de toda la ejecucion: el workflow se cancela a los 45 min y no publica nada. Pasado el tope no se
# inicia otra consulta y se publica lo que llego; los ~12 min de margen son para guardar y subir.
BUDGET_S = 33 * 60
MIN_QUERY_S = 60
RETRIES = 3
# Grupo con varias estaciones: menos intentos conjuntos y luego uno o dos por estacion.
GROUP_RETRIES = 2
STATION_RETRIES = 2


def groups() -> list:
    """El formulario de la DGA acepta 3 estaciones por consulta: se agrupan las series en ese orden.

    Las de cordillera van en grupos aparte: una consulta lenta de las quebradas no las arrastra.
    Con mas de 6 series en una consulta la DGA descarta en silencio las de la ultima estacion
    (dic-2026: 8 series pedidas, La Parva no llego), asi que ese es el tope.
    """
    by_station = {}
    for serie in SERIES:
        by_station.setdefault(serie[1], []).append(serie)
    out = []
    for station in by_station.values():
        zone = station[0][4] in MOUNTAIN_KINDS
        last = out[-1] if out else None
        fits = (
            last is not None
            and (last[0][4] in MOUNTAIN_KINDS) == zone
            and len({s[1] for s in last}) < 3
            and len(last) + len(station) <= MAX_SERIES_PER_QUERY
        )
        if fits:
            last.extend(station)
        else:
            out.append(list(station))
    return out


def fetch_graph(end: dt.date, series: list, timeout: float = 300) -> str:
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    # Se identifica como lo que es. Desde nov-2026 la DGA responde 403 a este User-Agent y, en dic-2026, el
    # formulario ya muestra un reCAPTCHA: no se esquivan, se pide acceso oficial a los datos.
    opener.addheaders = [("User-Agent", "andes-weather-dga-collector/1.0")]
    codes = list(dict.fromkeys(s[1] for s in series))
    codes += ["-1"] * (3 - len(codes))
    opener.open(BASE + "dgasat_param.jsp?param=1", timeout=timeout).read()
    form = {"accion": "refresca", "param": "1", "EsDL1": "0", "EsDL2": "0", "EsDL3": "0", "UserID": "nobody"}
    form.update({f"estacion{i + 1}": c for i, c in enumerate(codes)})
    opener.open(BASE + "dgasat_param_1.jsp", urllib.parse.urlencode(form).encode(), timeout=timeout).read()
    day = end.strftime("%d/%m/%Y")
    data = [(f"estacion{i + 1}", c) for i, c in enumerate(codes)]
    data += [("parametros", f"{code}_{pid}_{name}") for _, code, pid, name, _ in series]
    data += [("accion", "refresca"), ("param", ""), ("tipo", "ANO"), ("fechaFinGrafico", day), ("hora_fin", "0"),
             ("tiporep", "I"), ("period", "1d"), ("fechaInicioTabla", day), ("fechaFinTabla", day),
             ("UserID", "nobody"), ("EsDL1", "0"), ("EsDL2", "0"), ("EsDL3", "0")]
    body = urllib.parse.urlencode(data, encoding="latin-1").encode()
    return opener.open(BASE + "dgasat_param_graficos.jsp", body, timeout=timeout).read().decode("latin-1")


POINT = re.compile(
    r"valor=([-\d.]+);\s*fechacelda=new Date\((\d+),(\d+),(\d+),(\d+),(\d+),(\d+)\);"
    r"\s*chartData\d+\.push\(\{\s*date: fechacelda,\s*COD(\d{8})_(\d+): valor"
)


def parse(html: str) -> dict:
    """{id de serie: {datetime local: valor}}. La clave JS es COD<codigo sin digito verificador>_<grafico><parametro>."""
    out = {s[0]: {} for s in SERIES}
    for v, y, mo, d, h, mi, s, code, suffix in POINT.findall(html):
        when = dt.datetime(int(y), int(mo) + 1, int(d), int(h), int(mi), int(s))
        for sid, scode, pid, _, _ in SERIES:
            # El primer digito del sufijo es el numero de grafico; el resto, el id del parametro.
            if scode.split("-")[0] == code and suffix[1:] == pid:
                out[sid][when] = float(v)
    return out


def merge_csv(folder: str, sid: str, points: dict) -> int:
    """Agrega a data/raw/<sid>/<AAAA-MM>.csv las mediciones nuevas; devuelve cuantas."""
    added = 0
    by_month = {}
    for when, value in points.items():
        by_month.setdefault(when.strftime("%Y-%m"), {})[when] = value
    for month, values in by_month.items():
        path = os.path.join(folder, "raw", sid, f"{month}.csv")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        existing = {}
        if os.path.exists(path):
            with open(path, newline="", encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    existing[dt.datetime.fromisoformat(row["hora_local"])] = float(row["valor"])
        new = {k: v for k, v in values.items() if k not in existing}
        if not new:
            continue
        added += len(new)
        existing.update(new)
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["hora_local", "valor"])
            for k in sorted(existing):
                w.writerow([k.isoformat(timespec="minutes"), f"{existing[k]:g}"])
    return added


def hourly_rain(points: dict) -> dict:
    """Lluvia por hora (mm) desde el contador acumulado: clave = fin de la hora (como Open-Meteo)."""
    pts = sorted(points.items())
    hours = {}
    for (t0, v0), (t1, v1) in zip(pts, pts[1:]):
        end = (t1 + dt.timedelta(minutes=59, seconds=59)).replace(minute=0, second=0)
        dv = v1 - v0
        # Reinicios del contador, huecos largos y saltos imposibles no cuentan como lluvia.
        if dv < 0 or (t1 - t0) > dt.timedelta(hours=2) or dv > 30:
            dv = 0.0
        hours[end] = hours.get(end, 0.0) + dv
    return hours


def iso(when: dt.datetime) -> str:
    return when.replace(tzinfo=TZ).isoformat(timespec="minutes")


def latest(series: dict, now: dt.datetime, previous: dict = None) -> dict:
    since = now - dt.timedelta(hours=LATEST_HOURS)
    result = {"generado": iso(now), "fuente": "DGA DGASAT (snia.mop.gob.cl)", "estaciones": []}
    for sid, code, _, _, kind in SERIES:
        points = series.get(sid) or {}
        entry = {"id": sid, "codigo": code, **STATIONS[code], "tipo": kind}
        if not points:
            # La DGA falla a ratos (dic-2026): si esta serie ya estaba publicada se conserva su ultima
            # entrada, que la app descarta sola cuando es muy vieja. Asi una consulta fallida no borra
            # lo que ya se sabia de las demas estaciones.
            old = (previous or {}).get(sid)
            if old and old.get("ultima_medicion"):
                result["estaciones"].append(old)
                continue
            entry["sin_datos"] = True
            result["estaciones"].append(entry)
            continue
        last_time = max(points)
        entry["ultima_medicion"] = iso(last_time)
        if kind == "rain":
            hours = hourly_rain(points)
            entry["lluvia_por_hora_mm"] = [
                {"hora": iso(h), "mm": round(mm, 1)} for h, mm in sorted(hours.items()) if h > since
            ]

            def rain_since(start):
                before = [v for t, v in points.items() if t <= start]
                if not before:
                    return None
                after = sorted((t, v) for t, v in points.items() if t >= start)
                total, prev = 0.0, max(before)
                for _, v in after:
                    if v >= prev:
                        total += v - prev
                    prev = v
                return round(total, 1)

            entry["lluvia_ultima_hora_mm"] = rain_since(last_time - dt.timedelta(hours=1))
            entry["lluvia_24h_mm"] = rain_since(last_time - dt.timedelta(hours=24))
        else:
            entry["valor"] = points[last_time]
            entry["unidad"] = UNITS[kind]
            if kind in ("wind", "temp"):
                # La app solo usa el ultimo valor de viento y temperatura: sin serie el archivo pesa menos.
                result["estaciones"].append(entry)
                continue
            # Una lectura cada 10 min basta para seguir una crecida y mantiene liviano el archivo.
            buckets = {}
            for t, v in sorted(points.items()):
                if t > since:
                    buckets.setdefault(t.replace(minute=t.minute - t.minute % 10, second=0), (t, v))
            entry["serie"] = [{"hora": iso(t), "valor": v} for t, v in buckets.values()]
        result["estaciones"].append(entry)
    return result


def problems(series: dict, now: dt.datetime) -> dict:
    """{clave: detalle} de lo que no anda: la DGA entera o cada serie de lluvia sin datos o atrasada."""
    if sum(len(v) for v in series.values()) == 0:
        return {"dga": "La DGA no respondió o su página cambió: no se obtuvo ninguna medición."}
    found = {}
    for sid, code, _, _, kind in SERIES:
        # Solo la nieve de cordillera avisa: viento y temperatura salen de la misma estacion.
        if kind != "rain" and kind != "snow":
            continue
        name = STATIONS[code]["nombre"]
        points = series.get(sid) or {}
        limit = MOUNTAIN_STALE_HOURS if kind == "snow" else STALE_HOURS
        if not points:
            found[sid] = f"{name}: la DGA no entregó mediciones."
        elif now - max(points) > dt.timedelta(hours=limit):
            found[sid] = f"{name}: sin mediciones desde {max(points).strftime('%d-%m %H:%M')}."
    return found


def check_health(folder: str, series: dict, now: dt.datetime) -> None:
    """Guarda data/health.json y deja ALERT_FILE cuando un problema sigue en dos ejecuciones seguidas.

    La DGA falla a ratos y se recupera sola en la ejecucion siguiente (nov-2026): avisar al primer
    fallo mandaba un correo por cada parpadeo. Cada problema se avisa una sola vez mientras dure.
    """
    path = os.path.join(folder, "health.json")
    previous = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            previous = {p["clave"]: p for p in json.load(f).get("problemas", [])}
    current = problems(series, now)
    for key in previous.keys() - current.keys():
        print(f"Recuperado: {previous[key]['detalle']}")
    # Entradas antiguas sin "avisado" ya se avisaron al aparecer (regla anterior).
    to_alert = sorted(k for k in current if k in previous and not previous[k].get("avisado", True))
    entries = [
        {
            "clave": k,
            "detalle": v,
            "desde": previous[k]["desde"] if k in previous else iso(now),
            "avisado": k in to_alert or (k in previous and previous[k].get("avisado", True)),
        }
        for k, v in sorted(current.items())
    ]
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"revisado": iso(now), "problemas": entries}, f, ensure_ascii=False, indent=1)
    for k in sorted(current.keys() - previous.keys()):
        print(f"Problema nuevo (se avisa si sigue en la proxima ejecucion): {current[k]}")
    new = [current[k] for k in to_alert]
    if new:
        text = "Problemas en los datos DGA (siguen tras dos ejecuciones):\n" + "\n".join(f"- {n}" for n in new)
        print(text)
        with open(ALERT_FILE, "w", encoding="utf-8") as f:
            f.write(text + "\n")


def fetch_series(today: dt.date, group: list, retries: int, deadline: float):
    """{id de serie: puntos} de las series del grupo, o None si todos los intentos fallaron.

    Pasado [deadline] no se inicia ninguna consulta nueva, y cada una espera como mucho lo que queda.
    """
    names = ", ".join(s[0] for s in group)
    for attempt in range(1, retries + 1):
        left = deadline - time.time()
        if left < MIN_QUERY_S:
            print(f"Sin tiempo para consultar ({names}): se agoto el tope de {BUDGET_S // 60} min.")
            return None
        try:
            started = time.time()
            html = fetch_graph(today, group, min(TIMEOUT_S, left))
            print(f"DGA respondio en {time.time() - started:.0f} s ({len(html) // 1024} KB): {names}")
            return {k: v for k, v in parse(html).items() if k in {s[0] for s in group}}
        except Exception as e:  # noqa: BLE001 - se reintenta cualquier falla de red
            print(f"intento {attempt} fallo ({names}): {e}")
            if attempt < retries and deadline - time.time() > 30 * attempt + MIN_QUERY_S:
                time.sleep(30 * attempt)
    return None


def collect_group(today: dt.date, group: list, deadline: float) -> dict:
    """Las series de un grupo de consultas, con los reintentos de cada caso."""
    by_station = {}
    for s in group:
        by_station.setdefault(s[1], []).append(s)
    if len(by_station) == 1:
        return fetch_series(today, group, RETRIES, deadline) or {}
    # La DGA a veces responde 500 a una consulta conjunta que por separado si funciona (nov-2026):
    # pocos reintentos del grupo y despues una consulta por estacion, para no pasar el limite del workflow.
    got = fetch_series(today, group, GROUP_RETRIES, deadline)
    if got is None:
        print("Consulta conjunta fallida: se pide cada estacion por separado.")
        got = {}
        for station in by_station.values():
            got.update(fetch_series(today, station, STATION_RETRIES, deadline) or {})
    return got


def main() -> int:
    folder = sys.argv[1] if len(sys.argv) > 1 else "data"
    today = dt.datetime.now(TZ).date()
    series = {}
    deadline = time.time() + BUDGET_S
    # Una tras otra: la DGA responde 500 cuando recibe varias consultas pesadas a la vez (dic-2026,
    # probado en paralelo). La cordillera va primero porque responde en menos de un minuto; las
    # quebradas pueden tardar o fallar, y el tope de tiempo deja publicar lo que si llego.
    ordered = sorted(groups(), key=lambda g: g[0][4] not in MOUNTAIN_KINDS)
    for group in ordered:
        series.update(collect_group(today, group, deadline))
    now = dt.datetime.now(TZ).replace(tzinfo=None, second=0, microsecond=0)
    os.makedirs(folder, exist_ok=True)
    # Una consulta fallida deja sus series "sin_datos" en latest.json; las demas se publican igual.
    if sum(len(v) for v in series.values()) == 0:
        print("Ninguna consulta trajo mediciones: la DGA no responde o su pagina cambio.")
    else:
        for sid, points in series.items():
            added = merge_csv(folder, sid, points)
            last = max(points).isoformat(timespec="minutes") if points else "-"
            print(f"{sid}: {len(points)} mediciones, {added} nuevas, ultima {last}")
        path = os.path.join(folder, "latest.json")
        previous = {}
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    previous = {e["id"]: e for e in json.load(f).get("estaciones", [])}
            except (OSError, ValueError, KeyError):
                previous = {}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(latest(series, now, previous), f, ensure_ascii=False, separators=(",", ":"))
    check_health(folder, series, now)
    return 0


if __name__ == "__main__":
    sys.exit(main())
