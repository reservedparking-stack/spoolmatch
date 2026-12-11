# SpoolMatch

**Print what's already loaded.** SpoolMatch is a \$0/month, ToS-compliant multicolor 3D model matcher built natively for the **Snapmaker U1** (4 fixed SnapSwap toolheads `T1–T4`, 2 Left / 2 Right) alongside **Bambu Lab AMS**, **Prusa MMU3**, **Anycubic ACE Pro**, and **Creality CFS**.

## How It Works

1. **Daily Python Poller (`poller/`, stdlib + Pillow only)**
   - Polls popular multicolor models across 8 categories (`Flexi & Articulated`, `Functional & Desk`, `Gaming & Pop Culture`, `HueForge & Art`, `Home & Planters`, `Tabletop & Minis`, `Keychains & Quick`, `Multi-Material`) with polite **1.5 s** request pacing and incremental thumbnail caching (`poller/cache.json`).
   - Official API adapters:
     - **Printables** public GraphQL (`https://api.printables.com/graphql/`, `searchPrints2`, `ordering: popular` — no API key needed)
     - **Thingiverse** official REST API v1 (optional `THINGIVERSE_TOKEN` repository secret)
     - **Cults 3D** official GraphQL API (`https://cults3d.com/graphql`, `creationsSearchBatch`, `sort: BY_LIKES` — optional `CULTS3D_USER` + `CULTS3D_API_KEY` secrets)
     - **MyMiniFactory** official REST API v2 (optional `MMF_API_KEY` secret)
   - Downloads each newly discovered model's real preview photo, isolates foreground from backdrop via **CIELAB border flood-fill**, clusters foreground pixels via deterministic **CIELAB k-means++**, merges plastic shading duplicates using exact **CIEDE2000** (Sharma, Wu & Dalal 2005), skips single-color prints, and writes [`web/data/catalog.json`](web/data/catalog.json).
   - Includes a pure-Python `.3mf` exact `filament_colour` parser ([`poller/threemf.py`](poller/threemf.py)) supporting Snapmaker Orca / OrcaSlicer / Bambu Studio (`project_settings.config`, `slice_info.config`, `model_settings.config`), PrusaSlicer (`Slic3r_PE.config`), and 3MF Core materials.

2. **Static GitHub Pages Web App (`web/`, zero external CDNs)**
   - Browse daily polled models by category ranked by **fewest spool swaps (0 swaps first)**, popularity, and CIEDE2000 color match — showing real preview thumbnails and direct links to the original model pages.
   - **Snapmaker U1 default profile**: 4 fixed SnapSwap toolheads (`T1–T4`, 2L + 2R), all **20 official Snapmaker SnapSpeed PLA (RFID)** swatches plus **TPU 95A HF** and **PETG HF**, **U1 Starter Box** & **Multi-Material** quick racks, and one-click **Copy Snapmaker Orca T1–T4 Map**.
   - **Local Browser Spool Photo Scanner**: 100% client-side `<canvas>` detection with **Snapmaker U1 Sides (2L + 2R)** and **Horizontal Row** modes + draggable sampling pins.
   - **Local Browser `.3mf` Drop-in Color Checker**: parses `.3mf` archives in-browser without uploading and maps exact filament hex codes to your loaded rack.
   - **Smart 1-Swap Tip** and **Swap-Minimizing Print Queue** optimizer.

3. **Automated Daily Pipeline (`.github/workflows/poll-and-deploy.yml`)**
   - Runs daily at **06:00 UTC** (plus `workflow_dispatch` and pushes to `main`): runs unit tests, runs the incremental poller, commits updated `web/data/catalog.json`, and deploys `web/` to GitHub Pages.

## Local Usage

```bash
pip install -r requirements.txt

# Run unit tests
python3 -m unittest discover -s tests -v

# Run incremental poller
python3 -m poller.poll --delay 1.5

# Serve static web app locally
python3 -m http.server 8000 --directory web
```

## Optional Multi-Source Secrets

Configure any of these optional GitHub Actions repository secrets to automatically include additional official sources in the daily poll:

- `THINGIVERSE_TOKEN`
- `CULTS3D_USER` and `CULTS3D_API_KEY`
- `MMF_API_KEY`
