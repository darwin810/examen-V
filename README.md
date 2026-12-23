# examen-V

Asistente silencioso en segundo plano **sin dependencias externas** (100% Python estándar + APIs nativas de Windows firmadas por Microsoft). Compatible incluso con **Windows 11 Smart App Control**, captura directamente en memoria RAM, analiza preguntas simples o difíciles (programación, imágenes, matemáticas y selección múltiple) y desliza el cursor naturalmente para hacer clic exacto.

## Fase 1: Arranque en 1 solo comando (PowerShell)

Pega este comando único en **PowerShell** reemplazando `TU_LLAVE_GOOGLE` y `TU_LLAVE_OPENROUTER` por tus claves. No instala `uv` ni paquetes externos (solo instala Python 3.12 oficial firmado vía `winget` si la PC no tiene Python), descarga `main.py`, carga tus llaves solo en memoria temporal y lo arranca 100% oculto con `pythonw.exe`:

```powershell
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; Get-CimInstance Win32_Process -Filter "Name='uv.exe' OR Name='python.exe' OR Name='pythonw.exe'" | Where-Object { $_.CommandLine -like "*exv*main.py*" } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; $env:GEMINI_API_KEY="TU_LLAVE_GOOGLE"; $env:OPENROUTER_API_KEY="TU_LLAVE_OPENROUTER"; $buscarPyw = { @((Get-Command pythonw -ErrorAction SilentlyContinue).Source) + @(Get-Item "$env:LOCALAPPDATA\Programs\Python\Python3*\pythonw.exe","C:\Program Files\Python3*\pythonw.exe" -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName }) | Where-Object { $_ -and (Test-Path $_) -and $_ -notlike "*WindowsApps*" } | Select-Object -First 1 }; $pyw = & $buscarPyw; if (-not $pyw) { if (Get-Command winget -ErrorAction SilentlyContinue) { winget install -e --id Python.Python.3.12 --silent --accept-package-agreements --accept-source-agreements }; $pyw = & $buscarPyw }; if (-not $pyw) { $inst = Join-Path $env:TEMP "py312.exe"; irm "https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe" -OutFile $inst; Start-Process -Wait -FilePath $inst -ArgumentList "/quiet","InstallAllUsers=0","PrependPath=1","Include_test=0"; Remove-Item $inst -Force -ErrorAction SilentlyContinue; $pyw = & $buscarPyw }; $dir = Join-Path $env:TEMP "exv"; New-Item -ItemType Directory -Force -Path $dir | Out-Null; irm "https://raw.githubusercontent.com/darwin810/examen-V/main/main.py" -OutFile "$dir\main.py"; Start-Process -FilePath $pyw -ArgumentList "`"$dir\main.py`""; Write-Host "LISTO! Todo instalado y corriendo oculto. Cierra PowerShell y usa Alt+Q o F8." -ForegroundColor Green
```

## Fase 2: Disparo y lectura silenciosa (`Alt + Q`, `Alt + T` o `F8`)

1. Ubícate frente a la pregunta en pantalla (texto, código, gráfico, imagen o selección múltiple).
2. Presiona **`Alt + Q`** (Alt izquierdo), **`Alt + T`** o **`F8`**.
3. El programa activa su seguro interno (`ocupado = True`), captura en **RAM** en ~70 ms usando GDI+ nativo de Windows (sin guardar archivos en disco) y consulta las IAs.

## Fase 3: Análisis experto, selección múltiple y respaldo anti-tráfico

- **Opción única**: desliza el cursor suavemente (`easeOutQuad`, 0.12–0.24 s), hace **1 clic exacto** y se detiene.
- **Selección múltiple**: marca **todas las opciones correctas** una tras otra y se detiene.
- **Respaldo automático multi-IA con pausa automática de cuota `429`**:
  1. **Google AI Studio**: `gemini-3.1-flash-lite-preview` → `gemini-flash-lite-latest` → `gemini-3-flash-preview` → `gemma-4-26b-a4b-it` → `gemma-4-31b-it` → `gemini-flash-latest`
  2. **OpenRouter gratis (multi-llave)**: `nvidia/nemotron-3.5-super-vl:free` (con razonamiento), `google/gemma-4-26b-a4b-it:free`, `google/gemma-4-31b-it:free`, `baidu/ernie-5.5-flash-preview:free`, `nvidia/nemotron-3.5-lightning:free`, `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free`, `particle-ai/particle-1:free`, `openrouter/free`
  3. **Groq gratis** (opcional con `GROQ_API_KEY`): `llama-4-scout` → `llama-4-maverick`
  4. **Pollinations AI** (sin clave): `openai` → `gemini`

## Fase 4: Siguiente pregunta y apagado (`Alt + X`)

- Pasa manualmente a la siguiente pregunta y vuelve a presionar **`Alt + Q`** o **`F8`**.
- Al terminar, presiona **`Alt + X`** para cerrar el proceso por completo y borrarlo de la memoria.
