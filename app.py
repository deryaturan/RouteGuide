import json
import math
import os
import re
import time
import uuid

import requests
import streamlit as st

# Page setup for mobile responsiveness
st.set_page_config(page_title="Route - Smart Travel Guide", page_icon="📍", layout="centered")


# ---------------------------------------------------------
# CONFIGURATION (optional keys are read from Streamlit Secrets)
# ---------------------------------------------------------
def secret(name, default=""):
    try:
        value = st.secrets.get(name)
    except Exception:
        value = None
    return str(value).strip() if value else os.environ.get(name, default)


SB_URL = secret("SUPABASE_URL").rstrip("/")  # login + saved items (optional)
SB_KEY = secret("SUPABASE_KEY")
GEMINI_KEY = secret("GEMINI_API_KEY")  # smarter "popular place" picks (optional)
GEMINI_MODEL = secret("GEMINI_MODEL", "gemini-3.5-flash-lite")

NOMINATIM = "https://nominatim.openstreetmap.org"
HEADERS = {"User-Agent": "RouteApp_SystemAnalysis_Project/3.0"}
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

MANUAL = "Manual Address (City, District, Neighborhood)"
GPS = "Use GPS Coordinates (Lat, Lon)"

CATEGORIES = [
    "🏛️ Historical Site",
    "🖼️ Museum",
    "☕ Popular Cafe",
    "🍽️ Popular Restaurant",
    "🌳 Park & Nature",
    "🛍️ Local Market / Shopping",
]
# Search words per category (works in any country)
CATEGORY_TERMS = {
    "🏛️ Historical Site": "historical site",
    "🖼️ Museum": "museum",
    "☕ Popular Cafe": "cafe",
    "🍽️ Popular Restaurant": "restaurant",
    "🌳 Park & Nature": "park",
    "🛍️ Local Market / Shopping": "market",
}


# ---------------------------------------------------------
# HELPER FUNCTIONS (DISTANCE & TRANSIT TABS)
# ---------------------------------------------------------
def haversine_distance(lat1, lon1, lat2, lon2):
    """Calculates approximate distance between two points in km"""
    R = 6371.0  # Earth radius in km
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2)**2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2)**2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return R * c


def estimate_transit_times(dist_km):
    """Estimates transit, walking, and driving durations"""
    walk_min = round((dist_km / 4.5) * 60)      # 4.5 km/h walking speed
    transit_min = round((dist_km / 20.0) * 60 + 5)  # 20 km/h avg bus/metro + wait time
    drive_min = round((dist_km / 30.0) * 60 + 2)  # 30 km/h city driving
    return walk_min, transit_min, drive_min


def clean(text, limit=200):
    text = re.sub(r"[\x00-\x1f\x7f]", " ", str(text or ""))
    return re.sub(r"\s+", " ", text).strip()[:limit]


def md_escape(text):
    return re.sub(r"([\\`*_{}\[\]()#+!|<>~])", r"\\\1", str(text or ""))


# ---------------------------------------------------------
# WORLDWIDE PLACE SEARCH (OpenStreetMap Nominatim + optional Gemini)
# ---------------------------------------------------------
@st.cache_data(ttl=86400, show_spinner=False)
def nominatim_search(query, viewbox=None, limit=1):
    params = {"q": query, "format": "json", "limit": limit, "accept-language": "en", "addressdetails": 1}
    if viewbox:
        params["viewbox"] = viewbox
        params["bounded"] = 1
    time.sleep(1.0)  # Nominatim policy: max 1 request per second
    r = requests.get(f"{NOMINATIM}/search", params=params, headers=HEADERS, timeout=8)
    r.raise_for_status()
    return r.json()


@st.cache_data(ttl=86400, show_spinner=False)
def reverse_geocode(lat, lon):
    time.sleep(1.0)
    params = {"lat": lat, "lon": lon, "format": "json", "zoom": 14, "addressdetails": 1, "accept-language": "en"}
    r = requests.get(f"{NOMINATIM}/reverse", params=params, headers=HEADERS, timeout=8)
    r.raise_for_status()
    return r.json()


def area_info(addr):
    """(city, country) from a Nominatim address block."""
    addr = addr or {}
    city = next((addr[k] for k in ("city", "town", "village", "municipality", "county", "state") if addr.get(k)), "")
    return city, addr.get("country", "")


def place_name(item):
    return item.get("name") or item.get("display_name", "").split(",")[0]


def osm_pick(start, cfg, used):
    """Finds a place of the chosen category near the start (any country)."""
    term = CATEGORY_TERMS[cfg["category"]]
    district = cfg["district"].strip()
    d = 0.25  # ~25 km box around the start point
    box = f"{start['lon'] - d},{start['lat'] + d},{start['lon'] + d},{start['lat'] - d}"
    queries = []
    if district:
        queries.append((" ".join(x for x in [term, district, start["city"]] if x), None))
    queries.append((term, box))
    for query, viewbox in queries:
        try:
            results = nominatim_search(query, viewbox=viewbox, limit=5)
        except requests.RequestException:
            continue
        for item in results:
            name = place_name(item)
            far = haversine_distance(start["lat"], start["lon"], float(item["lat"]), float(item["lon"])) > 150
            if name and name.lower() not in used and not far:
                return {"name": name, "lat": float(item["lat"]), "lon": float(item["lon"])}
    return None


def gemini_picks(start, cfgs):
    """Optional: asks Gemini for one popular, real place per stop (single call)."""
    if not GEMINI_KEY or not start["city"]:
        return {}
    lines = [
        f'{i}. category="{CATEGORY_TERMS[c["category"]]}", area="{clean(c["district"], 60) or "near the start"}"'
        for i, c in enumerate(cfgs, start=1)
    ]
    prompt = (
        "You are a local travel expert. Pick ONE real, currently operating, popular and highly rated place "
        "for each stop. Places must be close to each other and to the start. Never invent places and do not "
        f"repeat a place.\nStart: {start['name']} in {start['city']}, {start['country']}.\n"
        "Stops:\n" + "\n".join(lines) + "\n"
        'Return JSON only: {"picks":[{"idx":1,"name":"Official place name","area":"District"}]}'
    )
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.3, "responseMimeType": "application/json"},
    }
    try:
        r = requests.post(
            GEMINI_URL.format(model=GEMINI_MODEL),
            json=body,
            headers={"x-goog-api-key": GEMINI_KEY, "Content-Type": "application/json"},
            timeout=30,
        )
        r.raise_for_status()
        text = "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"])
        text = text[text.find("{"): text.rfind("}") + 1]
        picks = {}
        for p in json.loads(text).get("picks", []):
            idx = int(p["idx"]) - 1
            if 0 <= idx < len(cfgs) and clean(p.get("name")):
                picks[idx] = {"name": clean(p["name"], 120), "area": clean(p.get("area"), 80)}
        return picks
    except Exception:
        return {}


def geocode_pick(start, pick, cfg):
    query = ", ".join(x for x in [pick["name"], pick["area"] or start["city"], start["country"]] if x)
    try:
        results = nominatim_search(query, limit=3)
    except requests.RequestException:
        return None
    for item in results:
        lat, lon = float(item["lat"]), float(item["lon"])
        if cfg["district"].strip() or haversine_distance(start["lat"], start["lon"], lat, lon) <= 60:
            return {"name": pick["name"], "lat": lat, "lon": lon}
    return None


# ---------------------------------------------------------
# ACCOUNT (Supabase) - login, favorites and saved routes
# ---------------------------------------------------------
def sb_enabled():
    return bool(SB_URL and SB_KEY)


def _json(resp):
    try:
        return resp.json()
    except ValueError:
        return {}


def _sb_message(data, default="Something went wrong. Please try again."):
    if isinstance(data, dict):
        return data.get("error_description") or data.get("msg") or data.get("message") or default
    return default


def sb_auth(path, payload, params=None):
    try:
        r = requests.post(f"{SB_URL}/auth/v1/{path}", params=params, json=payload, headers={"apikey": SB_KEY}, timeout=10)
    except requests.RequestException:
        return 0, {"msg": "Could not reach the account service. Please try again."}
    return r.status_code, _json(r)


def _store_session(data):
    old = st.session_state.get("auth") or {}
    st.session_state["auth"] = {
        "access_token": data["access_token"],
        "refresh_token": data.get("refresh_token") or old.get("refresh_token"),
        "email": (data.get("user") or {}).get("email") or old.get("email", ""),
    }


def sign_out():
    st.session_state["auth"] = None
    st.session_state["favs"] = []
    st.session_state["saved_routes"] = []


def refresh_session():
    auth = st.session_state.get("auth") or {}
    if not auth.get("refresh_token"):
        return False
    code, data = sb_auth("token", {"refresh_token": auth["refresh_token"]}, {"grant_type": "refresh_token"})
    if code == 200 and data.get("access_token"):
        _store_session(data)
        return True
    sign_out()
    return False


def sign_in(email, password):
    code, data = sb_auth("token", {"email": email, "password": password}, {"grant_type": "password"})
    if code == 200 and data.get("access_token"):
        _store_session(data)
        load_user_data()
        return True, ""
    return False, _sb_message(data, "Invalid email or password.")


def sign_up(email, password):
    code, data = sb_auth("signup", {"email": email, "password": password})
    if code in (200, 201):
        if data.get("access_token"):
            _store_session(data)
            load_user_data()
            return True, "Account created. You are signed in."
        return True, "Account created. Check your email to confirm your address, then sign in."
    return False, _sb_message(data)


def sb_db(method, table, params=None, body=None, prefer=None):
    """Row-level-security protected call. Returns (data, error_message)."""
    if not st.session_state.get("auth"):
        return None, "Please sign in first."
    r = None
    for attempt in (1, 2):
        headers = {
            "apikey": SB_KEY,
            "Authorization": f"Bearer {st.session_state['auth']['access_token']}",
            "Content-Type": "application/json",
        }
        if prefer:
            headers["Prefer"] = prefer
        try:
            r = requests.request(method, f"{SB_URL}/rest/v1/{table}", params=params, json=body, headers=headers, timeout=10)
        except requests.RequestException:
            return None, "Could not reach the database. Please try again."
        if r.status_code == 401 and attempt == 1 and refresh_session():
            continue
        break
    if r.status_code in (200, 201, 204):
        return (_json(r) if r.content else []), ""
    if r.status_code == 409:
        return None, "Already saved."
    return None, _sb_message(_json(r))


def load_user_data():
    favs, _ = sb_db("GET", "favorites", params={"select": "*", "order": "created_at.desc"})
    routes, _ = sb_db("GET", "saved_routes", params={"select": "*", "order": "created_at.desc"})
    st.session_state["favs"] = favs or []
    st.session_state["saved_routes"] = routes or []


def notify(message):
    st.session_state["notice"] = message


def delete_item(table, item_id):
    _, err = sb_db("DELETE", table, params={"id": f"eq.{item_id}"})
    notify(err or "Removed.")
    load_user_data()


def open_saved_route(route_id):
    for r in st.session_state["saved_routes"]:
        if r["id"] == route_id:
            st.session_state["route"] = {"id": str(uuid.uuid4()), "points": r["payload"]["points"]}
            notify("Route loaded below ⬇️")
            return


def save_favorite_cb(i):
    route = st.session_state["route"]
    pt = route["points"][i]
    label = pt["name"]
    if i == 0:
        label = st.session_state.get(f"lbl_{route['id']}") or label
    _, err = sb_db(
        "POST",
        "favorites",
        body={
            "kind": "start" if i == 0 else "place",
            "label": clean(label, 80),
            "lat": pt["lat"],
            "lon": pt["lon"],
            "address": "",
            "category": pt.get("type", ""),
        },
        prefer="return=minimal",
    )
    notify(err or "⭐ Saved to your favorites.")
    if not err:
        load_user_data()


def save_route_cb():
    route = st.session_state["route"]
    title = clean(st.session_state.get(f"rt_{route['id']}"), 100) or "My route"
    payload = {"points": route["points"]}
    _, err = sb_db("POST", "saved_routes", body={"title": title, "payload": payload}, prefer="return=minimal")
    notify(err or "💾 Route saved.")
    if not err:
        load_user_data()


for _key, _default in (("auth", None), ("favs", []), ("saved_routes", []), ("route", None)):
    st.session_state.setdefault(_key, _default)

if st.session_state.get("notice"):
    st.toast(st.session_state.pop("notice"))

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def render_sidebar():
    with st.sidebar:
        st.markdown("## 👤 Account")
        if not sb_enabled():
            st.info("Sign-in is not configured on this deployment. You can still plan routes as a guest.")
            return
        auth = st.session_state["auth"]
        if auth:
            st.success(f"Signed in as **{auth['email']}**")
            if st.button("Sign out", key="signout"):
                sign_out()
                st.rerun()
            favs, routes = st.session_state["favs"], st.session_state["saved_routes"]
            with st.expander(f"⭐ Favorite locations ({len(favs)})"):
                if not favs:
                    st.caption("Nothing saved yet.")
                for f in favs:
                    c1, c2 = st.columns([5, 1])
                    icon = "🏠" if f["kind"] == "start" else "📍"
                    url = f"https://www.google.com/maps/search/?api=1&query={f['lat']},{f['lon']}"
                    c1.markdown(f"{icon} **{md_escape(f['label'])}**  \n[Open in Maps]({url})")
                    c2.button("🗑", key=f"delf_{f['id']}", on_click=delete_item, args=("favorites", f["id"]), help="Remove")
            with st.expander(f"🗺️ Saved routes ({len(routes)})"):
                if not routes:
                    st.caption("No saved routes yet.")
                for r in routes:
                    st.markdown(f"**{md_escape(r['title'])}**")
                    c1, c2 = st.columns([3, 1])
                    c1.button("Open", key=f"openr_{r['id']}", on_click=open_saved_route, args=(r["id"],))
                    c2.button("🗑", key=f"delr_{r['id']}", on_click=delete_item, args=("saved_routes", r["id"]), help="Remove")
            return

        st.caption("Sign in to save favorite locations and routes.")
        tab_in, tab_up = st.tabs(["Sign in", "Create account"])
        with tab_in:
            with st.form("signin_form"):
                email = st.text_input("Email", key="si_email")
                password = st.text_input("Password", type="password", key="si_pw")
                submitted = st.form_submit_button("Sign in", use_container_width=True)
            if submitted:
                ok, msg = sign_in(email.strip(), password)
                if ok:
                    st.rerun()
                st.error(msg)
        with tab_up:
            with st.form("signup_form"):
                email = st.text_input("Email", key="su_email")
                password = st.text_input("Password (min. 8 characters)", type="password", key="su_pw")
                submitted = st.form_submit_button("Create account", use_container_width=True)
            if submitted:
                if not EMAIL_RE.match(email.strip()):
                    st.error("Please enter a valid email address.")
                elif len(password) < 8:
                    st.error("Password must be at least 8 characters.")
                else:
                    ok, msg = sign_up(email.strip(), password)
                    if ok and st.session_state["auth"]:
                        st.rerun()
                    (st.success if ok else st.error)(msg)


render_sidebar()

# ---------------------------------------------------------
# PAGE HEADER
# ---------------------------------------------------------
st.title("📍 Route")
st.caption("Your Independent Local Travel & Navigation Assistant")

st.markdown("---")

# ---------------------------------------------------------
# 1. STARTING LOCATION SECTION
# ---------------------------------------------------------
st.subheader("1. Starting Point")

loc_option = st.radio(
    "How would you like to set your starting location?",
    [MANUAL, GPS],
    horizontal=True
)

start_coords = None
start_address_str = ""
saved_start = None

if loc_option == MANUAL:
    favs = st.session_state["favs"]
    if favs:  # only visible after login, when favorites exist
        pick = st.selectbox(
            "⭐ Use a saved location (optional):",
            options=list(range(len(favs) + 1)),
            format_func=lambda k: "— type an address instead —" if k == 0
            else f"{'🏠' if favs[k - 1]['kind'] == 'start' else '📍'} {favs[k - 1]['label']}",
        )
        saved_start = favs[pick - 1] if pick else None
    start_address_str = st.text_input(
        "Enter Detailed Location:",
        placeholder="e.g. Alsancak, Konak, Izmir",
        disabled=saved_start is not None,
    )
else:
    col_lat, col_lon = st.columns(2)
    with col_lat:
        lat_in = st.number_input("Latitude:", value=38.4237, format="%.6f")
    with col_lon:
        lon_in = st.number_input("Longitude:", value=27.1428, format="%.6f")
    start_coords = (lat_in, lon_in)

# ---------------------------------------------------------
# 2. ITINERARY CUSTOMIZATION
# ---------------------------------------------------------
st.markdown("---")
st.subheader("2. Customize Your Itinerary Stops")

stop_count = st.slider("Select Number of Stops:", min_value=2, max_value=5, value=3)

stops_config = []

for i in range(stop_count):
    st.write(f"**Stop {i+1} Configuration:**")
    c1, c2 = st.columns(2)
    with c1:
        cat = st.selectbox(f"Category for Stop {i+1}:", CATEGORIES, key=f"cat_{i}")
    with c2:
        dist = st.text_input(f"District / Area for Stop {i+1}:", placeholder="e.g. Konak", key=f"dist_{i}")

    stops_config.append({"category": cat, "district": clean(dist, 80)})


# ---------------------------------------------------------
# 3. ROUTE GENERATION LOGIC
# ---------------------------------------------------------
def build_points():
    """Resolves the start and every stop. Returns a list of points or None (after showing an error)."""
    start_name, city, country = "Your Custom Location", "", ""

    # Resolve Starting Coordinates
    try:
        if saved_start:
            lat, lon, start_name = float(saved_start["lat"]), float(saved_start["lon"]), saved_start["label"]
        elif loc_option == MANUAL:
            r = nominatim_search(start_address_str.strip(), limit=1)
            if not r:
                st.error("Could not locate your starting address. Please be more specific.")
                return None
            lat, lon = float(r[0]["lat"]), float(r[0]["lon"])
            start_name = place_name(r[0])
            city, country = area_info(r[0].get("address"))
        else:
            lat, lon = start_coords
    except requests.RequestException:
        st.error("Network error resolving starting point.")
        return None

    if not city:  # city/country help worldwide searches and AI picks
        try:
            city, country = area_info(reverse_geocode(round(lat, 5), round(lon, 5)).get("address"))
        except requests.RequestException:
            pass

    start = {"name": start_name, "lat": lat, "lon": lon, "city": city, "country": country}
    points = [{"name": f"Starting Point: {start_name}", "lat": lat, "lon": lon, "type": "Start"}]

    picks = gemini_picks(start, stops_config)  # {} when no Gemini key is set
    used = set()

    # Resolve Each Stop
    for idx, cfg in enumerate(stops_config):
        place = geocode_pick(start, picks[idx], cfg) if idx in picks else None
        if place is None:
            place = osm_pick(start, cfg, used)
        if place:
            used.add(place["name"].lower())
            points.append({
                "name": f"Stop {len(points)}: {place['name']} ({cfg['category']})",
                "lat": place["lat"],
                "lon": place["lon"],
                "type": cfg["category"],
            })
    return points


st.markdown("---")

if st.button("🚀 Generate My Custom Route", type="primary"):
    if loc_option == MANUAL and not saved_start and not start_address_str.strip():
        st.warning("Please enter a starting location.")
    else:
        with st.spinner("Fetching best local spots and calculating transit routes..."):
            pts = build_points()
        if pts is not None:
            if len(pts) > 1:
                st.session_state["route"] = {"id": str(uuid.uuid4()), "points": pts}
            else:
                st.session_state["route"] = None
                st.warning("No locations could be found for the specified criteria. Try refining your district or category names.")


# ---------------------------------------------------------
# DISPLAY RESULTS & TRANSIT TIMELINE
# ---------------------------------------------------------
def render_route(route):
    route_points = route["points"]
    logged_in = bool(st.session_state["auth"])

    st.success("🎉 Route Successfully Created!")

    total_distance = 0.0
    total_transit_time = 0
    google_coords = []

    for i in range(len(route_points)):
        pt = route_points[i]
        google_coords.append(f"{pt['lat']},{pt['lon']}")

        st.subheader(f"📍 {md_escape(pt['name'])}")

        if logged_in:  # small save control, only visible after login
            if i == 0:
                s1, s2 = st.columns([3, 1])
                s1.text_input("Save as", value=clean(pt["name"].replace("Starting Point: ", ""), 80),
                              key=f"lbl_{route['id']}", label_visibility="collapsed",
                              placeholder="Name, e.g. Home")
                s2.button("⭐ Save", key=f"fav_{route['id']}_{i}", on_click=save_favorite_cb, args=(i,))
            else:
                st.button("⭐ Save", key=f"fav_{route['id']}_{i}", on_click=save_favorite_cb, args=(i,))

        # Calculate legs between stops
        if i < len(route_points) - 1:
            next_pt = route_points[i+1]
            leg_dist = haversine_distance(pt['lat'], pt['lon'], next_pt['lat'], next_pt['lon'])
            walk, transit, drive = estimate_transit_times(leg_dist)

            total_distance += leg_dist
            total_transit_time += transit

            # Display Transit Metrics inside a styled container
            with st.container():
                st.info(
                    f"**Travel to next stop ({leg_dist:.2f} km):**\n\n"
                    f"🚌 **Public Transit:** ~{transit} min  |  "
                    f"🚶‍♂️ **Walking:** ~{walk} min  |  "
                    f"🚗 **Drive/Taxi:** ~{drive} min"
                )
                st.markdown("↓")

    # Final Summary Box
    st.markdown("---")
    st.write("### 📊 Route Summary")
    col1, col2, col3 = st.columns(3)
    col1.metric("Total Distance", f"{total_distance:.1f} km")
    col2.metric("Total Est. Transit Time", f"~{total_transit_time} min")
    col3.metric("Total Stops", f"{len(route_points)-1}")

    # Google Maps Link
    maps_url = "https://www.google.com/maps/dir/" + "/".join(google_coords)
    st.link_button("🗺️ Open Interactive Route in Google Maps", maps_url)

    if logged_in:
        st.markdown("---")
        default_title = clean(route_points[1]["name"].split(": ", 1)[-1].split(" (")[0], 40) + " route"
        r1, r2 = st.columns([3, 1])
        r1.text_input("Route name", value=default_title, key=f"rt_{route['id']}", label_visibility="collapsed")
        r2.button("💾 Save route", key=f"saver_{route['id']}", on_click=save_route_cb, type="primary")
    elif sb_enabled():
        st.caption("🔐 Sign in from the sidebar to save places and routes.")


if st.session_state["route"]:
    render_route(st.session_state["route"])
