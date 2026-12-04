Kukkuta Shastra Pro - VERSION 2 (new design)
============================================

Files
- kukkuta_shastra_pro.html : the page (design + script)
- app.py                   : Flask server + Navamsha API proxy
- assets/                  : logo and icons used by the page
- requirements.txt         : Python packages
- .env.example             : copy to .env and add your key (local use only)

Run locally
1. pip install -r requirements.txt
2. Copy .env.example to .env and put your NAVAMSHA_API_KEY
3. python app.py   then open http://127.0.0.1:5000

On Render
- Keep NAVAMSHA_API_KEY in Render > Environment (never in the code).
- Start command: gunicorn app:app

Back arrow to the Kodimetraa home page
- Open kukkuta_shastra_pro.html, find  const HOME_URL=""
- Put your home page address between the quotes. The arrow then appears.

Security note
- app.py no longer serves the whole project folder. Only the page and
  the assets/ folder are public. Never commit .env to GitHub.
