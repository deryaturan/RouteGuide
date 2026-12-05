# Route - Smart Travel Guide (RouteGuide)

Multi-stop itinerary planner built with Streamlit. Works worldwide.

## Files
- `app.py` - the application
- `requirements.txt` - dependencies
- `supabase_schema.sql` - tables + security rules for login/saving (run once in Supabase)

## Secrets (Streamlit Cloud -> app -> Settings -> Secrets)
Never commit keys to GitHub. All keys are optional.

```toml
SUPABASE_URL = "https://xxxx.supabase.co"
SUPABASE_KEY = "..."          # anon / publishable key (not service_role)
GEMINI_API_KEY = "..."        # optional: smarter popular-place picks
```

- Without Supabase: guest mode (no login / saving).
- Without Gemini: places are found with OpenStreetMap only.

## Login setup (Supabase)
1. Create a free project at supabase.com.
2. SQL Editor -> paste and run `supabase_schema.sql`.
3. Project Settings -> API: copy URL and anon/publishable key into the secrets.
4. Authentication -> URL Configuration: set Site URL to your `*.streamlit.app` address.
5. For quick demos: Authentication -> Providers -> Email -> turn off "Confirm email".
