# VidLingo Offline Video Player

This project is a VLC-based desktop video player with offline multilingual subtitle translation powered by `facebook/nllb-200-distilled-600M`.

## Features

- Fully offline after the initial model download
- CPU-only inference with GPU disabled
- Local model loading only from `./models/nllb-200-distilled-600M/`
- Multilingual translation for Persian, English, Arabic, Turkish, Russian, French, and German
- Automatic source language detection
- Video player UI with subtitle click-to-translate flow
- Interactive multiline CLI for direct translation tests
- FastAPI service with startup preload, health check, logging, timeout handling, and thread-safe translation

## Project structure

```text
project/
│
├── app/
│   ├── api/
│   │   ├── __init__.py
│   │   ├── routes.py
│   │   └── schemas.py
│   ├── core/
│   │   ├── __init__.py
│   │   ├── config.py
│   │   └── logging.py
│   ├── translator/
│   │   ├── __init__.py
│   │   ├── detector.py
│   │   ├── languages.py
│   │   └── service.py
│   ├── utils/
│   │   ├── __init__.py
│   │   └── exceptions.py
│   ├── cli.py
│   └── main.py
├── models/
│   └── nllb-200-distilled-600M/
├── scripts/
│   └── download_model.py
├── main.py
├── requirements.txt
├── README.md
└── run.py
```

## Supported languages

```json
{
  "fa": "pes_Arab",
  "en": "eng_Latn",
  "ar": "arb_Arab",
  "tr": "tur_Latn",
  "ru": "rus_Cyrl",
  "fr": "fra_Latn",
  "de": "deu_Latn"
}
```

## Requirements

- Python 3.10+
- Enough disk space for the model files
- Internet only for the initial model download step

## Setup

1. Create or activate a Python 3.10+ virtual environment.
2. Install the dependencies:

```bash
pip install -r requirements.txt
```

3. Download the model exactly once:

```bash
python scripts/download_model.py
```

After the previous command finishes, the application works fully offline because runtime loading uses only the local directory.

## Video player usage

Run the desktop player:

```bash
python main.py
```

Or:

```bash
python run.py
```

How translation works in the player:

- Open a video file
- Add one or more subtitle files
- Choose the source language or leave it on `Auto Detect`
- Choose the target language
- Double-click a subtitle word to translate it offline
- Save the translated word into an Excel file named after the video

## CLI usage

Run the interactive terminal client:

```bash
python run.py cli
```

Or explicitly:

```bash
python run.py cli
```

CLI behavior:

- Prompts for source language, target language, and multiline text
- Accepts `auto` as the source language
- Ends multiline text input when you enter an empty line
- Exits when you type `exit` or `quit`

## API usage

Start the FastAPI server:

```bash
python run.py api --host 127.0.0.1 --port 8000
```

The API preloads the model once during startup.

### Health check

```http
GET /health
```

Example response:

```json
{
  "status": "ok",
  "model_loaded": true,
  "model_path": "models/nllb-200-distilled-600M"
}
```

### Translate endpoint

```http
POST /translate
Content-Type: application/json
```

Request:

```json
{
  "text": "سلام دنیا",
  "source_lang": "fa",
  "target_lang": "en"
}
```

Response:

```json
{
  "translation": "Hello world"
}
```

You can also use `"source_lang": "auto"` to enable auto detection.

## Offline guarantee

- Runtime model loading uses `local_files_only=True`
- Runtime path is fixed to `./models/nllb-200-distilled-600M/`
- No online Hugging Face loading is used after the download step
- Inference runs only on CPU

## Desktop dependencies

- VLC desktop files are expected under `./vlc_path/`
- `PyQt6`, `python-vlc`, `pysrt`, and `pandas` are required for the video player UI and vocabulary export

## CPU optimization details

- `torch.set_num_threads()` is configured automatically
- `torch.set_num_interop_threads(1)` is used when available
- Inference uses `torch.inference_mode()` and `torch.no_grad()`
- The model is cached in memory after the first load
- Generation uses small settings optimized for CPU responsiveness

## Production notes

- Translation requests are isolated with timeout handling
- The translator singleton is protected by a lock during model loading
- Health status is available through `/health`
- Logging is enabled for startup, loading, detection, and translation events

## Windows installer build

If you want to distribute the app without sharing the source code, build a Windows installer.

### Prerequisites

- Python 3.10+
- All project dependencies installed in the local virtual environment
- `pyinstaller`
- Inno Setup 6 for creating the final installer `.exe`

Install the packager:

```bash
pip install pyinstaller
```

### Build the packaged app and installer

From the project root:

```powershell
.
scripts\build_installer.ps1
```

The script does the following:

- Builds a packaged Windows app from `main.spec`
- Includes the local `models/` directory and `vlc_path/`
- Includes required runtime metadata for `torch`, `transformers`, `tokenizers`, and `sentencepiece`
- If Inno Setup 6 is installed, generates a final installer in `installer-output/`

### Final delivery

After a successful build, send this file to the target system:

```text
installer-output/VidLingoStudioSetup.exe
```

The target machine only needs to run the installer. No source code needs to be shared.
