"""
RouteGuide: AI-Powered Smart Multi-Stop Itinerary & Transit Planner
System Analysis and Design project (RG) - Streamlit prototype

Implements the report requirements:
  UC-01 Set starting location (browser GPS -> saved spots -> manual search)
  UC-02 Select stops (max. 5, BR-01)
  UC-03 AI popular pick (Gemini + Google Places verification)
  UC-04 Generate multi-stop itinerary (pairwise legs, Python sequencing, cache)
  UC-05 Compare transit vs driving (same stop order)
  UC-06 Personalized daily plan (interests, hours, pace, budget)
  UC-07 Open route in Google Maps (external export link)
  UC-08 Optional Google sign-in, saved places, favorite routes, settings (cloud storage)
  UC-09 International readiness: time zones, departure-time-aware transit, opening hours,
        km/mi units, worldwide currencies, map-data language, walking fallback
Guests stay stateless (st.session_state only); signed-in users are stored in Supabase.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import hmac
import html
import json
import logging
import math
import os
import re
import secrets as pysecrets
import time
import zlib
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time as dtime, timedelta, timezone
from itertools import permutations
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import requests
import streamlit as st
from streamlit_js_eval import get_geolocation, streamlit_js_eval

# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------
MAX_STOPS = 5                 # BR-01
MAX_RADIUS_KM = 15            # candidate venues must be near the anchor point
HTTP_TIMEOUT = 12
DRIVE_TRAFFIC_AWARE = True    # set False to save Routes API cost

# Optional pre-configured start points for every visitor, e.g.
# {"Taksim Square": "Taksim Square, Istanbul"}. Empty by default so the app works worldwide.
PRESET_SPOTS: dict[str, str] = {}

MAX_SPOTS = 20
MAX_FAVORITES = 20
LANGS = {"en": "English", "tr": "Türkçe", "de": "Deutsch", "fr": "Français",
         "es": "Español", "it": "Italiano"}
UI_LANGS = {"en": "English", "tr": "Türkçe"}
THEMES = ("light", "dark")
UNIT_KEYS = ("metric", "imperial")
UNIT_LABELS = {"metric": "Metric (km)", "imperial": "Imperial (mi)"}
PLACE_KEYS = ("id", "name", "address", "lat", "lng")
STOP_KEYS = PLACE_KEYS + ("rating", "reviews", "price", "type", "uri", "rationale",
                          "visit_minutes", "slot", "hours")

MAX_HISTORY = 30
AVATARS = {"compass": "Compass", "pin": "Pin", "map": "Map", "bus": "Bus", "train": "Train",
           "plane": "Plane", "bike": "Bike", "mountain": "Mountain", "sun": "Sun", "moon": "Moon",
           "camera": "Camera", "coffee": "Coffee", "leaf": "Leaf", "star": "Star",
           "heart": "Heart", "globe": "Globe"}
_AVATAR_SHAPES = {
    "compass": '<circle cx="12" cy="12" r="9"/><path d="M15.6 8.4l-2.1 5.1-5.1 2.1 2.1-5.1z"/>',
    "pin": '<path d="M12 21s-6.5-5.6-6.5-11a6.5 6.5 0 0 1 13 0c0 5.4-6.5 11-6.5 11z"/><circle cx="12" cy="10" r="2.4"/>',
    "map": '<path d="M3 6.5l6-2.5 6 2.5 6-2.5v13.5l-6 2.5-6-2.5-6 2.5z"/><path d="M9 4v13.5M15 6.5V20"/>',
    "bus": '<rect x="4" y="3.5" width="16" height="14" rx="3"/><path d="M4 11h16M8 21v-3.5M16 21v-3.5"/><circle cx="8" cy="14.3" r=".7"/><circle cx="16" cy="14.3" r=".7"/>',
    "train": '<rect x="5" y="3" width="14" height="14" rx="3"/><path d="M5 10.5h14M8 21l2-4M16 21l-2-4"/><circle cx="9" cy="13.8" r=".7"/><circle cx="15" cy="13.8" r=".7"/>',
    "plane": '<path d="M22 2L11 13"/><path d="M22 2l-7 20-4-9-9-4z"/>',
    "bike": '<circle cx="6" cy="16" r="3.5"/><circle cx="18" cy="16" r="3.5"/><path d="M6 16l4-8h5l3 8M10 8l1.5-3H14M9.2 12.5H15"/>',
    "mountain": '<path d="M3 19l6.5-11 4 6.5 2.5-4L21 19z"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2.5M12 19v2.5M2.5 12H5M19 12h2.5M5.3 5.3l1.8 1.8M16.9 16.9l1.8 1.8M5.3 18.7l1.8-1.8M16.9 7.1l1.8-1.8"/>',
    "moon": '<path d="M20 14.5A8.5 8.5 0 1 1 9.5 4a6.8 6.8 0 0 0 10.5 10.5z"/>',
    "camera": '<path d="M4 8h3l1.5-2.5h7L17 8h3a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1z"/><circle cx="12" cy="13" r="3.6"/>',
    "coffee": '<path d="M4 9h12v5a5 5 0 0 1-5 5H9a5 5 0 0 1-5-5z"/><path d="M16 10h2a2.5 2.5 0 0 1 0 5h-2M7 3.5V6M11 3.5V6"/>',
    "leaf": '<path d="M5 19c0-8 5-14 15-14 0 10-6 15-14 15"/><path d="M5 19c3-4 6-6 10-8"/>',
    "star": '<path d="M12 3l2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1L3.2 9.5l6.1-.9z"/>',
    "heart": '<path d="M12 20s-7.5-4.6-7.5-10A4.5 4.5 0 0 1 12 7a4.5 4.5 0 0 1 7.5 3c0 5.4-7.5 10-7.5 10z"/>',
    "globe": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18"/>',
}

AVATAR_COLORS = {
    "compass": ("#2f5bea", "#0ea5c6"), "pin": ("#ef4444", "#f97316"), "map": ("#10b981", "#0ea5c6"),
    "bus": ("#f59e0b", "#ef4444"), "train": ("#7c5cf0", "#2f5bea"), "plane": ("#0ea5e9", "#6366f1"),
    "bike": ("#22c55e", "#84cc16"), "mountain": ("#3b82f6", "#1e3a8a"), "sun": ("#fbbf24", "#f97316"),
    "moon": ("#6366f1", "#a855f7"), "camera": ("#ec4899", "#f43f5e"), "coffee": ("#b45309", "#f59e0b"),
    "leaf": ("#16a34a", "#4ade80"), "star": ("#facc15", "#f59e0b"), "heart": ("#f43f5e", "#ec4899"),
    "globe": ("#14b8a6", "#3b82f6"),
}

# label -> (Places query, default stay in minutes, best time of day)
CATEGORIES = {
    "Café": {"q": "best cafe", "stay": 45, "slot": "any"},
    "Restaurant": {"q": "restaurant", "stay": 60, "slot": "midday"},
    "Museum": {"q": "museum", "stay": 90, "slot": "morning"},
    "Park & nature": {"q": "park", "stay": 60, "slot": "any"},
    "Historical site": {"q": "historical landmark", "stay": 60, "slot": "morning"},
    "Shopping": {"q": "shopping", "stay": 60, "slot": "afternoon"},
    "Dessert": {"q": "dessert shop", "stay": 30, "slot": "afternoon"},
    "Viewpoint": {"q": "scenic viewpoint", "stay": 30, "slot": "evening"},
    "Bar": {"q": "bar", "stay": 60, "slot": "evening"},
}
SLOTS = {"any": "Any time", "morning": "Morning", "midday": "Midday",
         "afternoon": "Afternoon", "evening": "Evening"}
SLOT_WINDOWS = {"morning": (6 * 60, 12 * 60), "midday": (11 * 60 + 30, 14 * 60 + 30),
                "afternoon": (12 * 60, 18 * 60), "evening": (17 * 60, 23 * 60)}
VISIT_OPTIONS = [15, 30, 45, 60, 90, 120, 150, 180, 240]
DEFAULT_STAY = 45
PALETTE = ["#2f5bea", "#0ea5c6", "#7c5cf0", "#10b981", "#f59e0b"]
DEFAULT_PLAN_QUERIES = [
    "popular tourist attraction", "best restaurant", "best cafe", "museum", "park",
]
PACE_TARGET = {"Relaxed": "2-3", "Moderate": "3-4", "Packed": "4-5"}
BUDGETS = ["No preference", "Budget-friendly", "Mid-range", "Premium"]

# --------------------------------------------------------------------------
# UI Localization (EN / TR) - concise, scannable copy
# --------------------------------------------------------------------------
I18N = {
    "en": {
        "hero_sub": "Smart multi-stop routes with timed agendas, transit fares & drive comparison.",
        "chip_locate": "Locate", "chip_ai": "AI picks", "chip_agenda": "Timed agenda",
        "chip_compare": "Transit vs drive", "chip_world": "Worldwide", "chip_maps": "Maps export",
        "step1": "Where are you starting?", "step2": "Pick your stops", "step3": "Your day & route",
        "account_btn": "Account", "sign_in_btn": "Sign in", "app_btn": "Settings",
        "account_dlg": "Account & Settings",
        "tab_account": "Account", "tab_app": "App settings", "tab_favorites": "Favorites",
        "tab_history": "History", "tab_places": "Places",
        "synced_acc": "synced to your account", "session_only": "session only",
        "guest_info": "Browsing as guest. Sign in to sync your places, favorites and settings.",
        "choose_icon": "Profile icon",
        "icons_guest_hint": "Sign in to customize your profile icon.",
        "default_start": "Default starting address", "default_none": "None",
        "default_start_hint": "Loaded automatically on sign-in.",
        "save_account_prefs": "Save account preferences",
        "sign_out": "Sign out",
        "ui_lang_lbl": "Interface language", "theme_lbl": "Appearance",
        "theme_light": "Light", "theme_dark": "Dark",
        "units_lbl": "Distance units", "unit_metric": "Metric (km)", "unit_imperial": "Imperial (mi)",
        "map_lang_lbl": "Map data language",
        "app_settings_hint": "Applies to newly searched or added places.",
        "save_app_settings": "Save app settings",
        "settings_saved": "Settings saved.",
        "login_title": "Welcome to RouteGuide",
        "login_desc": "Sign in to **sync your places and favorite routes** across devices.",
        "continue_google": "Continue with Google",
        "google_new_tab": "Google opens in a new tab; continue there after signing in.",
        "login_not_setup": "Sign-in is not configured on this deployment.",
        "continue_guest": "Continue as guest",
        "guest_forget": "Guest data is cleared when the session ends.",
        "no_favs": "No favorites yet. Build a route and save it below.",
        "stops_from": "{n} stops · from {addr}", "load_plan": "Load & plan", "delete": "Delete",
        "no_hist": "Built routes appear here automatically.",
        "transit_short": "Transit {dur}", "drive_short": "Drive {dur}",
        "open_btn": "Open", "fav_btn": "Favorite", "clear_hist": "Clear history",
        "no_spots": "No saved places yet.",
        "use_as_start": "Use as start",
        "start_point": "Starting point", "tz_prefix": " · {tz}",
        "change_btn": "Change", "save_place_btn": "Save place", "name_lbl": "Name", "save_btn": "Save",
        "tab_my_loc": "My location", "tab_saved": "Saved", "tab_search": "Search",
        "gps_perm": "Allow location access to resolve your street address automatically.",
        "is_this_addr": "Is this your address?", "your_addr": "Your address",
        "use_this_addr": "Use this address", "another_addr": "Another address",
        "gps_noaddr": "Could not resolve a street address. Use the Search tab.",
        "try_loc_again": "Try location again",
        "gps_denied": "Location access denied. Type your address in the **Search** tab or pick a saved spot.",
        "use_my_loc": "Use my current location",
        "no_saved_yet": "No saved places yet.",
        "choose_spot": "Choose a spot", "use_this_spot": "Use this spot",
        "full_street_addr": "Full street address", "addr_ph": "Street, number, district, city",
        "find_addr": "Find address", "type_addr_warn": "Please type your street address.",
        "no_addr_found": "No address found. Include street, district and city.",
        "select_addr": "Select your address",
        "set_start_first": "Set a starting point first to add stops.",
        "stops_counter": "{n}/{max} stops",
        "limit_reached": "Limit reached ({max} stops max). Remove one to add another.",
        "stay_lbl": "Stay", "best_time_lbl": "Best time", "min_unit": "{m} min",
        "up_btn": "Up", "dn_btn": "Down", "rm_btn": "✕",
        "up_help": "Move up", "dn_help": "Move down", "rm_help": "Remove",
        "tab_ai_pick": "AI pick", "tab_daily_plan": "Daily plan",
        "venue_lbl": "Venue name or address", "venue_ph": "e.g. Kemeralti Bazaar, Konak, Izmir",
        "search_btn": "Search", "type_venue_warn": "Please type a venue name or address.",
        "loc_not_found": "Location not found. Try another spelling.",
        "select_venue": "Select venue", "add_itinerary": "Add to itinerary",
        "cat_lbl": "Category", "prefs_lbl": "Preferences (optional)",
        "prefs_ph": "e.g. quiet, vegetarian, scenic",
        "get_ai_rec": "Get AI recommendation", "finding_place": "Finding a verified place...",
        "no_results": "No results found. Try another category.",
        "ai_unavail": "AI recommendation unavailable right now. ({e})",
        "pick_of": "Pick {idx} of {total} · Google Maps verified",
        "why_badge": "AI Pick Reason", "add_btn": "Add", "next_pick": "Next pick",
        "no_more_picks": "No more picks. Try another category or search manually.",
        "plan_intro": "Describe your day; AI picks verified venues and builds the optimal schedule.",
        "interests_lbl": "Interests", "interests_ph": "e.g. history, street food, sea views",
        "avail_hours": "Available hours", "pace_lbl": "Pace", "budget_lbl": "Budget",
        "plan_my_day": "Plan my day", "building_plan": "Building your plan...",
        "no_plan_res": "No results found. Try different interests.",
        "sugg_unavail": "Suggestions unavailable right now. ({e})",
        "day_overview": "Day overview",
        "sel_visit_time": "Visit time: ~{dur} / {h} h (excl. travel)",
        "add_sel_build": "Add selected & build my day",
        "build_start_first": "Set a starting point and add stops to build your day.",
        "need_start_warn": "Please set a starting point first.",
        "need_stop_warn": "Add at least one stop first.",
        "date_lbl": "Date", "day_starts_at": "Day starts at",
        "tz_local": "Local time ({tz}).",
        "tz_fail": "Time zone unavailable; using current conditions.",
        "opt_checkbox": "Optimize stop order (shortest transit, open hours, time of day)",
        "build_my_day": "Build my day", "calc_spinner": "Calculating routes & agenda...",
        "sig_changed": "Inputs changed. Press **Build my day** to refresh your agenda and route.",
        "tab_agenda": "Daily agenda", "tab_route_cmp": "Route & compare",
        "travel_by": "Travel mode", "mode_transit": "Public transit", "mode_drive": "Driving",
        "day_begins": "Day begins", "end_of_day": "End of day",
        "runs_summary": "{start} → {end} · Total {dur}",
        "fits_hours": "Fits within {h} h",
        "over_hours": "Exceeds {h} h ({dur})",
        "unknown_legs": "Travel time unknown for leg(s) {legs} (counted as 0 min).",
        "add_ics": "Add to calendar (.ics)",
        "opt_route_hdr": "#### Optimized route",
        "depart_planned": "Times reflect your planned local departure.",
        "depart_past": "Planned time is in the past; using live conditions.",
        "depart_unavail": "Time zone unavailable; using live conditions.",
        "start_badge": "**Start** · {name}", "stop_n": "Stop {i} · {name}",
        "total_travel_hdr": "#### Total travel time", "faster_badge": "Faster", "unavailable": "unavailable",
        "faster_note": "{winner} is {dur} faster for this stop order.",
        "transit_unavail": "Total transit unavailable: no route for leg(s) {legs}.",
        "drive_unavail": "Driving duration unavailable{err}.",
        "est_fare_hdr": "Estimated public transit fare", "fare_unavail": "fare not available",
        "fare_incomplete": "missing fare for leg(s) {legs}",
        "fare_disclaimer": "Fares are Google Maps API estimates and may vary by ticket type.",
        "leg_by_leg": "#### Leg by leg",
        "open_leg_maps": "Open leg in Google Maps (transit)",
        "export_hdr": "#### Export", "open_gmaps": "Open in Google Maps",
        "gmaps_note": "Opens full multi-stop route in driving mode (use leg links above for transit).",
        "copy_link": "Copy link", "calc_in": "Calculated in {sec:.1f} s",
        "refresh_live": "Refresh live data", "refresh_help": "Clears cached legs for fresh times.",
        "save_this_plan": "##### Save this plan", "fav_name_lbl": "Favorite name", "save_as_fav": "Save as favorite",
        "reset_session": "Reset session",
        "swap_btn": "🔄",
        "swap_help": "Suggest a similar alternative nearby",
        "swap_done": "Replaced {old} with {new}.",
        "swap_none": "No suitable nearby alternative found.",
        "reorder_hdr": "↕️ Adjust stop order or swap a stop",
        "weather_indoor": "Indoor-friendly picks prioritized for this weather",
        "weather_pleasant": "Great weather for both indoor & outdoor stops",
        "step_prog_weather": "Checking weather forecast...",
        "step_prog_routes": "Scanning stops & transit routes...",
        "step_prog_traffic": "Checking traffic, walking & opening hours...",
        "step_prog_agenda": "Building your daily plan...",
        "step_prog_done": "Itinerary ready!",
        "plan_prog_1": "Analyzing your interests...",
        "plan_prog_2": "Checking weather & scanning nearby venues...",
        "plan_prog_3": "Curating your personalized day...",
        "plan_prog_done": "Suggestions ready!",
        "add_pdf": "📄 Download PDF Trip Card",
        "open_gmaps_short": "Open in Maps",
        "stops_short": "{n} stops",
        "maps_key_missing": "GOOGLE_MAPS_API_KEY is missing. Add it to Streamlit secrets and reload.",
        "gemini_missing": "GEMINI_API_KEY is not set: AI picks are disabled, manual search still works.",
        "retry_sync": "Retry loading my data",
        "msg_set_start_before": "Set a starting point before adding stops.",
        "msg_limit_stops": "Limit reached ({max} stops max). Remove one first.",
        "msg_already_stop": "“{name}” is already in your itinerary.",
        "msg_added_stop": "Added “{name}”.",
        "msg_removed_stop": "Removed “{name}”.",
        "msg_sel_one_venue": "Select at least one venue.",
        "msg_blocked_venues": "Added {added}/{total} venues (limit is {max} stops).",
        "msg_built_venues": "Added {added} venue(s). Building your day below.",
        "msg_no_problem_search": "Type your street address in the Search tab.",
        "msg_type_place_name": "Please type a name for this place.",
        "msg_spot_limit": "Max {max} saved places reached. Delete one first.",
        "msg_saved_where": "Saved “{name}” ({where}).",
        "where_account": "synced", "where_session": "session only",
        "msg_type_fav": "Please type a name for this favorite.",
        "msg_fav_limit": "Max {max} favorites reached. Delete one first.",
        "msg_loaded": "Loaded “{name}”.",
        "msg_hist_to_fav": "Added “{name}” to favorites.",
    },
    "tr": {
        "hero_sub": "Zamanlanmış günlük program, toplu taşıma ücretleri ve araç karşılaştırmalı akıllı rotalar.",
        "chip_locate": "Konum bul", "chip_ai": "YZ önerileri", "chip_agenda": "Saatli program",
        "chip_compare": "Taşıma vs Araç", "chip_world": "Dünya genelinde", "chip_maps": "Haritalar aktarımı",
        "step1": "Nereden başlıyorsunuz?", "step2": "Duraklarınızı seçin", "step3": "Gününüz ve rotanız",
        "account_btn": "Hesap", "sign_in_btn": "Giriş yap", "app_btn": "Ayarlar",
        "account_dlg": "Hesap ve Ayarlar",
        "tab_account": "Hesap", "tab_app": "Uygulama ayarları", "tab_favorites": "Favoriler",
        "tab_history": "Geçmiş", "tab_places": "Yerler",
        "synced_acc": "hesabınızla senkronize", "session_only": "yalnızca bu oturumda",
        "guest_info": "Misafir olarak geziniyorsunuz. Yerlerinizi, favorilerinizi ve ayarlarınızı saklamak için giriş yapın.",
        "choose_icon": "Profil ikonu",
        "icons_guest_hint": "Profil ikonunu giriş yaptıktan sonra özelleştirebilirsiniz.",
        "default_start": "Varsayılan başlangıç adresi", "default_none": "Yok",
        "default_start_hint": "Giriş yaptığınızda otomatik seçilir.",
        "save_account_prefs": "Hesap tercihlerini kaydet",
        "sign_out": "Çıkış yap",
        "ui_lang_lbl": "Arayüz dili", "theme_lbl": "Görünüm teması",
        "theme_light": "Aydınlık", "theme_dark": "Karanlık",
        "units_lbl": "Mesafe birimi", "unit_metric": "Metrik (km)", "unit_imperial": "İmperyal (mil)",
        "map_lang_lbl": "Harita verisi dili",
        "app_settings_hint": "Bundan sonra aranan veya eklenen yer adları için geçerlidir.",
        "save_app_settings": "Uygulama ayarlarını kaydet",
        "settings_saved": "Ayarlar kaydedildi.",
        "login_title": "RouteGuide'a Hoş Geldiniz",
        "login_desc": "**Yerlerinizi ve favori rotalarınızı** tüm cihazlarınızda saklamak için giriş yapın.",
        "continue_google": "Google ile devam et",
        "google_new_tab": "Google yeni sekmede açılır; giriş sonrası oradan devam edin.",
        "login_not_setup": "Bu dağıtımda Google ile giriş yapılandırılmamış.",
        "continue_guest": "Misafir olarak devam et",
        "guest_forget": "Oturum kapatıldığında misafir verileri silinir.",
        "no_favs": "Henüz favori yok. Bir rota oluşturup aşağıdan kaydedebilirsiniz.",
        "stops_from": "{n} durak · {addr}", "load_plan": "Yükle ve planla", "delete": "Sil",
        "no_hist": "Oluşturduğunuz rotalar burada otomatik görünür.",
        "transit_short": "Toplu taşıma {dur}", "drive_short": "Araç {dur}",
        "open_btn": "Aç", "fav_btn": "Favorile", "clear_hist": "Geçmişi temizle",
        "no_spots": "Henüz kayıtlı yer yok.",
        "use_as_start": "Başlangıç yap",
        "start_point": "Başlangıç noktası", "tz_prefix": " · {tz}",
        "change_btn": "Değiştir", "save_place_btn": "Yeri kaydet", "name_lbl": "Ad", "save_btn": "Kaydet",
        "tab_my_loc": "Konumum", "tab_saved": "Kayıtlılar", "tab_search": "Ara",
        "gps_perm": "Konum izni verin; koordinat yerine doğrudan sokak adresinizi bulalım.",
        "is_this_addr": "Adresiniz bu mu?", "your_addr": "Adresiniz",
        "use_this_addr": "Bu adresi kullan", "another_addr": "Başka bir adres",
        "gps_noaddr": "Sokak adresi çözümlenemedi. Lütfen Ara sekmesini kullanın.",
        "try_loc_again": "Konumu tekrar dene",
        "gps_denied": "Konum izni reddedildi. **Ara** sekmesine adres yazabilir veya kayıtlı yer seçebilirsiniz.",
        "use_my_loc": "Mevcut konumumu kullan",
        "no_saved_yet": "Henüz kayıtlı yer yok.",
        "choose_spot": "Bir nokta seçin", "use_this_spot": "Bu noktayı kullan",
        "full_street_addr": "Tam sokak adresi", "addr_ph": "Cadde/sokak, no, ilçe, şehir",
        "find_addr": "Adresi bul", "type_addr_warn": "Lütfen sokak adresinizi yazın.",
        "no_addr_found": "Adres bulunamadı. Sokak no, ilçe ve şehir ekleyip deneyin.",
        "select_addr": "Adresinizi seçin",
        "set_start_first": "Durak eklemek için önce başlangıç noktası belirleyin.",
        "stops_counter": "{n}/{max} durak",
        "limit_reached": "Durak sınırına ulaşıldı ({max}). Eklemek için birini kaldırın.",
        "stay_lbl": "Kalış süresi", "best_time_lbl": "En uygun zaman", "min_unit": "{m} dk",
        "up_btn": "Yukarı", "dn_btn": "Aşağı", "rm_btn": "✕",
        "up_help": "Yukarı taşı", "dn_help": "Aşağı taşı", "rm_help": "Kaldır",
        "tab_ai_pick": "YZ önerisi", "tab_daily_plan": "Günlük plan",
        "venue_lbl": "Mekân adı veya adres", "venue_ph": "örn. Kemeraltı Çarşısı, Konak, İzmir",
        "search_btn": "Ara", "type_venue_warn": "Lütfen bir mekân adı veya adres yazın.",
        "loc_not_found": "Konum bulunamadı. Farklı bir yazım deneyin.",
        "select_venue": "Mekânı seçin", "add_itinerary": "Rotaya ekle",
        "cat_lbl": "Kategori", "prefs_lbl": "Tercihler (isteğe bağlı)",
        "prefs_ph": "örn. sakin, vejetaryen, manzaralı",
        "get_ai_rec": "YZ önerisi al", "finding_place": "Doğrulanmış mekân aranıyor...",
        "no_results": "Sonuç bulunamadı. Başka bir kategori deneyin.",
        "ai_unavail": "YZ önerisi şu anda kullanılamıyor. ({e})",
        "pick_of": "Öneri {idx} / {total} · Google Haritalar onaylı",
        "why_badge": "YZ Seçim Nedeni", "add_btn": "Ekle", "next_pick": "Sonraki öneri",
        "no_more_picks": "Başka öneri kalmadı. Kategori değiştirin veya elle arayın.",
        "plan_intro": "Gününüzü tarif edin; YZ doğrulanmış mekânları seçip ideal programı kursun.",
        "interests_lbl": "İlgi alanları", "interests_ph": "örn. tarih, sokak lezzetleri, deniz manzarası",
        "avail_hours": "Uygun saat", "pace_lbl": "Tempo", "budget_lbl": "Bütçe",
        "plan_my_day": "Günümü planla", "building_plan": "Planınız hazırlanıyor...",
        "no_plan_res": "Sonuç bulunamadı. Farklı ilgi alanları deneyin.",
        "sugg_unavail": "Öneriler şu anda kullanılamıyor. ({e})",
        "day_overview": "Gün özeti",
        "sel_visit_time": "Ziyaret süresi: ~{dur} / {h} sa (ulaşım hariç)",
        "add_sel_build": "Seçilenleri ekle ve günümü oluştur",
        "build_start_first": "Gününüzü oluşturmak için başlangıç noktası ve duraklar ekleyin.",
        "need_start_warn": "Lütfen önce bir başlangıç noktası belirleyin.",
        "need_stop_warn": "Önce en az bir durak ekleyin.",
        "date_lbl": "Tarih", "day_starts_at": "Başlangıç saati",
        "tz_local": "Yerel saat ({tz}).",
        "tz_fail": "Saat dilimi alınamadı; mevcut koşullar kullanılıyor.",
        "opt_checkbox": "Durak sırasını optimize et (en kısa taşıma, açık saatler, uygun zaman)",
        "build_my_day": "Günümü oluştur", "calc_spinner": "Rotalar ve program hesaplanıyor...",
        "sig_changed": "Bilgiler değişti. Güncel program için **Günümü oluştur**'a basın.",
        "tab_agenda": "Günlük program", "tab_route_cmp": "Rota ve karşılaştır",
        "travel_by": "Ulaşım modu", "mode_transit": "Toplu taşıma", "mode_drive": "Araç",
        "day_begins": "Gününüz başlıyor", "end_of_day": "Günün sonu",
        "runs_summary": "{start} → {end} · Toplam {dur}",
        "fits_hours": "{h} sa içine sığıyor",
        "over_hours": "{h} saati aşıyor ({dur})",
        "unknown_legs": "{legs}. etap(lar) için süre bilinmiyor (0 dk sayıldı).",
        "add_ics": "Takvime ekle (.ics)",
        "opt_route_hdr": "#### Optimize edilmiş rota",
        "depart_planned": "Süreler planlanan yerel kalkış saatinize göredir.",
        "depart_past": "Planlanan saat geçmişte; canlı koşullar kullanıldı.",
        "depart_unavail": "Saat dilimi alınamadı; canlı koşullar kullanıldı.",
        "start_badge": "**Başlangıç** · {name}", "stop_n": "Durak {i} · {name}",
        "total_travel_hdr": "#### Toplam ulaşım süresi", "faster_badge": "Daha hızlı", "unavailable": "kullanılamıyor",
        "faster_note": "Bu sıra için {winner} {dur} daha hızlı.",
        "transit_unavail": "Toplam toplu taşıma hesaplanamadı: {legs}. etap(lar) için rota yok.",
        "drive_unavail": "Araç sürüş süresi şu anda kullanılamıyor{err}.",
        "est_fare_hdr": "Tahmini toplu taşıma ücreti", "fare_unavail": "ücret bilgisi yok",
        "fare_incomplete": "{legs}. etap(lar) için ücret eksik",
        "fare_disclaimer": "Ücretler Google Haritalar API tahminleridir; bilet türüne göre değişebilir.",
        "leg_by_leg": "#### Etap etap detaylar",
        "open_leg_maps": "Bu etabı Google Haritalar'da aç (toplu taşıma)",
        "export_hdr": "#### Dışa aktar", "open_gmaps": "Google Haritalar'da aç",
        "gmaps_note": "Tam rota araç modunda açılır (toplu taşıma için yukarıdaki etap bağlantılarını kullanın).",
        "copy_link": "Bağlantıyı kopyala", "calc_in": "{sec:.1f} sn içinde hesaplandı",
        "refresh_live": "Canlı verileri yenile", "refresh_help": "Önbelleği temizleyip güncel veri alır.",
        "save_this_plan": "##### Bu planı kaydet", "fav_name_lbl": "Favori adı", "save_as_fav": "Favori olarak kaydet",
        "reset_session": "Oturumu sıfırla",
        "swap_btn": "🔄",
        "swap_help": "Yakında benzer başka bir yer öner",
        "swap_done": "{old} yerine {new} önerildi.",
        "swap_none": "Yakında uygun başka bir alternatif bulunamadı.",
        "reorder_hdr": "↕️ Durak sırasını düzenle veya değiştir",
        "weather_indoor": "Bu hava durumu için kapalı mekânlara ağırlık veriliyor",
        "weather_pleasant": "Açık ve kapalı mekânlar için uygun hava",
        "step_prog_weather": "Hava durumu kontrol ediliyor...",
        "step_prog_routes": "Duraklar ve ulaşım rotaları taranıyor...",
        "step_prog_traffic": "Trafik, yürüyüş ve açılış saatleri kontrol ediliyor...",
        "step_prog_agenda": "Günlük plan oluşturuluyor...",
        "step_prog_done": "Günlük plan hazır!",
        "plan_prog_1": "İlgi alanlarınız analiz ediliyor...",
        "plan_prog_2": "Hava durumu ve yakındaki mekânlar taranıyor...",
        "plan_prog_3": "Kişisel gün planınız hazırlanıyor...",
        "plan_prog_done": "Öneriler hazır!",
        "add_pdf": "📄 PDF Gezi Kartını İndir",
        "open_gmaps_short": "Haritalar'da Aç",
        "stops_short": "{n} durak",
        "maps_key_missing": "GOOGLE_MAPS_API_KEY eksik. Streamlit secrets içine ekleyip yenileyin.",
        "gemini_missing": "GEMINI_API_KEY ayarlı değil: YZ önerileri kapalı, elle arama ve rota çalışır.",
        "retry_sync": "Verilerimi tekrar yükle",
        "msg_set_start_before": "Durak eklemeden önce başlangıç noktası belirleyin.",
        "msg_limit_stops": "Durak sınırına ulaşıldı ({max}). Önce birini kaldırın.",
        "msg_already_stop": "“{name}” zaten rotanızda mevcut.",
        "msg_added_stop": "“{name}” eklendi.",
        "msg_removed_stop": "“{name}” kaldırıldı.",
        "msg_sel_one_venue": "En az bir mekân seçin.",
        "msg_blocked_venues": "{added}/{total} mekân eklendi (sınır {max} durak).",
        "msg_built_venues": "{added} mekân eklendi. Gününüz aşağıda hazırlanıyor.",
        "msg_no_problem_search": "Ara sekmesine tam sokak adresinizi yazabilirsiniz.",
        "msg_type_place_name": "Lütfen bu yer için bir ad yazın.",
        "msg_spot_limit": "En fazla {max} yer kaydedilebilir. Önce birini silin.",
        "msg_saved_where": "“{name}” kaydedildi ({where}).",
        "where_account": "senkronize", "where_session": "oturumluk",
        "msg_type_fav": "Lütfen bu favori için bir ad yazın.",
        "msg_fav_limit": "En fazla {max} favori saklanabilir. Önce birini silin.",
        "msg_loaded": "“{name}” yüklendi.",
        "msg_hist_to_fav": "“{name}” favorilere eklendi.",
    },
}

CAT_LABELS = {
    "en": {k: k for k in CATEGORIES},
    "tr": {
        "Café": "Kafe", "Restaurant": "Restoran", "Museum": "Müze",
        "Park & nature": "Park ve doğa", "Historical site": "Tarihi mekân",
        "Shopping": "Alışveriş", "Dessert": "Tatlı", "Viewpoint": "Seyir noktası", "Bar": "Bar",
    },
}
SLOT_LABELS = {
    "en": SLOTS,
    "tr": {"any": "Her zaman", "morning": "Sabah", "midday": "Öğle",
           "afternoon": "Öğleden sonra", "evening": "Akşam"},
}
PACE_LABELS = {
    "en": {k: k for k in PACE_TARGET},
    "tr": {"Relaxed": "Sakin", "Moderate": "Dengeli", "Packed": "Yoğun"},
}
BUDGET_LABELS = {
    "en": {b: b for b in BUDGETS},
    "tr": {"No preference": "Fark etmez", "Budget-friendly": "Ekonomik",
           "Mid-range": "Orta düzey", "Premium": "Üst segment"},
}
AVATAR_LABELS = {
    "en": AVATARS,
    "tr": {
        "compass": "Pusula", "pin": "Konum", "map": "Harita", "bus": "Otobüs", "train": "Tren",
        "plane": "Uçak", "bike": "Bisiklet", "mountain": "Dağ", "sun": "Güneş", "moon": "Ay",
        "camera": "Kamera", "coffee": "Kahve", "leaf": "Yaprak", "star": "Yıldız",
        "heart": "Kalp", "globe": "Dünya",
    },
}

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("routeguide")


def _make_icon():
    try:
        from PIL import Image, ImageDraw
        size = 128
        grad = Image.new("RGBA", (size, size))
        px = grad.load()
        for y in range(size):
            for x in range(size):
                t = (x + y) / (2 * size - 2)
                px[x, y] = (int(30 + (14 - 30) * t), int(58 + (165 - 58) * t), int(138 + (198 - 138) * t), 255)
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius=30, fill=255)
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        img.paste(grad, (0, 0), mask)
        d = ImageDraw.Draw(img)
        cx, cy, r = 80, 48, 26
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill="white")
        d.polygon([(cx - 21, cy + 15), (cx + 21, cy + 15), (cx, cy + 52)], fill="white")
        d.ellipse((cx - 10, cy - 10, cx + 10, cy + 10), fill=(30, 100, 200, 255))
        d.ellipse((22, 88, 44, 110), fill="white")
        for x0 in (52, 64, 76):
            d.ellipse((x0, 96, x0 + 7, 103), fill=(255, 255, 255, 230))
        return img
    except Exception:
        return "🧭"


st.set_page_config(
    page_title="RouteGuide",
    page_icon=_make_icon(),
    layout="centered",
    initial_sidebar_state="collapsed",
)


def _secret(name: str, default=None):
    try:
        if name in st.secrets:
            return st.secrets[name]
    except Exception:
        pass
    return os.environ.get(name, default)


def _clean_key(v):
    return str(v).strip().strip("\"'").strip() if v else v


MAPS_KEY = _clean_key(_secret("GOOGLE_MAPS_API_KEY"))
GEMINI_KEY = _clean_key(_secret("GEMINI_API_KEY"))
GEMINI_MODEL = _secret("GEMINI_MODEL", "gemini-3.5-flash-lite")
# If the chosen model returns 404 (retired / not available to this project),
# the next ones are tried automatically.
GEMINI_FALLBACKS = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-3.5-flash"]
SUPABASE_URL = str(_secret("SUPABASE_URL") or "").strip().rstrip("/")
if SUPABASE_URL.endswith("/rest/v1"):
    SUPABASE_URL = SUPABASE_URL[: -len("/rest/v1")]
SUPABASE_KEY = _secret("SUPABASE_SERVICE_KEY")
# Sign-in is available only if the app has an [auth] section in its secrets (st.login, OIDC).
AUTH_MODE = str(_secret("AUTH_MODE", "builtin") or "builtin").strip().lower()
APP_URL = str(_secret("APP_URL", "") or "").strip()
if APP_URL:
    APP_URL = APP_URL.rstrip("/") + "/"
try:
    _AUTH_CFG = dict(_secret("auth") or {})
except Exception:
    _AUTH_CFG = {}
GOOGLE_CLIENT_ID = str(_AUTH_CFG.get("client_id", "")).strip()
GOOGLE_CLIENT_SECRET = str(_AUTH_CFG.get("client_secret", "")).strip()
COOKIE_SECRET = str(_AUTH_CFG.get("cookie_secret", "")).strip()
# CUSTOM_AUTH = the app's own Google sign-in (does not use Streamlit's auth routes or Authlib).
CUSTOM_AUTH = (AUTH_MODE == "custom" and APP_URL.startswith(("https://", "http://localhost"))
               and bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET and len(COOKIE_SECRET) >= 16))
AUTH_ENABLED = CUSTOM_AUTH or (AUTH_MODE != "custom" and hasattr(st, "login") and bool(_AUTH_CFG))


# --------------------------------------------------------------------------
# Styling & Creative Panoramic Watermark (Light / Dark mode, Frosted Panels)
# --------------------------------------------------------------------------
def build_css(dark: bool) -> str:
    if dark:
        vars_css = """
        :root {
          --rg-bg: #0b1120;
          --rg-panel: rgba(15, 23, 42, 0.91);
          --rg-panel-bd: rgba(56, 189, 248, 0.16);
          --rg-surface: #131c31;
          --rg-surface-2: #1b263f;
          --rg-text: #e2e8f0;
          --rg-muted: #94a3b8;
          --rg-border: #2a3958;
          --rg-accent: #60a5fa;
          --rg-accent-2: #22d3ee;
          --rg-shadow: 0 6px 20px rgba(0, 0, 0, .42);
          --rg-pip-off: #26344f;
          --rg-topbar-btn-bg: rgba(22, 32, 56, 0.92);
          --rg-topbar-btn-fg: #93c5fd;
          --rg-topbar-btn-bd: #3b82f6;
          --rg-why-bg: rgba(96, 165, 250, 0.12);
          --rg-why-bd: rgba(96, 165, 250, 0.34);
          --rg-why-fg: #dbeafe;
          --rg-alert-bg: rgba(30, 41, 59, 0.94);
          --rg-alert-bd: #3b4f75;
          --rg-hero-bg: radial-gradient(circle at 88% 10%, rgba(56,189,248,.22), transparent 45%),
                        linear-gradient(120deg, #0f172a 0%, #1e3a8a 55%, #0e7490 100%);
        }
        """
        dark_overrides = """
        .stApp, .stApp p, .stApp span, .stApp label, .stApp li,
        .stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp h5,
        [data-testid="stMarkdownContainer"] p,
        [data-testid="stMarkdownContainer"] li,
        [data-testid="stMarkdownContainer"] span {
          color: var(--rg-text);
        }
        [data-testid="stRadio"] label,
        [data-testid="stRadio"] label p,
        [data-testid="stRadio"] div[role="radiogroup"] label,
        [data-testid="stRadio"] div[role="radiogroup"] p,
        [data-baseweb="radio"] div,
        [data-baseweb="radio"] p,
        [data-testid="stCheckbox"] label,
        [data-testid="stCheckbox"] label p,
        [data-testid="stWidgetLabel"],
        [data-testid="stWidgetLabel"] p,
        [data-testid="stWidgetLabel"] span {
          color: var(--rg-text) !important;
        }
        [data-testid="stDialog"] [role="dialog"],
        [data-testid="stModal"] [role="dialog"] {
          background: var(--rg-surface) !important;
          color: var(--rg-text) !important;
          border: 1px solid var(--rg-border) !important;
        }
        [data-testid="stDialog"] label, [data-testid="stDialog"] p,
        [data-testid="stDialog"] h1, [data-testid="stDialog"] h2,
        [data-testid="stDialog"] h3, [data-testid="stDialog"] span {
          color: var(--rg-text) !important;
        }
        input, textarea,
        [data-baseweb="input"] > div,
        [data-baseweb="base-input"] > div,
        [data-baseweb="select"] > div,
        [data-baseweb="select"] span {
          background-color: var(--rg-surface-2) !important;
          color: var(--rg-text) !important;
          border-color: var(--rg-border) !important;
        }
        input::placeholder, textarea::placeholder { color: var(--rg-muted) !important; opacity: 1 !important; }
        [data-baseweb="popover"], [data-baseweb="menu"], [role="listbox"], [role="option"] {
          background-color: var(--rg-surface-2) !important;
          color: var(--rg-text) !important;
          border-color: var(--rg-border) !important;
        }
        [role="option"]:hover, [aria-selected="true"] {
          background-color: rgba(59, 130, 246, .20) !important;
        }
        [data-testid="stVerticalBlockBorderWrapper"] {
          border-color: var(--rg-border) !important;
          background: var(--rg-surface) !important;
        }
        [data-testid="stExpander"],
        [data-testid="stExpander"] details {
          background: var(--rg-surface) !important;
          border-color: var(--rg-border) !important;
        }
        [data-testid="stExpander"] summary,
        [data-testid="stExpander"] summary p,
        [data-testid="stExpander"] summary span,
        [data-testid="stExpander"] summary svg {
          color: var(--rg-text) !important;
          fill: var(--rg-text) !important;
        }
        [data-testid="stAlert"] {
          background-color: var(--rg-alert-bg) !important;
          color: var(--rg-text) !important;
          border: 1px solid var(--rg-alert-bd) !important;
        }
        [data-testid="stAlert"] p,
        [data-testid="stAlert"] span,
        [data-testid="stAlert"] strong,
        [data-testid="stAlert"] [data-testid="stMarkdownContainer"],
        [data-testid="stAlert"] [data-testid="stMarkdownContainer"] p {
          color: var(--rg-text) !important;
          background: transparent !important;
        }
        [data-testid="stCaptionContainer"], .stCaption,
        [data-testid="stCaptionContainer"] p,
        [data-testid="stCaptionContainer"] span {
          color: var(--rg-muted) !important;
        }
        [data-testid="stDivider"], hr { border-color: var(--rg-border) !important; }
        button[data-baseweb="tab"], button[data-baseweb="tab"] p { color: var(--rg-muted) !important; }
        button[data-baseweb="tab"][aria-selected="true"],
        button[data-baseweb="tab"][aria-selected="true"] p { color: var(--rg-accent) !important; }
        [data-testid^="stBaseButton-secondary"],
        [data-testid="stBaseLinkButton-secondary"],
        [data-testid="stBaseButton-secondaryFormSubmit"] {
          background: var(--rg-surface-2) !important;
          color: var(--rg-text) !important;
          border-color: var(--rg-border) !important;
        }
        [data-testid^="stBaseButton-secondary"] p,
        [data-testid^="stBaseButton-secondary"] span,
        [data-testid="stBaseLinkButton-secondary"] p,
        [data-testid="stBaseLinkButton-secondary"] span,
        [data-testid="stBaseButton-secondaryFormSubmit"] p {
          color: var(--rg-text) !important;
        }
        [data-testid^="stBaseButton-secondary"]:hover,
        [data-testid="stBaseButton-secondaryFormSubmit"]:hover {
          background: rgba(59, 130, 246, .16) !important;
          border-color: var(--rg-accent) !important;
        }
        [data-testid="stPopover"] > div { background: var(--rg-surface) !important; color: var(--rg-text) !important; }
        [data-testid="stStatusWidget"],
        [data-testid="stStatusWidget"] p,
        [data-testid="stStatusWidget"] span {
          background: var(--rg-surface) !important;
          color: var(--rg-text) !important;
          border-color: var(--rg-border) !important;
        }
        """
    else:
        vars_css = """
        :root {
          --rg-bg: #f6f8fc;
          --rg-panel: rgba(255, 255, 255, 0.92);
          --rg-panel-bd: rgba(203, 213, 225, 0.72);
          --rg-surface: #ffffff;
          --rg-surface-2: #f8fafc;
          --rg-text: #15233b;
          --rg-muted: #52627a;
          --rg-border: #e1e8f5;
          --rg-accent: #2f5bea;
          --rg-accent-2: #0ea5c6;
          --rg-shadow: 0 4px 16px rgba(16, 42, 76, .06);
          --rg-pip-off: #e3e9f4;
          --rg-topbar-btn-bg: rgba(255, 255, 255, 0.94);
          --rg-topbar-btn-fg: #2f5bea;
          --rg-topbar-btn-bd: #2f5bea;
          --rg-why-bg: linear-gradient(90deg, rgba(47,91,234,.08), rgba(14,165,198,.07));
          --rg-why-bd: rgba(47, 91, 234, 0.24);
          --rg-why-fg: #1e3a8a;
          --rg-alert-bg: #eef4ff;
          --rg-alert-bd: #bfdbfe;
          --rg-hero-bg: radial-gradient(circle at 88% 10%, rgba(255,255,255,.24), transparent 42%),
                        linear-gradient(120deg, #1e3a8a 0%, #2f5bea 52%, #0ea5c6 100%);
        }
        """
        dark_overrides = """
        .stApp, .stApp p, .stApp span, .stApp label, .stApp li,
        .stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp h5,
        [data-testid="stMarkdownContainer"] p,
        [data-testid="stMarkdownContainer"] li,
        [data-testid="stMarkdownContainer"] span {
          color: var(--rg-text);
        }
        [data-testid="stRadio"] label,
        [data-testid="stRadio"] label p,
        [data-testid="stRadio"] div[role="radiogroup"] label,
        [data-testid="stRadio"] div[role="radiogroup"] p,
        [data-baseweb="radio"] div,
        [data-baseweb="radio"] p,
        [data-testid="stCheckbox"] label,
        [data-testid="stCheckbox"] label p,
        [data-testid="stWidgetLabel"],
        [data-testid="stWidgetLabel"] p,
        [data-testid="stWidgetLabel"] span {
          color: var(--rg-text) !important;
        }
        [data-testid="stDialog"] [role="dialog"],
        [data-testid="stModal"] [role="dialog"] {
          background: var(--rg-surface) !important;
          color: var(--rg-text) !important;
          border: 1px solid var(--rg-border) !important;
        }
        [data-testid="stDialog"] label, [data-testid="stDialog"] p,
        [data-testid="stDialog"] h1, [data-testid="stDialog"] h2,
        [data-testid="stDialog"] h3, [data-testid="stDialog"] span {
          color: var(--rg-text) !important;
        }
        input, textarea,
        [data-baseweb="input"] > div,
        [data-baseweb="base-input"] > div,
        [data-baseweb="select"] > div,
        [data-baseweb="select"] span {
          background-color: var(--rg-surface-2) !important;
          color: var(--rg-text) !important;
          border-color: var(--rg-border) !important;
        }
        input::placeholder, textarea::placeholder { color: var(--rg-muted) !important; opacity: 1 !important; }
        [data-baseweb="popover"], [data-baseweb="menu"], [role="listbox"], [role="option"] {
          background-color: var(--rg-surface-2) !important;
          color: var(--rg-text) !important;
          border-color: var(--rg-border) !important;
        }
        [role="option"]:hover, [aria-selected="true"] {
          background-color: rgba(59, 130, 246, .20) !important;
        }
        [data-testid="stVerticalBlockBorderWrapper"] {
          border-color: var(--rg-border) !important;
          background: var(--rg-surface) !important;
        }
        [data-testid="stExpander"],
        [data-testid="stExpander"] details {
          background: var(--rg-surface) !important;
          border-color: var(--rg-border) !important;
        }
        [data-testid="stExpander"] summary,
        [data-testid="stExpander"] summary p,
        [data-testid="stExpander"] summary span,
        [data-testid="stExpander"] summary svg {
          color: var(--rg-text) !important;
          fill: var(--rg-text) !important;
        }
        [data-testid="stAlert"] {
          background-color: var(--rg-alert-bg) !important;
          color: var(--rg-text) !important;
          border: 1px solid var(--rg-alert-bd) !important;
        }
        [data-testid="stAlert"] p,
        [data-testid="stAlert"] span,
        [data-testid="stAlert"] strong,
        [data-testid="stAlert"] [data-testid="stMarkdownContainer"],
        [data-testid="stAlert"] [data-testid="stMarkdownContainer"] p {
          color: var(--rg-text) !important;
          background: transparent !important;
        }
        [data-testid="stCaptionContainer"], .stCaption,
        [data-testid="stCaptionContainer"] p,
        [data-testid="stCaptionContainer"] span {
          color: var(--rg-muted) !important;
        }
        [data-testid="stDivider"], hr { border-color: var(--rg-border) !important; }
        button[data-baseweb="tab"], button[data-baseweb="tab"] p { color: var(--rg-muted) !important; }
        button[data-baseweb="tab"][aria-selected="true"],
        button[data-baseweb="tab"][aria-selected="true"] p { color: var(--rg-accent) !important; }
        [data-testid^="stBaseButton-secondary"],
        [data-testid="stBaseLinkButton-secondary"],
        [data-testid="stBaseButton-secondaryFormSubmit"] {
          background: var(--rg-surface-2) !important;
          color: var(--rg-text) !important;
          border-color: var(--rg-border) !important;
        }
        [data-testid^="stBaseButton-secondary"] p,
        [data-testid^="stBaseButton-secondary"] span,
        [data-testid="stBaseLinkButton-secondary"] p,
        [data-testid="stBaseLinkButton-secondary"] span,
        [data-testid="stBaseButton-secondaryFormSubmit"] p {
          color: var(--rg-text) !important;
        }
        [data-testid^="stBaseButton-secondary"]:hover,
        [data-testid="stBaseButton-secondaryFormSubmit"]:hover {
          background: rgba(59, 130, 246, .16) !important;
          border-color: var(--rg-accent) !important;
        }
        [data-testid="stPopover"] > div { background: var(--rg-surface) !important; color: var(--rg-text) !important; }
        [data-testid="stStatusWidget"],
        [data-testid="stStatusWidget"] p,
        [data-testid="stStatusWidget"] span {
          background: var(--rg-surface) !important;
          color: var(--rg-text) !important;
          border-color: var(--rg-border) !important;
        }
        """

    return f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
{vars_css}
.stApp {{ color: var(--rg-text); }}
.stApp, .stApp p, .stApp label, .stApp button, .stApp input, .stApp textarea, .stApp li,
.stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp h5 {{
  font-family: 'Inter', system-ui, -apple-system, 'Segoe UI', sans-serif;
}}
.block-container {{ padding: 4.1rem .9rem 3.5rem !important; max-width: 760px; }}
/* frosted-glass section cards so foreground text is always crisp over the map watermark */
.st-key-sec_start, .st-key-sec_stops, .st-key-sec_gen {{
  background: var(--rg-panel);
  backdrop-filter: blur(10px);
  -webkit-backdrop-filter: blur(10px);
  border: 1px solid var(--rg-panel-bd);
  border-radius: 18px;
  padding: 1.05rem 1.15rem 1.15rem;
  margin-bottom: 1rem;
  box-shadow: var(--rg-shadow);
}}
.st-key-sec_start {{ border-top: 3px solid #0ea5c6; }}
.st-key-sec_stops {{ border-top: 3px solid #4f46e5; }}
.st-key-sec_gen {{ border-top: 3px solid #f59e0b; }}
@media(max-width:640px) {{
  .st-key-sec_start, .st-key-sec_stops, .st-key-sec_gen {{ padding: .85rem .8rem .95rem; border-radius: 14px; }}
}}
/* hero */
.hero {{
  position: relative; overflow: hidden; border-radius: 18px; padding: 1.2rem 1.3rem 1rem;
  color: #fff; margin-bottom: 1rem; background: var(--rg-hero-bg);
  box-shadow: 0 10px 26px rgba(47, 91, 234, .22);
}}
.hero .brand {{ display: flex; align-items: center; gap: .8rem; margin-bottom: .75rem; }}
.hero .brand img {{ flex: none; width: 46px; height: 46px; }}
.hero .t {{ font-size: 1.8rem; font-weight: 500; letter-spacing: -.6px; line-height: 1.1; }}
.hero .t b {{ font-weight: 800; }}
.hero .s {{ opacity: .94; font-size: .92rem; margin-top: .2rem; color: #fff !important; }}
.hero .chips span {{
  display: inline-block; background: rgba(255,255,255,.16); border: 1px solid rgba(255,255,255,.38);
  border-radius: 999px; padding: .1rem .65rem; margin: 0 .35rem .35rem 0; font-size: .74rem; font-weight: 600;
  color: #fff !important;
}}
/* step headers */
.step {{
  display: flex; align-items: center; gap: .65rem; margin: .1rem 0 .7rem;
  font-size: 1.12rem; font-weight: 700; color: var(--rg-text);
}}
.step .n {{
  flex: none; width: 1.9rem; height: 1.9rem; border-radius: 9px; display: grid; place-items: center;
  color: #fff !important; font-weight: 700; font-size: .92rem; box-shadow: 0 3px 8px rgba(47,91,234,.25);
}}
/* keep small button rows side by side on phones */
div[data-testid="stHorizontalBlock"] {{ flex-wrap: nowrap !important; gap: .4rem !important; }}
div[data-testid="stColumn"], div[data-testid="column"] {{ min-width: 0 !important; flex: 1 1 0 !important; width: auto !important; }}
.stButton>button, .stLinkButton>a, .stDownloadButton>button {{ width: 100%; }}
[data-testid^="stBaseButton-secondary"], [data-testid="stBaseLinkButton-secondary"] {{
  border-radius: 10px !important; font-weight: 600 !important; border-color: rgba(47,91,234,.35) !important;
}}
[data-testid^="stBaseButton-secondary"]:hover {{
  background: rgba(47,91,234,.08) !important; border-color: var(--rg-accent) !important;
}}
button[kind="primary"], [data-testid="stBaseButton-primary"], [data-testid="stBaseLinkButton-primary"] {{
  background: linear-gradient(135deg, #2f5bea 0%, #0ea5c6 100%) !important; border: none !important;
  color: #fff !important; font-weight: 600 !important; border-radius: 10px !important;
  box-shadow: 0 4px 12px rgba(47,91,234,.28);
}}
button[kind="primary"] p, [data-testid="stBaseButton-primary"] p, [data-testid="stBaseLinkButton-primary"] p {{
  color: #fff !important;
}}
button[kind="primary"]:hover, [data-testid="stBaseButton-primary"]:hover, [data-testid="stBaseLinkButton-primary"]:hover {{
  filter: brightness(1.07);
}}
[data-testid="stBaseButton-secondaryFormSubmit"] {{
  border: 1.5px solid var(--rg-accent) !important; color: var(--rg-accent) !important;
  background: var(--rg-surface) !important; font-weight: 600 !important; border-radius: 10px !important;
}}
div[data-baseweb="tab-highlight"] {{ background: linear-gradient(90deg, #2f5bea, #0ea5c6) !important; height: 3px !important; }}
button[data-baseweb="tab"] {{ font-weight: 600; }}
/* account & quick toggles bar (top right) */
.st-key-topbar {{
  flex-direction: row !important; justify-content: flex-end !important; align-items: center !important;
  gap: .45rem !important; margin: -.3rem 0 .5rem;
}}
.avatar {{ display: block; line-height: 0; border-radius: 50%; box-shadow: 0 2px 8px rgba(16,42,76,.28); }}
.st-key-topbar > div {{ width: auto !important; }}
.st-key-topbar button {{
  width: auto !important; padding: .15rem .85rem !important; border-radius: 999px !important;
  font-weight: 600 !important; background: var(--rg-topbar-btn-bg) !important;
  border: 1.5px solid var(--rg-topbar-btn-bd) !important; color: var(--rg-topbar-btn-fg) !important;
  min-height: 2.05rem !important;
}}
.st-key-topbar button p, .st-key-topbar button span {{ color: inherit !important; }}
.st-key-topbar .st-key-tb_theme button, .st-key-topbar .st-key-tb_lang button {{
  padding: .15rem .6rem !important; font-size: .82rem !important;
  border-color: var(--rg-border) !important; color: var(--rg-text) !important;
}}
.st-key-topbar .st-key-open_login button {{
  background: linear-gradient(135deg, #2f5bea, #0ea5c6) !important;
  color: #fff !important; border: none !important;
}}
.st-key-topbar .st-key-open_login button p,
.st-key-topbar .st-key-open_login button span {{ color: #fff !important; }}
/* cards & AI rationale callout */
.sub {{ opacity: .78; font-size: .85rem; word-break: break-word; color: var(--rg-text); }}
.card {{
  display: flex; gap: .7rem; align-items: flex-start; border: 1px solid var(--rg-border);
  border-left: 4px solid var(--c); border-radius: 12px; padding: .6rem .8rem; margin-bottom: .45rem;
  background: linear-gradient(90deg, color-mix(in srgb, var(--c) 13%, var(--rg-surface)) 0%, var(--rg-surface) 72%);
  box-shadow: 0 1px 4px rgba(16, 42, 76, .08); color: var(--rg-text);
}}
.card .bd {{
  flex: none; min-width: 1.7rem; height: 1.7rem; border-radius: 8px; background: var(--c); color: #fff !important;
  display: grid; place-items: center; font-weight: 700; font-size: .78rem;
}}
.card .tx {{ min-width: 0; flex: 1; }}
.why-box {{
  display: flex; align-items: flex-start; gap: .5rem;
  background: var(--rg-why-bg); border: 1px solid var(--rg-why-bd);
  border-radius: 10px; padding: .48rem .72rem; margin: .15rem 0 .55rem;
  font-size: .86rem; line-height: 1.42; color: var(--rg-text);
}}
.why-tag {{
  flex: none; display: inline-flex; align-items: center; gap: .2rem;
  background: linear-gradient(135deg, #2f5bea, #0ea5c6); color: #fff !important;
  font-size: .68rem; font-weight: 700; letter-spacing: .3px; text-transform: uppercase;
  padding: .12rem .5rem; border-radius: 999px; margin-top: .08rem; white-space: nowrap;
}}
.summary-pill {{
  display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: .45rem;
  border: 1px solid var(--rg-border); border-radius: 11px; padding: .5rem .8rem; margin: .2rem 0 .6rem;
  background: var(--rg-surface-2); font-size: .86rem; font-weight: 600; color: var(--rg-text);
}}
.summary-pill .ok {{ color: #10b981; font-weight: 700; }}
.summary-pill .warn {{ color: #f59e0b; font-weight: 700; }}
.weather-pill {{
  display: inline-flex; flex-wrap: wrap; align-items: center; gap: .45rem;
  border: 1px solid rgba(14, 165, 198, 0.35); border-radius: 999px; padding: .35rem .85rem;
  margin: .15rem 0 .65rem; background: linear-gradient(90deg, rgba(14,165,198,.14), rgba(79,70,229,.10)); font-size: .82rem; font-weight: 600;
  color: var(--rg-text);
}}
.mobile-dock {{
  position: fixed; left: 50%; bottom: .75rem; transform: translateX(-50%);
  width: min(740px, calc(100vw - 1.5rem)); z-index: 999;
  display: flex; align-items: center; justify-content: space-between; gap: .7rem;
  padding: .58rem .85rem; border-radius: 16px;
  background: var(--rg-panel); border: 1px solid var(--rg-panel-bd);
  backdrop-filter: blur(12px); -webkit-backdrop-filter: blur(12px);
  box-shadow: 0 10px 28px rgba(15, 23, 42, .22);
  color: var(--rg-text); font-size: .86rem; font-weight: 600;
}}
.mobile-dock .dock-meta {{
  display: flex; flex-wrap: wrap; align-items: center; gap: .55rem; min-width: 0;
}}
.mobile-dock .dock-btn {{
  flex: none; text-decoration: none !important;
  background: linear-gradient(135deg, #2f5bea, #0ea5c6); color: #fff !important;
  padding: .42rem .9rem; border-radius: 999px; font-weight: 700; font-size: .82rem;
  white-space: nowrap; box-shadow: 0 2px 8px rgba(47, 91, 234, .32);
}}
@media (max-width: 640px) {{
  .mobile-dock {{
    bottom: 0; left: 0; transform: none; width: 100%; border-radius: 16px 16px 0 0;
    padding: .65rem .9rem calc(.65rem + env(safe-area-inset-bottom));
  }}
  .main .block-container {{ padding-bottom: 5.5rem !important; }}
}}
.startcard {{
  border-radius: 12px; padding: .7rem 1rem; margin-bottom: .5rem; border: 1px solid var(--rg-border);
  border-left: 4px solid #0ea5c6; color: var(--rg-text);
  background: linear-gradient(90deg, rgba(14,165,198,.15), rgba(47,91,234,.05) 80%);
}}
.startcard .lbl {{ font-size: .7rem; font-weight: 700; letter-spacing: .6px; text-transform: uppercase; opacity: .72; }}
.pips {{ display: flex; gap: .35rem; align-items: center; margin: .1rem 0 .65rem; }}
.pip {{ width: 100%; max-width: 56px; height: 7px; border-radius: 4px; background: var(--rg-pip-off); }}
.pip.on {{ background: var(--c); }}
.pips .cnt {{ margin-left: .4rem; font-weight: 600; font-size: .85rem; white-space: nowrap; color: var(--rg-text); }}
.daycard {{
  border-radius: 12px; padding: .7rem 1rem; margin: .2rem 0 .8rem; border: 1px solid var(--rg-border);
  border-left: 4px solid #2f5bea; color: var(--rg-text);
  background: linear-gradient(90deg, rgba(47,91,234,.13), rgba(14,165,198,.05) 80%); font-size: .93rem;
}}
/* comparison + fare */
.cmp {{ display: flex; gap: .6rem; flex-wrap: wrap; margin: .4rem 0 .8rem; }}
.cmp .box {{
  flex: 1 1 140px; border: 1px solid var(--rg-border); border-radius: 12px; padding: .7rem .8rem;
  background: var(--rg-surface); box-shadow: 0 1px 4px rgba(16, 42, 76, .08); color: var(--rg-text);
}}
.cmp .box.win {{
  border: 2px solid #0ea5c6;
  background: linear-gradient(135deg, rgba(14,165,198,.16), rgba(47,91,234,.07));
}}
.cmp .lbl {{ font-size: .82rem; opacity: .82; font-weight: 600; }}
.cmp .val {{ font-size: 1.35rem; font-weight: 700; line-height: 1.3; }}
.cmp .badge {{
  display: inline-block; margin-top: .2rem; font-size: .66rem; font-weight: 700; letter-spacing: .3px;
  padding: .05rem .5rem; border-radius: 999px; background: linear-gradient(135deg, #2f5bea, #0ea5c6);
  color: #fff !important; text-transform: uppercase;
}}
.fare {{
  border: 1px solid rgba(245,158,11,.35); border-left: 4px solid #f59e0b; border-radius: 12px;
  padding: .6rem .8rem; margin-bottom: .6rem; color: var(--rg-text);
  background: linear-gradient(90deg, rgba(245,158,11,.14), rgba(245,158,11,.03) 80%);
}}
.fare b {{ font-size: 1.15rem; }}
/* agenda timeline */
.tl {{ margin: .4rem 0 .8rem; }}
.tl-row {{ display: flex; gap: .55rem; }}
.tl-time {{
  flex: none; width: 3.1rem; text-align: right; font-weight: 700; font-size: .9rem;
  font-variant-numeric: tabular-nums; padding-top: .05rem; color: var(--rg-text);
}}
.tl-rail {{ flex: none; width: 16px; display: flex; flex-direction: column; align-items: center; }}
.tl-dot {{
  flex: none; width: 12px; height: 12px; border-radius: 50%; background: var(--c);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--c) 24%, transparent); margin-top: .2rem;
}}
.tl-dot.sm {{ width: 7px; height: 7px; margin-top: .35rem; box-shadow: none; opacity: .6; }}
.tl-line {{ flex: 1; width: 2px; min-height: 12px; background: linear-gradient(#2f5bea, #0ea5c6); opacity: .35; }}
.tl-body {{ flex: 1; min-width: 0; padding-bottom: .65rem; }}
.tl-card {{
  border-radius: 12px; padding: .55rem .8rem; border: 1px solid var(--rg-border);
  border-left: 4px solid var(--c); box-shadow: 0 1px 4px rgba(16, 42, 76, .08); color: var(--rg-text);
  background: linear-gradient(90deg, color-mix(in srgb, var(--c) 13%, var(--rg-surface)) 0%, var(--rg-surface) 72%);
}}
.tl-card .ttl {{ font-weight: 700; }}
.tl-travel {{ font-size: .84rem; opacity: .88; padding: .1rem 0 .1rem .1rem; color: var(--rg-text); }}
.tl-end {{ font-weight: 700; color: var(--rg-text); }}
{dark_overrides}
</style>
"""


LOGO_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96" viewBox="0 0 48 48">'
    '<defs><linearGradient id="g" x1="8" y1="6" x2="40" y2="42" gradientUnits="userSpaceOnUse">'
    '<stop offset="0" stop-color="#1e3a8a"/><stop offset="0.55" stop-color="#2f5bea"/>'
    '<stop offset="1" stop-color="#0ea5c6"/></linearGradient></defs>'
    '<rect x="1" y="1" width="46" height="46" rx="14" fill="#ffffff"/>'
    '<path d="M24 8c-5.8 0-10.4 4.5-10.4 10.2 0 7.4 10.4 17.3 10.4 17.3s10.4-9.9 10.4-17.3C34.4 12.5 29.8 8 24 8z" fill="url(#g)"/>'
    '<circle cx="24" cy="18.2" r="4" fill="#ffffff"/>'
    '<path d="M9 41.5c4.6-3.4 9.2-2.4 13-5.8" stroke="url(#g)" stroke-width="3" stroke-linecap="round" fill="none"/>'
    '<circle cx="9" cy="41.5" r="2.7" fill="url(#g)"/></svg>'
)
LOGO_B64 = base64.b64encode(LOGO_SVG.encode()).decode()


def build_bg_css(dark: bool) -> str:
    """Large panoramic travel-map watermark (1200x900 seamless canvas) with varied landmarks."""
    primary = "#60a5fa" if dark else "#2f5bea"
    teal = "#22d3ee" if dark else "#0ea5c6"
    violet = "#a78bfa" if dark else "#7c5cf0"
    emerald = "#34d399" if dark else "#10b981"
    amber = "#fbbf24" if dark else "#f59e0b"
    center_dot = "#0b1120" if dark else "#f6f8fc"
    page_bg = "#0b1120" if dark else "#f6f8fc"
    tile_opacity = "0.34" if dark else "0.50"

    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="900" viewBox="0 0 1200 900" fill="none">'
        f'<g opacity="{tile_opacity}">'
        # Soft topographic contour rings (top-left & bottom-right)
        f'<g stroke="{teal}" stroke-width="2" opacity="0.14">'
        '<ellipse cx="160" cy="150" rx="120" ry="65" transform="rotate(-12 160 150)"/>'
        '<ellipse cx="160" cy="150" rx="85" ry="44" transform="rotate(-12 160 150)"/>'
        '<ellipse cx="160" cy="150" rx="48" ry="24" transform="rotate(-12 160 150)"/>'
        '<ellipse cx="1010" cy="740" rx="140" ry="78" transform="rotate(18 1010 740)"/>'
        '<ellipse cx="1010" cy="740" rx="95" ry="50" transform="rotate(18 1010 740)"/></g>'
        # Winding river across the whole canvas
        f'<path d="M0 620 C220 510 380 730 610 610 S960 440 1200 540" stroke="{teal}" stroke-width="52" stroke-linecap="round" opacity="0.10"/>'
        # Major curved avenues & roundabout
        f'<g stroke="{primary}" opacity="0.11" stroke-width="8" stroke-linecap="round">'
        '<path d="M90 0 C150 220 60 420 220 600 S310 790 90 900"/>'
        '<path d="M0 240 C260 190 470 310 680 210 S970 110 1200 240"/>'
        '<path d="M780 0 C720 190 860 360 760 540 S690 760 780 900"/>'
        '<path d="M0 780 C250 710 470 830 710 750 S1010 690 1200 780"/></g>'
        f'<circle cx="560" cy="260" r="36" stroke="{primary}" stroke-width="7" opacity="0.12"/>'
        # Subtle secondary street grid
        f'<g stroke="{primary}" opacity="0.06" stroke-width="3">'
        '<path d="M0 110 L1200 95"/><path d="M0 430 L1200 390"/>'
        '<path d="M350 0 L310 900"/><path d="M980 0 L1020 900"/></g>'
        # Dotted scenic itinerary paths connecting landmarks
        f'<path d="M130 730 C230 610 310 620 400 470 S540 310 560 260" stroke="{primary}" stroke-width="5.5" stroke-dasharray="2 16" stroke-linecap="round" opacity="0.34"/>'
        f'<path d="M560 260 C690 210 830 280 960 175 S1070 150 1120 110" stroke="{violet}" stroke-width="5.5" stroke-dasharray="2 16" stroke-linecap="round" opacity="0.30"/>'
        f'<path d="M400 470 C540 490 660 590 830 560 S970 670 1050 740" stroke="{emerald}" stroke-width="5" stroke-dasharray="2 16" stroke-linecap="round" opacity="0.28"/>'
        # Station / stop nodes
        f'<g fill="{center_dot}" stroke="{primary}" stroke-width="4.5" opacity="0.38">'
        '<circle cx="130" cy="730" r="10"/><circle cx="400" cy="470" r="10"/><circle cx="560" cy="260" r="11"/></g>'
        f'<circle cx="960" cy="175" r="9" fill="{center_dot}" stroke="{violet}" stroke-width="4.5" opacity="0.36"/>'
        f'<circle cx="830" cy="560" r="9" fill="{center_dot}" stroke="{emerald}" stroke-width="4.5" opacity="0.36"/>'
        # 1. Location Pin (top right)
        f'<g transform="translate(1070 70)" opacity="0.26">'
        f'<path d="M28 0C12.5 0 0 12.2 0 27.2C0 47 28 72 28 72S56 47 56 27.2C56 12.2 43.5 0 28 0Z" fill="{primary}"/>'
        f'<circle cx="28" cy="27" r="9" fill="{center_dot}"/></g>'
        # 2. Compass Rose (mid-left)
        f'<g transform="translate(145 360)" opacity="0.25">'
        f'<circle r="40" stroke="{violet}" stroke-width="4.5"/>'
        f'<path d="M0 -30L8 0L0 30L-8 0Z" fill="{violet}"/><path d="M0 -30L8 0H-8Z" fill="{primary}"/></g>'
        # 3. Bus icon (top-center-left)
        f'<g transform="translate(310 115)" stroke="{primary}" stroke-width="4.5" opacity="0.24">'
        '<rect x="0" y="0" width="76" height="48" rx="11"/><path d="M0 30H76"/>'
        '<rect x="10" y="8" width="16" height="14" rx="3"/><rect x="30" y="8" width="16" height="14" rx="3"/>'
        '<rect x="50" y="8" width="16" height="14" rx="3"/>'
        f'<circle cx="19" cy="51" r="6.5" fill="{center_dot}"/><circle cx="57" cy="51" r="6.5" fill="{center_dot}"/></g>'
        # 4. Metro badge (bottom-center)
        f'<g transform="translate(560 715)" opacity="0.24">'
        f'<circle r="28" stroke="{teal}" stroke-width="4.5"/>'
        f'<path d="M-11 10V-11L0 2L11 -11V10" stroke="{teal}" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round"/></g>'
        # 5. Airplane + dashed arc (top-right-center)
        f'<g transform="translate(860 95) rotate(-18)" opacity="0.24" stroke="{amber}" stroke-width="4" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M32 16L6 4L11 16L6 28Z"/><path d="M11 16H25"/></g>'
        # 6. Cafe cup (mid-center-right)
        f'<g transform="translate(970 365)" stroke="{amber}" stroke-width="4" stroke-linecap="round" opacity="0.23">'
        '<path d="M0 10H34V24C34 32 28 38 17 38C6 38 0 32 0 24Z"/><path d="M34 14H40C44 14 44 24 40 24H34"/>'
        '<path d="M10 0V5M22 0V5"/></g>'
        # 7. Park trees cluster (bottom-left)
        f'<g transform="translate(230 755)" stroke="{emerald}" stroke-width="4" stroke-linecap="round" opacity="0.24">'
        '<circle cx="18" cy="18" r="14"/><path d="M18 32V46"/><circle cx="44" cy="24" r="11"/><path d="M44 35V46"/></g>'
        # 8. Camera / viewpoint (center)
        f'<g transform="translate(640 430)" stroke="{violet}" stroke-width="4" stroke-linecap="round" opacity="0.22">'
        '<rect x="0" y="8" width="46" height="32" rx="7"/><path d="M12 8L16 2H30L34 8"/>'
        '<circle cx="23" cy="24" r="8"/></g>'
        '</g></svg>'
    )
    b64 = base64.b64encode(svg.encode()).decode()
    return (
        "<style>"
        f"html{{background:{page_bg}!important}}"
        "body{background:transparent!important}"
        ".stApp,[data-testid='stAppViewContainer'],[data-testid='stMain'],[data-testid='stHeader']{background:transparent!important}"
        "body::before{content:'';position:fixed;inset:0;z-index:-1;pointer-events:none;"
        f"background-image:url(data:image/svg+xml;base64,{b64});"
        "background-repeat:repeat;background-position:top left;background-size:960px 720px}"
        "@media(max-width:640px){body::before{background-size:640px 480px}}"
        "</style>"
    )


def hero_html() -> str:
    chips = "".join(f"<span>{T(k)}</span>" for k in (
        "chip_locate", "chip_ai", "chip_agenda", "chip_compare", "chip_world", "chip_maps"))
    return (
        f'<div class="hero"><div class="brand"><img alt="RouteGuide logo" src="data:image/svg+xml;base64,{LOGO_B64}"/>'
        f'<div><div class="t"><b>Route</b>Guide</div>'
        f'<div class="s">{T("hero_sub")}</div></div></div>'
        f'<div class="chips">{chips}</div></div>'
    )


def step_header(n: int, title: str, color: str = ""):
    grads = {1: ("#0ea5c6", "#2f5bea"), 2: ("#2f5bea", "#7c5cf0"), 3: ("#10b981", "#0ea5c6")}
    c1, c2 = grads.get(n, ("#2f5bea", "#0ea5c6"))
    st.markdown(f"<div class='step'><span class='n' style='background:linear-gradient(135deg,{c1},{c2})'>{n}</span>"
                f"{title}</div>", unsafe_allow_html=True)


def card_html(badge: str, name: str, lines: list[str], color: str) -> str:
    sub = "".join(f"<div class='sub'>{safe(x)}</div>" for x in lines if x)
    return (f"<div class='card' style='--c:{color}'><span class='bd'>{badge}</span>"
            f"<div class='tx'><b>{safe(name)}</b>{sub}</div></div>")


def why_html(rationale: str) -> str:
    if not rationale:
        return ""
    return (f"<div class='why-box'><span class='why-tag'>✨ {T('why_badge')}</span>"
            f"<span>{safe(rationale)}</span></div>")


def avatar_svg(key: str, size: int = 48) -> str:
    """Round, colourful profile badge: gradient disc, soft highlight, white glyph and sparkles."""
    c1, c2 = AVATAR_COLORS.get(key, AVATAR_COLORS["compass"])
    shapes = _AVATAR_SHAPES.get(key, _AVATAR_SHAPES["compass"])
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 48 48">'
        f'<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{c1}"/>'
        f'<stop offset="1" stop-color="{c2}"/></linearGradient>'
        '<radialGradient id="h" cx="0.3" cy="0.22" r="0.65"><stop offset="0" stop-color="#fff" stop-opacity="0.5"/>'
        '<stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient></defs>'
        '<circle cx="24" cy="24" r="23" fill="url(#g)"/><circle cx="24" cy="24" r="23" fill="url(#h)"/>'
        '<g transform="translate(11 11) scale(1.1)" fill="rgba(255,255,255,0.28)" stroke="#fff" '
        'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">' + shapes + '</g>'
        '<path d="M39 7l1.1 2.6 2.6 1.1-2.6 1.1L39 14.4l-1.1-2.6-2.6-1.1 2.6-1.1z" fill="#fff" opacity="0.9"/>'
        '<circle cx="9" cy="39" r="1.4" fill="#fff" opacity="0.7"/></svg>')


def avatar_img(key: str, size: int = 40) -> str:
    b64 = base64.b64encode(avatar_svg(key, size).encode()).decode()
    return f'<img alt="" width="{size}" height="{size}" src="data:image/svg+xml;base64,{b64}"/>'


def avatar_tile(key: str, selected: bool) -> str:
    return (f"<div class='avt{' on' if selected else ''}'>{avatar_img(key, 46)}"
            f"<span>{AVATARS[key]}</span></div>")


def avatar_grid_css(active_key: str, dark: bool) -> str:
    """Makes each avatar button itself display its SVG icon cleanly with zero 'Use' buttons."""
    base_bg = "#1b263f" if dark else "#ffffff"
    base_bd = "#2a3958" if dark else "#e1e8f5"
    hover_bg = "rgba(59, 130, 246, 0.16)" if dark else "#f3f7fd"
    act_bg = "rgba(59, 130, 246, 0.22)" if dark else "#eef4ff"
    act_bd = "#60a5fa" if dark else "#2f5bea"
    rules = [
        "[class*='st-key-ad_av_'] button {"
        f"background-color: {base_bg} !important; border: 1.5px solid {base_bd} !important;"
        "background-repeat: no-repeat !important; background-position: center 10px !important;"
        "background-size: 46px 46px !important; height: 86px !important; padding: 56px 4px 6px !important;"
        "border-radius: 12px !important; font-size: .72rem !important; font-weight: 600 !important;"
        "display: flex !important; align-items: flex-end !important; justify-content: center !important;"
        "transition: transform .12s ease, border-color .15s ease, box-shadow .15s ease !important;"
        "}",
        "[class*='st-key-ad_av_'] button:hover {"
        f"background-color: {hover_bg} !important; border-color: {act_bd} !important;"
        "transform: translateY(-1px);"
        "}",
    ]
    for k in AVATARS:
        b64 = base64.b64encode(avatar_svg(k, 46).encode()).decode()
        rules.append(f".st-key-ad_av_{k} button {{ background-image: url('data:image/svg+xml;base64,{b64}') !important; }}")
    if active_key in AVATARS:
        rules.append(
            f".st-key-ad_av_{active_key} button {{"
            f"border: 2px solid {act_bd} !important; background-color: {act_bg} !important;"
            "box-shadow: 0 0 0 3px rgba(47,91,234,.22) !important;"
            "}"
        )
    return "<style>" + "\n".join(rules) + "</style>"


# --------------------------------------------------------------------------
# Session state (stateless app: nothing leaves st.session_state, NFR-04)
# --------------------------------------------------------------------------
def empty_profile() -> dict:
    return {"spots": {}, "favorites": [], "history": [],
            "settings": {"units": "metric", "lang": "en", "ui_lang": "en",
                         "theme": "light", "avatar": "compass", "default_start": ""}}


DEFAULTS = dict(
    account_open=False,
    profile=empty_profile(), profile_email=None, welcome_shown=False, show_login=False, account_note="", sync_ok=True, tz_error=None,
    start=None, stops=[],
    gps_state="pending", gps_candidates=[], gps_no=0, gps_error="",
    start_results=[], start_search_no=0,
    stop_results=[], stop_search_no=0,
    ai_picks=[], ai_idx=0,
    plan=None, plan_no=0,
    result=None, gen_error=None,
    custom_user=None, token_checked=False, js_task=None, used_codes=[],
    optimize=True, day_hours=None, day_summary="", auto_generate=False,
    rejected_ids=[],
    cache={}, flash={},
)


def init_state():
    for k, v in DEFAULTS.items():
        if k not in st.session_state:
            st.session_state[k] = copy.deepcopy(v)


ss = st.session_state


def ui_lang() -> str:
    v = ss.get("profile", {}).get("settings", {}).get("ui_lang", "en")
    return v if v in UI_LANGS else "en"


def is_dark() -> bool:
    return ss.get("profile", {}).get("settings", {}).get("theme", "light") == "dark"


def T(key: str, **kw) -> str:
    txt = I18N[ui_lang()].get(key, I18N["en"].get(key, key))
    return txt.format(**kw) if kw else txt


def flash(channel: str, kind: str, msg: str):
    ss.flash[channel] = (kind, msg)


def show_flash(channel: str):
    item = ss.flash.pop(channel, None)
    if item:
        getattr(st, item[0])(item[1])


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------
def safe(text) -> str:
    """Escape external text for markdown/HTML ($ would start LaTeX)."""
    return html.escape(str(text or "")).replace("$", "&#36;")


def haversine_km(lat1, lng1, lat2, lng2) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def fmt_dur(sec: int) -> str:
    m = round(sec / 60)
    tr = ui_lang() == "tr"
    if m < 1:
        return "< 1 dk" if tr else "< 1 min"
    h, m = divmod(m, 60)
    if tr:
        if h and m:
            return f"{h} sa {m} dk"
        return f"{h} sa" if h else f"{m} dk"
    if h and m:
        return f"{h} h {m} min"
    return f"{h} h" if h else f"{m} min"


CURRENCY = {"TRY": "₺", "USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥", "CNY": "CN¥",
            "KRW": "₩", "INR": "₹", "CHF": "CHF ", "CAD": "CA$", "AUD": "A$", "NZD": "NZ$",
            "SEK": "kr ", "NOK": "kr ", "DKK": "kr ", "PLN": "zł ", "CZK": "Kč ",
            "HUF": "Ft ", "AED": "AED ", "SAR": "SAR ", "THB": "฿", "MXN": "MX$",
            "BRL": "R$", "SGD": "S$", "HKD": "HK$", "ZAR": "R "}
ZERO_DECIMALS = {"JPY", "KRW", "VND", "CLP", "ISK"}


def fmt_money(amount: float, cur: str) -> str:
    dec = 0 if cur in ZERO_DECIMALS else 2
    sym = CURRENCY.get(cur)
    return f"{sym}{amount:,.{dec}f}" if sym else f"{amount:,.{dec}f} {cur}"


def lang() -> str:
    return ss.profile.get("settings", {}).get("lang", "en")


def fmt_dist(meters) -> str:
    if meters is None:
        return ""
    if ss.profile.get("settings", {}).get("units") == "imperial":
        mi = meters / 1609.344
        return f"{int(meters * 3.281)} ft" if mi < 0.1 else f"{mi:.1f} mi"
    return f"{int(round(meters))} m" if meters < 1000 else f"{meters / 1000:.1f} km"


def local_tz():
    """Time zone of the start location (None if the lookup failed)."""
    name = (ss.start or {}).get("tz")
    try:
        return ZoneInfo(name) if name else None
    except Exception:
        return None


def local_now() -> datetime:
    tz = local_tz()
    return datetime.now(tz) if tz else datetime.now()


def week_min_of(dt: datetime) -> int:
    """Minutes since Sunday 00:00 (Google Places day numbering: 0 = Sunday)."""
    return ((dt.weekday() + 1) % 7) * 1440 + dt.hour * 60 + dt.minute


def bucket_iso(dt):
    """RFC3339 UTC departure time rounded up to 15 min (cache friendly).
    None means 'leave now' (naive or past times)."""
    if dt is None or dt.tzinfo is None:
        return None
    u = dt.astimezone(timezone.utc)
    if u < datetime.now(timezone.utc) + timedelta(minutes=1):
        return None
    u = u.replace(second=0, microsecond=0)
    u += timedelta(minutes=(-u.minute) % 15)
    return u.strftime("%Y-%m-%dT%H:%M:%SZ")


def hours_intervals(roh):
    """Places regularOpeningHours -> 'always' | [[open_wm, close_wm], ...] | None."""
    periods = (roh or {}).get("periods")
    if not periods:
        return None
    out = []
    for p in periods:
        o, c = p.get("open"), p.get("close")
        if not o:
            continue
        if not c:
            return "always"
        om = o.get("day", 0) * 1440 + o.get("hour", 0) * 60 + o.get("minute", 0)
        cm = c.get("day", 0) * 1440 + c.get("hour", 0) * 60 + c.get("minute", 0)
        if cm <= om:
            cm += 7 * 1440
        out.append([om, cm])
    return out or None


def open_status(hours, week_min: int, stay: int):
    """True / False, or None when Google has no opening hours for the place.
    Open means: already open at arrival with at least min(stay, 30) minutes left."""
    if not hours:
        return None
    if hours == "always":
        return True
    need = min(int(stay or 30), 30)
    for o, c in hours:
        for k in (-1, 0, 1):
            if o + k * 10080 <= week_min and week_min + need <= c + k * 10080:
                return True
    return False


def looks_like_coords(text) -> bool:
    return bool(re.fullmatch(r"\s*-?\d{1,3}(\.\d+)?\s*[,;]\s*-?\d{1,3}(\.\d+)?\s*", str(text or "")))


def short_address(addr: str) -> str:
    parts = [p.strip() for p in str(addr or "").split(",") if p.strip()]
    if not parts:
        return "Seçilen adres" if ui_lang() == "tr" else "Selected address"
    return parts[0] if (len(parts[0]) >= 6 or len(parts) == 1) else ", ".join(parts[:2])


def place_label(p: dict) -> str:
    name, addr = p.get("name") or "", p.get("address") or ""
    if not addr:
        return name
    return addr if (not name or addr.lower().startswith(name.lower())) else f"{name} — {addr}"


def snap(m) -> int:
    return min(VISIT_OPTIONS, key=lambda o: abs(o - int(m or DEFAULT_STAY)))


def slot_penalty(slot: str, minute: int) -> int:
    w = SLOT_WINDOWS.get(slot)
    return max(0, w[0] - minute, minute - w[1]) if w else 0


def maps_url(origin: dict, dests: list[dict], mode: str) -> str:
    p = {
        "api": "1",
        "origin": f"{origin['lat']},{origin['lng']}",
        "destination": f"{dests[-1]['lat']},{dests[-1]['lng']}",
        "travelmode": mode,
    }
    if len(dests) > 1:
        p["waypoints"] = "|".join(f"{d['lat']},{d['lng']}" for d in dests[:-1])
    return "https://www.google.com/maps/dir/?" + urlencode(p)


# --------------------------------------------------------------------------
# HTTP + error handling
# --------------------------------------------------------------------------
class ApiError(Exception):
    pass


class QuotaError(ApiError):
    pass


def friendly(e: Exception) -> str:
    if isinstance(e, QuotaError):
        return ("Servis kotası veya hız sınırına ulaşıldı. Girdileriniz ve alınan sonuçlar korundu; lütfen birazdan tekrar deneyin."
                if ui_lang() == "tr" else
                "The service quota or rate limit was reached. Your inputs and the "
                "results already retrieved are kept; please retry in a moment.")
    suffix = " Girdileriniz korundu; lütfen tekrar deneyin." if ui_lang() == "tr" else " Your inputs are kept; please retry."
    return f"{e}{suffix}"


def _http(method: str, url: str, **kw):
    last = None
    for attempt in range(2):
        try:
            r = requests.request(method, url, timeout=HTTP_TIMEOUT, **kw)
        except requests.RequestException:
            last = ApiError("Network error while contacting the service.")
            continue
        if r.status_code in (500, 502, 503, 504) and attempt == 0:
            time.sleep(0.4)
            continue
        return r
    raise last or ApiError("The service is unavailable.")


BILLING_HINT = ("Link a billing account to the Google Cloud project that owns this API key: "
                "Console > Billing > Link a billing account (choose your free-trial account), "
                "then wait a few minutes.")
API_NAMES = {"Places search": "Places API (New)", "Routes API": "Routes API",
             "Gemini": "Gemini API (Generative Language API)", "Geocoding API": "Geocoding API",
             "Time Zone API": "Time Zone API"}


def explain_google_error(r, what: str) -> str:
    """Turns a Google API error response into one precise sentence plus a fix."""
    try:
        body = r.json()
    except ValueError:
        body = {}
    err = body.get("error", {}) if isinstance(body, dict) else {}
    err = err if isinstance(err, dict) else {}
    status, msg = str(err.get("status", "")), str(err.get("message", ""))
    reason = ""
    for d in err.get("details") or []:
        if isinstance(d, dict) and d.get("reason"):
            reason = str(d["reason"])
            break
    low, api = msg.lower(), API_NAMES.get(what, what)
    project = ""
    for d in err.get("details") or []:
        meta = d.get("metadata") if isinstance(d, dict) else None
        if isinstance(meta, dict) and meta.get("consumer"):
            project = f" (key project: {str(meta['consumer']).replace('projects/', '')})"
            break
    if "billing" in low:
        hint = BILLING_HINT
    elif reason == "SERVICE_DISABLED" or "has not been used" in low or "is disabled" in low:
        hint = f'Enable "{api}" for this Google Cloud project (APIs & Services > Library).'
    elif reason == "API_KEY_SERVICE_BLOCKED" or "are blocked" in low:
        hint = (f'The API key is restricted and does not allow "{api}". Add it under '
                "Credentials > your key > API restrictions (for Places choose \"Places API (New)\").")
    elif reason == "API_KEY_INVALID" or "api key not valid" in low:
        hint = "The API key is wrong or deleted. Create a new key and update the app secrets."
    elif reason.startswith("API_KEY_") or "referer" in low or "ip address" in low:
        hint = "The key has an Application restriction. Set Application restrictions to None."
    elif what == "Gemini":
        hint = "Create a new key in Google AI Studio and update GEMINI_API_KEY."
    elif status == "PERMISSION_DENIED" or r.status_code == 403:
        hint = (f'Check that "{api}" is enabled, that the key allows it (Credentials > API restrictions) '
                "and that billing is linked to the project.")
    else:
        hint = ""
    head = f"{what}: Google says {status or r.status_code}" + (f" ({reason})" if reason else "") + project
    return f"{head}. {msg[:180]} {hint}".replace("  ", " ").strip()


def _raise_for(r, what: str):
    try:
        body = r.json()
    except ValueError:
        body = {}
    err = body.get("error", {}) if isinstance(body, dict) else {}
    if r.status_code == 429 or (isinstance(err, dict) and err.get("status") == "RESOURCE_EXHAUSTED"):
        raise QuotaError(f"{what}: quota exceeded.")
    if r.status_code >= 500:
        raise ApiError(f"{what}: service error ({r.status_code}).")
    raise ApiError(explain_google_error(r, what))


def _legacy_json(url: str, params: dict, what: str) -> dict:
    """Geocoding / Time Zone style APIs: HTTP 200 with a 'status' field."""
    r = _http("GET", url, params=params)
    try:
        data = r.json()
    except ValueError:
        raise ApiError(f"{what}: unreadable answer (HTTP {r.status_code}).")
    status = data.get("status")
    if status in ("OK", "ZERO_RESULTS"):
        return data
    msg = re.sub(r"\s*Learn more at \S+", "", str(data.get("error_message") or data.get("errorMessage") or ""))
    msg = re.sub(r"https://console\.cloud\.google\.com/\S+", "the Google Cloud Console", msg)[:200]
    if status in ("OVER_QUERY_LIMIT", "OVER_DAILY_LIMIT"):
        raise QuotaError(f"{what}: quota exceeded.")
    hint = ""
    if status == "REQUEST_DENIED":
        if "billing" in msg.lower():
            hint = " " + BILLING_HINT
        else:
            hint = (f' Enable "{what}" for the project, allow it in the key\'s API restrictions '
                    "and make sure billing is linked.")
    raise ApiError(f"{what}: Google says {status}. {msg}{hint}".replace("  ", " ").strip())


# --------------------------------------------------------------------------
# Google Places (New) / Geocoding / Routes
# --------------------------------------------------------------------------
PLACES_URL = "https://places.googleapis.com/v1/places:searchText"
FIELDS_LEAN = "places.id,places.displayName,places.formattedAddress,places.location"
FIELDS_RICH = (FIELDS_LEAN + ",places.rating,places.userRatingCount,places.priceLevel,"
               "places.googleMapsUri,places.primaryTypeDisplayName,places.regularOpeningHours")
PRICE = {"PRICE_LEVEL_FREE": "Free", "PRICE_LEVEL_INEXPENSIVE": "$",
         "PRICE_LEVEL_MODERATE": "$$", "PRICE_LEVEL_EXPENSIVE": "$$$",
         "PRICE_LEVEL_VERY_EXPENSIVE": "$$$$"}


def _norm_place(p: dict):
    loc = p.get("location") or {}
    if p.get("id") is None or loc.get("latitude") is None:
        return None
    return {
        "id": p["id"],
        "name": (p.get("displayName") or {}).get("text", "Unnamed place"),
        "address": p.get("formattedAddress", ""),
        "lat": loc["latitude"], "lng": loc["longitude"],
        "rating": p.get("rating"), "reviews": p.get("userRatingCount"),
        "price": PRICE.get(p.get("priceLevel")),
        "type": (p.get("primaryTypeDisplayName") or {}).get("text"),
        "uri": p.get("googleMapsUri"),
        "hours": hours_intervals(p.get("regularOpeningHours")),
    }


def places_search(query: str, bias: dict | None = None, radius_m: int = 20000,
                  n: int = 5, rich: bool = False) -> list[dict]:
    cache = ss.cache.setdefault("places", {})
    key = (query.lower(), round(bias["lat"], 3) if bias else None,
           round(bias["lng"], 3) if bias else None, radius_m, n, rich, lang())
    if key in cache:
        return cache[key]
    body = {"textQuery": query, "pageSize": n, "languageCode": lang()}
    if bias:
        body["locationBias"] = {"circle": {
            "center": {"latitude": bias["lat"], "longitude": bias["lng"]},
            "radius": float(radius_m)}}
    r = _http("POST", PLACES_URL, json=body, headers={
        "Content-Type": "application/json", "X-Goog-Api-Key": MAPS_KEY,
        "X-Goog-FieldMask": FIELDS_RICH if rich else FIELDS_LEAN})
    if r.status_code != 200:
        _raise_for(r, "Places search")
    out = [p for p in (_norm_place(x) for x in r.json().get("places", [])) if p]
    cache[key] = out
    return out


def reverse_geocode_candidates(lat: float, lng: float, n: int = 4) -> list[dict]:
    """Street addresses near a GPS point. The user always gets addresses, never coordinates."""
    url = "https://maps.googleapis.com/maps/api/geocode/json"

    def fetch(extra: dict) -> list:
        params = {"latlng": f"{lat},{lng}", "key": MAPS_KEY, "language": lang(), **extra}
        return _legacy_json(url, params, "Geocoding API").get("results") or []

    results = fetch({"result_type": "street_address|premise|subpremise|route"}) or fetch({})
    out, seen = [], set()
    for r in results:
        addr = str(r.get("formatted_address") or "").strip()
        loc = (r.get("geometry") or {}).get("location") or {}
        if (not addr or addr in seen or "plus_code" in (r.get("types") or []) or looks_like_coords(addr)
                or re.match(r"^[A-Z0-9]{4,}\+[A-Z0-9]{2,}", addr) or "lat" not in loc or "lng" not in loc):
            continue
        seen.add(addr)
        out.append({"id": r.get("place_id") or f"addr{len(out)}", "name": short_address(addr),
                    "address": addr, "lat": loc["lat"], "lng": loc["lng"]})
        if len(out) >= n:
            break
    return out


def lookup_tz(lat: float, lng: float) -> str:
    """IANA time zone of a coordinate (Google Time Zone API), cached per session."""
    cache = ss.cache.setdefault("tz", {})
    key = (round(lat, 1), round(lng, 1))
    if key in cache:
        return cache[key]
    data = _legacy_json("https://maps.googleapis.com/maps/api/timezone/json",
                        {"location": f"{lat},{lng}", "timestamp": int(time.time()), "key": MAPS_KEY},
                        "Time Zone API")
    if not data.get("timeZoneId"):
        raise ApiError("Time Zone API: no time zone found for this location.")
    cache[key] = data["timeZoneId"]
    return cache[key]


ROUTES_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"


def fetch_leg(a: dict, b: dict, mode: str, key: str, depart: str | None = None) -> dict:
    """One pairwise leg (TRANSIT / DRIVE / WALK). Pure function: thread-safe, no Streamlit state."""
    if haversine_km(a["lat"], a["lng"], b["lat"], b["lng"]) < 0.03:
        return {"status": "ok", "seconds": 0, "fare": None, "meters": 0}
    transit = mode == "TRANSIT"
    body = {
        "origin": {"location": {"latLng": {"latitude": a["lat"], "longitude": a["lng"]}}},
        "destination": {"location": {"latLng": {"latitude": b["lat"], "longitude": b["lng"]}}},
        "travelMode": mode, "languageCode": "en-US", "units": "METRIC",
    }
    if mode == "DRIVE" and DRIVE_TRAFFIC_AWARE:
        body["routingPreference"] = "TRAFFIC_AWARE"
    use_departure = bool(depart) and (transit or (mode == "DRIVE" and DRIVE_TRAFFIC_AWARE))
    if use_departure:
        body["departureTime"] = depart
    mask = "routes.duration,routes.distanceMeters"
    if transit:
        mask += ",routes.travelAdvisory.transitFare"
    headers = {"Content-Type": "application/json", "X-Goog-Api-Key": key,
               "X-Goog-FieldMask": mask}
    r = _http("POST", ROUTES_URL, json=body, headers=headers)
    if r.status_code == 400 and use_departure:      # e.g. date too far ahead: use "now"
        body.pop("departureTime", None)
        r = _http("POST", ROUTES_URL, json=body, headers=headers)
    if r.status_code == 404:
        return {"status": "no_route"}
    if r.status_code != 200:
        _raise_for(r, "Routes API")
    routes = r.json().get("routes") or []
    if not routes or not routes[0].get("duration"):
        return {"status": "no_route"}
    seconds = int(float(str(routes[0]["duration"]).rstrip("s")))
    fare = None
    if transit:
        tf = (routes[0].get("travelAdvisory") or {}).get("transitFare")
        if tf and tf.get("currencyCode"):
            amount = int(tf.get("units", 0) or 0) + (tf.get("nanos", 0) or 0) / 1e9
            fare = {"amount": amount, "currency": tf["currencyCode"]}
    return {"status": "ok", "seconds": seconds, "fare": fare,
            "meters": int(routes[0].get("distanceMeters", 0) or 0)}


def leg_key(a, b, mode, dep=None):
    return f"{a['lat']:.5f},{a['lng']:.5f}>{b['lat']:.5f},{b['lng']:.5f}|{mode}|{dep or 'now'}"


def ensure_legs(items: list[tuple], mode: str) -> list[dict]:
    """items = [(origin, destination, departure_iso_or_None), ...].
    Leg-level session cache (NFR-01): only uncached origin/destination/mode/time legs are
    requested, in parallel to stay within the 3 s target (NFR-03)."""
    cache = ss.cache.setdefault("legs", {})
    todo, seen = [], set()
    for a, b, dep in items:
        k = leg_key(a, b, mode, dep)
        if k not in cache and k not in seen:
            todo.append((k, a, b, dep))
            seen.add(k)
    errors = []
    if todo:
        with ThreadPoolExecutor(max_workers=min(8, len(todo))) as ex:
            futures = [(k, ex.submit(fetch_leg, a, b, mode, MAPS_KEY, dep)) for k, a, b, dep in todo]
            for k, f in futures:
                try:
                    cache[k] = f.result()
                except ApiError as e:
                    errors.append(e)
    if errors:
        raise next((e for e in errors if isinstance(e, QuotaError)), errors[0])
    return [cache[leg_key(a, b, mode, dep)] for a, b, dep in items]


# --------------------------------------------------------------------------
# Gemini (recommendation engine only; never used for routing)
# --------------------------------------------------------------------------
def gemini_json(prompt: str, system: str, temperature: float = 0.4):
    if not GEMINI_KEY:
        raise ApiError("Gemini API key is not configured.")
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": temperature,
                             "responseMimeType": "application/json"},
    }
    models = [GEMINI_MODEL] + [m for m in GEMINI_FALLBACKS if m != GEMINI_MODEL]
    r = None
    for model in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        r = _http("POST", url, json=body, headers={
            "Content-Type": "application/json", "x-goog-api-key": GEMINI_KEY})
        if r.status_code != 404:
            break
        log.warning("Gemini model %s returned 404, trying next", model)
    if r.status_code != 200:
        if r.status_code == 404:
            raise ApiError("Gemini: none of the configured models is available to this key. "
                           "Set GEMINI_MODEL in the app secrets.")
        _raise_for(r, "Gemini")
    try:
        parts = r.json()["candidates"][0]["content"]["parts"]
        text = "".join(p.get("text", "") for p in parts).strip()
        text = text.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        return json.loads(text)
    except (KeyError, IndexError, ValueError):
        raise ApiError("Gemini returned an unusable answer.")


REC_SYSTEM = (
    "You are the recommendation engine of RouteGuide, a travel itinerary planner. "
    "You receive JSON with a traveler's context and a list of VERIFIED candidate venues "
    "from Google Places. Choose ONLY from the candidates and refer to them by their "
    "'cid'. Never invent venues. Prefer strong ratings with many reviews, fit with the "
    "traveler's preferences, and convenience relative to the start and existing stops. "
    "Write every rationale in 1-2 plain sentences in the requested language. Respond with JSON only."
)



def fetch_weather(lat: float, lng: float, day, dep_hour: int) -> dict | None:
    """Free Open-Meteo hourly forecast (no API key). Returns None on error or >16d out."""
    cache = ss.cache.setdefault("weather", {})
    key = f"{round(lat, 3)},{round(lng, 3)},{day.isoformat()},{int(dep_hour)}"
    if key in cache:
        return cache[key]
    try:
        r = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": round(lat, 4),
                "longitude": round(lng, 4),
                "hourly": "temperature_2m,precipitation_probability,weather_code",
                "start_date": day.isoformat(),
                "end_date": day.isoformat(),
                "timezone": "auto",
            },
            timeout=5,
        )
        if r.status_code != 200:
            cache[key] = None
            return None
        h = r.json().get("hourly") or {}
        temps = h.get("temperature_2m") or []
        probs = h.get("precipitation_probability") or []
        codes = h.get("weather_code") or []
        idx = max(0, min(len(temps) - 1, int(dep_hour)))
        if not temps:
            cache[key] = None
            return None
        temp_c = float(temps[idx])
        precip = int(probs[idx]) if idx < len(probs) and probs[idx] is not None else 0
        code = int(codes[idx]) if idx < len(codes) and codes[idx] is not None else 0
        if code >= 95:
            cond, icon = "storm", "⛈️"
        elif precip >= 50 or code >= 51:
            cond, icon = "rain", "🌧️"
        elif temp_c >= 32:
            cond, icon = "hot", "🥵"
        elif temp_c <= 5:
            cond, icon = "cold", "🧥"
        elif code in (1, 2, 3):
            cond, icon = "cloudy", "⛅"
        else:
            cond, icon = "clear", "☀️"
        indoor_bias = cond in ("storm", "rain", "hot", "cold")
        out = {
            "temp_c": round(temp_c),
            "precip_prob": precip,
            "code": code,
            "condition": cond,
            "indoor_bias": indoor_bias,
            "icon": icon,
        }
        cache[key] = out
        return out
    except Exception:
        cache[key] = None
        return None


def weather_context() -> dict | None:
    if not ss.start:
        return None
    d = ss.get("day_date") or local_now().date()
    t = ss.get("day_start_time") or dtime(9, 0)
    return fetch_weather(ss.start["lat"], ss.start["lng"], d, t.hour)


def weather_pill_html(w: dict | None) -> str:
    if not w:
        return ""
    note = T("weather_indoor") if w["indoor_bias"] else T("weather_pleasant")
    return (f"<div class='weather-pill'><span>{w['icon']} {w['temp_c']}°C · %{w['precip_prob']}</span>"
            f"<span>· {safe(note)}</span></div>")


def gather_candidates(queries: list[str], anchor: dict, limit: int = 12) -> list[dict]:
    """Google Places candidates near the anchor, excluding places already used."""
    exclude = {s["id"] for s in ss.stops} | {ss.start["id"]} | set(ss.get("rejected_ids") or [])
    found: dict[str, dict] = {}
    for q in queries:
        for p in places_search(q, bias=anchor, radius_m=int(MAX_RADIUS_KM * 1000),
                               n=15, rich=True):
            if p["id"] in exclude or p["id"] in found:
                continue
            km = haversine_km(anchor["lat"], anchor["lng"], p["lat"], p["lng"])
            if km > MAX_RADIUS_KM:
                continue
            p = dict(p, km=round(km, 1))
            p["score"] = (p["rating"] or 0) * math.log10((p["reviews"] or 0) + 1)
            found[p["id"]] = p
    ranked = sorted(found.values(), key=lambda x: x["score"], reverse=True)[:limit]
    for i, p in enumerate(ranked, 1):
        p["cid"] = f"c{i}"
    return ranked


def candidate_payload(cands: list[dict]) -> list[dict]:
    return [{"cid": c["cid"], "name": c["name"], "type": c["type"], "rating": c["rating"],
             "reviews": c["reviews"], "price": c["price"], "address": c["address"],
             "km_from_anchor": c["km"]} for c in cands]


def ai_popular_picks(category_label: str, prefs: str) -> list[dict]:
    """UC-03: returns ranked, Places-verified picks (never unverified ones)."""
    anchor = ss.stops[-1] if ss.stops else ss.start
    cands = gather_candidates([CATEGORIES[category_label]["q"]], anchor)
    if not cands:
        return []
    out_lang = "Turkish" if ui_lang() == "tr" else "English"
    w = weather_context()
    w_rule = ("Prefer indoor venues (museums, cafes, covered spots) because weather is "
              f"{w['condition']} ({w['temp_c']}C, {w['precip_prob']}% precip) and mention weather fit in rationale."
              if w and w["indoor_bias"] else
              (f"Weather is {w['condition']} ({w['temp_c']}C); indoor and outdoor both work." if w else "unknown"))
    prompt = json.dumps({
        "task": f"Pick the 3 best '{category_label}' venues, best first.",
        "rationale_language": out_lang,
        "weather_guidance": w_rule,
        "traveler_preferences": prefs or "none given",
        "start": ss.start["address"] or ss.start["name"],
        "existing_stops": [s["name"] for s in ss.stops],
        "candidates": candidate_payload(cands),
        "output_format": {"picks": [{"cid": "<candidate cid>", "rationale": "<why>"}]},
    }, ensure_ascii=False)
    data = gemini_json(prompt, REC_SYSTEM)
    cmap = {c["cid"]: c for c in cands}
    picks = []
    for item in (data.get("picks") if isinstance(data, dict) else None) or []:
        c = cmap.get(str(item.get("cid")))
        if c and all(c["id"] != p["id"] for p in picks):
            picks.append(dict(c, rationale=str(item.get("rationale", ""))[:400],
                              visit_minutes=CATEGORIES[category_label]["stay"],
                              slot=CATEGORIES[category_label]["slot"]))
    return picks


def daily_plan(interests: str, hours: int, pace: str, budget: str, status_cb=None) -> dict:
    """UC-06: preference parsing (Gemini) -> Places candidates -> selection (Gemini)."""
    anchor = ss.start
    notice = None
    queries = DEFAULT_PLAN_QUERIES
    if status_cb:
        status_cb(T("plan_prog_1"))
    if interests.strip():
        data = gemini_json(json.dumps({
            "task": "Convert the traveler's interests into at most 4 short Google Places "
                    "text-search queries (max 5 words each), diverse and specific.",
            "interests": interests.strip(),
            "output_format": {"queries": ["..."]}}, ensure_ascii=False),
            "You turn travel interests into search queries. Respond with JSON only.")
        qs = [str(q) for q in (data.get("queries") if isinstance(data, dict) else None) or []]
        queries = qs[:4] or DEFAULT_PLAN_QUERIES
    else:
        notice = ("Tercih belirtilmedi: dengeli bir genel plan kullanıldı."
                  if ui_lang() == "tr" else
                  "No preferences given: a balanced general plan was used.")
    if status_cb:
        status_cb(T("plan_prog_2"))
    w = weather_context()
    if w and w["indoor_bias"] and not interests.strip():
        queries = ["museum", "cafe", "art gallery", "covered market"]
    cands = gather_candidates(queries, anchor, limit=15)
    if not cands:
        return {"picks": [], "summary": "", "notice": notice, "hours": hours, "weather": w}
    if status_cb:
        status_cb(T("plan_prog_3"))
    out_lang = "Turkish" if ui_lang() == "tr" else "English"
    w_rule = ("Prioritize indoor venues (museums, cafes, covered markets) because forecast is "
              f"{w['condition']} ({w['temp_c']}C, {w['precip_prob']}% precip) and explain weather fit in rationale."
              if w and w["indoor_bias"] else
              (f"Forecast is {w['condition']} ({w['temp_c']}C); balance indoor/outdoor venues." if w else "unknown"))
    prompt = json.dumps({
        "task": "Build a one-day plan from the candidates. Choose between 1 and 5 venues. "
                "Visiting order does not matter (routing is handled elsewhere).",
        "output_language": out_lang,
        "weather_guidance": w_rule,
        "interests": interests.strip() or "none given (balance categories)",
        "available_hours": hours,
        "pace": pace, "target_number_of_venues_for_pace": PACE_TARGET[pace],
        "budget": budget,
        "rules": "Total visit_minutes must fit within available hours, leaving about 20% "
                 "for travel. Respect the budget using each candidate's price level. Give every pick a 'slot' chosen from: morning, midday, afternoon, evening, any (e.g. museums in the morning, restaurants at midday or evening, viewpoints near sunset, bars in the evening).",
        "start": anchor["address"] or anchor["name"],
        "existing_stops": [s["name"] for s in ss.stops],
        "candidates": candidate_payload(cands),
        "output_format": {"summary": "<2 sentence overview>",
                          "picks": [{"cid": "<cid>", "rationale": "<why>",
                                     "visit_minutes": 60, "slot": "midday"}]},
    }, ensure_ascii=False)
    data = gemini_json(prompt, REC_SYSTEM)
    cmap = {c["cid"]: c for c in cands}
    picks = []
    for item in (data.get("picks") if isinstance(data, dict) else None) or []:
        c = cmap.get(str(item.get("cid")))
        if not c or any(c["id"] == p["id"] for p in picks):
            continue
        try:
            vm = max(15, min(240, int(item.get("visit_minutes", 60))))
        except (TypeError, ValueError):
            vm = 60
        slot = str(item.get("slot", "any")).lower()
        picks.append(dict(c, rationale=str(item.get("rationale", ""))[:400],
                          visit_minutes=snap(vm), slot=slot if slot in SLOTS else "any"))
    summary = str(data.get("summary", ""))[:500] if isinstance(data, dict) else ""
    return {"picks": picks[:5], "summary": summary, "notice": notice, "hours": hours, "weather": w}


# --------------------------------------------------------------------------
# Stop management (UC-02, BR-01)
# --------------------------------------------------------------------------
def add_stop(place: dict) -> tuple[bool, str]:
    if not ss.start:
        return False, T("msg_set_start_before")
    if len(ss.stops) >= MAX_STOPS:
        return False, T("msg_limit_stops", max=MAX_STOPS)
    for s in ss.stops:
        if s["id"] == place["id"] or haversine_km(s["lat"], s["lng"], place["lat"], place["lng"]) < 0.03:
            return False, T("msg_already_stop", name=place["name"])
    keep = ("id", "name", "address", "lat", "lng", "rating", "reviews", "price", "type",
            "uri", "rationale", "hours")
    stop = {k: place.get(k) for k in keep}
    stop["visit_minutes"] = snap(place.get("visit_minutes") or DEFAULT_STAY)
    stop["slot"] = place.get("slot") if place.get("slot") in SLOTS else "any"
    ss.stops.append(stop)
    return True, T("msg_added_stop", name=place["name"])


def cb_add_stop(place: dict, clear_ai: bool = False):
    ok, msg = add_stop(place)
    flash("stops", "success" if ok else "error", msg)
    if ok and clear_ai:
        ss.ai_picks, ss.ai_idx = [], 0


def cb_add_from_search():
    res = ss.stop_results
    idx = ss.get(f"stop_radio_{ss.stop_search_no}", 0)
    if res and 0 <= idx < len(res):
        cb_add_stop(res[idx])
        ss.stop_results = []


def cb_move(i: int, d: int):
    j = i + d
    if 0 <= j < len(ss.stops):
        ss.stops[i], ss.stops[j] = ss.stops[j], ss.stops[i]
        if ss.result and ss.start:
            ss.optimize = False
            recompute_result_from_sequence([ss.start] + list(ss.stops))




def ai_swap_stop(old: dict) -> dict | None:
    """Find one verified nearby alternative matching the old stop's vibe, slot, and weather."""
    rejected = list(ss.get("rejected_ids") or [])
    if old.get("id") and old["id"] not in rejected:
        rejected.append(old["id"])
    ss.rejected_ids = rejected[-40:]
    q = (old.get("type") or "popular place").replace("_", " ")
    cands = gather_candidates([q, "cafe museum landmark"], old, limit=10)
    if not cands:
        return None
    chosen = cands[0]
    rationale = ""
    if GEMINI_KEY:
        try:
            w = weather_context()
            out_lang = "Turkish" if ui_lang() == "tr" else "English"
            w_rule = (f"Weather is {w['condition']} ({w['temp_c']}C, {w['precip_prob']}% precip); "
                      f"{'favor indoor venues' if w['indoor_bias'] else 'outdoor/indoor both fine'}.") if w else "unknown"
            data = gemini_json(json.dumps({
                "task": f"Pick 1 best replacement for '{old['name']}' in the same area and time slot '{old.get('slot', 'any')}'.",
                "rationale_language": out_lang,
                "weather_guidance": w_rule,
                "candidates": candidate_payload(cands),
                "output_format": {"cid": "<cid>", "rationale": "<1-2 sentence why>"},
            }, ensure_ascii=False), REC_SYSTEM)
            cmap = {c["cid"]: c for c in cands}
            if isinstance(data, dict) and cmap.get(str(data.get("cid"))):
                chosen = cmap[str(data["cid"])]
                rationale = str(data.get("rationale", ""))[:400]
        except ApiError:
            pass
    keep = ("id", "name", "address", "lat", "lng", "rating", "reviews", "price", "type", "uri", "hours")
    new_stop = {k: chosen.get(k) for k in keep}
    new_stop["visit_minutes"] = snap(old.get("visit_minutes") or DEFAULT_STAY)
    new_stop["slot"] = old.get("slot") if old.get("slot") in SLOTS else "any"
    new_stop["rationale"] = rationale or old.get("rationale") or ""
    return new_stop


def cb_swap_stop(i: int):
    if not (0 <= i < len(ss.stops)):
        return
    old = ss.stops[i]
    try:
        alt = ai_swap_stop(old)
    except ApiError as e:
        flash("stops", "error", friendly(e))
        return
    if not alt:
        flash("stops", "warning", T("swap_none"))
        return
    ss.stops[i] = alt
    flash("stops", "success", T("swap_done", old=old["name"], new=alt["name"]))
    if ss.result and ss.start:
        recompute_result_from_sequence([ss.start] + list(ss.stops))


def cb_move_result(pos: int, delta: int):
    r = ss.result
    if not r or not r.get("ordered"):
        return
    seq = list(r["ordered"])
    j = pos + delta
    if not (1 <= pos < len(seq) and 1 <= j < len(seq)):
        return
    seq[pos], seq[j] = seq[j], seq[pos]
    ss.stops = list(seq[1:])
    ss.optimize = False
    recompute_result_from_sequence(seq)


def cb_swap_result_stop(pos: int):
    r = ss.result
    if not r or not r.get("ordered"):
        return
    seq = list(r["ordered"])
    if not (1 <= pos < len(seq)):
        return
    old = seq[pos]
    try:
        alt = ai_swap_stop(old)
    except ApiError as e:
        ss.gen_error = friendly(e)
        return
    if not alt:
        flash("stops", "warning", T("swap_none"))
        return
    seq[pos] = alt
    ss.stops = list(seq[1:])
    recompute_result_from_sequence(seq)

def cb_remove(i: int):
    if 0 <= i < len(ss.stops):
        name = ss.stops.pop(i)["name"]
        flash("stops", "info", T("msg_removed_stop", name=name))


def cb_add_plan_selection():
    plan = ss.plan
    if not plan:
        return
    chosen = [p for i, p in enumerate(plan["picks"]) if ss.get(f"plan_{ss.plan_no}_{i}")]
    if not chosen:
        flash("stops", "warning", T("msg_sel_one_venue"))
        return
    added, blocked = 0, 0
    for p in chosen:
        ok, _ = add_stop(p)
        if ok:
            added += 1
        else:
            blocked += 1
    if blocked:
        flash("stops", "error", T("msg_blocked_venues", added=added, total=len(chosen), max=MAX_STOPS))
    else:
        flash("stops", "success", T("msg_built_venues", added=added))
    if added:
        ss.auto_generate = True
    ss.plan = None


# --------------------------------------------------------------------------
# Accounts & persistence (UC-08): optional Google sign-in + Supabase storage
# --------------------------------------------------------------------------
GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
SESSION_DAYS = 30


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(txt: str) -> bytes:
    return base64.urlsafe_b64decode(txt + "=" * (-len(txt) % 4))


def sign_token(payload: dict, purpose: str, ttl: int) -> str:
    """Compact HMAC-signed token (state parameter and remember-me token)."""
    body = dict(payload, t=purpose, exp=int(time.time()) + ttl)
    raw = _b64(json.dumps(body, separators=(",", ":")).encode())
    key = hashlib.sha256(("routeguide|" + COOKIE_SECRET).encode()).digest()
    return raw + "." + _b64(hmac.new(key, raw.encode(), hashlib.sha256).digest())


def verify_token(token: str, purpose: str):
    try:
        raw, sig = str(token).split(".", 1)
        key = hashlib.sha256(("routeguide|" + COOKIE_SECRET).encode()).digest()
        good = _b64(hmac.new(key, raw.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, good):
            return None
        body = json.loads(_unb64(raw))
        if body.get("t") != purpose or int(body.get("exp", 0)) < time.time():
            return None
        return body
    except Exception:
        return None


def google_auth_url() -> str:
    state = sign_token({"n": pysecrets.token_urlsafe(8)}, "state", 600)
    return GOOGLE_AUTH_URL + "?" + urlencode({
        "client_id": GOOGLE_CLIENT_ID, "redirect_uri": APP_URL, "response_type": "code",
        "scope": "openid email profile", "state": state, "prompt": "select_account"})


def handle_oauth_callback():
    """Runs when Google sends the visitor back to APP_URL with ?code=...&state=..."""
    if not CUSTOM_AUTH:
        return
    qp = st.query_params
    code, state, err = qp.get("code"), qp.get("state"), qp.get("error")
    if not (code or err):
        return
    try:
        st.query_params.clear()
    except Exception:
        pass
    if err:
        ss.account_note = f"Google sign-in was cancelled or refused ({err})."
        return
    if not state or not verify_token(state, "state"):
        ss.account_note = "The sign-in link expired or is invalid. Please try again."
        return
    if code in ss.used_codes:
        return
    ss.used_codes.append(code)
    try:
        r = _http("POST", GOOGLE_TOKEN_URL, data={
            "grant_type": "authorization_code", "code": code, "redirect_uri": APP_URL,
            "client_id": GOOGLE_CLIENT_ID, "client_secret": GOOGLE_CLIENT_SECRET})
        data = r.json()
        if r.status_code != 200 or "access_token" not in data:
            raise ApiError(f"Google refused the sign-in ({data.get('error', 'error')}: "
                           f"{str(data.get('error_description', ''))[:120]}).")
        u = _http("GET", GOOGLE_USERINFO_URL, headers={"Authorization": f"Bearer {data['access_token']}"})
        info = u.json()
        email = str(info.get("email", "")).lower()
        if not email or info.get("email_verified") is False:
            raise ApiError("Your Google account has no verified e-mail address.")
        user = {"email": email, "name": str(info.get("name") or email)}
    except (ApiError, ValueError) as e:
        ss.account_note = f"Sign-in failed: {e}"
        return
    ss.custom_user = user
    ss.token_checked = True
    ss.js_task = ("set", sign_token(user, "session", SESSION_DAYS * 86400))


def restore_session():
    """Remember-me: reads the signed token from the browser's localStorage after a refresh."""
    if not CUSTOM_AUTH or ss.custom_user or ss.token_checked:
        return
    val = streamlit_js_eval(js_expressions="localStorage.getItem('rg_token') || 'none'", key="rg_read")
    if val is None:                      # the browser has not answered yet
        return
    ss.token_checked = True
    body = verify_token(val, "session") if val != "none" else None
    if body and body.get("email"):
        ss.custom_user = {"email": body["email"], "name": body.get("name") or body["email"]}


def run_js_task():
    task = ss.js_task
    if not (CUSTOM_AUTH and task):
        return
    kind, tok = task
    expr = (f"(localStorage.setItem('rg_token', {json.dumps(tok)}), 'ok')" if kind == "set"
            else "(localStorage.removeItem('rg_token'), 'ok')")
    if streamlit_js_eval(js_expressions=expr, key=f"rg_js_{kind}") == "ok":
        ss.js_task = None


def cb_logout():
    if CUSTOM_AUTH:
        ss.custom_user = None
        ss.token_checked = True
        ss.js_task = ("remove", None)
    else:
        st.logout()


def current_user():
    if AUTH_MODE == "custom":
        return ss.get("custom_user") if CUSTOM_AUTH else None
    if not AUTH_ENABLED:
        return None
    try:
        u = st.user
        if not getattr(u, "is_logged_in", False):
            return None
        email = getattr(u, "email", None)
        if not email or getattr(u, "email_verified", True) is False:
            return None
        return {"email": str(email).lower(), "name": str(getattr(u, "name", None) or email)}
    except Exception:
        return None


def storage_enabled() -> bool:
    return bool(SUPABASE_URL and SUPABASE_KEY)


def _sb_headers() -> dict:
    h = {"apikey": SUPABASE_KEY, "Content-Type": "application/json"}
    if not str(SUPABASE_KEY).startswith("sb_"):        # legacy JWT service_role key
        h["Authorization"] = f"Bearer {SUPABASE_KEY}"
    return h


def _ok_place(p) -> bool:
    return (isinstance(p, dict) and bool(p.get("name"))
            and isinstance(p.get("lat"), (int, float)) and isinstance(p.get("lng"), (int, float)))


def _num(v):
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 else None


def clean_route(f):
    """Validates a stored route (favorite or history entry). Returns None if unusable."""
    if not (isinstance(f, dict) and _ok_place(f.get("start")) and isinstance(f.get("stops"), list)):
        return None
    stops = []
    for st_ in f["stops"][:MAX_STOPS]:
        if _ok_place(st_):
            stop = {k: st_.get(k) for k in STOP_KEYS}
            stop["id"] = st_.get("id") or uuid.uuid4().hex[:10]
            stops.append(stop)
    start = {k: f["start"].get(k) for k in PLACE_KEYS}
    start["id"] = f["start"].get("id") or "start"
    return {"id": str(f.get("id") or uuid.uuid4().hex[:10])[:12],
            "name": str(f.get("name") or "Route")[:60],
            "created": str(f.get("created") or "")[:32], "start": start, "stops": stops,
            "optimize": bool(f.get("optimize", True)),
            "transit_sec": _num(f.get("transit_sec")), "driving_sec": _num(f.get("driving_sec")),
            "fare": str(f.get("fare") or "")[:40], "tz": str(f.get("tz") or "")[:40]}


def merge_profile(data) -> dict:
    """Validate whatever came back from storage; never trust it blindly."""
    prof = empty_profile()
    if not isinstance(data, dict):
        return prof
    spots = data.get("spots")
    if isinstance(spots, dict):
        for name, p in list(spots.items())[:MAX_SPOTS]:
            if _ok_place(p):
                key = str(name)[:40]
                prof["spots"][key] = {k: p.get(k) for k in PLACE_KEYS}
                prof["spots"][key]["id"] = p.get("id") or key
                if looks_like_coords(prof["spots"][key].get("address")):
                    prof["spots"][key]["address"] = ""
    for key, limit in (("favorites", MAX_FAVORITES), ("history", MAX_HISTORY)):
        items = data.get(key)
        if isinstance(items, list):
            for f in items[:limit]:
                route = clean_route(f)
                if route:
                    prof[key].append(route)
    cfg = data.get("settings")
    if isinstance(cfg, dict):
        if cfg.get("units") in UNIT_LABELS:
            prof["settings"]["units"] = cfg["units"]
        if cfg.get("lang") in LANGS:
            prof["settings"]["lang"] = cfg["lang"]
        if cfg.get("ui_lang") in UI_LANGS:
            prof["settings"]["ui_lang"] = cfg["ui_lang"]
        if cfg.get("theme") in THEMES:
            prof["settings"]["theme"] = cfg["theme"]
        if cfg.get("avatar") in AVATARS:
            prof["settings"]["avatar"] = cfg["avatar"]
        if isinstance(cfg.get("default_start"), str):
            prof["settings"]["default_start"] = cfg["default_start"][:40]
    return prof


def supabase_key_kind() -> str:
    """What kind of Supabase key was pasted: service_role / secret (correct) or anon / publishable (wrong)."""
    k = str(SUPABASE_KEY or "")
    if k.startswith("sb_secret_"):
        return "secret"
    if k.startswith("sb_publishable_"):
        return "publishable"
    if k.count(".") == 2:
        try:
            return str(json.loads(_unb64(k.split(".")[1])).get("role", "unknown"))
        except Exception:
            return "unknown"
    return "unknown"


GRANT_SQL = ("grant usage on schema public to service_role; "
             "grant select, insert, update, delete on table public.user_data to service_role;")


def sb_explain(r, action: str) -> str:
    try:
        body = r.json()
    except ValueError:
        body = {}
    body = body if isinstance(body, dict) else {}
    code, msg = str(body.get("code") or ""), str(body.get("message") or "")
    if r.status_code == 404 and (code == "PGRST205" or "schema cache" in msg.lower() or "relation" in msg.lower()):
        hint = ("The table user_data does not exist yet. In Supabase open SQL Editor, run the SQL from the "
                "README (create table user_data ...), then press Retry.")
    elif r.status_code == 404:
        hint = "SUPABASE_URL looks wrong. Use the Project URL, for example https://xxxx.supabase.co"
    elif r.status_code in (401, 403):
        kind = supabase_key_kind()
        if kind in ("anon", "publishable"):
            hint = (f"SUPABASE_SERVICE_KEY holds the public key ({kind}). Paste the service_role (legacy tab) "
                    "or the secret key instead.")
        elif "permission denied" in msg.lower():
            hint = (f"The key is fine (type: {kind}) but the role has no rights on the table. "
                    f"In Supabase SQL Editor run: {GRANT_SQL}")
        else:
            hint = f"SUPABASE_SERVICE_KEY is wrong (type: {kind}). Use the service_role or secret key of this project."
    else:
        hint = ""
    return f"Storage: could not {action} (HTTP {r.status_code}). {msg[:150]} {hint}".replace("  ", " ").strip()


def storage_check() -> str:
    if not storage_enabled():
        raise ApiError("Cloud storage is not configured (SUPABASE_URL / SUPABASE_SERVICE_KEY).")
    r = _http("GET", f"{SUPABASE_URL}/rest/v1/user_data", params={"select": "email", "limit": "1"},
              headers=_sb_headers())
    if r.status_code != 200:
        raise ApiError(sb_explain(r, "reach the table"))
    return f"the table user_data is reachable (key type: {supabase_key_kind()})."


def load_profile(email: str) -> dict:
    r = _http("GET", f"{SUPABASE_URL}/rest/v1/user_data",
              params={"email": f"eq.{email}", "select": "data"}, headers=_sb_headers())
    if r.status_code != 200:
        raise ApiError(sb_explain(r, "load your data"))
    rows = r.json()
    return merge_profile(rows[0].get("data") if rows else {})


def save_profile(email: str, profile: dict):
    body = {"email": email, "data": profile,
            "updated_at": datetime.now(timezone.utc).isoformat()}
    r = _http("POST", f"{SUPABASE_URL}/rest/v1/user_data", json=body, headers={
        **_sb_headers(), "Prefer": "resolution=merge-duplicates,return=minimal"})
    if r.status_code not in (200, 201, 204):
        raise ApiError(sb_explain(r, "save your data"))


def persist() -> bool:
    """Write the profile to cloud storage when signed in. Guests keep it in the session."""
    email = ss.profile_email
    if not email or not storage_enabled():
        return True
    if not ss.sync_ok:
        return False
    try:
        save_profile(email, ss.profile)
        return True
    except ApiError as e:
        flash("account", "error", f"Kept for this session, but cloud sync failed. {e}")
        return False


def apply_default_start():
    name = ss.profile["settings"].get("default_start")
    spot = ss.profile["spots"].get(name) if name else None
    if spot and not ss.start:
        set_start(dict(spot), "saved")


def sync_account():
    u = current_user()
    email = u["email"] if u else None
    if ss.profile_email == email:
        return
    ss.profile_email = email
    ss.account_note, ss.sync_ok = "", True
    if email and storage_enabled():
        try:
            ss.profile = load_profile(email)
            apply_default_start()
        except ApiError as e:
            ss.sync_ok = False
            ss.account_note = (f"Cloud storage is not ready. {e} Until this is fixed, places and favorites "
                               "are kept for this session only.")
    elif not email:
        ss.profile = empty_profile()


def cb_retry_sync():
    ss.profile_email = None


def cb_account_setting():
    cfg = ss.profile["settings"]
    chosen = ss.get("set_default")
    cfg["default_start"] = chosen if chosen in ss.profile["spots"] else ""
    persist()
    flash("account", "success", T("settings_saved"))


def cb_app_setting():
    cfg = ss.profile["settings"]
    if ss.get("set_ui_lang") in UI_LANGS:
        cfg["ui_lang"] = ss["set_ui_lang"]
    if ss.get("set_theme") in THEMES:
        cfg["theme"] = ss["set_theme"]
    if ss.get("set_units") in UNIT_KEYS:
        cfg["units"] = ss["set_units"]
    if ss.get("set_lang") in LANGS:
        cfg["lang"] = ss["set_lang"]
    persist()
    flash("account", "success", T("settings_saved"))


def cb_toggle_theme():
    cfg = ss.profile["settings"]
    cfg["theme"] = "light" if cfg.get("theme") == "dark" else "dark"
    persist()


def cb_toggle_ui_lang():
    cfg = ss.profile["settings"]
    cfg["ui_lang"] = "tr" if cfg.get("ui_lang", "en") == "en" else "en"
    persist()


def cb_set_avatar(key: str):
    if key in AVATARS:
        ss.profile["settings"]["avatar"] = key
        persist()


def cb_delete_spot(name: str):
    ss.profile["spots"].pop(name, None)
    persist()


def cb_save_favorite(key: str):
    if not (ss.start and ss.stops):
        return
    name = str(ss.get(key, "")).strip()[:60]
    if not name:
        flash("fav", "warning", T("msg_type_fav"))
        return
    favs = ss.profile["favorites"]
    if len(favs) >= MAX_FAVORITES:
        flash("fav", "error", T("msg_fav_limit", max=MAX_FAVORITES))
        return
    favs.insert(0, {
        "id": uuid.uuid4().hex[:10], "name": name,
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "start": {k: ss.start.get(k) for k in PLACE_KEYS},
        "stops": [{k: s.get(k) for k in STOP_KEYS} for s in ss.stops],
        "optimize": bool(ss.optimize)})
    ok = persist()
    where = T("where_account") if (ss.profile_email and ok) else T("where_session")
    flash("fav", "success" if ok else "warning", T("msg_saved_where", name=name, where=where))


def cb_delete_favorite(fid: str):
    ss.profile["favorites"] = [f for f in ss.profile["favorites"] if f["id"] != fid]
    persist()


def load_route(route: dict, label: str):
    for s_ in ss.stops:                       # drop stale per-stop widget state
        ss.pop(f"vm_{s_['id']}", None)
        ss.pop(f"sl_{s_['id']}", None)
    set_start(dict(route["start"]), "saved")
    ss.stops = [dict(s_) for s_ in route["stops"][:MAX_STOPS]]
    ss.optimize = bool(route.get("optimize", True))
    ss.result = None
    ss.auto_generate = True
    flash("stops", "success", T("msg_loaded", name=label))


def cb_load_favorite(fid: str):
    fav = next((f for f in ss.profile["favorites"] if f["id"] == fid), None)
    if fav:
        load_route(fav, fav["name"])


def cb_load_history(hid: str):
    h = next((x for x in ss.profile["history"] if x["id"] == hid), None)
    if h:
        load_route(h, h["name"])


def cb_history_to_favorite(hid: str):
    h = next((x for x in ss.profile["history"] if x["id"] == hid), None)
    if not h:
        return
    favs = ss.profile["favorites"]
    if len(favs) >= MAX_FAVORITES:
        flash("account", "error", T("msg_fav_limit", max=MAX_FAVORITES))
        return
    favs.insert(0, dict(h, id=uuid.uuid4().hex[:10]))
    ok = persist()
    flash("account", "success" if ok else "warning", T("msg_hist_to_fav", name=h["name"]))


def cb_delete_history(hid: str):
    ss.profile["history"] = [x for x in ss.profile["history"] if x["id"] != hid]
    persist()


def cb_clear_history():
    ss.profile["history"] = []
    persist()


def route_name(start_name: str, names: list[str]) -> str:
    name = f"{short_address(start_name)} → {names[0]}" if names else short_address(start_name)
    if len(names) > 1:
        name += f" +{len(names) - 1}"
    return name[:60]


def record_history():
    """Adds the route that was just built to the user's history (newest first)."""
    r = ss.result
    if not (r and ss.start and ss.stops):
        return
    ordered = r["ordered"]
    entry = clean_route({
        "id": uuid.uuid4().hex[:10], "name": route_name(ss.start["name"], [p["name"] for p in ordered[1:]]),
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "start": ss.start, "stops": ordered[1:], "optimize": ss.optimize,
        "transit_sec": r["transit_total"], "driving_sec": r["driving_total"],
        "fare": fare_summary(r["legs"])[0], "tz": ss.start.get("tz") or ""})
    if not entry:
        return
    hist = ss.profile.setdefault("history", [])

    def key(e):
        return (e["start"].get("id"), tuple(sorted(x["id"] for x in e["stops"])))

    if hist and key(hist[0]) == key(entry):
        entry["id"] = hist[0]["id"]
        hist[0] = entry
    else:
        hist.insert(0, entry)
        del hist[MAX_HISTORY:]
    persist()


def history_when(h: dict) -> str:
    try:
        dt = datetime.fromisoformat(h["created"])
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        try:
            dt = dt.astimezone(ZoneInfo(h["tz"])) if h.get("tz") else dt.astimezone(timezone.utc)
            suffix = ""
        except Exception:
            dt, suffix = dt.astimezone(timezone.utc), " UTC"
        return f"{dt:%d %b %Y, %H:%M}" + (suffix if h.get("tz") else " UTC")
    except Exception:
        return ""


@st.dialog("RouteGuide")
def login_dialog():
    st.subheader(T("login_title"))
    st.markdown(T("login_desc"))
    if CUSTOM_AUTH:
        st.link_button(T("continue_google"), google_auth_url(), type="primary",
                       use_container_width=True)
        st.caption(T("google_new_tab"))
    elif AUTH_ENABLED:
        st.button(T("continue_google"), on_click=st.login, type="primary",
                  use_container_width=True, key="dlg_login")
    else:
        st.warning(T("login_not_setup"))
    if st.button(T("continue_guest"), use_container_width=True, key="dlg_guest"):
        st.rerun()
    st.caption(T("guest_forget"))


def cb_open_login():
    ss.show_login = True


def cb_open_account():
    ss.account_open = True


def _act(fn, *args, reopen: bool = True):
    """Runs an account action, then refreshes the whole page (and reopens the dialog if wanted)."""
    fn(*args)
    ss.account_open = reopen
    st.rerun()


@st.dialog("RouteGuide", width="large")
def account_dialog():
    st.subheader(T("account_dlg"))
    show_flash("account")
    u = current_user()
    cfg = ss.profile["settings"]
    t_acc, t_app, t_fav, t_hist, t_places = st.tabs([
        T("tab_account"), T("tab_app"), T("tab_favorites"), T("tab_history"), T("tab_places")
    ])

    # --- Tab 1: Account Settings (personalization, icon selection, email, default start) ---
    with t_acc:
        if u:
            icon = cfg.get("avatar", "compass")
            sync_txt = T("synced_acc") if storage_enabled() else T("session_only")
            st.markdown(
                f"<div class='startcard' style='display:flex;gap:.8rem;align-items:center'>"
                f"{avatar_img(icon, 44)}<div><b>{safe(u['name'])}</b>"
                f"<div class='sub'>{safe(u['email'])} · {safe(sync_txt)}</div></div></div>",
                unsafe_allow_html=True,
            )
            st.markdown(f"**{T('choose_icon')}**")
            st.markdown(avatar_grid_css(icon, is_dark()), unsafe_allow_html=True)
            keys = list(AVATARS)
            av_labels = AVATAR_LABELS[ui_lang()]
            for row in range(0, len(keys), 4):
                for col, k in zip(st.columns(4), keys[row:row + 4]):
                    if col.button(av_labels[k], key=f"ad_av_{k}", use_container_width=True):
                        _act(cb_set_avatar, k)
        else:
            st.info(T("guest_info"))
            if AUTH_ENABLED:
                if CUSTOM_AUTH:
                    st.link_button(T("continue_google"), google_auth_url(), type="primary", use_container_width=True)
                else:
                    if st.button(T("continue_google"), key="ad_dlg_login", type="primary", use_container_width=True):
                        st.login()
            st.caption(T("icons_guest_hint"))

        spot_names = list(ss.profile["spots"])
        options = ["__none__"] + spot_names
        current = cfg.get("default_start") if cfg.get("default_start") in ss.profile["spots"] else "__none__"
        st.selectbox(
            T("default_start"), options, index=options.index(current), key="set_default",
            format_func=lambda k: T("default_none") if k == "__none__" else k,
        )
        st.caption(T("default_start_hint"))
        c_save, c_out = st.columns(2)
        if c_save.button(T("save_account_prefs"), key="ad_save_acc", type="primary"):
            _act(cb_account_setting)
        if u and c_out.button(T("sign_out"), key="ad_logout"):
            _act(cb_logout, reopen=False)

    # --- Tab 2: App Settings (UI language, light/dark theme, distance units, map data language) ---
    with t_app:
        st.selectbox(
            T("ui_lang_lbl"), list(UI_LANGS), key="set_ui_lang",
            format_func=UI_LANGS.get, index=list(UI_LANGS).index(ui_lang()),
        )
        st.selectbox(
            T("theme_lbl"), list(THEMES), key="set_theme",
            format_func=lambda k: T(f"theme_{k}"), index=list(THEMES).index(cfg.get("theme", "light")),
        )
        st.selectbox(
            T("units_lbl"), list(UNIT_KEYS), key="set_units",
            format_func=lambda k: T(f"unit_{k}"), index=list(UNIT_KEYS).index(cfg.get("units", "metric")),
        )
        st.selectbox(
            T("map_lang_lbl"), list(LANGS), key="set_lang",
            format_func=LANGS.get, index=list(LANGS).index(cfg.get("lang", "en")),
        )
        st.caption(T("app_settings_hint"))
        if st.button(T("save_app_settings"), key="ad_save_app", type="primary"):
            _act(cb_app_setting)

    # --- Tab 3: Favorites ---
    with t_fav:
        favs = ss.profile["favorites"]
        if not favs:
            st.caption(T("no_favs"))
        for f in favs:
            st.markdown(card_html("★", f["name"],
                                  [T("stops_from", n=len(f["stops"]), addr=short_address(f["start"]["name"]))],
                                  "#d98a1f"), unsafe_allow_html=True)
            c1, c2 = st.columns(2)
            if c1.button(T("load_plan"), key=f"ad_fl_{f['id']}"):
                _act(cb_load_favorite, f["id"], reopen=False)
            if c2.button(T("delete"), key=f"ad_fd_{f['id']}"):
                _act(cb_delete_favorite, f["id"])

    # --- Tab 4: History ---
    with t_hist:
        hist = ss.profile["history"]
        if not hist:
            st.caption(T("no_hist"))
        for h in hist:
            bits = []
            if h.get("transit_sec") is not None:
                bits.append(T("transit_short", dur=fmt_dur(h["transit_sec"])))
            if h.get("driving_sec") is not None:
                bits.append(T("drive_short", dur=fmt_dur(h["driving_sec"])))
            if h.get("fare"):
                bits.append(h["fare"])
            st.markdown(card_html(str(len(h["stops"])), h["name"], [history_when(h), " · ".join(bits)],
                                  "#2f5bea"), unsafe_allow_html=True)
            c1, c2, c3 = st.columns(3)
            if c1.button(T("open_btn"), key=f"ad_ho_{h['id']}"):
                _act(cb_load_history, h["id"], reopen=False)
            if c2.button(T("fav_btn"), key=f"ad_hf_{h['id']}"):
                _act(cb_history_to_favorite, h["id"])
            if c3.button(T("delete"), key=f"ad_hd_{h['id']}"):
                _act(cb_delete_history, h["id"])
        if hist and st.button(T("clear_hist"), key="ad_hclear"):
            _act(cb_clear_history)

    # --- Tab 5: Saved Places ---
    with t_places:
        spots = ss.profile["spots"]
        if not spots:
            st.caption(T("no_spots"))
        for i, (name, p) in enumerate(spots.items()):
            st.markdown(card_html(name[:1].upper(), name, [p.get("address") or p["name"]], "#0f9d8a"),
                        unsafe_allow_html=True)
            c1, c2 = st.columns(2)
            if c1.button(T("use_as_start"), key=f"ad_su_{i}"):
                _act(cb_use_saved, name, reopen=False)
            if c2.button(T("delete"), key=f"ad_sd_{i}"):
                _act(cb_delete_spot, name)


def top_bar():
    """Top-right corner: quick theme/language toggles + account chip (signed in) or Account + Sign in."""
    u = current_user()
    with st.container(key="topbar"):
        st.button("☀️" if is_dark() else "🌙", on_click=cb_toggle_theme, key="tb_theme",
                  help=T("theme_light") if is_dark() else T("theme_dark"))
        st.button("EN" if ui_lang() == "tr" else "TR", on_click=cb_toggle_ui_lang, key="tb_lang",
                  help=T("ui_lang_lbl"))
        if u:
            icon = ss.profile["settings"].get("avatar", "compass")
            st.markdown(f"<div class='avatar'>{avatar_img(icon, 36)}</div>", unsafe_allow_html=True)
            st.button(u["name"].split()[0][:14], on_click=cb_open_account, key="open_account")
        else:
            st.button(T("account_btn"), on_click=cb_open_account, key="open_account")
            st.button(T("sign_in_btn"), on_click=cb_open_login, key="open_login")
    if not u and ss.pop("show_login", False):
        ss.welcome_shown = True
        login_dialog()
    elif ss.pop("account_open", False):
        account_dialog()
    elif not u and AUTH_ENABLED and not ss.welcome_shown and (not CUSTOM_AUTH or ss.token_checked):
        ss.welcome_shown = True          # shown once per session, even if closed with X
        login_dialog()


def custom_auth_diagnostics() -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []

    def add(ok: bool, msg: str):
        rows.append(("OK" if ok else "CHECK", msg))

    add(True, "AUTH_MODE is custom: the app runs its own Google sign-in (no Streamlit auth routes, no Authlib).")
    add(bool(APP_URL), "APP_URL is set.")
    add(APP_URL.startswith("https://") or APP_URL.startswith("http://localhost"), "APP_URL starts with https://")
    host = None
    try:
        host = st.context.headers.get("Host")
    except Exception:
        pass
    if host:
        scheme = "http" if host.startswith(("localhost", "127.0.0.1")) else "https"
        add(APP_URL == f"{scheme}://{host}/", f"APP_URL equals this page's address: {scheme}://{host}/")
    add(GOOGLE_CLIENT_ID.endswith(".apps.googleusercontent.com"), "client_id (in [auth]) ends with .apps.googleusercontent.com")
    add(GOOGLE_CLIENT_SECRET.startswith("GOCSPX-"), "client_secret (in [auth]) starts with GOCSPX-.")
    add(len(COOKIE_SECRET) >= 16, "cookie_secret (in [auth]) is at least 16 characters.")
    add(CUSTOM_AUTH, "Custom sign-in is active." if CUSTOM_AUTH else "Custom sign-in is NOT active: fix the red lines above.")
    rows.append(("OK", f"Register exactly this Authorized redirect URI in Google Cloud: {APP_URL or '(set APP_URL first)'}"))
    return rows


def auth_diagnostics() -> list[tuple[str, str]]:
    """Checks the [auth] secrets without ever printing a secret value."""
    rows: list[tuple[str, str]] = []

    def add(ok: bool, msg: str):
        rows.append(("OK" if ok else "CHECK", msg))

    if AUTH_MODE == "custom":
        return custom_auth_diagnostics()
    raw = _secret("auth")
    if not raw:
        return [("CHECK", "No [auth] section was found in the app secrets.")]
    try:
        cfg = dict(raw)
    except Exception:
        cfg = {}
    add(True, "[auth] section found.")
    for k in ("redirect_uri", "cookie_secret", "client_id", "client_secret", "server_metadata_url"):
        add(bool(str(cfg.get(k, "")).strip()), f"{k} is set.")
    stray = [k for k in cfg if k in ("SUPABASE_URL", "SUPABASE_SERVICE_KEY", "GOOGLE_MAPS_API_KEY", "GEMINI_API_KEY")]
    add(not stray, "No app keys are placed inside [auth]." if not stray else
        f"{', '.join(stray)} sit inside [auth]. Move those lines ABOVE the [auth] line.")
    ru = str(cfg.get("redirect_uri", ""))
    add(ru == ru.strip() and not any(c in ru for c in " \"'“”"), "redirect_uri has no spaces or curly quotes.")
    add(ru.startswith("https://") or ru.startswith("http://localhost"), "redirect_uri starts with https://")
    add(ru.endswith("/oauth2callback"), "redirect_uri ends with /oauth2callback")
    add(not ru.rstrip("/").endswith("//oauth2callback") and not ru.endswith("/oauth2callback/"),
        "redirect_uri has no extra slash at the end.")
    host = None
    try:
        host = st.context.headers.get("Host")
    except Exception:
        pass
    if host:
        scheme = "http" if host.startswith(("localhost", "127.0.0.1")) else "https"
        expected = f"{scheme}://{host}/oauth2callback"
        add(ru == expected, f"redirect_uri equals this page's address: {expected}")
    cid = str(cfg.get("client_id", ""))
    add(cid.endswith(".apps.googleusercontent.com"), "client_id ends with .apps.googleusercontent.com")
    sec = str(cfg.get("client_secret", ""))
    add(len(sec) >= 20 and sec == sec.strip() and sec.startswith("GOCSPX-"),
        "client_secret looks like a Google secret (starts with GOCSPX-, no spaces).")
    add(len(str(cfg.get("cookie_secret", ""))) >= 16, "cookie_secret is at least 16 characters.")
    add(str(cfg.get("server_metadata_url", "")).strip() == "https://accounts.google.com/.well-known/openid-configuration",
        "server_metadata_url is Google's discovery URL.")
    try:
        import importlib.metadata as md
        add(True, f"Authlib {md.version('Authlib')} is installed.")
    except Exception:
        add(False, "Authlib is not installed (add Authlib>=1.3.2 to requirements.txt and reboot).")
    try:
        ver = tuple(int(x) for x in st.__version__.split(".")[:2])
        add(ver >= (1, 42), f"Streamlit {st.__version__} (needs 1.42 or newer for sign-in).")
    except Exception:
        pass
    return rows


def auth_live_check() -> list[tuple[str, str]]:
    """Asks Google whether the client_id / client_secret pair is accepted. A fake
    authorization code is sent: 'invalid_grant' means the credentials are fine,
    'invalid_client' means Google rejected them. Nothing secret is displayed."""
    rows: list[tuple[str, str]] = []
    try:
        cfg = dict(_secret("auth") or {})
    except Exception:
        cfg = {}
    try:
        r = requests.get(str(cfg.get("server_metadata_url", "")).strip()
                         or "https://accounts.google.com/.well-known/openid-configuration", timeout=8)
        ok = r.status_code == 200 and "token_endpoint" in r.text
        rows.append(("OK" if ok else "CHECK",
                     "Google's discovery document is reachable." if ok
                     else f"Google's discovery document returned HTTP {r.status_code}."))
    except requests.RequestException as e:
        rows.append(("CHECK", f"Could not reach Google's discovery document ({type(e).__name__})."))
    try:
        r = requests.post("https://oauth2.googleapis.com/token", timeout=10, data={
            "grant_type": "authorization_code", "code": "routeguide-connection-test",
            "redirect_uri": APP_URL if AUTH_MODE == "custom" else str(cfg.get("redirect_uri", "")).strip(),
            "client_id": str(cfg.get("client_id", "")).strip(),
            "client_secret": str(cfg.get("client_secret", "")).strip()})
        body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        err, desc = body.get("error", ""), body.get("error_description", "")
        if err == "invalid_client":
            hint = ("The client_id does not exist." if "not found" in desc.lower()
                    else "The client_secret does not belong to this client_id (or was disabled).")
            rows.append(("CHECK", f"Google rejected the credentials (invalid_client: {desc or 'no detail'}). {hint} "
                                  "Create a new secret for this exact client and paste it into the app secrets."))
        elif err:
            rows.append(("OK", f"Google accepted the client_id and client_secret (answer: {err}, expected for a test code)."))
        else:
            rows.append(("CHECK", f"Unexpected answer from Google (HTTP {r.status_code})."))
    except requests.RequestException as e:
        rows.append(("CHECK", f"Could not reach Google's token endpoint ({type(e).__name__})."))
    return rows


def service_check() -> list[tuple[str, str]]:
    """Calls every external service once with a tiny request and reports the real answer."""
    rows: list[tuple[str, str]] = []

    def run(name, fn):
        try:
            rows.append(("OK", f"{name}: {fn()}"))
        except ApiError as e:
            rows.append(("CHECK", f"{name}: {e}"))
        except Exception as e:
            rows.append(("CHECK", f"{name}: unexpected error ({type(e).__name__})."))

    def places(mask):
        def go():
            r = _http("POST", PLACES_URL, json={"textQuery": "coffee Paris", "pageSize": 1}, headers={
                "Content-Type": "application/json", "X-Goog-Api-Key": MAPS_KEY, "X-Goog-FieldMask": mask})
            if r.status_code != 200:
                _raise_for(r, "Places search")
            return "works."
        return go

    def routes():
        body = {"origin": {"location": {"latLng": {"latitude": 48.8584, "longitude": 2.2945}}},
                "destination": {"location": {"latLng": {"latitude": 48.8606, "longitude": 2.3376}}},
                "travelMode": "DRIVE"}
        r = _http("POST", ROUTES_URL, json=body, headers={
            "Content-Type": "application/json", "X-Goog-Api-Key": MAPS_KEY,
            "X-Goog-FieldMask": "routes.duration"})
        if r.status_code != 200:
            _raise_for(r, "Routes API")
        return "works."

    def geocoding():
        _legacy_json("https://maps.googleapis.com/maps/api/geocode/json",
                     {"latlng": "48.8584,2.2945", "key": MAPS_KEY}, "Geocoding API")
        return "works."

    def timezone_api():
        _legacy_json("https://maps.googleapis.com/maps/api/timezone/json",
                     {"location": "48.8584,2.2945", "timestamp": int(time.time()), "key": MAPS_KEY}, "Time Zone API")
        return "works."

    def gemini():
        gemini_json('Reply with the JSON {"ok": true}', "Respond with JSON only.")
        return "works."

    run("Places API (New), basic fields", places(FIELDS_LEAN))
    run("Places API (New), ratings and opening hours", places(FIELDS_RICH))
    run("Routes API", routes)
    run("Geocoding API", geocoding)
    run("Time Zone API", timezone_api)
    run("Gemini", gemini)
    if storage_enabled():
        run("Cloud storage (Supabase)", storage_check)
    else:
        rows.append(("OK", "Cloud storage (Supabase): not configured (optional)."))
    return rows


def key_fingerprint(k) -> str:
    k = str(k or "")
    return f"{k[:6]}…{k[-4:]} ({len(k)} characters)" if len(k) > 12 else f"({len(k)} characters)"


def key_report() -> list[tuple[str, str]]:
    """Which Maps key is the app really using? Shown masked, never in full."""
    mk, gk = str(MAPS_KEY or ""), str(GEMINI_KEY or "")
    rows = [("OK", f"GOOGLE_MAPS_API_KEY in use: {key_fingerprint(mk)}. Compare it with the key you see in "
                   "Google Cloud > APIs & Services > Credentials > your key > Show key.")]
    if mk and mk == gk:
        rows.append(("CHECK", "GOOGLE_MAPS_API_KEY and GEMINI_API_KEY are the SAME key. They must be two different "
                              "keys: the Maps key comes from Google Cloud > Credentials (project with billing)."))
    if mk and not mk.startswith("AIza"):
        rows.append(("CHECK", "Google API keys normally start with AIza. This value does not look like one."))
    if mk and len(mk) != 39:
        rows.append(("CHECK", f"Google API keys have 39 characters, this one has {len(mk)}. It may be cut or have extra text."))
    return rows


def section_account():
    show_flash("account")
    if str(st.query_params.get("debug", "")) == "1":
        with st.expander("Sign-in diagnostics (admin)", expanded=True):
            for status, msg in key_report():
                (st.success if status == "OK" else st.error)(msg)
            for status, msg in auth_diagnostics():
                (st.success if status == "OK" else st.error)(msg)
            if st.button("Test the Google credentials now", key="live_check"):
                for status, msg in auth_live_check():
                    (st.success if status == "OK" else st.error)(msg)
                st.caption("Google's own redirect-URI list cannot be read from here: open the OAuth client in "
                           "Google Cloud and compare its Authorized redirect URI with the value above.")
            if st.button("Check Google services and storage", key="svc_check"):
                for status, msg in service_check():
                    (st.success if status == "OK" else st.error)(msg)
            st.caption("No secret values are shown. Remove ?debug=1 from the address to hide this panel.")
    if ss.account_note:
        st.warning(ss.account_note)
        st.button(T("retry_sync"), on_click=cb_retry_sync, key="retry_sync")


# --------------------------------------------------------------------------
# Start location (UC-01, BR-02)
# --------------------------------------------------------------------------
def set_start(place: dict, source: str):
    tz = None
    ss.tz_error = None
    try:
        tz = lookup_tz(place["lat"], place["lng"])
    except ApiError as e:
        ss.tz_error = str(e)
        log.warning("time zone lookup failed: %s", e)
    address = "" if looks_like_coords(place.get("address")) else place.get("address", "")
    name = place["name"]
    if looks_like_coords(name):
        name = short_address(address) if address else short_address("")
    ss.start = {"id": place.get("id") or "start", "name": name,
                "address": address, "lat": place["lat"],
                "lng": place["lng"], "source": source, "tz": tz}
    ss.start_results, ss.stop_results = [], []
    ss.ai_picks, ss.plan = [], None


def cb_clear_start():
    ss.start = None
    ss.gps_state = "idle"


def cb_gps_retry():
    ss.gps_state = "pending"


def cb_gps_accept():
    cands = ss.gps_candidates
    i = ss.get(f"gps_choice_{ss.gps_no}", 0)
    if cands and 0 <= i < len(cands):
        set_start(dict(cands[i]), "gps")


def cb_gps_reject():
    ss.gps_candidates = []
    ss.gps_state = "idle"
    flash("start", "info", T("msg_no_problem_search"))


def cb_use_saved(name: str):
    try:
        spots = ss.profile["spots"]
        if name in spots:
            set_start(dict(spots[name]), "saved")
        elif name in PRESET_SPOTS:
            res = places_search(PRESET_SPOTS[name], n=1)
            if not res:
                flash("start", "error", T("no_addr_found"))
                return
            set_start(dict(res[0], name=name), "saved")
    except ApiError as e:
        flash("start", "error", friendly(e))


def cb_set_start_from_results():
    res = ss.start_results
    idx = ss.get(f"start_radio_{ss.start_search_no}", 0)
    if res and 0 <= idx < len(res):
        set_start(res[idx], "search")


def cb_save_spot(key: str):
    s_ = ss.start
    name = str(ss.get(key, "")).strip()[:40]
    if not s_:
        return
    if not name:
        flash("start_saved", "warning", T("msg_type_place_name"))
        return
    spots = ss.profile["spots"]
    if name not in spots and len(spots) >= MAX_SPOTS:
        flash("start_saved", "error", T("msg_spot_limit", max=MAX_SPOTS))
        return
    spots[name] = {k: s_.get(k) for k in PLACE_KEYS}
    ok = persist()
    where = T("where_account") if (ss.profile_email and ok) else T("where_session")
    flash("start_saved", "success" if ok else "warning", T("msg_saved_where", name=name, where=where))


def gps_tab():
    state = ss.gps_state
    if state == "pending":
        st.caption(T("gps_perm"))
        loc = get_geolocation()
        if loc:
            coords = loc.get("coords") if isinstance(loc, dict) else None
            if coords and coords.get("latitude") is not None:
                ss.gps_error = ""
                try:
                    ss.gps_candidates = reverse_geocode_candidates(coords["latitude"], coords["longitude"])
                except ApiError as e:
                    ss.gps_candidates, ss.gps_error = [], str(e)
                ss.gps_no += 1
                ss.gps_state = "found" if ss.gps_candidates else "noaddr"
            else:
                ss.gps_state = "denied"   # BR-02: never crash, fall back
            st.rerun()
    elif state == "found":
        cands = ss.gps_candidates
        st.markdown(f"**{T('is_this_addr')}**")
        st.radio(T("your_addr"), range(len(cands)), key=f"gps_choice_{ss.gps_no}",
                 label_visibility="collapsed", format_func=lambda i: cands[i]["address"])
        c1, c2 = st.columns(2)
        c1.button(T("use_this_addr"), on_click=cb_gps_accept, key="gps_ok", type="primary")
        c2.button(T("another_addr"), on_click=cb_gps_reject, key="gps_reject")
    elif state == "noaddr":
        st.info(T("gps_noaddr"))
        if ss.gps_error:
            st.caption(ss.gps_error)
        st.button(T("try_loc_again"), on_click=cb_gps_retry, key="gps_retry2")
    elif state == "denied":
        st.info(T("gps_denied"))
        st.button(T("try_loc_again"), on_click=cb_gps_retry, key="gps_retry")
    else:
        st.button(T("use_my_loc"), on_click=cb_gps_retry, key="gps_use")


def saved_tab():
    names = list(ss.profile["spots"]) + list(PRESET_SPOTS)
    if not names:
        st.info(T("no_saved_yet"))
        return
    choice = st.selectbox(T("choose_spot"), names, key="saved_choice")
    st.button(T("use_this_spot"), on_click=cb_use_saved, args=(choice,), key="saved_use", type="primary")


def start_search_tab():
    with st.form("start_form"):
        q = st.text_input(T("full_street_addr"), placeholder=T("addr_ph"))
        go = st.form_submit_button(T("find_addr"), use_container_width=True)
    if go:
        if not q.strip():
            st.warning(T("type_addr_warn"))
        else:
            try:
                ss.start_results = places_search(q.strip(), n=5)
                ss.start_search_no += 1
                if not ss.start_results:
                    st.error(T("no_addr_found"))
            except ApiError as e:
                st.error(friendly(e))
    if ss.start_results:
        res = ss.start_results
        st.radio(T("select_addr"), range(len(res)), key=f"start_radio_{ss.start_search_no}",
                 format_func=lambda i: place_label(res[i]))
        st.button(T("use_this_addr"), on_click=cb_set_start_from_results, key="start_set", type="primary")


def section_start():
    with st.container(key="sec_start"):
        step_header(1, T("step1"), "#0f9d8a")
        if ss.start:
            s_ = ss.start
            addr = s_["address"] if s_["address"] and s_["address"] != s_["name"] else ""
            tzinfo = T("tz_prefix", tz=s_["tz"]) if s_.get("tz") else ""
            st.markdown(f"<div class='startcard'><div class='lbl'>{T('start_point')}</div><b>{safe(s_['name'])}</b>"
                        f"<div class='sub'>{safe(addr)}{safe(tzinfo)}</div></div>", unsafe_allow_html=True)
            show_flash("start_saved")
            c1, c2 = st.columns(2)
            c1.button(T("change_btn"), on_click=cb_clear_start, key="chg_start")
            with c2.popover(T("save_place_btn")):
                st.text_input(T("name_lbl"), value="Ev" if ui_lang() == "tr" else "Home", key="spot_name", max_chars=40)
                st.button(T("save_btn"), on_click=cb_save_spot, args=("spot_name",), key="spot_save", type="primary")
            return
        show_flash("start")
        t1, t2, t3 = st.tabs([T("tab_my_loc"), T("tab_saved"), T("tab_search")])
        with t1:
            gps_tab()
        with t2:
            saved_tab()
        with t3:
            start_search_tab()


# --------------------------------------------------------------------------
# Stops section: manual search (UC-02), AI pick (UC-03), daily plan (UC-06)
# --------------------------------------------------------------------------
def stars(p: dict) -> str:
    bits = []
    if p.get("rating"):
        bits.append(f"★ {p['rating']:.1f}" + (f" ({p['reviews']:,})" if p.get("reviews") else ""))
    if p.get("price"):
        bits.append(p["price"])
    if p.get("type"):
        bits.append(p["type"])
    return " · ".join(bits)


def pick_card(p: dict):
    meta = [stars(p), p["address"]]
    if p.get("slot") and p["slot"] != "any":
        slot_lbl = SLOT_LABELS[ui_lang()][p["slot"]]
        meta.insert(1, f"{slot_lbl} · ~{p.get('visit_minutes', DEFAULT_STAY)} " + ("dk" if ui_lang() == "tr" else "min"))
    st.markdown(card_html("AI", p["name"], meta, "#2f5bea") + why_html(p.get("rationale", "")),
                unsafe_allow_html=True)


def tab_search_stop(full: bool):
    anchor = ss.stops[-1] if ss.stops else ss.start
    with st.form("stop_form"):
        q = st.text_input(T("venue_lbl"), placeholder=T("venue_ph"))
        go = st.form_submit_button(T("search_btn"), use_container_width=True, disabled=full)
    if go:
        if not q.strip():
            st.warning(T("type_venue_warn"))
        else:
            try:
                ss.stop_results = places_search(q.strip(), bias=anchor, n=5, rich=True)
                ss.stop_search_no += 1
                if not ss.stop_results:
                    st.error(T("loc_not_found"))
            except ApiError as e:
                st.error(friendly(e))
    if ss.stop_results and not full:
        res = ss.stop_results
        st.radio(T("select_venue"), range(len(res)), key=f"stop_radio_{ss.stop_search_no}",
                 format_func=lambda i: f"{res[i]['name']} - {res[i]['address']}")
        st.button(T("add_itinerary"), on_click=cb_add_from_search, key="stop_add", type="primary")


def tab_ai_pick(full: bool):
    cat_map = CAT_LABELS[ui_lang()]
    cat = st.selectbox(T("cat_lbl"), list(CATEGORIES), format_func=cat_map.get, key="ai_cat")
    prefs = st.text_input(T("prefs_lbl"), key="ai_prefs", placeholder=T("prefs_ph"))
    if st.button(T("get_ai_rec"), disabled=full, key="ai_go", type="primary"):
        try:
            with st.spinner(T("finding_place")):
                ss.ai_picks = ai_popular_picks(cat, prefs)
                ss.ai_idx = 0
            if not ss.ai_picks:
                st.warning(T("no_results"))
        except ApiError as e:
            ss.ai_picks = []
            st.error(T("ai_unavail", e=e))
    picks, idx = ss.ai_picks, ss.ai_idx
    if picks and not full:
        if idx < len(picks):
            with st.container(border=True):
                st.caption(T("pick_of", idx=idx + 1, total=len(picks)))
                pick_card(picks[idx])
                c1, c2 = st.columns(2)
                c1.button(T("add_btn"), on_click=cb_add_stop, args=(picks[idx], True), key=f"ai_add_{idx}", type="primary")
                c2.button(T("next_pick"), on_click=lambda: ss.update(ai_idx=ss.ai_idx + 1), key=f"ai_next_{idx}")
        else:
            st.info(T("no_more_picks"))


def tab_daily_plan(full: bool, remaining: int):
    st.caption(T("plan_intro"))
    pace_map = PACE_LABELS[ui_lang()]
    budget_map = BUDGET_LABELS[ui_lang()]
    with st.form("plan_form"):
        interests = st.text_area(T("interests_lbl"), placeholder=T("interests_ph"), height=74)
        hours = st.slider(T("avail_hours"), 1, 12, 4)
        pace = st.select_slider(T("pace_lbl"), options=list(PACE_TARGET), value="Moderate",
                                format_func=pace_map.get)
        budget = st.selectbox(T("budget_lbl"), BUDGETS, format_func=budget_map.get)
        go = st.form_submit_button(T("plan_my_day"), use_container_width=True, disabled=full)
    if go:
        try:
            with st.status(T("building_plan"), expanded=True) as _pst:
                ss.plan = daily_plan(interests, hours, pace, budget, status_cb=lambda m: _pst.write(m))
                ss.plan_no += 1
                _pst.update(label=T("plan_prog_done"), state="complete", expanded=False)
            if not ss.plan["picks"]:
                st.warning(T("no_plan_res"))
                ss.plan = None
            else:
                ss.day_hours = hours
                ss.day_summary = ss.plan.get("summary", "")
        except ApiError as e:
            ss.plan = None
            st.error(T("sugg_unavail", e=e))
    plan = ss.plan
    if plan and not full:
        if plan.get("notice"):
            st.info(plan["notice"])
        if plan.get("summary"):
            st.markdown(f"<div class='daycard'><b>{T('day_overview')}</b><br>{safe(plan['summary'])}</div>",
                        unsafe_allow_html=True)
        total = 0
        slot_map = SLOT_LABELS[ui_lang()]
        for i, p in enumerate(plan["picks"]):
            color = PALETTE[i % len(PALETTE)]
            on = st.checkbox(f"**{p['name']}**", value=i < remaining, key=f"plan_{ss.plan_no}_{i}")
            st.markdown(
                card_html(str(i + 1), p["name"],
                          [stars(p), f"{slot_map[p['slot']]} · ~{p['visit_minutes']} " + ("dk" if ui_lang() == "tr" else "min"),
                           p["address"]], color)
                + why_html(p.get("rationale", "")),
                unsafe_allow_html=True,
            )
            if on:
                total += p["visit_minutes"]
        st.caption(T("sel_visit_time", dur=fmt_dur(total * 60), h=plan["hours"]))
        st.button(T("add_sel_build"), on_click=cb_add_plan_selection,
                  key="plan_add", type="primary")


def section_stops():
    with st.container(key="sec_stops"):
        step_header(2, T("step2"), "#2f5bea")
        if not ss.start:
            st.info(T("set_start_first"))
            return
        n = len(ss.stops)
        full = n >= MAX_STOPS
        pips = "".join(f"<span class='pip{' on' if i < n else ''}' style='--c:{PALETTE[i]}'></span>"
                       for i in range(MAX_STOPS))
        st.markdown(f"<div class='pips'>{pips}<span class='cnt'>{T('stops_counter', n=n, max=MAX_STOPS)}</span></div>",
                    unsafe_allow_html=True)
        st.markdown(weather_pill_html(weather_context()), unsafe_allow_html=True)
        show_flash("stops")
        if full:
            st.warning(T("limit_reached", max=MAX_STOPS))
        slot_map = SLOT_LABELS[ui_lang()]
        for i, s in enumerate(ss.stops):
            color = PALETTE[i % len(PALETTE)]
            st.markdown(card_html(str(i + 1), s["name"], [stars(s), s["address"]], color),
                        unsafe_allow_html=True)
            slot_keys = list(SLOTS)
            a, b = st.columns(2)
            s["visit_minutes"] = a.selectbox(
                T("stay_lbl"), VISIT_OPTIONS, index=VISIT_OPTIONS.index(snap(s.get("visit_minutes"))),
                format_func=lambda m: T("min_unit", m=m), key=f"vm_{s['id']}")
            s["slot"] = b.selectbox(
                T("best_time_lbl"), slot_keys, index=slot_keys.index(s.get("slot", "any")),
                format_func=slot_map.get, key=f"sl_{s['id']}")
            c1, c2, c3, c4 = st.columns(4)
            c1.button(T("up_btn"), key=f"up_{s['id']}", on_click=cb_move, args=(i, -1),
                      disabled=i == 0, help=T("up_help"))
            c2.button(T("dn_btn"), key=f"dn_{s['id']}", on_click=cb_move, args=(i, 1),
                      disabled=i == n - 1, help=T("dn_help"))
            c3.button(T("swap_btn"), key=f"sw_{s['id']}", on_click=cb_swap_stop, args=(i,), help=T("swap_help"))
            c4.button(T("rm_btn"), key=f"rm_{s['id']}", on_click=cb_remove, args=(i,), help=T("rm_help"))
        t1, t2, t3 = st.tabs([T("tab_search"), T("tab_ai_pick"), T("tab_daily_plan")])
        with t1:
            tab_search_stop(full)
        with t2:
            tab_ai_pick(full)
        with t3:
            tab_daily_plan(full, MAX_STOPS - n)


# --------------------------------------------------------------------------
# Itinerary generation (UC-04), comparison (UC-05), export (UC-07)
# --------------------------------------------------------------------------
def current_signature() -> str:
    s_ = ss.start
    return json.dumps([
        (round(s_["lat"], 5), round(s_["lng"], 5)) if s_ else None,
        [p["id"] for p in ss.stops], bool(ss.optimize),
        str(ss.get("day_date")), str(ss.get("day_start_time"))])


def best_order(M: dict, n: int, visits: dict, slots: dict, start_clock: int,
               hours: dict | None = None) -> list[int]:
    """Python sequencing logic (start fixed). Priorities: 1) avoid legs without a transit
    route, 2) avoid closed venues and respect each stop's best time of day (simulated
    clock, week minutes), 3) minimize total public transit time."""
    hours = hours or {}
    best = None
    for perm in permutations(range(1, n + 1)):
        miss = tot = pen = 0
        prev, clock = 0, start_clock
        for j in perm:
            v = M[(prev, j)]
            if v is None:
                miss += 1
                clock += 20
            else:
                tot += v
                clock += math.ceil(v / 60)
            pen += slot_penalty(slots[j], clock % 1440)
            if open_status(hours.get(j), clock % 10080, visits[j]) is False:
                pen += 600
            clock += visits[j]
            prev = j
        if best is None or (miss, pen, tot) < best[0]:
            best = ((miss, pen, tot), perm)
    return list(best[1])


def planned_departure() -> datetime:
    """Planned start of the day: local time at the start location (aware when known)."""
    tz = local_tz()
    d = ss.get("day_date") or local_now().date()
    t = ss.get("day_start_time") or dtime(9, 0)
    return datetime.combine(d, t, tzinfo=tz) if tz else datetime.combine(d, t)


def generate(status_cb=None):
    ss.gen_error = None
    if not ss.start:
        st.warning(T("need_start_warn"))
        return
    if not ss.stops:
        st.warning(T("need_stop_warn"))
        return
    t0 = time.perf_counter()
    start, stops = ss.start, list(ss.stops)
    n = len(stops)
    nodes = [start] + stops
    day_start = planned_departure()
    aware = day_start.tzinfo is not None
    dep0 = bucket_iso(day_start)
    if not aware:
        depart_info = "unavailable"
    elif dep0 is None:
        depart_info = "past"
    else:
        depart_info = "planned"

    def stay(p):
        return int(p.get("visit_minutes") or DEFAULT_STAY)

    if status_cb:
        status_cb(T('step_prog_weather'))
    weather_context()
    if status_cb:
        status_cb(T('step_prog_routes'))
    try:
        if ss.optimize and n > 1:
            pairs = [(i, j) for i in range(n + 1) for j in range(1, n + 1) if i != j]
            legs = ensure_legs([(nodes[i], nodes[j], dep0) for i, j in pairs], "TRANSIT")
            M = {p: (l["seconds"] if l["status"] == "ok" else None) for p, l in zip(pairs, legs)}
            visits = {i + 1: stay(stops[i]) for i in range(n)}
            slots = {i + 1: stops[i].get("slot", "any") for i in range(n)}
            hours = {i + 1: stops[i].get("hours") for i in range(n)}
            order = best_order(M, n, visits, slots, week_min_of(day_start), hours)
        else:
            order = list(range(1, n + 1))
        seq = [start] + [nodes[k] for k in order]
    except ApiError as e:
        tail = (" Önbellekteki etaplar korundu; bir sonraki denemede yalnızca eksik olanlar istenir."
                if ui_lang() == "tr" else
                " Legs already retrieved stay cached, so only the missing ones are requested next time. No partial total is shown.")
        ss.gen_error = friendly(e) + tail
        ss.result = None
        return
    recompute_result_from_sequence(seq, t0=t0, status_cb=status_cb)


def recompute_result_from_sequence(seq: list[dict], t0: float | None = None, status_cb=None):
    t0 = t0 or time.perf_counter()
    start = seq[0]
    n = len(seq) - 1
    day_start = planned_departure()
    aware = day_start.tzinfo is not None
    dep0 = bucket_iso(day_start)
    if not aware:
        depart_info = "unavailable"
    elif dep0 is None:
        depart_info = "past"
    else:
        depart_info = "planned"

    def stay(p):
        return int(p.get("visit_minutes") or DEFAULT_STAY)

    pair_seq = list(zip(seq[:-1], seq[1:]))
    if status_cb:
        status_cb(T("step_prog_traffic"))
    try:
        base = ensure_legs([(a, b, dep0) for a, b in pair_seq], "TRANSIT")
        clock, deps = day_start, []
        for (a, b), bl in zip(pair_seq, base):
            deps.append(bucket_iso(clock))
            clock += timedelta(seconds=bl["seconds"] if bl["status"] == "ok" else 1200,
                               minutes=stay(b))
        items = [(a, b, d) for (a, b), d in zip(pair_seq, deps)]
        transit = ensure_legs(items, "TRANSIT")
    except ApiError as e:
        tail = (" Önbellekteki etaplar korundu; bir sonraki denemede yalnızca eksik olanlar istenir."
                if ui_lang() == "tr" else
                " Legs already retrieved stay cached, so only the missing ones are requested next time. No partial total is shown.")
        ss.gen_error = friendly(e) + tail
        ss.result = None
        return

    driving, driving_error = None, None
    try:
        driving = ensure_legs(items, "DRIVE")
    except ApiError as e:
        driving_error = str(e)
    walk = [None] * len(pair_seq)
    need = [i for i, t_ in enumerate(transit) if t_["status"] != "ok"]
    if need:
        try:
            for i, w in zip(need, ensure_legs([(pair_seq[i][0], pair_seq[i][1], None) for i in need], "WALK")):
                walk[i] = w
        except ApiError:
            pass

    if status_cb:
        status_cb(T("step_prog_agenda"))
    legs_out = []
    for i, (a, b) in enumerate(pair_seq):
        legs_out.append({
            "from": a["name"], "to": b["name"], "transit": transit[i],
            "driving": driving[i] if driving else None, "walking": walk[i],
            "url": maps_url(a, [b], "transit"),
        })
    t_ok = all(l["transit"]["status"] == "ok" for l in legs_out)
    d_ok = bool(driving) and all(l["driving"]["status"] == "ok" for l in legs_out)
    elapsed = time.perf_counter() - t0
    log.info("Itinerary generated: %d stops, %.2fs", n, elapsed)
    ss.result = {
        "signature": current_signature(),
        "sequence": [p["name"] for p in seq],
        "ordered": seq,
        "legs": legs_out,
        "transit_total": sum(l["transit"]["seconds"] for l in legs_out) if t_ok else None,
        "driving_total": sum(l["driving"]["seconds"] for l in legs_out) if d_ok else None,
        "driving_error": driving_error,
        "depart_info": depart_info,
        "export_url": maps_url(start, seq[1:], "driving"),
        "elapsed": elapsed,
        "weather": weather_context(),
    }
    record_history()


def cmp_html(t_total, d_total) -> str:
    faster = None
    if t_total is not None and d_total is not None and t_total != d_total:
        faster = "transit" if t_total < d_total else "driving"

    def box(label, val, key):
        win = faster == key
        txt = fmt_dur(val) if val is not None else T("unavailable")
        badge = f"<span class='badge'>{T('faster_badge')}</span>" if win else ""
        return (f"<div class='box{' win' if win else ''}'><div class='lbl'>{label}</div>"
                f"<div class='val'>{txt}</div>{badge}</div>")

    return ("<div class='cmp'>" + box(T("mode_transit"), t_total, "transit")
            + box(T("mode_drive"), d_total, "driving") + "</div>")


def fare_summary(legs: list[dict]):
    totals: dict[str, float] = {}
    missing = []
    for i, l in enumerate(legs, 1):
        t = l["transit"]
        f = t.get("fare")
        if f:
            totals[f["currency"]] = totals.get(f["currency"], 0) + f["amount"]
        elif not (t["status"] == "ok" and t.get("seconds") == 0):
            missing.append(i)
    if not totals:
        return T("fare_unavail"), None
    head = " + ".join(fmt_money(v, c) for c, v in totals.items())
    note = (T("fare_incomplete", legs=", ".join(map(str, missing))) if missing else None)
    return head, note


def build_agenda(r: dict, day_start: datetime, mode: str):
    """Turn the optimized route into a timed agenda (travel + stay for every stop)."""
    seq, legs = r["ordered"], r["legs"]
    by_id = {s_["id"]: s_ for s_ in ss.stops}
    tr_lang = ui_lang() == "tr"
    label = {"transit": "Toplu taşıma" if tr_lang else "Transit",
             "drive": "Araç" if tr_lang else "Drive",
             "walk": "Yürüyüş" if tr_lang else "Walk"}
    plain = {"transit": "toplu taşıma" if tr_lang else "public transit",
             "drive": "araç" if tr_lang else "driving",
             "walk": "yürüyüş" if tr_lang else "walking"}
    t = day_start
    items = [{"kind": "start", "start": t, "end": t, "title": seq[0]["name"],
              "sub": T("day_begins"), "color": "#0f9d8a"}]
    unknown, mismatch, closed = [], [], []
    slot_map = SLOT_LABELS[ui_lang()]
    for i, leg in enumerate(legs):
        dest = seq[i + 1]
        stop = by_id.get(dest["id"], dest)
        tr, dr, wk = leg["transit"], leg["driving"], leg.get("walking")
        okw = wk if wk and wk["status"] == "ok" else None
        if mode == "transit":
            want = "transit"
            cands = [("transit", tr), ("walk", okw if okw and okw["seconds"] <= 1800 else None),
                     ("drive", dr), ("walk", okw)]
        else:
            want = "drive"
            cands = [("drive", dr), ("transit", tr), ("walk", okw)]
        chosen = next(((k, x) for k, x in cands if x and x["status"] == "ok"), None)
        secs, kind, bits = 0, None, []
        if chosen:
            kind, x = chosen
            secs = x["seconds"]
            if x.get("meters"):
                bits.append(fmt_dist(x["meters"]))
            if kind != want:
                bits.append(f"seçilen modda rota yok, {plain[kind]} kullanıldı" if tr_lang
                            else f"no route for the chosen mode, used {plain[kind]}")
            elif kind == "transit" and x.get("fare"):
                bits.append(("tahmini ücret " if tr_lang else "est. fare ")
                            + fmt_money(x["fare"]["amount"], x["fare"]["currency"]))
        else:
            unknown.append(i + 1)
        depart = t
        t = t + timedelta(minutes=math.ceil(secs / 60))
        title = (f"{label[kind]} · {fmt_dur(secs)} → {dest['name']}" if chosen
                 else (("Ulaşım süresi bilinmiyor" if tr_lang else "Travel time unknown") + f" → {dest['name']}"))
        items.append({"kind": "travel", "start": depart, "end": t, "title": title,
                      "sub": " · ".join(bits)})
        stay = int(stop.get("visit_minutes") or DEFAULT_STAY)
        arrive = t
        t = t + timedelta(minutes=stay)
        slot = stop.get("slot", "any")
        if slot_penalty(slot, arrive.hour * 60 + arrive.minute) > 0:
            if tr_lang:
                mismatch.append(f"{dest['name']} ziyareti {arrive:%H:%M} saatinde başlıyor; tercih edilen "
                                f"{slot_map[slot].lower()} aralığının dışında.")
            else:
                mismatch.append(f"{dest['name']} starts at {arrive:%H:%M}, outside its preferred "
                                f"{slot_map[slot].lower()} window.")
        is_open = open_status(stop.get("hours"), week_min_of(arrive), stay)
        if is_open is False:
            if tr_lang:
                closed.append(f"{dest['name']} {arrive:%H:%M} saatinde kapalı olabilir (Google açılış saatleri).")
            else:
                closed.append(f"{dest['name']} may be closed at {arrive:%H:%M} on {arrive:%A} "
                              "(opening hours from Google).")
        closed_tag = (" · Kapalı olabilir" if tr_lang else " · May be closed") if is_open is False else ""
        sub_txt = (f"{stay} dk · {t:%H:%M} bitiş{closed_tag}" if tr_lang
                   else f"{stay} min · until {t:%H:%M}{closed_tag}")
        items.append({"kind": "visit", "start": arrive, "end": t, "title": dest["name"],
                      "sub": sub_txt,
                      "addr": dest.get("address", ""),
                      "extra": stop.get("rationale") or "", "color": PALETTE[i % len(PALETTE)]})
    items.append({"kind": "end", "start": t, "end": t, "title": T("end_of_day"),
                  "sub": "", "color": "#d98a1f"})
    return items, unknown, mismatch, closed


def timeline_html(items: list[dict]) -> str:
    rows = []
    for k, it in enumerate(items):
        color = it.get("color", "#94a3b8")
        last = k == len(items) - 1
        dot = "<span class='tl-dot'></span>"
        if it["kind"] == "travel":
            dot = "<span class='tl-dot sm'></span>"
            body = (f"<div class='tl-travel'>{safe(it['title'])}"
                    + (f"<div class='sub'>{safe(it['sub'])}</div>" if it["sub"] else "") + "</div>")
        elif it["kind"] == "visit":
            extra = why_html(it.get("extra", ""))
            body = (f"<div class='tl-card'><div class='ttl'>{safe(it['title'])}</div>"
                    f"<div class='sub'>{safe(it['sub'])}</div>"
                    f"<div class='sub'>{safe(it['addr'])}</div>{extra}</div>")
        elif it["kind"] == "start":
            body = (f"<div class='tl-card'><div class='ttl'>{safe(it['title'])}</div>"
                    f"<div class='sub'>{safe(it['sub'])}</div></div>")
        else:
            body = f"<div class='tl-end'>{safe(it['title'])}</div>"
        line = "" if last else "<span class='tl-line'></span>"
        rows.append(f"<div class='tl-row' style='--c:{color}'>"
                    f"<div class='tl-time'>{it['start']:%H:%M}</div>"
                    f"<div class='tl-rail'>{dot}{line}</div><div class='tl-body'>{body}</div></div>")
    return "<div class='tl'>" + "".join(rows) + "</div>"


def ics_escape(text) -> str:
    return (str(text or "").replace("\\", "\\\\").replace(";", "\\;")
            .replace(",", "\\,").replace("\n", "\\n"))


def _ics_dt(d: datetime) -> str:
    """UTC instants when the time zone is known, so calendars show the right local time."""
    if d.tzinfo:
        return d.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return d.strftime("%Y%m%dT%H%M%S")


def build_ics(items: list[dict]) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//RouteGuide//Daily Plan//EN",
           "CALSCALE:GREGORIAN"]
    for n, it in enumerate(items):
        if it["kind"] not in ("visit", "travel"):
            continue
        title = it["title"] if it["kind"] == "visit" else "Travel: " + it["title"]
        out += ["BEGIN:VEVENT", f"UID:rg-{stamp}-{n}@routeguide", f"DTSTAMP:{stamp}",
                f"DTSTART:{_ics_dt(it['start'])}", f"DTEND:{_ics_dt(it['end'])}",
                f"SUMMARY:{ics_escape(title)}"]
        if it.get("addr"):
            out.append(f"LOCATION:{ics_escape(it['addr'])}")
        desc = it.get("extra") or it.get("sub")
        if desc:
            out.append(f"DESCRIPTION:{ics_escape(desc)}")
        out.append("END:VEVENT")
    out.append("END:VCALENDAR")
    return "\r\n".join(out)



def _pdf_safe(text: str) -> str:
    rep = {"ğ": "g", "Ğ": "G", "ş": "s", "Ş": "S", "ı": "i", "İ": "I",
           "—": "-", "–": "-", "→": "->", "·": "-", "✓": "OK", "⚠": "!",
           "✨": "*", "🕒": "", "📍": "", "🚌": "", "🚗": "", "🚶": ""}
    for k, v in rep.items():
        text = text.replace(k, v)
    out = []
    for ch in text:
        try:
            b = ch.encode("latin-1")
            out.append(ch if b[0] >= 32 else " ")
        except UnicodeEncodeError:
            out.append(" ")
    return "".join(out)


def _pdf_esc(text: str) -> str:
    s = _pdf_safe(text)
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _wrap_pdf(text: str, max_chars: int = 72) -> list[str]:
    words = _pdf_safe(text).split()
    lines, cur = [], ""
    for w in words:
        if len(cur) + len(w) + 1 <= max_chars:
            cur = f"{cur} {w}".strip()
        else:
            if cur:
                lines.append(cur)
            cur = w[:max_chars]
    if cur:
        lines.append(cur)
    return lines or [""]


def _mercator_xy(lat: float, lng: float, zoom: int) -> tuple[float, float]:
    scale = 256.0 * (2 ** zoom)
    x = (lng + 180.0) / 360.0 * scale
    siny = min(max(math.sin(math.radians(lat)), -0.9999), 0.9999)
    y = (0.5 - math.log((1.0 + siny) / (1.0 - siny)) / (4.0 * math.pi)) * scale
    return x, y


def _fit_static_map_viewport(pts: list[tuple[float, float]], w_px: int = 640, h_px: int = 220) -> tuple[float, float, int]:
    lats = [a for a, _ in pts]
    lngs = [b for _, b in pts]
    clat = (min(lats) + max(lats)) / 2.0
    clng = (min(lngs) + max(lngs)) / 2.0
    if len(pts) == 1:
        return clat, clng, 15
    for zoom in range(17, 2, -1):
        cx, cy = _mercator_xy(clat, clng, zoom)
        xs = [_mercator_xy(a, b, zoom)[0] for a, b in pts]
        ys = [_mercator_xy(a, b, zoom)[1] for a, b in pts]
        half_w = max((max(xs) - min(xs)) / 2.0 + 48.0, 1.0)
        half_h = max((max(ys) - min(ys)) / 2.0 + 48.0, 1.0)
        if half_w <= w_px * 0.46 and half_h <= h_px * 0.46:
            return clat, clng, zoom
    return clat, clng, 4


def fetch_static_map_png(ordered: list[dict], mode: str = "driving") -> tuple[bytes | None, dict | None]:
    """Fetch Google Maps Static API PNG with fixed center/zoom so overlays align to exact coords."""
    if not MAPS_KEY:
        return None, None
    pts = [(float(p["lat"]), float(p["lng"])) for p in (ordered or [])
           if p.get("lat") is not None and p.get("lng") is not None][:6]
    if not pts:
        return None, None
    w_px, h_px, scale = 640, 220, 2
    clat, clng, zoom = _fit_static_map_viewport(pts, w_px, h_px)
    vp = {"lat": clat, "lng": clng, "zoom": zoom, "w": w_px * scale, "h": h_px * scale}
    coord_str = "|".join(f"{a:.5f},{b:.5f}" for a, b in pts)

    cache = None
    try:
        cache = ss.cache.setdefault("static_map", {})
        ck = f"{mode}|{zoom}|{coord_str}"
        if isinstance(cache.get(ck), (bytes, bytearray)):
            return bytes(cache[ck]), vp
    except Exception:
        cache = None
        ck = None

    params = [
        ("center", f"{clat:.5f},{clng:.5f}"),
        ("zoom", str(zoom)),
        ("size", f"{w_px}x{h_px}"),
        ("scale", str(scale)),
        ("maptype", "roadmap"),
        ("format", "png"),
        ("key", MAPS_KEY),
    ]
    if len(pts) > 1:
        params.append(("path", f"color:0x1d4ed8cc|weight:4|{coord_str}"))
    try:
        resp = _http("GET", "https://maps.googleapis.com/maps/api/staticmap", params=params)
        raw = resp.content if resp.status_code == 200 else None
        if raw and raw.startswith(b"\x89PNG\r\n\x1a\n"):
            try:
                ss.cache.pop("static_map_err", None)
            except Exception:
                pass
            if cache is not None and ck:
                cache[ck] = raw
            return raw, vp
        # Retry once at scale=1 in case scale=2 is rejected
        params_1x = [(k, ("1" if k == "scale" else v)) for k, v in params]
        resp1 = _http("GET", "https://maps.googleapis.com/maps/api/staticmap", params=params_1x)
        raw1 = resp1.content if resp1.status_code == 200 else None
        if raw1 and raw1.startswith(b"\x89PNG\r\n\x1a\n"):
            vp = dict(vp, w=w_px, h=h_px)
            try:
                ss.cache.pop("static_map_err", None)
            except Exception:
                pass
            if cache is not None and ck:
                cache[ck] = raw1
            return raw1, vp
        err_hdr = (resp1.headers.get("X-Staticmap-API-Warning")
                   or resp1.headers.get("X-Goog-Api-Warning")
                   or resp.headers.get("X-Staticmap-API-Warning")
                   or "")
        snippet = ""
        try:
            txt = (resp1.text or resp.text or "").strip()
            if txt and not txt.startswith("\x89PNG"):
                snippet = re.sub(r"\s+", " ", txt)[:120]
        except Exception:
            pass
        msg = f"HTTP {resp1.status_code}" + (f" ({err_hdr})" if err_hdr else "") + (f": {snippet}" if snippet else "")
        log.warning("Maps Static API failed: %s", msg)
        try:
            ss.cache["static_map_err"] = msg
        except Exception:
            pass
    except Exception as e:
        log.warning("Maps Static API request error: %s", e)
        try:
            ss.cache["static_map_err"] = str(e)
        except Exception:
            pass
    return None, vp


def _overlay_route_on_map_png(png_bytes: bytes, ordered: list[dict], vp: dict | None) -> bytes:
    """Draw exact coordinate-aligned connecting lines and numbered S/1..N pins over the map image."""
    if not vp:
        return png_bytes
    try:
        from io import BytesIO
        from PIL import Image, ImageDraw, ImageFont
        im = Image.open(BytesIO(png_bytes)).convert("RGBA")
        w, h = im.size
        cx_w, cy_w = _mercator_xy(vp["lat"], vp["lng"], vp["zoom"])
        factor = float(vp.get("w", w)) / float(w // 2 if w >= 640 else w) if vp.get("w") else 2.0
        scale_px = 2.0 if factor >= 1.5 else 1.0
        draw = ImageDraw.Draw(im, "RGBA")

        coords = []
        for p in (ordered or [])[:6]:
            if p.get("lat") is None or p.get("lng") is None:
                continue
            px_w, py_w = _mercator_xy(float(p["lat"]), float(p["lng"]), vp["zoom"])
            sx = w / 2.0 + (px_w - cx_w) * scale_px
            sy = h / 2.0 + (py_w - cy_w) * scale_px
            coords.append((sx, sy))

        if len(coords) > 1:
            line_w = max(5, int(round(4 * scale_px)))
            draw.line(coords, fill=(29, 78, 216, 230), width=line_w, joint="curve")

        r_pin = max(14, int(round(12 * scale_px)))
        font = ImageFont.load_default()
        for idx, (sx, sy) in enumerate(coords):
            fill = (14, 165, 198, 255) if idx == 0 else (47, 91, 234, 255)
            draw.ellipse((sx - r_pin - 2, sy - r_pin - 2, sx + r_pin + 2, sy + r_pin + 2),
                         fill=(255, 255, 255, 255))
            draw.ellipse((sx - r_pin, sy - r_pin, sx + r_pin, sy + r_pin), fill=fill)
            lbl = "S" if idx == 0 else str(idx)
            bbox = draw.textbbox((0, 0), lbl, font=font)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            draw.text((sx - tw / 2.0, sy - th / 2.0), lbl, fill=(255, 255, 255, 255), font=font)

        out = BytesIO()
        im.save(out, format="PNG")
        return out.getvalue()
    except Exception:
        return png_bytes


def _png_to_pdf_xobjects(png_bytes: bytes, obj_num_rgb: int, obj_num_mask: int | None = None):
    """Convert PNG bytes to PDF RGB FlateDecode XObject (and optional SMask) via Pillow."""
    try:
        from io import BytesIO
        from PIL import Image
        im = Image.open(BytesIO(png_bytes))
        w, h = im.size
        if im.mode in ("RGBA", "LA") or ("transparency" in im.info):
            rgba = im.convert("RGBA")
            raw_rgba = rgba.tobytes()
            rgb = bytearray(w * h * 3)
            alpha = bytearray(w * h)
            for i in range(w * h):
                j = i * 4
                rgb[i * 3] = raw_rgba[j]
                rgb[i * 3 + 1] = raw_rgba[j + 1]
                rgb[i * 3 + 2] = raw_rgba[j + 2]
                alpha[i] = raw_rgba[j + 3]
            rgb_z = zlib.compress(bytes(rgb), level=6)
            mask_z = zlib.compress(bytes(alpha), level=6)
            mask_ref = f" /SMask {obj_num_mask} 0 R" if obj_num_mask else ""
            rgb_obj = (
                f"{obj_num_rgb} 0 obj << /Type /XObject /Subtype /Image /Width {w} /Height {h} "
                f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode /Length {len(rgb_z)}{mask_ref} >>\n"
                f"stream\n".encode("ascii") + rgb_z + b"\nendstream\nendobj\n"
            )
            mask_obj = None
            if obj_num_mask:
                mask_obj = (
                    f"{obj_num_mask} 0 obj << /Type /XObject /Subtype /Image /Width {w} /Height {h} "
                    f"/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode /Length {len(mask_z)} >>\n"
                    f"stream\n".encode("ascii") + mask_z + b"\nendstream\nendobj\n"
                )
            return rgb_obj, mask_obj
        rgb_bytes = im.convert("RGB").tobytes()
        rgb_z = zlib.compress(rgb_bytes, level=6)
        rgb_obj = (
            f"{obj_num_rgb} 0 obj << /Type /XObject /Subtype /Image /Width {w} /Height {h} "
            f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode /Length {len(rgb_z)} >>\n"
            f"stream\n".encode("ascii") + rgb_z + b"\nendstream\nendobj\n"
        )
        return rgb_obj, None
    except Exception:
        return None, None


def build_agenda_pdf(r: dict, items: list[dict], day_start: datetime, mode: str, w: dict | None) -> bytes:
    """Zero-dependency A4 single-page PDF trip card with Google Maps image & aligned route overlay."""
    cmds = []
    # Header banner (A4: 595 x 842)
    cmds.append("0.118 0.227 0.541 rg 0 762 595 80 re f")
    cmds.append("1 1 1 rg BT /F2 18 Tf 36 806 Td (RouteGuide - Daily Trip Card) Tj ET")
    sub = f"{day_start:%Y-%m-%d %H:%M} | Mode: {mode.upper()}"
    if w:
        sub += f" | {w['temp_c']}C, {w['precip_prob']}% precip"
    cmds.append(f"0.85 0.92 1 rg BT /F1 10 Tf 36 784 Td ({_pdf_esc(sub)}) Tj ET")

    # Map box (top band: x=36..559, y=612..746)
    mx, my, mw, mh = 36.0, 612.0, 523.0, 134.0
    seq = r.get("ordered") or []
    map_png, vp = fetch_static_map_png(seq, mode)
    map_xobjs = []
    has_gmaps_img = False

    if map_png:
        laid_png = _overlay_route_on_map_png(map_png, seq, vp)
        rgb_obj, mask_obj = _png_to_pdf_xobjects(laid_png, 7, 8)
        if rgb_obj:
            has_gmaps_img = True
            img_w, img_h = 344.0, 134.0
            cmds.append(f"q {img_w:.1f} 0 0 {img_h:.1f} {mx:.1f} {my:.1f} cm /GMAP Do Q")
            lx0, lw = mx + img_w, mw - img_w
            cmds.append(f"0.972 0.980 0.996 rg {lx0:.1f} {my:.1f} {lw:.1f} {mh:.1f} re f")
            cmds.append(f"0.796 0.835 0.882 RG 0.8 w {mx:.1f} {my:.1f} {mw:.1f} {mh:.1f} re S")
            cmds.append(f"0.32 0.39 0.48 rg BT /F2 8.5 Tf {lx0+10:.1f} 732 Td (GOOGLE MAPS ROUTE) Tj ET")
            for idx, pt in enumerate(seq[:6]):
                lbl = "S" if idx == 0 else str(idx)
                ly = 716 - idx * 17
                if ly >= my + 8:
                    cmds.append(
                        f"0.08 0.14 0.23 rg BT /F1 8 Tf {lx0+10:.1f} {ly} Td "
                        f"({_pdf_esc(lbl + '. ' + str(pt.get('name', ''))[:25])}) Tj ET"
                    )
            map_xobjs.append(rgb_obj)
            if mask_obj:
                map_xobjs.append(mask_obj)

    if not has_gmaps_img:
        cmds.append(f"0.965 0.976 0.992 rg {mx} {my} {mw} {mh} re f")
        cmds.append(f"0.796 0.835 0.882 RG 0.8 w {mx} {my} {mw} {mh} re S")
        cmds.append("0.32 0.39 0.48 rg BT /F2 9 Tf 46 732 Td (ROUTE MAP SUMMARY) Tj ET")
        pts = [(float(p["lng"]), float(p["lat"]), p["name"]) for p in seq if p.get("lat") is not None]
        if pts:
            lngs = [pt[0] for pt in pts]
            lats = [pt[1] for pt in pts]
            min_x, max_x = min(lngs), max(lngs)
            min_y, max_y = min(lats), max(lats)
            span_x = max(max_x - min_x, 0.004)
            span_y = max(max_y - min_y, 0.004)
            px0, py0, pw, ph = mx + 28, my + 20, 250.0, 96.0
            cmds.append("0.88 0.91 0.95 RG 0.5 w")
            for g in range(1, 4):
                gx = px0 + pw * g / 4
                gy = py0 + ph * g / 4
                cmds.append(f"{gx:.1f} {py0:.1f} m {gx:.1f} {py0+ph:.1f} l S")
                cmds.append(f"{px0:.1f} {gy:.1f} m {px0+pw:.1f} {gy:.1f} l S")
            coords = [
                (px0 + (x - min_x) / span_x * pw, py0 + (y - min_y) / span_y * ph, nm)
                for x, y, nm in pts
            ]
            if len(coords) > 1:
                cmds.append("0.184 0.357 0.918 RG 1.8 w")
                cmds.append(f"{coords[0][0]:.1f} {coords[0][1]:.1f} m " +
                            " ".join(f"{cx:.1f} {cy:.1f} l" for cx, cy, _ in coords[1:]) + " S")
            for idx, (cx, cy, nm) in enumerate(coords):
                if idx == 0:
                    cmds.append("0.055 0.647 0.914 rg")
                else:
                    cmds.append("0.184 0.357 0.918 rg")
                cmds.append(f"{cx-6:.1f} {cy-6:.1f} 12 12 re f")
                lbl = "S" if idx == 0 else str(idx)
                cmds.append(f"1 1 1 rg BT /F2 7.5 Tf {cx-2.5:.1f} {cy-2.5:.1f} Td ({lbl}) Tj ET")
                ly = 720 - idx * 17
                if ly >= my + 12:
                    cmds.append(f"0.08 0.14 0.23 rg BT /F1 8.5 Tf 332 {ly} Td ({_pdf_esc(lbl + '. ' + nm[:34])}) Tj ET")

    # Agenda list
    y = 588.0
    cmds.append("0.08 0.14 0.23 rg BT /F2 11 Tf 36 592 Td (DAILY AGENDA) Tj ET")
    cmds.append("0.85 0.89 0.94 RG 0.8 w 36 586 m 559 586 l S")
    y = 568.0
    for it in items:
        if y < 44:
            break
        if it["kind"] == "end":
            tstr = f"{it['start']:%H:%M}"
            cmds.append(f"0.06 0.55 0.40 rg BT /F2 9.5 Tf 36 {y:.1f} Td ({_pdf_esc(tstr + '  ' + it['title'])}) Tj ET")
            y -= 18
            continue
        tstr = f"{it['start']:%H:%M} - {it['end']:%H:%M}"
        if it["kind"] == "travel":
            line = f"{tstr}   {it['title']} ({it.get('sub', '')})"
            cmds.append(f"0.35 0.43 0.53 rg BT /F1 8.5 Tf 42 {y:.1f} Td ({_pdf_esc(line[:92])}) Tj ET")
            y -= 15
        else:
            cmds.append(f"0.184 0.357 0.918 rg BT /F2 9.5 Tf 36 {y:.1f} Td ({_pdf_esc(tstr)}) Tj ET")
            cmds.append(f"0.08 0.14 0.23 rg BT /F2 10 Tf 112 {y:.1f} Td ({_pdf_esc(it['title'][:60])}) Tj ET")
            y -= 13
            if it.get("sub"):
                cmds.append(f"0.32 0.39 0.48 rg BT /F1 8.5 Tf 112 {y:.1f} Td ({_pdf_esc(it['sub'][:78])}) Tj ET")
                y -= 12
            if it.get("extra"):
                for wl in _wrap_pdf(it["extra"], 76)[:2]:
                    if y < 44:
                        break
                    cmds.append(f"0.15 0.28 0.55 rg BT /F1 8 Tf 118 {y:.1f} Td ({_pdf_esc('AI: ' + wl)}) Tj ET")
                    y -= 11
            y -= 5

    cmds.append("0.45 0.52 0.62 rg BT /F1 8 Tf 36 22 Td (Generated by RouteGuide) Tj ET")
    stream_bytes = zlib.compress("\n".join(cmds).encode("latin-1", errors="replace"))

    res_xobj = " /XObject << /GMAP 7 0 R >>" if has_gmaps_img else ""
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        f"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R /F2 5 0 R >>{res_xobj} >> /Contents 6 0 R >> endobj\n".encode("ascii"),
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >> endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >> endobj\n",
        f"6 0 obj << /Length {len(stream_bytes)} /Filter /FlateDecode >>\nstream\n".encode("ascii") + stream_bytes + b"\nendstream\nendobj\n",
    ]
    for xo in map_xobjs:
        objs.append(xo)
    buf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for o in objs:
        offsets.append(len(buf))
        buf.extend(o)
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    return bytes(buf)
def render_agenda(r: dict):
    mode = st.radio(
        T("travel_by"), ["transit", "drive"],
        format_func=lambda m: T(f"mode_{m}"), horizontal=True, key="agenda_mode",
    )
    day_start = planned_departure()
    items, unknown, mismatch, closed = build_agenda(r, day_start, mode)
    w = r.get("weather") or weather_context()
    if w:
        st.markdown(weather_pill_html(w), unsafe_allow_html=True)
    if ss.day_summary:
        st.markdown(f"<div class='daycard'><b>{T('day_overview')}</b><br>{safe(ss.day_summary)}</div>",
                    unsafe_allow_html=True)
    total_min = int((items[-1]["start"] - day_start).total_seconds() // 60)
    summary_left = T("runs_summary", start=f"{day_start:%H:%M}", end=f"{items[-1]['start']:%H:%M}",
                     dur=fmt_dur(total_min * 60))
    summary_right = ""
    if ss.day_hours:
        if total_min > ss.day_hours * 60:
            summary_right = f"<span class='warn'>⚠ {T('over_hours', dur=fmt_dur(total_min * 60), h=ss.day_hours)}</span>"
        else:
            summary_right = f"<span class='ok'>✓ {T('fits_hours', h=ss.day_hours)}</span>"
    st.markdown(f"<div class='summary-pill'><span>🕒 {safe(summary_left)}</span>{summary_right}</div>",
                unsafe_allow_html=True)
    st.markdown(timeline_html(items), unsafe_allow_html=True)
    for m in closed:
        st.warning(m)
    if unknown:
        st.warning(T("unknown_legs", legs=", ".join(map(str, unknown))))
    for m in mismatch[:3]:
        st.info(m)
    if mode == "transit":
        st.caption(T("fare_disclaimer"))
    c_ics, c_pdf = st.columns(2)
    c_ics.download_button(T("add_ics"), data=build_ics(items),
                          file_name="routeguide-day-plan.ics", mime="text/calendar",
                          key="ics_dl", use_container_width=True)
    pdf_bytes = build_agenda_pdf(r, items, day_start, mode, w)
    c_pdf.download_button(T("add_pdf"), data=pdf_bytes,
                          file_name="routeguide-trip-card.pdf", mime="application/pdf",
                          key="pdf_dl", use_container_width=True)
    sm_err = ss.cache.get("static_map_err")
    if sm_err:
        st.caption(
            ("PDF haritası için Maps Static API yanıt vermedi (" if ui_lang() == "tr" else
             "Maps Static API did not return an image (")
            + f"{safe(sm_err)}"
            + ("); Google Cloud'da Maps Static API'yi etkinleştirin. Şimdilik yedek çizim kullanıldı."
               if ui_lang() == "tr" else
               "); enable Maps Static API in Google Cloud. Fallback drawing used.")
        )


def render_route(r: dict):
    legs = r["legs"]
    st.markdown(T("opt_route_hdr"))
    info = {
        "planned": T("depart_planned"),
        "past": T("depart_past"),
        "unavailable": T("depart_unavail"),
    }.get(r.get("depart_info"), "")
    if info:
        st.caption(info)
    st.markdown("  \n".join(
        (T("start_badge", name=safe(name)) if i == 0 else T("stop_n", i=i, name=safe(name)))
        for i, name in enumerate(r["sequence"])), unsafe_allow_html=True)

    st.markdown(T("total_travel_hdr"))
    st.markdown(cmp_html(r["transit_total"], r["driving_total"]), unsafe_allow_html=True)
    t, d = r["transit_total"], r["driving_total"]
    if t is not None and d is not None and t != d:
        winner = T("mode_transit") if t < d else T("mode_drive")
        st.caption(T("faster_note", winner=winner, dur=fmt_dur(abs(t - d))))
    if t is None:
        bad = [str(i) for i, l in enumerate(legs, 1) if l["transit"]["status"] != "ok"]
        st.warning(T("transit_unavail", legs=", ".join(bad)))
    if d is None:
        err_part = f" ({r['driving_error']})" if r["driving_error"] else ""
        st.warning(T("drive_unavail", err=err_part))

    head, note = fare_summary(legs)
    st.markdown(f"<div class='fare'>{T('est_fare_hdr')}<br><b>" + safe(head) + "</b>"
                + (f"<br><span class='sub'>{safe(note)}</span>" if note else "") + "</div>",
                unsafe_allow_html=True)
    st.caption(T("fare_disclaimer"))

    st.markdown(T("leg_by_leg"))
    tr_lang = ui_lang() == "tr"
    for i, l in enumerate(legs, 1):
        t_, d_, w_ = l["transit"], l["driving"], l.get("walking")
        if t_["status"] == "ok":
            tx = (("Toplu taşıma: " if tr_lang else "Transit: ") + fmt_dur(t_["seconds"])
                  + (f" · {fmt_dist(t_['meters'])}" if t_.get("meters") else ""))
            tx += (" · " + fmt_money(t_["fare"]["amount"], t_["fare"]["currency"])
                   if t_.get("fare") else (" · ücret bilgisi yok" if tr_lang else " · fare not available"))
        else:
            tx = "Toplu taşıma: rota bulunamadı · ücret bilgisi yok" if tr_lang else "Transit: no route found · fare not available"
            if w_ and w_["status"] == "ok":
                tx += ("  \n" + ("Yürüyüş: " if tr_lang else "Walk: ")
                       + f"{fmt_dur(w_['seconds'])} · {fmt_dist(w_['meters'])}")
        dx = (("Araç: " if tr_lang else "Drive: ")
              + (fmt_dur(d_["seconds"]) + (f" · {fmt_dist(d_['meters'])}" if d_.get("meters") else "")
                 if d_ and d_["status"] == "ok" else T("unavailable")))
        with st.container(border=True):
            st.markdown(f"**{i}. {safe(l['from'])} → {safe(l['to'])}**  \n{tx}  \n{dx}  \n"
                        f"[{T('open_leg_maps')}]({l['url']})",
                        unsafe_allow_html=True)

    st.markdown(T("export_hdr"))
    st.link_button(T("open_gmaps"), r["export_url"], type="primary", use_container_width=True)
    with st.expander(T("copy_link")):
        st.code(r["export_url"], language=None)
    c_calc, c_ref = st.columns([2, 1])
    c_calc.caption(T("calc_in", sec=r["elapsed"]))
    c_ref.button(T("refresh_live"), on_click=lambda: ss.cache.pop("legs", None),
                 key="refresh_legs", help=T("refresh_help"))


def render_results():
    r = ss.result
    if ss.gen_error:
        st.error(ss.gen_error)
    if not r:
        return
    if r["signature"] != current_signature():
        st.info(T("sig_changed"))
        return
    t1, t2 = st.tabs([T("tab_agenda"), T("tab_route_cmp")])
    with t1:
        render_agenda(r)
    with t2:
        render_route(r)


def section_favorite():
    if not (ss.start and ss.stops):
        return
    st.markdown(T("save_this_plan"))
    show_flash("fav")
    default = ss.start["name"] + " → " + ss.stops[0]["name"]
    if len(ss.stops) > 1:
        default += f" +{len(ss.stops) - 1}"
    key = f"fav_name_{abs(hash(default)) % 100000}"
    c_in, c_btn = st.columns([2, 1])
    c_in.text_input(T("fav_name_lbl"), value=default[:60], key=key, max_chars=60,
                    label_visibility="collapsed")
    c_btn.button(T("save_as_fav"), on_click=cb_save_favorite, args=(key,), key="fav_save")


def section_generate():
    with st.container(key="sec_gen"):
        step_header(3, T("step3"), "#d98a1f")
        if not ss.start:
            st.info(T("build_start_first"))
            return
        c1, c2 = st.columns(2)
        c1.date_input(T("date_lbl"), value=local_now().date(), key="day_date")
        c2.time_input(T("day_starts_at"), value=dtime(9, 0), key="day_start_time", step=900)
        if ss.start.get("tz"):
            st.caption(T("tz_local", tz=ss.start["tz"]))
        elif ss.tz_error:
            st.caption(T("tz_fail"))
        st.checkbox(T("opt_checkbox"), key="optimize")
        go = st.button(T("build_my_day"), type="primary", use_container_width=True, key="gen")
        if go or ss.pop("auto_generate", False):
            with st.status(T("calc_spinner"), expanded=True) as _gst:
                generate(status_cb=lambda m: _gst.write(m))
                _gst.update(label=T("step_prog_done"), state="complete", expanded=False)
        render_results()
        section_favorite()


# --------------------------------------------------------------------------
# App
# --------------------------------------------------------------------------


def mobile_dock_html() -> str:
    r = ss.result
    if not r or r.get("signature") != current_signature():
        return ""
    n_stops = max(0, len(r.get("ordered") or []) - 1)
    mode = ss.get("agenda_mode", "transit")
    dur = r["driving_total"] if mode == "drive" else r["transit_total"]
    if dur is None:
        dur = r["transit_total"] if r["transit_total"] is not None else r["driving_total"]
    dur_txt = fmt_dur(dur) if dur is not None else T("unavailable")
    w = r.get("weather")
    w_txt = f"<span>{w['icon']} {w['temp_c']}°C</span>" if w else ""
    return (
        "<div class='mobile-dock'>"
        f"<div class='dock-meta'><span>📍 {safe(T('stops_short', n=n_stops))}</span>"
        f"<span>· 🕒 {safe(dur_txt)}</span>{w_txt}</div>"
        f"<a class='dock-btn' href='{safe(r['export_url'])}' target='_blank' rel='noopener'>"
        f"🗺️ {safe(T('open_gmaps_short'))}</a></div>"
    )

def main():
    init_state()
    dark = is_dark()
    st.markdown(build_css(dark) + build_bg_css(dark), unsafe_allow_html=True)
    if not MAPS_KEY:
        st.error(T("maps_key_missing"))
        st.stop()
    handle_oauth_callback()
    restore_session()
    run_js_task()
    sync_account()
    top_bar()
    st.markdown(hero_html(), unsafe_allow_html=True)
    if not GEMINI_KEY:
        st.caption(T("gemini_missing"))
    section_account()
    section_start()
    section_stops()
    section_generate()
    st.button(T("reset_session"), on_click=lambda: ss.clear(), key="reset")
    dock = mobile_dock_html()
    if dock:
        st.markdown(dock, unsafe_allow_html=True)


main()
