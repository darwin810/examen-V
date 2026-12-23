# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "google-genai",
#   "mss",
#   "pyautogui",
#   "keyboard",
#   "pillow",
#   "requests",
# ]
# ///

import base64
import ctypes
import gc
import io
import json
import math
import os
import re
import sys
import threading
import time
import keyboard
import mss
import pyautogui
import requests
from PIL import Image
from google import genai
from google.genai import types

# Ajuste de DPI en Windows para que la captura y el clic coincidan al píxel
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

pyautogui.FAILSAFE = False
pyautogui.PAUSE = 0

# Llaves cargadas únicamente desde la memoria temporal de la sesión (soporta varias separadas por coma)
GOOGLE_KEYS = [
    k.strip()
    for k in os.environ.get("GEMINI_API_KEY", "").split(",")
    if k.strip()
]
OPENROUTER_KEYS = [
    k.strip()
    for k in os.environ.get("OPENROUTER_API_KEY", "").split(",")
    if k.strip()
]
GROQ_KEYS = [
    k.strip()
    for k in os.environ.get("GROQ_API_KEY", "").split(",")
    if k.strip()
]

# Orden ultra rápido (~0.9s - 1.5s) con razonamiento ligero y precisión en programación/imágenes
# Tupla: (nombre_modelo, usar_json_schema, thinking_budget_o_None)
MODELOS_GOOGLE = [
    ("gemini-3.1-flash-lite-preview", True, 128),
    ("gemini-flash-lite-latest", True, None),
    ("gemini-3-flash-preview", True, 128),
    ("gemma-4-26b-a4b-it", False, None),
    ("gemma-4-31b-it", False, None),
    ("gemini-flash-latest", True, 128),
]

MODELOS_OPENROUTER_GRATIS = [
    "nvidia/nemotron-3.5-super-vl:free",
    "google/gemma-4-26b-a4b-it:free",
    "google/gemma-4-31b-it:free",
    "baidu/ernie-5.5-flash-preview:free",
    "nvidia/nemotron-3.5-lightning:free",
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
    "particle-ai/particle-1:free",
    "openrouter/free",
]

MODELOS_GROQ_GRATIS = [
    "meta-llama/llama-4-scout-17b-16e-instruct",
    "meta-llama/llama-4-maverick-17b-128e-instruct",
]

MODELOS_POLLINATIONS_GRATIS = [
    "openai",
    "gemini",
]

PROMPT_EXPERTO = (
    "Experto en programación, matemáticas, imágenes y lógica. "
    "Lee toda la pregunta, código y alternativas en pantalla. "
    "Devuelve 1 caja si es opción única, o TODAS las cajas correctas si es selección múltiple. "
    "Coordenadas 0-1000 sobre el botón/casilla/texto clickeable de cada opción correcta. "
    'SOLO JSON: {"cajas":[{"xmin":0,"ymin":0,"xmax":0,"ymax":0}]}'
)

SCHEMA_GEMINI = {
    "type": "OBJECT",
    "properties": {
        "cajas": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "xmin": {"type": "INTEGER"},
                    "ymin": {"type": "INTEGER"},
                    "xmax": {"type": "INTEGER"},
                    "ymax": {"type": "INTEGER"},
                },
                "required": ["xmin", "ymin", "xmax", "ymax"],
            },
        }
    },
    "required": ["cajas"],
}

# Clientes persistentes (Keep-Alive), sin reintentos lentos (attempts=1) para saltar en 0.2s si hay 429
CLIENTES_GOOGLE = []
for _k in GOOGLE_KEYS:
    try:
        try:
            _http_opts = types.HttpOptions(
                api_version="v1beta",
                timeout=12000,
                retry_options=types.HttpRetryOptions(attempts=1),
            )
        except Exception:
            _http_opts = types.HttpOptions(api_version="v1beta", timeout=12000)
        CLIENTES_GOOGLE.append(genai.Client(api_key=_k, http_options=_http_opts))
    except Exception:
        pass

SESION_HTTP = requests.Session()

# Memoria temporal en RAM de modelos en pausa (evita reintentar modelos con cuota 429 agotada)
EN_PAUSA_HASTA: dict[str, float] = {}

ocupado_lock = threading.Lock()
ocupado = False


def esta_en_pausa(clave: str) -> bool:
    return time.monotonic() < EN_PAUSA_HASTA.get(clave, 0.0)


def pausar_si_cuota(clave: str, err: Exception) -> None:
    msg = str(err)
    if "429" in msg or "RESOURCE_EXHAUSTED" in msg or "401" in msg or "UNAUTHENTICATED" in msg:
        EN_PAUSA_HASTA[clave] = time.monotonic() + 300.0
    elif "503" in msg or "UNAVAILABLE" in msg:
        EN_PAUSA_HASTA[clave] = time.monotonic() + 45.0


def validar_caja(data: dict) -> dict | None:
    if not isinstance(data, dict):
        return None
    try:
        xmin = float(data["xmin"])
        ymin = float(data["ymin"])
        xmax = float(data["xmax"])
        ymax = float(data["ymax"])
    except (KeyError, TypeError, ValueError):
        return None

    if xmax < xmin:
        xmin, xmax = xmax, xmin
    if ymax < ymin:
        ymin, ymax = ymax, ymin

    xmin = max(0.0, min(1000.0, xmin))
    ymin = max(0.0, min(1000.0, ymin))
    xmax = max(0.0, min(1000.0, xmax))
    ymax = max(0.0, min(1000.0, ymax))

    if xmax - xmin < 1 or ymax - ymin < 1:
        return None

    return {"xmin": xmin, "ymin": ymin, "xmax": xmax, "ymax": ymax}


def extraer_cajas_desde_obj(obj) -> list[dict] | None:
    if isinstance(obj, dict):
        if "cajas" in obj and isinstance(obj["cajas"], list):
            validas = [c for item in obj["cajas"] if (c := validar_caja(item))]
            if validas:
                return validas
        unica = validar_caja(obj)
        if unica:
            return [unica]
    elif isinstance(obj, list):
        validas = [c for item in obj if (c := validar_caja(item))]
        if validas:
            return validas
    return None


def extraer_cajas(texto: str) -> list[dict] | None:
    if not texto:
        return None

    limpio = texto.strip()
    limpio = re.sub(r"^```(?:json)?\s*", "", limpio, flags=re.IGNORECASE)
    limpio = re.sub(r"\s*```$", "", limpio)

    try:
        parsed = json.loads(limpio)
        res = extraer_cajas_desde_obj(parsed)
        if res:
            return res
    except Exception:
        pass

    decoder = json.JSONDecoder()
    for match in re.finditer(r"[\{\[]", limpio):
        try:
            obj, _ = decoder.raw_decode(limpio[match.start():])
            res = extraer_cajas_desde_obj(obj)
            if res:
                return res
        except Exception:
            continue

    claves = {}
    for k in ("xmin", "ymin", "xmax", "ymax"):
        m = re.search(rf'"{k}"\s*:\s*([0-9]+(?:\.[0-9]+)?)', limpio)
        if m:
            claves[k] = float(m.group(1))
    if len(claves) == 4:
        unica = validar_caja(claves)
        if unica:
            return [unica]

    return None


def comprimir_jpeg(img: Image.Image, max_ancho: int = 960, quality: int = 68) -> bytes:
    if img.width > max_ancho:
        ratio = max_ancho / img.width
        nuevo_alto = max(1, int(img.height * ratio))
        img = img.resize((max_ancho, nuevo_alto), Image.Resampling.BILINEAR)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


def consultar_openai_compatible(
    url: str,
    api_key: str | None,
    modelo: str,
    img_b64: str,
    extra_headers: dict | None = None,
    extra_payload: dict | None = None,
    timeout: int = 8,
) -> list[dict] | None:
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if extra_headers:
        headers.update(extra_headers)

    payload = {
        "model": modelo,
        "temperature": 0.0,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": PROMPT_EXPERTO},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"},
                    },
                ],
            }
        ],
    }
    if extra_payload:
        payload.update(extra_payload)
    r = SESION_HTTP.post(url, headers=headers, json=payload, timeout=timeout)
    r.raise_for_status()
    content = r.json()["choices"][0]["message"]["content"]
    return extraer_cajas(content)


def consultar_ia(img: Image.Image) -> list[dict] | None:
    jpeg_bytes = comprimir_jpeg(img, max_ancho=960, quality=68)
    img_part = types.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg")

    # 1. Google AI Studio ultra rápido (~0.9s - 1.5s)
    for idx_c, client in enumerate(CLIENTES_GOOGLE):
        for modelo, usar_schema, thinking_budget in MODELOS_GOOGLE:
            clave_pausa = f"g:{idx_c}:{modelo}"
            if esta_en_pausa(clave_pausa):
                continue
            try:
                cfg_kwargs = {"temperature": 0.0}
                if usar_schema:
                    cfg_kwargs["response_mime_type"] = "application/json"
                    cfg_kwargs["response_schema"] = SCHEMA_GEMINI
                if thinking_budget is not None:
                    cfg_kwargs["thinking_config"] = types.ThinkingConfig(
                        thinking_budget=thinking_budget
                    )

                res = client.models.generate_content(
                    model=modelo,
                    contents=[img_part, PROMPT_EXPERTO],
                    config=types.GenerateContentConfig(**cfg_kwargs),
                )
                cajas = extraer_cajas(res.text)
                if cajas:
                    return cajas
            except Exception as e:
                pausar_si_cuota(clave_pausa, e)
                continue

    img_b64 = base64.b64encode(jpeg_bytes).decode("utf-8")

    # 2. OpenRouter gratuito (rotación automática entre todas las llaves disponibles)
    if OPENROUTER_KEYS:
        or_headers = {
            "HTTP-Referer": "https://localhost",
            "X-Title": "ExamenV",
        }
        for idx_k, or_key in enumerate(OPENROUTER_KEYS):
            for modelo in MODELOS_OPENROUTER_GRATIS:
                clave_pausa = f"or:{idx_k}:{modelo}"
                if esta_en_pausa(clave_pausa):
                    continue
                try:
                    extra_body = (
                        {"reasoning": {"enabled": True}}
                        if "nemotron-3.5-super-vl" in modelo
                        else None
                    )
                    cajas = consultar_openai_compatible(
                        "https://openrouter.ai/api/v1/chat/completions",
                        or_key,
                        modelo,
                        img_b64,
                        extra_headers=or_headers,
                        extra_payload=extra_body,
                        timeout=8,
                    )
                    if cajas:
                        return cajas
                except Exception as e:
                    pausar_si_cuota(clave_pausa, e)
                    continue

    # 3. Groq gratuito (si se provee GROQ_API_KEY; soporta varias llaves)
    for idx_g, groq_key in enumerate(GROQ_KEYS):
        for modelo in MODELOS_GROQ_GRATIS:
            clave_pausa = f"gq:{idx_g}:{modelo}"
            if esta_en_pausa(clave_pausa):
                continue
            try:
                cajas = consultar_openai_compatible(
                    "https://api.groq.com/openai/v1/chat/completions",
                    groq_key,
                    modelo,
                    img_b64,
                    timeout=8,
                )
                if cajas:
                    return cajas
            except Exception as e:
                pausar_si_cuota(clave_pausa, e)
                continue

    # 4. Pollinations AI (respaldo gratuito sin clave)
    small_bytes = comprimir_jpeg(img, max_ancho=640, quality=50)
    img_b64_small = base64.b64encode(small_bytes).decode("utf-8")
    if len(img_b64_small) < 14000:
        for modelo in MODELOS_POLLINATIONS_GRATIS:
            try:
                cajas = consultar_openai_compatible(
                    "https://text.pollinations.ai/openai",
                    None,
                    modelo,
                    img_b64_small,
                    timeout=8,
                )
                if cajas:
                    return cajas
            except Exception:
                continue

    return None


def obtener_monitor_actual(sct: mss.mss) -> dict:
    try:
        mx, my = pyautogui.position()
        for mon in sct.monitors[1:]:
            if (
                mon["left"] <= mx < mon["left"] + mon["width"]
                and mon["top"] <= my < mon["top"] + mon["height"]
            ):
                return mon
    except Exception:
        pass
    return sct.monitors[1]


def mover_y_clic_natural(x: int, y: int) -> None:
    try:
        ax, ay = pyautogui.position()
        dist = math.hypot(x - ax, y - ay)
        duracion = max(0.12, min(0.24, dist / 3500.0))
        pyautogui.moveTo(x, y, duration=duracion, tween=pyautogui.easeOutQuad)
        pyautogui.click()
    except Exception:
        pyautogui.click(x, y)


def _ejecutar_resolucion() -> None:
    global ocupado
    img = None
    raw = None
    try:
        with mss.mss() as sct:
            mon = obtener_monitor_actual(sct)
            raw = sct.grab(mon)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

        cajas = consultar_ia(img)
        if cajas:
            for idx, data in enumerate(cajas):
                x = int(mon["left"] + ((data["xmin"] + data["xmax"]) / 2.0) / 1000.0 * mon["width"])
                y = int(mon["top"] + ((data["ymin"] + data["ymax"]) / 2.0) / 1000.0 * mon["height"])
                mover_y_clic_natural(x, y)
                if idx + 1 < len(cajas):
                    time.sleep(0.10)
    except Exception:
        pass
    finally:
        img = None
        raw = None
        gc.collect()
        with ocupado_lock:
            ocupado = False


def resolver() -> None:
    global ocupado
    with ocupado_lock:
        if ocupado:
            return
        ocupado = True
    threading.Thread(target=_ejecutar_resolucion, daemon=True).start()


def main() -> None:
    if "--preparar" in sys.argv:
        sys.exit(0)
    keyboard.add_hotkey("f8", resolver)
    keyboard.add_hotkey("alt+q", resolver)
    keyboard.add_hotkey("alt+t", resolver)
    keyboard.wait("alt+x")
    sys.exit(0)


if __name__ == "__main__":
    main()
