RouteGuide

Multi-stop itinerary, timed daily agenda and transit planner (System Analysis and Design project, code RG). Works worldwide: time zones, departure-time-aware transit, opening hours, km/mi, local currencies, map language. Optional Google sign-in with saved places, favorite routes and settings.

Repository layout
app.py
requirements.txt
README.md
.gitignore
.streamlit/config.toml      (theme colors, optional but recommended)
secrets.toml.example        (template only; real keys go into Streamlit Secrets)
Run locally
pip install -r requirements.txt
mkdir -p .streamlit && cp secrets.toml.example .streamlit/secrets.toml   # then edit the values
streamlit run app.py
Google Cloud setup

Enable on the project that owns your Maps key: Places API (New), Routes API, Geocoding API, Time Zone API. Restrict the key to those four APIs (Application restrictions: None). The Gemini key comes from Google AI Studio.

Sign in with Google (optional)
Google Auth Platform > Get started: app name, support e-mail, Audience = External, contact e-mail.
Audience: while Publishing status is Testing, add every tester's Gmail under Test users.
Clients > Create client > Web application. Authorized redirect URI: https://YOUR-APP-NAME.streamlit.app/oauth2callback (local: http://localhost:8501/oauth2callback).
Copy Client ID and Client secret into the [auth] section of the app secrets.
Sign-in troubleshooting

Open the app with ?debug=1 at the end of the address (for example https://YOUR-APP-NAME.streamlit.app/?debug=1). A diagnostics panel lists every check on the [auth] secrets (no secret values are shown) and prints the exact redirect_uri this page expects. That value must be identical in the Streamlit secrets and in Google's Authorized redirect URIs.

Cloud storage with Supabase (optional)

Create a free project at supabase.com, then run in the SQL editor:

sql
create table user_data (
  email text primary key,
  data jsonb not null default '{}'::jsonb,
  updated_at timestamptz default now()
);
alter table user_data enable row level security;

Put the Project URL and the service_role (or secret) key into SUPABASE_URL and SUPABASE_SERVICE_KEY. Never commit that key and never expose it in the browser.

Notes
Guests are stateless. Signed-in users: only e-mail, saved places, favorites and settings are stored.
Fares come only from the Routes API; missing fares show as "fare not available".
The stop order is chosen by Python (transit time, opening hours, time of day), not by Gemini.
