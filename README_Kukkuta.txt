Kukkuta Shastra Pro - API integration starter
============================================

Files:
- kukkuta_shastra_pro.html : updated Telugu UI
- app.py                   : Flask proxy for Navamsha API
- requirements.txt         : Python dependencies
- .env.example             : environment-variable template

Run:
1. Install Python 3.10+.
2. Copy .env.example to .env and add your Navamsha API key.
3. Install dependencies:
     pip install -r requirements.txt
4. Run:
     python app.py
5. Open http://127.0.0.1:5000

Security:
- Keep NAVAMSHA_API_KEY in the server-side .env file.
- Do not put your API key in HTML/JavaScript or commit .env to GitHub.

Accuracy notes:
- The frontend calls /api/panchang and uses the API Nakshatra when returned.
- Sunrise/sunset are used only if the provider actually returns them.
- If the API does not return sunrise/sunset, Jamu times fall back to a 06:00-18:00 placeholder.
- The current Panchapakshi bird-state mapping is still a placeholder. The uploaded book has low-resolution photographed tables; those rules must be transcribed and checked before claiming exact win predictions.
- The 5 day and 5 night Jamu time intervals are divided into equal fifths between sunrise/sunset and sunset/next sunrise. This is a time-division scaffold, not yet the validated Panchapakshi state schedule.
