"""Recolector liviano de CR2 VisMet para Andes Weather.

VisMet (https://vismet.cr2.cl, Centro de Ciencia del Clima y la Resiliencia) publica un CSV con la
lluvia o la temperatura por hora de unas 1.900 estaciones (DGA, DMC, Agromet, RedMeteo, CEAZA) en
una sola peticion de ~200 KB y sin clave:

    https://vismet.cr2.cl/api/measure/by-measure-type/<1|2>/by-timestamp/<hora UTC>/by-interval/<h>/sum/csv

    tipo 1 = lluvia (mm), 2 = temperatura (°C, el valor por hora; con intervalo >1 SUMA las horas).
    La etiqueta de la hora es la hora en que EMPIEZA la medicion y el intervalo n suma las etiquetas
    t-n+1 ... t. La columna Confianza es el % de la hora con datos.

Se piden pocas veces (4 a 6 peticiones cada 30 min, con pausa entre ellas) y se publica solo un
resumen de las estaciones que sirven en data/vismet.json, con el mismo formato que latest.json.
Es el reemplazo de los pluviometros de la DGA mientras DGASAT pida un reCAPTCHA.

Uso:
    python collector/vismet_collect.py [carpeta_data]
"""
import csv
import datetime as dt
import io
import json
import os
import sys
import time
import urllib.request
from zoneinfo import ZoneInfo

URL = "https://vismet.cr2.cl/api/measure/by-measure-type/{kind}/by-timestamp/{ts}/by-interval/{hours}/sum/csv"
# Se identifica para que CR2 pueda ubicarnos si el trafico les molesta.
USER_AGENT = "AndesWeather-collector/1.0 (uso familiar sin fines de lucro; https://github.com/blackcrow-66/andes-dga-datos)"
TZ = ZoneInfo("America/Santiago")
TIMEOUT_S = 60
RETRIES = 3
PAUSE_S = 3
OUT_FILE = "vismet.json"
# Una hora con menos de este % de cobertura no se usa como "ultima medicion".
MIN_CONFIDENCE = 30

# id, codigo DGA (con digito verificador), nombre, altitud, cordillera (se muestra en la tarjeta de altura)
RAIN_STATIONS = [
    ("vismet_ramon_1_lluvia", "05730061-2", "Quebrada de Ramón 1", 1110, False),
    ("vismet_ramon_emos_lluvia", "05730008-6", "Quebrada de Ramón en recinto EMOS", 846, False),
    ("vismet_calan_lluvia", "05730012-4", "Cerro Calán", 848, False),
    ("vismet_farellones_lluvia", "05720005-7", "Farellones", 2452, True),
    ("vismet_la_parva_lluvia", "05721019-2", "La Parva", 2703, True),
    ("vismet_termas_del_plomo_lluvia", "05703014-3", "Termas del Plomo", 3000, True),
]
TEMP_STATIONS = [
    ("vismet_farellones_temp", "05720005-7", "Farellones", 2452),
    ("vismet_la_parva_temp", "05721019-2", "La Parva", 2703),
    ("vismet_termas_del_plomo_temp", "05703014-3", "Termas del Plomo", 3000),
]


def iso(t: dt.datetime) -> str:
    return t.astimezone(TZ).isoformat(timespec="minutes")


def fetch(kind: int, hour: dt.datetime, hours: int):
    """{codigo: (valor | None, confianza)} de un CSV de VisMet, o None si no se pudo leer."""
    url = URL.format(kind=kind, ts=int(hour.timestamp()), hours=hours)
    last_error = None
    for attempt in range(RETRIES):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
                text = response.read().decode("utf-8", "replace")
            rows = {}
            for row in csv.DictReader(io.StringIO(text)):
                value = row.get("Valor", "").strip()
                try:
                    confidence = int(float(row.get("Confianza") or 0))
                except ValueError:
                    confidence = 0
                try:
                    rows[row["Código"]] = (float(value) if value else None, confidence)
                except ValueError:
                    rows[row["Código"]] = (None, confidence)
            if not rows:
                raise ValueError("CSV sin estaciones")
            return rows
        except Exception as error:  # noqa: BLE001 - se reintenta y se informa
            last_error = error
            time.sleep(PAUSE_S * (attempt + 1))
    print(f"  VisMet tipo {kind} hora {hour:%d %H}Z intervalo {hours}: {last_error}", file=sys.stderr)
    return None


def pick(now: dt.datetime, current, previous, code):
    """Hora a usar para una estacion: (valor, ultima_medicion) o None.

    La hora en curso trae datos parciales pero es la mas fresca; si no hay, la anterior ya cerrada.
    """
    hour = now.replace(minute=0, second=0, microsecond=0)
    for label, rows in ((hour, current), (hour - dt.timedelta(hours=1), previous)):
        value, confidence = (rows or {}).get(code, (None, 0))
        if value is not None and confidence >= MIN_CONFIDENCE:
            return value, min(now, label + dt.timedelta(hours=1)), label == hour
    return None


def build(now: dt.datetime, previous_entries: dict) -> tuple:
    hour = now.replace(minute=0, second=0, microsecond=0)
    prev_hour = hour - dt.timedelta(hours=1)
    requests_ok = 0
    rain_now = fetch(1, hour, 1)
    time.sleep(PAUSE_S)
    rain_prev = fetch(1, prev_hour, 1)
    time.sleep(PAUSE_S)
    rain_24h = fetch(1, hour, 24)
    time.sleep(PAUSE_S)
    temp_now = fetch(2, hour, 1)
    temp_prev = None
    requests_ok = sum(1 for r in (rain_now, rain_prev, rain_24h, temp_now) if r is not None)
    # La hora previa de temperatura solo si a alguna estacion le falta la actual.
    if temp_now is not None and any(pick(now, temp_now, None, code) is None for _, code, _, _ in TEMP_STATIONS):
        time.sleep(PAUSE_S)
        temp_prev = fetch(2, prev_hour, 1)
        requests_ok += temp_prev is not None

    entries = []

    def keep_or_empty(entry: dict):
        old = previous_entries.get(entry["id"])
        if old and old.get("ultima_medicion"):
            entries.append(old)  # la app descarta sola lo que quedo viejo
        else:
            entries.append({**entry, "sin_datos": True})

    for sid, code, name, altitude, mountain in RAIN_STATIONS:
        entry = {"id": sid, "codigo": code, "nombre": name, "altitud_m": altitude, "tipo": "rain"}
        if mountain:
            entry["cordillera"] = True
        chosen = pick(now, rain_now, rain_prev, code)
        if chosen is None:
            keep_or_empty(entry)
            continue
        value, last, partial = chosen
        # Con la hora en curso a medias, la lluvia "de la ultima hora" es lo mayor entre ella y la hora cerrada.
        previous_value = (rain_prev or {}).get(code, (None, 0))[0]
        hour_mm = max(value, previous_value or 0.0) if partial else value
        entry["ultima_medicion"] = iso(last)
        entry["lluvia_ultima_hora_mm"] = round(hour_mm, 1)
        day = (rain_24h or {}).get(code, (None, 0))[0]
        if day is not None:
            entry["lluvia_24h_mm"] = round(day, 1)
        entries.append(entry)

    for sid, code, name, altitude in TEMP_STATIONS:
        entry = {"id": sid, "codigo": code, "nombre": name, "altitud_m": altitude, "tipo": "temp", "unidad": "°C"}
        chosen = pick(now, temp_now, temp_prev, code)
        if chosen is None:
            keep_or_empty(entry)
            continue
        value, last, _ = chosen
        entry["ultima_medicion"] = iso(last)
        entry["valor"] = round(value, 1)
        entries.append(entry)

    return entries, requests_ok


def main() -> int:
    folder = sys.argv[1] if len(sys.argv) > 1 else "data"
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, OUT_FILE)
    previous = {}
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                previous = {e["id"]: e for e in json.load(f).get("estaciones", [])}
        except (OSError, ValueError, KeyError):
            previous = {}

    now = dt.datetime.now(dt.timezone.utc)
    entries, ok = build(now, previous)
    if ok == 0:
        print("VisMet no respondio: no se publica nada nuevo.", file=sys.stderr)
        return 1
    live = [e for e in entries if e.get("ultima_medicion")]
    print(f"{ok} peticiones; {len(live)}/{len(entries)} series con datos")
    for e in entries:
        value = e.get("valor", e.get("lluvia_ultima_hora_mm"))
        print(f"  {e['id']}: {value} · {e.get('ultima_medicion', 'sin datos')}")

    # Solo se reescribe si cambiaron las estaciones, para no llenar el historial de commits vacios.
    if [e for e in previous.values()] == entries and previous:
        print("Sin cambios")
        return 0
    doc = {
        "generado": iso(now),
        "fuente": "CR2 VisMet (vismet.cr2.cl), datos de la DGA",
        "estaciones": entries,
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
        f.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
