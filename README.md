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

The app has its own Google sign-in (AUTH_MODE = "custom"). It talks to Google directly, so it does not depend on Streamlit's built-in st.login routes or on the Authlib version. A signed "remember me" token keeps users signed in for 30 days in the same browser.

Google Auth Platform > Get started: app name, support e-mail, Audience = External, contact e-mail.
Audience: while Publishing status is Testing, add every tester's Gmail under Test users.
Clients > Create client > Web application. Authorized redirect URI: the value of APP_URL including the final slash, for example https://YOUR-APP-NAME.streamlit.app/ (local: http://localhost:8501/).
Secrets: AUTH_MODE = "custom", APP_URL, and the [auth] block with cookie_secret, client_id, client_secret.
Open the app with ?debug=1 to check the configuration and test the Google credentials.
Troubleshooting with one click

Open the app with ?debug=1 and press Check Google services and storage. Every service (Places API (New), Routes API, Geocoding API, Time Zone API, Gemini, Supabase) is called once and the panel prints Google's real answer with the fix, for example "Enable Places API (New)" or "The API key does not allow Places API (New)".

Sign-in troubleshooting

Open the app with ?debug=1 at the end of the address (for example https://YOUR-APP-NAME.streamlit.app/?debug=1). A diagnostics panel lists every check on the [auth] secrets (no secret values are shown) and prints the exact redirect URI this page expects. That value must be identical in the Streamlit secrets and in Google's Authorized redirect URIs.

Cloud storage with Supabase (optional)

Create a free project at supabase.com, then run in the SQL editor:

sql
create table user_data (
  email text primary key,
  data jsonb not null default '{}'::jsonb,
  updated_at timestamptz default now()
);
alter table user_data enable row level security;
notify pgrst, 'reload schema';

Put the Project URL and the service_role (or secret) key into SUPABASE_URL and SUPABASE_SERVICE_KEY. Never commit that key and never expose it in the browser.

Account features
Sign-in with Google (own flow, 30-day remember-me), profile icon chosen from 16 icons, units, map language and a default starting address.
Favorites, saved addresses and an automatic history of every route you build (latest 30), stored in Supabase.
The start point is always a street address. Coordinates are never requested or shown.
Notes
Guests are stateless. Signed-in users: only e-mail, saved places, favorites and settings are stored.
Fares come only from the Routes API; missing fares show as "fare not available".
The stop order is chosen by Python (transit time, opening hours, time of day), not by Gemini.
