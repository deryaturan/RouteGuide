# Route - Smart Travel Guide (RouteGuide)

Multi-stop itinerary planner built with Streamlit. Works worldwide.

## Files
- `app.py` - the application
- `requirements.txt` - dependencies
- `supabase_schema.sql` - tables + security rules for accounts (run once)

## Secrets (Streamlit Cloud -> app -> Settings -> Secrets)
Never commit keys to GitHub. Every key is optional; the app falls back gracefully.

```toml
GEMINI_API_KEY = "..."            # AI picks, summaries, tips, travel notes
GEMINI_MODEL = "gemini-3.5-flash-lite"   # optional
GOOGLE_MAPS_API_KEY = "..."       # optional: live transit times/fares, rated places
SUPABASE_URL = "https://xxxx.supabase.co"
SUPABASE_KEY = "..."              # anon / publishable key (not the service_role key)
```

| Missing key | Behaviour |
|---|---|
| Gemini | No AI picks/notes; places come from OpenStreetMap |
| Google Maps | Places from AI + OpenStreetMap; travel times are estimates (marked ~) |
| Supabase | Guest mode only (no login / saving) |

## Accounts (Supabase)
1. Create a free project at supabase.com.
2. SQL Editor -> paste and run `supabase_schema.sql`.
3. Project Settings -> API: copy the URL and the anon/publishable key into the secrets.
4. Authentication -> URL Configuration: set Site URL to your `*.streamlit.app` address.
5. For quick demos, Authentication -> Providers -> Email -> turn off "Confirm email".

Sessions last for the browser tab; refreshing the page signs the user out.
