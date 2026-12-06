# RouteGuide

AI-powered multi-stop itinerary, daily agenda and transit planner (System Analysis and Design project, code RG).
Works worldwide: time zones, departure-time-aware transit, opening hours, km/mi, local currencies, map language.

## Run locally
```
pip install -r requirements.txt
mkdir .streamlit && cp secrets.toml.example .streamlit/secrets.toml   # then add your keys
streamlit run app.py
```

## Google Cloud setup
Enable on the project that owns your Maps key: **Places API (New)**, **Routes API**, **Geocoding API**, **Time Zone API**.
Restrict the key to those four APIs. The Gemini key comes from Google AI Studio.

## Optional: sign-in with Google
1. Google Cloud > APIs & Services > Credentials > Create credentials > OAuth client ID > Web application.
2. Authorized redirect URI: `https://YOUR-APP.streamlit.app/oauth2callback` (local: `http://localhost:8501/oauth2callback`).
3. OAuth consent screen: add yourself (and testers) as test users while the app is in Testing mode.
4. Put the `[auth]` block from `secrets.toml.example` into the app secrets.

## Optional: cloud storage (Supabase) for saved places and favorite routes
Create a free project at supabase.com, then run this in the SQL editor:
```sql
create table user_data (
  email text primary key,
  data jsonb not null default '{}'::jsonb,
  updated_at timestamptz default now()
);
alter table user_data enable row level security;   -- no policies: only the server key can access it
```
Add `SUPABASE_URL` and `SUPABASE_SERVICE_KEY` (service_role key) to the secrets. Never expose that key in the repo or the browser.

## Deploy (Streamlit Community Cloud)
1. Push `app.py`, `requirements.txt`, `README.md`, `.gitignore` to GitHub (never commit real keys).
2. share.streamlit.io > New app > pick repo, branch and `app.py`.
3. App settings > Secrets: paste your values.

## Notes
- Without sign-in the app is stateless (guest). Saved places and favorites then live only in the session.
- Only an email address and your saved places/favorites/settings are stored for signed-in users.
- Fares come only from the Routes API; missing fares show as "fare not available".
- The stop order is chosen by Python (transit time, opening hours, time of day), not by Gemini.
