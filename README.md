# examen-V

Asistente silencioso en segundo plano que captura la pantalla directamente en memoria RAM (sin guardar archivos ni mostrar ventanas), analiza la pregunta en ~2 segundos con una cascada de modelos de IA gratuitos y hace un clic exacto en la alternativa correcta.

## Fase 1: Arranque en 1 solo comando (PowerShell)

Pega este comando único en **PowerShell** reemplazando `TU_LLAVE_GOOGLE` y `TU_LLAVE_OPENROUTER` por tus claves. El comando instala `uv` si no existe, descarga `main.py` en una carpeta temporal, carga tus llaves solo en la memoria de esa sesión y lanza el programa completamente oculto (`-WindowStyle Hidden`). Luego puedes cerrar PowerShell sin problema:

```powershell
$env:GEMINI_API_KEY="TU_LLAVE_GOOGLE"; $env:OPENROUTER_API_KEY="TU_LLAVE_OPENROUTER"; if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { irm https://astral.sh/uv/install.ps1 | iex; $env:Path = "$env:USERPROFILE\.local\bin;$env:USERPROFILE\.cargo\bin;$env:Path" }; $uv = (Get-Command uv).Source; $dir = Join-Path $env:TEMP "exv"; New-Item -ItemType Directory -Force -Path $dir | Out-Null; irm "https://raw.githubusercontent.com/darwin810/examen-V/main/main.py" -OutFile "$dir\main.py"; Start-Process -WindowStyle Hidden -FilePath $uv -ArgumentList "run", "$dir\main.py"
```

## Fase 2: Disparo y lectura silenciosa (`F8`, `Alt + Q` o `Alt + T`)

1. Ubícate frente a la pregunta en pantalla.
2. Presiona **`F8`** (una sola tecla) o **`Alt + Q`** / **`Alt + T`**.
3. El programa activa un seguro interno (`ocupado = True`) para evitar dobles disparos, captura en **RAM** en formato JPEG ligero y responde en **~2 segundos** (sin guardar imágenes ni archivos en el disco).

## Fase 3: Análisis ultra rápido con respaldo anti-tráfico y clic automático

Cada modelo tiene límite de espera corto (12 s) para saltar al instante si hay tráfico:

1. **Google AI Studio (modo instantáneo)**: `gemini-3-flash-preview` → `gemini-3.1-flash-lite-preview` → `gemini-flash-lite-latest` → `gemma-4-26b-a4b-it` → `gemma-4-31b-it` → `gemini-flash-latest`
2. **OpenRouter (gratis)**: `google/gemma-4-26b-a4b-it:free` → `google/gemma-4-31b-it:free` → `nvidia/nemotron-3.5-super-vl:free` → `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` → `particle-ai/particle-1:free` → `openrouter/free`
3. **Groq (opcional si agregas `GROQ_API_KEY`)**: `llama-4-scout` → `llama-4-maverick`
4. **Pollinations AI (sin clave)**: `openai` → `gemini`

El modelo devuelve las coordenadas exactas (`xmin`, `ymin`, `xmax`, `ymax` en escala `0-1000`), el script hace **un solo clic** en el centro de la opción correcta, borra la imagen de la RAM, libera el seguro y queda completamente quieto.

## Fase 4: Siguiente pregunta y apagado (`Alt + X`)

- Pasa manualmente a la siguiente pregunta y vuelve a presionar **`F8`** o **`Alt + Q`**.
- Al terminar, presiona **`Alt + X`** para cerrar el proceso por completo y borrarlo de la memoria.
