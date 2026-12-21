# Running FloodOps 2.0 locally

All data in the dashboard is simulated.

## Two ways to open it

1. **Just the HTML file (`FloodOps_dashboard.html`).** Shows the six precomputed scenarios S1-S6.
   The **Run Optimization** button does not work here: the solver is Python and cannot run inside a web page.
2. **The local app (Windows: double-click `Start-FloodOps.bat`).** Starts a small server on this computer
   only (127.0.0.1:8765), opens the dashboard in your browser, and lets **Run Optimization** call the real solver.
   Start-up takes about 30-40 seconds. Keep the black window open; close it to stop the app.

Manual command (any system): `PYTHONPATH=src python scripts/serve_dashboard.py --port 8765`, then open http://127.0.0.1:8765

## Requirements
Python 3.10+ and `pip install -r requirements.txt` (the .bat does this on first run).

## Screen fit
On the Resource Allocation tab, the blue button at the bottom-right switches between "Fit to screen"
(everything visible, no scrolling, drawn smaller) and "Full size (scroll)".
