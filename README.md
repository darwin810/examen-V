# examen-V

Asistente silencioso en segundo plano que captura la pantalla directamente en memoria RAM (sin guardar archivos ni mostrar ventanas), analiza preguntas simples o difíciles (programación, código, imágenes, diagramas, matemáticas y selección múltiple) y hace clic exacto en las respuestas correctas.

## Fase 1: Arranque en 1 solo comando (PowerShell)

Pega este comando único en **PowerShell** reemplazando `TU_LLAVE_GOOGLE` por tu clave. El comando cierra cualquier copia anterior, instala `uv` si no existe, descarga `main.py` en una carpeta temporal, carga tu llave solo en la memoria de esa sesión y lanza el programa completamente oculto (`-WindowStyle Hidden`). Luego puedes cerrar PowerShell sin problema:

```powershell
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; Get-CimInstance Win32_Process -Filter "Name='uv.exe' OR Name='python.exe'" | Where-Object { $_.CommandLine -like "*exv*main.py*" } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; $env:GEMINI_API_KEY="TU_LLAVE_GOOGLE"; $env:OPENROUTER_API_KEY="TU_LLAVE_OPENROUTER"; $py = Get-Command python -ErrorAction SilentlyContinue; if (-not $py -or $py.Source -like "*WindowsApps*") { winget install -e --id Python.Python.3.12 --silent --accept-package-agreements --accept-source-agreements; $env:Path = "$env:LOCALAPPDATA\Programs\Python\Python312;$env:LOCALAPPDATA\Programs\Python\Python312\Scripts;$env:Path" }; $uv = (Get-Command uv -ErrorAction SilentlyContinue).Source; if (-not $uv) { powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; irm https://astral.sh/uv/install.ps1 | iex"; $uv = @("$env:USERPROFILE\.local\bin\uv.exe","$env:USERPROFILE\.cargo\bin\uv.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1 }; $dir = Join-Path $env:TEMP "exv"; New-Item -ItemType Directory -Force -Path $dir | Out-Null; irm "https://raw.githubusercontent.com/darwin810/examen-V/main/main.py" -OutFile "$dir\main.py"; & $uv run --python-preference only-system "$dir\main.py" --preparar; if ($LASTEXITCODE -eq 0) { Start-Process -WindowStyle Hidden -FilePath $uv -ArgumentList "run", "--python-preference", "only-system", "$dir\main.py"; Write-Host "LISTO! Ya esta 100% activo y oculto. Cierra PowerShell y usa Alt+Q o F8." -ForegroundColor Green }
```

## Fase 2: Disparo y lectura silenciosa (`F8` o `Alt + Q`)

1. Ubícate frente a la pregunta en pantalla (texto, código, gráfico, imagen o selección múltiple).
2. Presiona **`F8`** (o **`Alt + Q`**).
3. El programa activa un seguro interno (`ocupado = True`), captura en **RAM** en alta nitidez JPEG (`1280px`) y razona automáticamente para dar la respuesta correcta en ~2-3 segundos.

## Fase 3: Análisis experto, selección múltiple y respaldo anti-tráfico

- **Opción única**: hace **1 solo clic** exacto en la alternativa correcta y se detiene.
- **Selección múltiple**: si la pregunta pide marcar varias opciones (*"marca todas las correctas"* / checkboxes), hace clic en **cada opción correcta** y luego se detiene.
- **Respaldo automático multi-IA**:
  1. **Google Gemini**: `gemini-3-flash-preview` → `gemini-3.1-flash-lite-preview` → `gemini-flash-lite-latest` → `gemini-flash-latest`
  2. **Google Gemma 4** (usa la misma llave): `gemma-4-26b-a4b-it` → `gemma-4-31b-it`
  3. **OpenRouter gratis** (opcional con `OPENROUTER_API_KEY`): `nvidia/nemotron-3.5-super-vl:free` (con razonamiento), `google/gemma-4-26b-a4b-it:free`, `google/gemma-4-31b-it:free`, `baidu/ernie-5.5-flash-preview:free`, `nvidia/nemotron-3.5-lightning:free`, `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free`, `particle-ai/particle-1:free`, `openrouter/free`
  4. **Groq gratis** (opcional con `GROQ_API_KEY`): `llama-4-scout` → `llama-4-maverick`
  5. **Pollinations AI** (sin clave, respaldo de emergencia): `openai` → `gemini`

## Fase 4: Siguiente pregunta y apagado (`Alt + X`)

- Pasa manualmente a la siguiente pregunta y vuelve a presionar **`F8`** (o **`Alt + Q`**).
- Al terminar, presiona **`Alt + X`** para cerrar el proceso por completo y borrarlo de la memoria.
