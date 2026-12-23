# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///

import base64
import ctypes
from ctypes import wintypes
import gc
import json
import math
import os
import re
import struct
import sys
import threading
import time
import urllib.error
import urllib.request
import zlib

# --- Ajuste de DPI en Windows para que captura y clic coincidan al píxel ---
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
ole32 = ctypes.windll.ole32
kernel32 = ctypes.windll.kernel32
gdiplus = ctypes.windll.gdiplus

# --- Llaves cargadas únicamente desde la memoria temporal de la sesión ---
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

# Orden ultra rápido (~1s - 1.5s) con razonamiento experto y precisión en código/imágenes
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

EN_PAUSA_HASTA: dict[str, float] = {}
ocupado_lock = threading.Lock()
ocupado = False


# ============================================================================
# CAPTURA NATIVA EN RAM (100% Win32 + GDI+ firmados por Microsoft, 0 DLLs extra)
# ============================================================================
class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", wintypes.DWORD),
    ]


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class GdiplusStartupInput(ctypes.Structure):
    _fields_ = [
        ("GdiplusVersion", ctypes.c_uint32),
        ("DebugEventCallback", ctypes.c_void_p),
        ("SuppressBackgroundThread", wintypes.BOOL),
        ("SuppressExternalCodecs", wintypes.BOOL),
    ]


class EncoderParameter(ctypes.Structure):
    _fields_ = [
        ("Guid", GUID),
        ("NumberOfValues", wintypes.ULONG),
        ("Type", wintypes.ULONG),
        ("Value", ctypes.c_void_p),
    ]


class EncoderParameters(ctypes.Structure):
    _fields_ = [
        ("Count", wintypes.UINT),
        ("Parameter", EncoderParameter * 1),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


# CLSID oficial del encoder JPEG de GDI+ {557CF401-1A04-11D3-9A73-0000F81EF32E}
CLSID_JPEG = GUID(
    0x557CF401, 0x1A04, 0x11D3, (ctypes.c_ubyte * 8)(0x9A, 0x73, 0x00, 0x00, 0xF8, 0x1E, 0xF3, 0x2E)
)
# GUID oficial de calidad JPEG de GDI+ {1D5BE4B5-FA4A-452D-9CDD-5DB35105E7EB}
GUID_QUALITY = GUID(
    0x1D5BE4B5, 0xFA4A, 0x452D, (ctypes.c_ubyte * 8)(0x9C, 0xDD, 0x5D, 0xB3, 0x51, 0x05, 0xE7, 0xEB)
)

# Configurar tipos de punteros de 64 bits para Win32/GDI+
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.SetStretchBltMode.argtypes = [wintypes.HDC, ctypes.c_int]
gdi32.StretchBlt.argtypes = [
    wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.DWORD,
]
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.MonitorFromPoint.argtypes = [POINT, wintypes.DWORD]
user32.MonitorFromPoint.restype = wintypes.HMONITOR
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
user32.GetMonitorInfoW.restype = wintypes.BOOL

ole32.CreateStreamOnHGlobal.argtypes = [wintypes.HGLOBAL, wintypes.BOOL, ctypes.POINTER(ctypes.c_void_p)]
ole32.CreateStreamOnHGlobal.restype = ctypes.c_long
ole32.GetHGlobalFromStream.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.HGLOBAL)]
ole32.GetHGlobalFromStream.restype = ctypes.c_long
kernel32.GlobalSize.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalSize.restype = ctypes.c_size_t
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]

gdiplus.GdiplusStartup.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(GdiplusStartupInput), ctypes.c_void_p]
gdiplus.GdipCreateBitmapFromHBITMAP.argtypes = [wintypes.HBITMAP, wintypes.HPALETTE, ctypes.POINTER(ctypes.c_void_p)]
gdiplus.GdipSaveImageToStream.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(GUID), ctypes.POINTER(EncoderParameters)]
gdiplus.GdipDisposeImage.argtypes = [ctypes.c_void_p]

_gdip_token = ctypes.c_void_p()
gdiplus.GdiplusStartup(ctypes.byref(_gdip_token), ctypes.byref(GdiplusStartupInput(1, None, False, False)), None)


def obtener_monitor_actual() -> dict:
    pt = POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    hmon = user32.MonitorFromPoint(pt, 2)  # MONITOR_DEFAULTTONEAREST
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    if hmon and user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
        r = mi.rcMonitor
        return {
            "left": r.left,
            "top": r.top,
            "width": r.right - r.left,
            "height": r.bottom - r.top,
        }
    return {
        "left": 0,
        "top": 0,
        "width": user32.GetSystemMetrics(0),
        "height": user32.GetSystemMetrics(1),
    }


def _com_release(ptr: ctypes.c_void_p) -> None:
    if not ptr:
        return
    try:
        vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        release_fn = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])
        release_fn(ptr)
    except Exception:
        pass


def capturar_jpeg_en_ram(mon: dict, max_ancho: int = 960, quality: int = 70) -> bytes | None:
    w, h = mon["width"], mon["height"]
    if w <= 0 or h <= 0:
        return None

    if w > max_ancho:
        dst_w = max_ancho
        dst_h = max(1, int(h * max_ancho / w))
    else:
        dst_w, dst_h = w, h

    hdc_scr = user32.GetDC(None)
    hdc_mem = gdi32.CreateCompatibleDC(hdc_scr)
    hbmp = gdi32.CreateCompatibleBitmap(hdc_scr, dst_w, dst_h)
    old_obj = gdi32.SelectObject(hdc_mem, hbmp)

    jpeg_bytes = None
    gdip_bmp = ctypes.c_void_p()
    istream = ctypes.c_void_p()

    try:
        # HALFTONE (4) da escalado nítido de texto pequeño directamente en GDI
        gdi32.SetStretchBltMode(hdc_mem, 4)
        gdi32.StretchBlt(
            hdc_mem, 0, 0, dst_w, dst_h,
            hdc_scr, mon["left"], mon["top"], w, h,
            0x00CC0020,  # SRCCOPY
        )
        gdi32.SelectObject(hdc_mem, old_obj)
        old_obj = None

        if gdiplus.GdipCreateBitmapFromHBITMAP(hbmp, None, ctypes.byref(gdip_bmp)) == 0:
            if ole32.CreateStreamOnHGlobal(None, True, ctypes.byref(istream)) == 0:
                q_val = wintypes.ULONG(quality)
                params = EncoderParameters()
                params.Count = 1
                params.Parameter[0].Guid = GUID_QUALITY
                params.Parameter[0].NumberOfValues = 1
                params.Parameter[0].Type = 4  # EncoderParameterValueTypeLong
                params.Parameter[0].Value = ctypes.cast(ctypes.byref(q_val), ctypes.c_void_p)

                if gdiplus.GdipSaveImageToStream(gdip_bmp, istream, ctypes.byref(CLSID_JPEG), ctypes.byref(params)) == 0:
                    hglobal = wintypes.HGLOBAL()
                    if ole32.GetHGlobalFromStream(istream, ctypes.byref(hglobal)) == 0:
                        size = kernel32.GlobalSize(hglobal)
                        ptr = kernel32.GlobalLock(hglobal)
                        if ptr and size > 0:
                            try:
                                jpeg_bytes = ctypes.string_at(ptr, size)
                            finally:
                                kernel32.GlobalUnlock(hglobal)
    finally:
        if gdip_bmp:
            gdiplus.GdipDisposeImage(gdip_bmp)
        if istream:
            _com_release(istream)
        if old_obj:
            gdi32.SelectObject(hdc_mem, old_obj)
        if hbmp:
            gdi32.DeleteObject(hbmp)
        if hdc_mem:
            gdi32.DeleteDC(hdc_mem)
        if hdc_scr:
            user32.ReleaseDC(None, hdc_scr)

    return jpeg_bytes


# ============================================================================
# UTILIDADES DE VALIDACIÓN Y EXTRACCIÓN DE COORDENADAS
# ============================================================================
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


# ============================================================================
# CLIENTE HTTP PURO (urllib.request — cero dependencias externas)
# ============================================================================
def _http_post_json(url: str, payload: dict, headers: dict, timeout: int = 10) -> dict:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as e:
        detalle = ""
        try:
            detalle = e.read().decode("utf-8", errors="replace")[:200]
        except Exception:
            pass
        raise RuntimeError(f"HTTP {e.code}: {detalle}") from e


def consultar_google_rest(
    api_key: str,
    modelo: str,
    img_b64: str,
    usar_schema: bool,
    thinking_budget: int | None,
    timeout: int = 12,
) -> list[dict] | None:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent?key={api_key}"
    gen_cfg: dict = {"temperature": 0.0}
    if usar_schema:
        gen_cfg["responseMimeType"] = "application/json"
        gen_cfg["responseSchema"] = SCHEMA_GEMINI
    if thinking_budget is not None:
        gen_cfg["thinkingConfig"] = {"thinkingBudget": thinking_budget}

    payload = {
        "contents": [
            {
                "parts": [
                    {"inline_data": {"mime_type": "image/jpeg", "data": img_b64}},
                    {"text": PROMPT_EXPERTO},
                ]
            }
        ],
        "generationConfig": gen_cfg,
    }
    data = _http_post_json(url, payload, {"Content-Type": "application/json"}, timeout=timeout)
    cands = data.get("candidates") or []
    if not cands:
        return None
    parts = (cands[0].get("content") or {}).get("parts") or []
    texto = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
    return extraer_cajas(texto)


def consultar_openai_compatible(
    url: str,
    api_key: str | None,
    modelo: str,
    img_b64: str,
    extra_headers: dict | None = None,
    extra_payload: dict | None = None,
    timeout: int = 9,
) -> list[dict] | None:
    headers = {"Content-Type": "application/json", "User-Agent": "ExamenV/1.0"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if extra_headers:
        headers.update(extra_headers)

    payload: dict = {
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

    data = _http_post_json(url, payload, headers, timeout=timeout)
    content = data["choices"][0]["message"]["content"]
    return extraer_cajas(content)


def consultar_ia(jpeg_bytes: bytes, mon: dict | None = None) -> list[dict] | None:
    img_b64 = base64.b64encode(jpeg_bytes).decode("utf-8")

    # 1. Google AI Studio (Gemini 3.1 Flash-Lite, Gemini 3 Flash, Gemma 4)
    for idx_c, g_key in enumerate(GOOGLE_KEYS):
        for modelo, usar_schema, thinking_budget in MODELOS_GOOGLE:
            clave_pausa = f"g:{idx_c}:{modelo}"
            if esta_en_pausa(clave_pausa):
                continue
            try:
                cajas = consultar_google_rest(
                    g_key, modelo, img_b64, usar_schema, thinking_budget, timeout=12
                )
                if cajas:
                    return cajas
            except Exception as e:
                pausar_si_cuota(clave_pausa, e)
                continue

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
                        timeout=9,
                    )
                    if cajas:
                        return cajas
                except Exception as e:
                    pausar_si_cuota(clave_pausa, e)
                    continue

    # 3. Groq gratuito (si se provee GROQ_API_KEY)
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
                    timeout=9,
                )
                if cajas:
                    return cajas
            except Exception as e:
                pausar_si_cuota(clave_pausa, e)
                continue

    # 4. Pollinations AI (respaldo gratuito sin clave)
    small_b64 = img_b64
    if mon is not None and len(small_b64) >= 14000:
        small_bytes = capturar_jpeg_en_ram(mon, max_ancho=640, quality=48)
        if small_bytes:
            small_b64 = base64.b64encode(small_bytes).decode("utf-8")
    if len(small_b64) < 14000:
        for modelo in MODELOS_POLLINATIONS_GRATIS:
            try:
                cajas = consultar_openai_compatible(
                    "https://text.pollinations.ai/openai",
                    None,
                    modelo,
                    small_b64,
                    timeout=9,
                )
                if cajas:
                    return cajas
            except Exception:
                continue

    return None


# ============================================================================
# MOVIMIENTO NATURAL DEL MOUSE + CLIC NATIVO (user32.dll)
# ============================================================================
def mover_y_clic_natural(x: int, y: int) -> None:
    pt = POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    ax, ay = pt.x, pt.y
    dist = math.hypot(x - ax, y - ay)
    duracion = max(0.12, min(0.24, dist / 3500.0))
    pasos = max(10, int(duracion * 90))
    pausa = duracion / pasos

    for i in range(1, pasos + 1):
        t = i / pasos
        # easeOutQuad: arranca rápido y frena suavemente sobre la opción
        ease = 1.0 - (1.0 - t) * (1.0 - t)
        nx = int(round(ax + (x - ax) * ease))
        ny = int(round(ay + (y - ay) * ease))
        user32.SetCursorPos(nx, ny)
        time.sleep(pausa)

    user32.SetCursorPos(x, y)
    user32.mouse_event(0x0002, 0, 0, 0, 0)  # MOUSEEVENTF_LEFTDOWN
    time.sleep(0.02)
    user32.mouse_event(0x0004, 0, 0, 0, 0)  # MOUSEEVENTF_LEFTUP


def _ejecutar_resolucion() -> None:
    global ocupado
    jpeg_bytes = None
    try:
        mon = obtener_monitor_actual()
        jpeg_bytes = capturar_jpeg_en_ram(mon, max_ancho=960, quality=70)
        if not jpeg_bytes:
            return

        cajas = consultar_ia(jpeg_bytes, mon=mon)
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
        jpeg_bytes = None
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


# ============================================================================
# ATAJOS GLOBALES NATIVOS DE WINDOWS (RegisterHotKey — 0% CPU, 0 librerías)
# ============================================================================
WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_NOREPEAT = 0x4000
VK_F8 = 0x77
VK_Q = 0x51
VK_T = 0x54
VK_X = 0x58

ID_F8 = 1
ID_ALT_Q = 2
ID_ALT_T = 3
ID_ALT_X = 4


def main() -> None:
    if "--preparar" in sys.argv:
        sys.exit(0)

    user32.RegisterHotKey(None, ID_F8, MOD_NOREPEAT, VK_F8)
    user32.RegisterHotKey(None, ID_ALT_Q, MOD_ALT | MOD_NOREPEAT, VK_Q)
    user32.RegisterHotKey(None, ID_ALT_T, MOD_ALT | MOD_NOREPEAT, VK_T)
    user32.RegisterHotKey(None, ID_ALT_X, MOD_ALT | MOD_NOREPEAT, VK_X)

    msg = wintypes.MSG()
    try:
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            if msg.message == WM_HOTKEY:
                if msg.wParam == ID_ALT_X:
                    break
                if msg.wParam in (ID_F8, ID_ALT_Q, ID_ALT_T):
                    resolver()
    finally:
        for hid in (ID_F8, ID_ALT_Q, ID_ALT_T, ID_ALT_X):
            user32.UnregisterHotKey(None, hid)
    sys.exit(0)


if __name__ == "__main__":
    main()
