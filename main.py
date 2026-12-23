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
import os
import re
import sys
import threading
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

# Llaves cargadas únicamente desde la memoria temporal de la sesión
GOOGLE_KEYS = [
    k.strip()
    for k in os.environ.get("GEMINI_API_KEY", "").split(",")
    if k.strip()
]
OPENROUTER_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()
GROQ_KEY = os.environ.get("GROQ_API_KEY", "").strip()

# Cascada de modelos gratuitos y verificados (respaldo automático anti-tráfico)
MODELOS_GOOGLE = [
    "gemini-flash-latest",
    "gemini-3-flash-preview",
    "gemini-3.1-flash-lite-preview",
    "gemma-4-31b-it",
    "gemma-4-26b-a4b-it",
    "gemini-flash-lite-latest",
]

MODELOS_OPENROUTER_GRATIS = [
    "google/gemma-4-31b-it:free",
    "google/gemma-4-26b-a4b-it:free",
    "nvidia/nemotron-3.5-super-vl:free",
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
    "Eres un experto multidisciplinario de élite (matemáticas, ciencias, programación, lógica, "
    "derecho, idiomas, medicina, ingeniería y humanidades). Analiza con máxima precisión toda "
    "la pantalla: lee el enunciado completo, gráficos, fórmulas, código y TODAS las alternativas "
    "disponibles. Razona con rigor para determinar la ÚNICA respuesta correcta.\n"
    "Luego ubica las coordenadas exactas (escala normalizada de 0 a 1000 en X e Y, donde 0,0 es "
    "la esquina superior izquierda y 1000,1000 la inferior derecha) de la alternativa correcta "
    "(preferiblemente sobre el botón de radio, casilla o texto clickeable de esa opción).\n"
    "Responde ÚNICAMENTE con un JSON válido con este formato exacto:\n"
    '{"xmin": 0, "ymin": 0, "xmax": 0, "ymax": 0}'
)

SCHEMA_GEMINI = {
    "type": "OBJECT",
    "properties": {
        "xmin": {"type": "INTEGER"},
        "ymin": {"type": "INTEGER"},
        "xmax": {"type": "INTEGER"},
        "ymax": {"type": "INTEGER"},
    },
    "required": ["xmin", "ymin", "xmax", "ymax"],
}

ocupado_lock = threading.Lock()
ocupado = False


def validar_coords(data: dict) -> dict | None:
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


def extraer_json(texto: str) -> dict | None:
    if not texto:
        return None

    limpio = texto.strip()
    limpio = re.sub(r"^```(?:json)?\s*", "", limpio, flags=re.IGNORECASE)
    limpio = re.sub(r"\s*```$", "", limpio)

    try:
        parsed = json.loads(limpio)
        if isinstance(parsed, dict):
            res = validar_coords(parsed)
            if res:
                return res
    except Exception:
        pass

    decoder = json.JSONDecoder()
    for match in re.finditer(r"\{", limpio):
        try:
            obj, _ = decoder.raw_decode(limpio[match.start():])
            if isinstance(obj, dict):
                res = validar_coords(obj)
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
        return validar_coords(claves)

    return None


def preparar_imagen(img: Image.Image, max_ancho: int = 1280) -> Image.Image:
    if img.width > max_ancho:
        ratio = max_ancho / img.width
        nuevo_alto = max(1, int(img.height * ratio))
        return img.resize((max_ancho, nuevo_alto), Image.Resampling.LANCZOS)
    return img


def img_a_base64(img: Image.Image, quality: int = 82) -> str:
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=True)
    return base64.b64encode(buf.getvalue()).decode("utf-8")


def consultar_openai_compatible(
    url: str,
    api_key: str | None,
    modelo: str,
    img_b64: str,
    extra_headers: dict | None = None,
    timeout: int = 25,
) -> dict | None:
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if extra_headers:
        headers.update(extra_headers)

    payload = {
        "model": modelo,
        "temperature": 0.1,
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
    r = requests.post(url, headers=headers, json=payload, timeout=timeout)
    r.raise_for_status()
    content = r.json()["choices"][0]["message"]["content"]
    return extraer_json(content)


def consultar_ia(img: Image.Image) -> dict | None:
    img_opt = preparar_imagen(img, max_ancho=1280)

    # 1. Google AI Studio (Gemini Flash + Gemma 4)
    for key in GOOGLE_KEYS:
        try:
            client = genai.Client(
                api_key=key,
                http_options=types.HttpOptions(api_version="v1beta"),
            )
        except Exception:
            continue

        for modelo in MODELOS_GOOGLE:
            try:
                if modelo.startswith("gemini"):
                    config = types.GenerateContentConfig(
                        temperature=0.1,
                        response_mime_type="application/json",
                        response_schema=SCHEMA_GEMINI,
                    )
                else:
                    config = types.GenerateContentConfig(temperature=0.1)

                res = client.models.generate_content(
                    model=modelo,
                    contents=[img_opt, PROMPT_EXPERTO],
                    config=config,
                )
                data = extraer_json(res.text)
                if data:
                    return data
            except Exception:
                continue

    img_b64 = img_a_base64(img_opt, quality=82)

    # 2. OpenRouter gratuito (Gemma 4, Nemotron VL, Particle, Free Router)
    if OPENROUTER_KEY:
        or_headers = {
            "HTTP-Referer": "https://localhost",
            "X-Title": "ExamenV",
        }
        for modelo in MODELOS_OPENROUTER_GRATIS:
            try:
                data = consultar_openai_compatible(
                    "https://openrouter.ai/api/v1/chat/completions",
                    OPENROUTER_KEY,
                    modelo,
                    img_b64,
                    extra_headers=or_headers,
                    timeout=25,
                )
                if data:
                    return data
            except Exception:
                continue

    # 3. Groq gratuito (si se provee GROQ_API_KEY)
    if GROQ_KEY:
        for modelo in MODELOS_GROQ_GRATIS:
            try:
                data = consultar_openai_compatible(
                    "https://api.groq.com/openai/v1/chat/completions",
                    GROQ_KEY,
                    modelo,
                    img_b64,
                    timeout=20,
                )
                if data:
                    return data
            except Exception:
                continue

    # 4. Pollinations AI (respaldo gratuito sin clave)
    img_compacta = preparar_imagen(img, max_ancho=640)
    img_b64_small = img_a_base64(img_compacta, quality=50)
    if len(img_b64_small) < 14000:
        for modelo in MODELOS_POLLINATIONS_GRATIS:
            try:
                data = consultar_openai_compatible(
                    "https://text.pollinations.ai/openai",
                    None,
                    modelo,
                    img_b64_small,
                    timeout=20,
                )
                if data:
                    return data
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


def _ejecutar_resolucion() -> None:
    global ocupado
    img = None
    raw = None
    try:
        with mss.mss() as sct:
            mon = obtener_monitor_actual(sct)
            raw = sct.grab(mon)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

        data = consultar_ia(img)
        if data:
            x = int(mon["left"] + ((data["xmin"] + data["xmax"]) / 2.0) / 1000.0 * mon["width"])
            y = int(mon["top"] + ((data["ymin"] + data["ymax"]) / 2.0) / 1000.0 * mon["height"])
            pyautogui.click(x, y)
    except Exception:
        pass
    finally:
        # Liberar imagen de la RAM y quitar el seguro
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
    keyboard.add_hotkey("alt+q", resolver)
    keyboard.add_hotkey("alt+t", resolver)
    keyboard.wait("alt+x")
    sys.exit(0)


if __name__ == "__main__":
    main()
