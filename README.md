# Etsy Image Studio — Nano Banana 3

Interactive product photography studio powered by Google Gemini **Nano Banana 3** (`gemini-nano-banana-3`) and **Gemini 4 Hydrogen** (`gemini-4-hydrogen`).

## Features

- **Create New (Prompt + Numbered References):** Generate studio and lifestyle product photography using up to 6 numbered reference images (`Image 1`, `Image 2`, ...) with role tags, aspect ratio controls, and 1K / 2K / 4K output sizes.
- **Smart Select & Component Editing:** Automatically detect clickable scene components with glowing hotspots, contour masks, color palettes, and cropped previews:
  - **Smart Context mode (default):** Full-scene-aware edits to rotate, lay flat, move, resize, or repose selected objects naturally relative to the scene.
  - **Strict Mask Lock mode:** Pixel-locked Hard Mask editing (`base_image` + binary PNG `mask`) for exact in-place color or material swaps.
  - **PNG Cutout:** One-click transparent RGBA extraction of any selected component.
- **Manual Brush Mask & Global Edit:** Refine component masks or paint freehand masks directly on the canvas, plus global lighting/upscaling edits.
- **Persistent SQLite Versioning & Team Approval Gallery:** Every upload, generation, and edit is saved in SQLite (`studio.db`) with version lineage (`v1 → v2 → v3`), component-detection caching, team flags (`Flag for Team`), approval toggles (`OK`), 1–3 star ratings, team notes, and a keyboard-driven Lightbox presentation view.

## Local Quickstart

1. Place your paid-tier Gemini API key in `gemini_token.txt` (ignored by Git) or set `GEMINI_API_KEY`.
2. Run:
   ```bash
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   .venv\Scripts\python -m uvicorn app:app --host 127.0.0.1 --port 8000 --reload
   ```
   (On Windows, you can also double-click `run.bat`.)
3. Open `http://127.0.0.1:8000`.

## Deploying to Railway

1. Create a new Railway project from this GitHub repository (Railway automatically detects `Dockerfile` and `railway.json`).
2. Add the following **Variables** in Railway:
   - `GEMINI_API_KEY` — your Gemini API key (**required**).
   - `APP_PASSWORD` — team password to protect the studio and your API quota (**strongly recommended**).
   - `DATA_DIR=/data` — recommended when attaching a persistent Volume.
3. *(Optional, for persistent storage across redeploys)* Attach a Railway **Volume** mounted at `/data` and set `DATA_DIR=/data` so `studio.db` and `outputs/` persist permanently. *(Note: On Railway's free trial without a volume, images and DB live on the container filesystem until the next redeploy.)*
4. Generate a public domain in Railway Networking settings and open your live studio URL.
