import streamlit as st
import os
from openai import OpenAI
from dotenv import load_dotenv
import requests
import time
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
import re
import json
import pydeck as pdk
import pandas as pd
import math
from datetime import datetime, timezone, date, timedelta
import hashlib
import openai
import uuid
from fpdf import FPDF
import base64
from sqlalchemy import text
 
DAY_COLORS = [
    [230, 80, 60], [70, 110, 200], [60, 170, 90], [200, 140, 60],
    [160, 80, 190], [40, 170, 180], [220, 90, 150],
]

load_dotenv()
api_key = os.environ.get("OPENAI_API_KEY")
if not api_key:
    st.error("OPENAI_API_KEY is missing. Set it in .env (local) or under Secrets (Streamlit Cloud).")
    st.stop()
client = OpenAI(api_key=api_key, timeout=60, max_retries=3)
 
DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
os.makedirs(DATA_DIR, exist_ok=True)
IMAGE_DIR = os.path.join(DATA_DIR, "images")
os.makedirs(IMAGE_DIR, exist_ok=True)
 
FEEDBACK_FILE = os.path.join(DATA_DIR, "feedback.jsonl")

# ---------- Database ----------
@st.cache_resource(show_spinner=False)
def get_db():
    """The SQL connection, or None if no database is configured."""
    try:
        return st.connection("db", type="sql")
    except Exception as e:
        print(f"Database unavailable: {e}")
        return None

def db_execute(sql, params=None):
    """Run an INSERT. Returns True if it worked. Never crashes the app."""
    conn = get_db()
    if conn is None:
        return False
    try:
        with conn.session as s:
            s.execute(text(sql), params or {})
            s.commit()
        return True
    except Exception as e:
        print(f"Database write failed: {e}")
        return False

def db_query(sql, params=None, ttl=0):
    """Run a SELECT and return a DataFrame, or None if the database isn't available."""
    conn = get_db()
    if conn is None:
        return None
    try:
        return conn.query(sql, params=params, ttl=ttl)
    except Exception as e:
        print(f"Database read failed: {e}")
        return None

def log_event(event, **props):
    db_execute(
        "insert into events (session_id, user_email, event, props) "
        "values (:sid, :email, :event, cast(:props as jsonb))",
        {"sid": SESSION_ID, "email": current_user(), "event": event,
         "props": json.dumps(props, ensure_ascii=False)},
    )

def log_search(destination, days, pace, interests, success, seconds, model, fast, compare):
    db_execute(
        """insert into searches (session_id, user_email, destination, days, pace, interests,
                                 fast_mode, compare, success, total_seconds, model)
           values (:sid, :email, :destination, :days, :pace, :interests,
                   :fast, :compare, :success, :seconds, :model)""",
        {"sid": SESSION_ID, "email": current_user(), "destination": destination, "days": int(days), "pace": pace,
         "interests": list(interests), "fast": fast, "compare": compare,
         "success": bool(success), "seconds": round(seconds, 1), "model": model},
    )

# ---------- Login ----------
def auth_configured():
    """True if [auth] is in the secrets, so login is possible."""
    try:
        return "auth" in st.secrets
    except Exception:
        return False

def current_user():
    """The logged-in user's email, or None."""
    try:
        return st.user.email if st.user.is_logged_in else None
    except Exception:
        return None
 
# Set USER_AGENT in your .env, e.g. USER_AGENT="trip-planner-capstone/1.0 (your contact)"
user_agent = os.environ.get("USER_AGENT", "trip-planner-capstone/1.0")
headers = {"User-Agent": user_agent}
 
NOVATIM_URL = "https://nominatim.openstreetmap.org/search"
OVERPASS_URLS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]
PHOTON_URL = "https://photon.komoot.io/api/"
OSM_TYPES = {"N": "node", "W": "way", "R": "relation"}
VIKIVOYAGE_URL="https://en.wikivoyage.org/w/api.php"
WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
WEATHER_CODES = {
    0: "☀️ Clear", 1: "🌤️ Mostly clear", 2: "⛅ Partly cloudy", 3: "☁️ Overcast",
    45: "🌫️ Fog", 48: "🌫️ Fog", 51: "🌦️ Drizzle", 53: "🌦️ Drizzle", 55: "🌦️ Drizzle",
    61: "🌧️ Rain", 63: "🌧️ Rain", 65: "🌧️ Heavy rain", 71: "🌨️ Snow", 73: "🌨️ Snow",
    75: "🌨️ Heavy snow", 80: "🌦️ Showers", 81: "🌦️ Showers", 82: "⛈️ Heavy showers",
    95: "⛈️ Thunderstorm", 96: "⛈️ Thunderstorm", 99: "⛈️ Thunderstorm",
}
IMAGE_MODEL = "gpt-image-2.5-flare"
MAX_AI_IMAGES_PER_SESSION = 3

def wait_time(response, attempt):
    """Use the server's Retry-After if it sends one, otherwise 1, 2, 4, 8 s."""
    retry_after = response.headers.get("Retry-After") if response is not None else None
    if retry_after and retry_after.isdigit():
        return min(int(retry_after), 30)
    return 2 ** attempt
 
@st.cache_data(show_spinner=False)
def geocoder(city):
    for attempt in range(4):
        try:
            r = None
            r = requests.get(
                NOVATIM_URL,
                params={"q": city, "format": "json", "limit": 1},
                headers=headers,
                timeout=15
            )
            if r.status_code == 200:
                results = r.json()
                if not results:
                    return None                       # nothing found
                top = results[0]
 
                return float(top["lat"]), float(top["lon"]), top["display_name"]
            elif r.status_code not in (429, 500, 502, 503, 504):
                break 
        except (requests.RequestException, KeyError, ValueError, TypeError):
            pass
        time.sleep(wait_time(r, attempt))
    raise RuntimeError(f"Geocoding failed for {city}")
 
CATEGORIES = {
    "Restaurants": ("amenity", "restaurant"),
    "Cafés":       ("amenity", "cafe"),
    "Museums":     ("tourism", "museum"),
    "Parks":       ("leisure", "park"),
    "Attractions": ("tourism", "attraction"),
}
 
INTERESTS = {
    "food":     ["Restaurants", "Cafés"],
    "history":  ["Museums"],
    "culture":  ["Attractions"],
    "outdoors": ["Parks"],
}
 
@st.cache_data(ttl=86400, show_spinner=False)
def find_pois(lat, lon, categories, radius=1000, limit=20):
    """One Overpass request for all categories. `categories` must be a tuple."""
    parts = []
    for category in categories:
        key, value = CATEGORIES[category]
        parts.append(f'nwr["{key}"="{value}"]["name"](around:{radius},{lat},{lon});\nout center {limit};')
    query = "[out:json][timeout:12];\n" + "\n".join(parts)

    for attempt, url in enumerate(OVERPASS_URLS):
        r = None
        try:
            r = requests.post(
                url,
                data={"data": query},
                headers=headers,
                timeout=(5, 15)
            )
            if r.status_code == 200:
                results = r.json()
                elements = results.get("elements", [])
                if not elements and "remark" in results:
                    raise ValueError(f"Overpass remark: {results['remark']}")
                pois = {}
 
                for element in elements:
                    tags = element.get("tags", {})
                    category = next((c for c in categories if tags.get(CATEGORIES[c][0]) == CATEGORIES[c][1]), None)
                    if category is None:
                        continue
                    poi_id = f"{element['type']}/{element['id']}"
                    pois[poi_id] = {
                        "poi_id": poi_id,
                        "name": tags.get("name"),
                        "category": category,
                        "lat": element.get("lat") or element.get("center", {}).get("lat"),
                        "lon": element.get("lon") or element.get("center", {}).get("lon"),
                        "url": tags.get("website") or "No website found"
                    }
                return list(pois.values())
            if r.status_code == 429:
                time.sleep(wait_time(r, attempt))
            elif r.status_code not in (500, 502, 503, 504):
                break
            print("Overpass status:", url, r.status_code)
        except (requests.RequestException, KeyError, ValueError, TypeError) as e:
            print("Overpass error:", url, e)
    raise RuntimeError("all Overpass servers failed or timed out")

@st.cache_data(ttl=86400, show_spinner=False)
def find_pois_photon(lat, lon, categories, radius=1000, limit=20):
    """Fallback when Overpass is down: same OSM data via Photon."""
    dlat = radius / 111_000                                       # metres → degrees latitude
    dlon = radius / (111_000 * math.cos(math.radians(lat)))       # degrees of longitude shrink toward the poles
    bbox = f"{lon - dlon},{lat - dlat},{lon + dlon},{lat + dlat}"

    pois = {}
    any_success = False
    for category in categories:
        key, value = CATEGORIES[category]
        try:
            r = requests.get(
                PHOTON_URL,
                params={"q": value, "osm_tag": f"{key}:{value}", "bbox": bbox,
                        "lat": lat, "lon": lon, "limit": limit},
                headers=headers,
                timeout=(5, 15),
            )
            r.raise_for_status()
            features = r.json().get("features", [])
            any_success = True
        except (requests.RequestException, ValueError) as e:
            print("Photon error:", category, e)
            continue

        for f in features:
            props = f.get("properties", {})
            coords = f.get("geometry", {}).get("coordinates") or [None, None]
            if not props.get("name") or props.get("osm_type") not in OSM_TYPES:
                continue
            poi_id = f"{OSM_TYPES[props['osm_type']]}/{props['osm_id']}"
            pois[poi_id] = {
                "poi_id": poi_id,
                "name": props["name"],
                "category": category,
                "lat": coords[1],
                "lon": coords[0],
                "url": props.get("website") or "No website found",
            }

    if not any_success:
        raise RuntimeError("Photon failed for every category")
    return list(pois.values())
 
def search_pois(city, interests, radius=1000, limit=20):
    radius = max(300, min(int(radius), 5000))
    try:
        location = geocoder(city)
    except RuntimeError as e:
        return {"error": str(e)}
    if location is None:
        return {"error": f"Could not find {city}. Try adding the country, e.g. 'Paris, France'."}
    lat, lon, name = location
    categories = tuple(sorted({c for i in interests for c in INTERESTS.get(i, [])}))
    if not categories:
        return {"error": "No valid interests were given."}
    pois = []
    wide_radius = min(radius * 3, 5000)
    for search_radius in (radius, wide_radius):
        try:
            pois = find_pois_photon(lat, lon, categories, radius=search_radius, limit=limit)
            print(f"Photon returned {len(pois)} POIs")
        except RuntimeError as e:
            print("Photon failed, trying Overpass:", e)
            try:
                pois = find_pois(lat, lon, categories, radius=search_radius, limit=limit)
            except RuntimeError as e2:
                return {"error": f"Both place services are unavailable right now ({e2}). Try again in a minute."}
        if pois:
            break
    if not pois:
        return {"error": f"No {', '.join(interests)} places found near {name}, even within "
                         f"{wide_radius} m. Try other interests or a larger nearby city."}
    boosts = compute_boosts(city_key(name))
    for p in pois:
        p["feedback_boost"] = round(boosts.get(p["poi_id"], 0.0), 2)
    pois.sort(key=lambda p: p["feedback_boost"], reverse=True)
    return {"location": name, "pois": pois}
 
 
def clean_text(text):
    text = re.sub(r"=+\s*(.+?)\s*=+", r"\1", text)   # "== See ==" → "See"
    text = re.sub(r"\n{2,}", "\n", text)             # several blank lines → one
    text = re.sub(r"[ \t]+", " ", text)              # several spaces → one
    return text.strip()
 
def fetch_vikivoyage(destination):
    for attempt in range(4):
        r = None
        try:
            r = requests.get(
                VIKIVOYAGE_URL,
                params={
                    "action":"query",
                    "prop":"extracts",
                    "explaintext": 1,
                    "redirects": 1,
                    "titles": destination,
                    "format": "json"
                },
                headers=headers,
                timeout=15
            )
            if r.status_code == 200:
                print("Vikivoyage fetched successfully")
                data = r.json()
                page = next(iter(data["query"]["pages"].values()))
                if "missing" in page:
                    return None
                title = page["title"]
                text = clean_text(page["extract"])
                return title, text
            elif r.status_code not in (429, 500, 502, 503, 504):
                break
        except (requests.RequestException, KeyError, ValueError, TypeError, StopIteration) as e:
            print("Wikivoyage error:", e)
        time.sleep(wait_time(r, attempt))
    raise RuntimeError(f"Wikivoyage unreachable for {destination}")
 
 
@st.cache_data(show_spinner="Loading travel guide...")
def build_index(destination):
    data = fetch_vikivoyage(destination)
    if not data:
        return None
    title, text = data
    chunks = [text[i:i + 1000] for i in range(0, len(text), 1000)]
    vectorizer = TfidfVectorizer(stop_words="english")
    doc_vectors = vectorizer.fit_transform(chunks)
    return vectorizer, doc_vectors, chunks, title
 
def search_chunks(destination, query, k=3):
    try:
        index = build_index(destination)
    except RuntimeError as e:
        print(e)
        return []
    if index is None:
        return []
    vectorizer, doc_vectors, chunks, title = index
    query_vec = vectorizer.transform([query])
    scores = cosine_similarity(query_vec, doc_vectors)[0]
    top_idx = scores.argsort()[::-1][:k]
    results = []
    for i in top_idx:
        if scores[i] > 0:
            results.append(
                {
                    "title": title,
                    "chunk_id": f"{title}_{i}",
                    "source": f"https://en.wikivoyage.org/wiki/{title.replace(' ', '_')}",
                    "text": chunks[i],
                    "score": round(float(scores[i]), 3),
                })
 
    return results

@st.cache_data(ttl=3600, show_spinner=False)
def get_forecast(lat, lon, start, days):
    "Daily forecast for the trip. Returns none if the days are beyond the forecast window"
    last_forecast_day = date.today() + timedelta(days=15)
    if start > last_forecast_day:
        return None                                  
    end = min(start + timedelta(days=days - 1), last_forecast_day)
    try:
        r = requests.get(WEATHER_URL, params={
            "latitude": lat, "longitude": lon, "timezone": "auto",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "start_date": start.isoformat(), "end_date": end.isoformat(),
        }, headers=headers, timeout=10)
        r.raise_for_status()
        d = r.json()['daily']
    except (requests.RequestException, KeyError, ValueError):
        return None
    forecast = []
    for i in range(len(d["time"])):
        t_max, t_min = d["temperature_2m_max"][i], d["temperature_2m_min"][i]
        if t_max is None or t_min is None:
            break                       # no usable data from here on
        forecast.append({
            "date": d["time"][i],
            "summary": WEATHER_CODES.get(d["weather_code"][i], "Unknown"),
            "t_max": t_max,
            "t_min": t_min,
            "rain_chance": d["precipitation_probability_max"][i] or 0,
        })
    return forecast or None

@st.cache_data(ttl=86400, show_spinner=False)
def destination_photo(title):
    """Banner/lead image of the destination's Wikivoyage page, or None if it has none."""
    r = requests.get(VIKIVOYAGE_URL, params={
        "action": "query", "prop": "pageimages", "piprop": "thumbnail|name",
        "pithumbsize": 1200, "titles": title, "redirects": 1, "format": "json",
    }, headers=headers, timeout=10)
    r.raise_for_status()
    page = next(iter(r.json()["query"]["pages"].values()), {})
    thumb = page.get("thumbnail", {}).get("source")
    if not thumb:
        return None
    name = page.get("pageimage")
    return {"url": thumb,
            "file_page": f"https://commons.wikimedia.org/wiki/File:{name}" if name else None}

def generate_destination_image(destination):
    """Generate (or reuse) an AI illustration of the destination. Returns the file path."""
    path = os.path.join(IMAGE_DIR, hashlib.md5(destination.lower().encode()).hexdigest() + ".png")
    if os.path.exists(path):
        return path
    prompt = (f"A bright, inviting travel-poster style illustration of {destination}, "
              "capturing its typical atmosphere and architecture. No text, no logos, no people's faces.")
    result = client.images.generate(model=IMAGE_MODEL, prompt=prompt, size="1536x1024", quality="low")
    with open(path, "wb") as f:
        f.write(base64.b64decode(result.data[0].b64_json))
    return path

def render_destination_header(state):
    destination = state.get("destination") or (state.get("city") or "").split(",")[0]
    if not destination:
        return

    try:
        photo = destination_photo(destination)
    except (requests.RequestException, KeyError, ValueError):
        photo = None
    if photo:
        st.image(photo["url"])
        credit = f"[Wikimedia Commons]({photo['file_page']})" if photo["file_page"] else "Wikivoyage"
        st.caption(f"Photo of {destination} via {credit}")

    ai_path = os.path.join(IMAGE_DIR, hashlib.md5(destination.lower().encode()).hexdigest() + ".png")
    if os.path.exists(ai_path):
        st.image(ai_path)
        st.caption("✨ AI-generated illustration, not a photo.")
    else:
        used = st.session_state.get("ai_images_used", 0)
        if st.button("✨ Generate AI preview", disabled=used >= MAX_AI_IMAGES_PER_SESSION,
                     help=f"Creates an illustration of {destination}. Max {MAX_AI_IMAGES_PER_SESSION} per session."):
            with st.spinner("Generating image..."):
                try:
                    generate_destination_image(destination)
                    st.session_state["ai_images_used"] = used + 1
                    log_event("ai_image", destination=destination)
                except openai.OpenAIError as e:
                    st.error(f"Couldn't generate an image: {e}")
                    return
            st.rerun()
 
tool_schemas = [
    {
        "type": "function",
        "name": "search_pois",
        "description": "Find points of interest in a city based on the user's interests.",
        "parameters": {
            "type": "object",
            "properties": {
                "city": {
                    "type": "string",
                    "description": "The name of the city, that the user wants to be shown points of interests in, e.g. 'Copenhagen'",
                },
                "interests": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["food", "history", "culture", "outdoors"]},
                    "description": "What the user is interested in, and wants to be shown points of interests for.",
                },
                "radius": {
                    "type": "integer",
                    "description": "Search radius in metres",
                },
            },
            "required": ["city", "interests", "radius"],
            "additionalProperties": False,
        },
        "strict": True
    },
    {
        "type": "function",
        "name": "retrieve_guides",
        "description": """Retrieve Wikivoyage travel-guide passages for a destination: local tips, neighbourhoods
                        and practical advice. Useful when explaining why places fit the traveller.""",
        "parameters": {
            "type": "object",
            "properties": {
                "destination": {
                    "type": "string",
                    "description": "The name of the city, that the user wants a guide for, e.g. 'Copenhagen'",
                },
                "query": {
                    "type":"string",
                    "description": "A query that specifies, the guides the user is looking for."
                }
            },
            "required": ["destination", "query"],
            "additionalProperties": False
        },
        "strict": True
    }
]
 
tool_funcs = {
    "search_pois": search_pois,
    "retrieve_guides": search_chunks
}
 
FORMAT_INSTRUCTIONS = """
ONLY return valid JSON in the following shape:
{
    "title": "string",
    "days": [
    {
        "day": 1,
        "theme": "string",
        "blocks": [
            {"time": "Morning", "poi_id": "node/123", "activity": "string", "place": "string", "explanation": "why this place fits the traveller","notes": "string",
            "estimated_cost": 12,
            "sources": ["chunk_id of any guide text used"]}
        ]
    }
    ]
    estimated_cost is your estimate of the cost per person in EUR for that block (0 is free).
"""
 
def render_itinerary(answer: str, pois: dict, chunks: list, city: str = "", weather=None):
    try:
        plan = json.loads(answer)
    except (json.JSONDecodeError, TypeError):
        st.error("This itinerary couldn't be read: the planner didn't return valid JSON. "
                 "Generate it again, or try a shorter request.")
        with st.expander("Show the raw output"):
            st.code(str(answer))
        return
 
    st.header(plan.get("title", "Your itinerary"))
    days = plan.get("days", [])
    if not days:
        st.info("No days in the itinerary")
        return
    tabs = st.tabs([f"Day {d.get('day', i + 1)}" for i, d in enumerate(days)])
    chunk_by_id = {c["chunk_id"]: c for c in chunks}
    itin_id = hashlib.md5(answer.encode()).hexdigest()[:10]   # add `import hashlib` at the top
    for d_idx, (tab, day) in enumerate(zip(tabs, days)):
        with tab:
            if weather and d_idx < len(weather):
                w = weather[d_idx]
                st.caption(f"{w['summary']} · {w['t_min']:.0f}–{w['t_max']:.0f} °C · "
                           f"{w['rain_chance']}% chance of rain · {w['date']}")
            if day.get("theme"):
                st.subheader(day["theme"])
            day_cost = sum(b.get("estimated_cost", 0) for b in day.get("blocks", []))
            if day_cost:
                st.caption(f"Day total ≈ €{day_cost:.0f} per person")
            for i, block in enumerate(day.get("blocks", [])):
                with st.container(border=True):
                    poi = pois.get(block.get("poi_id"))
                    col_time, col_body = st.columns([1, 4])
                    if block.get('time'):
                        col_time.markdown(f"**{block.get('time', '')}**")
                    col_body.markdown(f"**{block.get('activity', '')}**")
                    if poi:
                        col_body.caption(f"📍 {poi['name']} · {poi['category']}")
                        if city:
                            wkey = f"fb_{itin_id}_{day['day']}_{i}"
                            with col_body:
                                st.feedback("thumbs", key=wkey,
                                            on_change=on_poi_feedback, args=(wkey, poi, city))
                    else:
                        col_body.caption("Unverified place")
                    if block.get('explanation'):
                        col_body.write(f"**Why** {block['explanation']}")
                    if block.get("notes"):
                        col_body.write(block["notes"])
                    if block.get("estimated_cost"):
                        col_body.caption(f"≈ €{block['estimated_cost']:.0f} per person")
                    cited = [chunk_by_id[s] for s in block.get("sources", []) if s in chunk_by_id]
                    if cited:
                        links = ", ".join(f"[{c['title']}]({c['source']})" for c in cited)
                        col_body.caption(f"Source: {links}")
    if chunks:
        with st.expander("Sources"):
            seen = set()
            for c in chunks:
                if c['chunk_id'] in seen:
                    continue
                seen.add(c['chunk_id'])
                st.markdown(f"- [{c['title']}]({c['source']}) · chunk `{c['chunk_id']}` (score {c['score']})")
    else:
        st.caption("No guide sources were used for this itinerary")
 

def check_plan(text):
    plan = json.loads(text)
    if not isinstance(plan, dict):
        raise ValueError("The top level is not a JSON object")
    days = plan.get("days")
    if not isinstance(days, list) or not days:
        raise ValueError("'days' is missing or empty")
    for i, day in enumerate(days, start=1):
        if not isinstance(day, dict) or not isinstance(day.get("blocks"), list):
            raise ValueError(f"day {i} has no 'blocks' list")
        day["day"] = i
        for block in day['blocks']:
            if not isinstance(block, dict):
                continue
            try:
                block["estimated_cost"] = max(0.0, float(block.get("estimated_cost") or 0))
            except (TypeError, ValueError):
                block['estimated_cost'] = 0.0
    return json.dumps(plan, ensure_ascii=False) 
 
def run_agent(user_message, max_steps=5, on_progress=None, time_budget=120, model="gpt-5.4-nano", fast=False, require_pois=True):
    def report(msg):
        if on_progress:
            on_progress(msg)

    deadline = time.time() + time_budget
    repaired = False
    state = {"pois": {}, "chunks": [], "city": None, "trace": []}
    tools = tool_schemas
    max_tool_calls=6
    system_extra = ""
    if fast:
        tools = [t for t in tool_schemas if t["name"] == "search_pois"]
        max_steps = min(max_steps, 3)
        max_tool_calls = 1
        system_extra = "FAST MODE: call search_pois once with all interests, then write the itinerary immediately."
    tool_calls_done = 0

 
    input_list = [
        {"role": "system", "content": """You are a trip planner. Use the tools to find real places, then write an itinerary.
        Only include places returned by search_pois, and put each place's poi_id in the "poi_id" field. When you use information from retrieve_guides,
        list the chunk_id values in 'sources'. Each POI has a feedback_boost from past travellers. Prefer places with a higher boost,
        and avoid places with a negative boost unless they fit the request especially well.
        """ + system_extra},
        {"role": "user", "content": user_message + FORMAT_INSTRUCTIONS},
    ]
 
    for step in range(max_steps):
        if time.time() > deadline:
            state["error"] = "Planning took too long. Try again, or ask for fewer days."
            return None, state
        report(f"Step {step + 1}: thinking...")
        t0 = time.time()
        try:
            response = client.responses.create(
                model=model,
                input=input_list,
                tools=tools,
                text={"format": {"type": "json_object"}},
            )
        except openai.APITimeoutError:
            state["error"] = "OpenAI didn't respond in time. Try again in a moment."
            return None, state
        except openai.RateLimitError:
            state["error"] = "OpenAI's rate limit was hit. Wait a minute and try again."
            return None, state
        except openai.APIConnectionError:
            state["error"] = "Couldn't reach OpenAI. Check your internet connection."
            return None, state
        except openai.APIStatusError as e:
            state["error"] = f"OpenAI returned an error ({e.status_code}). Check your API key and model name."
            return None, state
        usage = getattr(response, "usage", None)
        state["trace"].append({
            "step": step, "tool": "model", "args": None, "result": f"{getattr(usage, 'input_tokens', 0)} in / {getattr(usage, 'output_tokens', 0)} out tokens",
            "seconds": round(time.time() - t0, 2),
        })
        
        input_list += response.output
        calls = [item for item in response.output if item.type == "function_call"]
        if not calls:
            try:
                plan_text = check_plan(response.output_text)
            except ValueError as e:
                if repaired:
                    state["error"] = f"The planner returned an invalid itinerary twice ({e}). Try again."
                    return None, state
                repaired = True
                report(f"Invalid itinerary ({e}), asking the model to fix it...")
                input_list.append({"role": "user", "content":
                    f"Your answer was not a valid itinerary: {e}. Return ONLY the corrected JSON in the required shape."})
                continue
            if require_pois and not state["pois"]:
                state["error"] = ("Couldn't load real places, so no itinerary was made. "
                                  "The place services may be unavailable. Try again in a minute.")
                return None, state
            return plan_text, state
 
        for call in calls:
            tool_calls_done += 1
            if tool_calls_done > max_tool_calls:
                result = {"error": "Tool limit reached. Write the itinerary now with the places you have."}
                input_list.append({"type": "function_call_output", "call_id": call.call_id, "output": json.dumps(result)})
                continue

            report(f"Calling **{call.name}** with {call.arguments}")
            start = time.time()
            args = None
            try:
                args = json.loads(call.arguments)
                func = tool_funcs.get(call.name)
                if func is None:
                    result = {"error": f"Unknown tool: {call.name}"}
                else:
                    result = func(**args)
            except Exception as e:
                result = {"error": f"{type(e).__name__}: {e}"}
 
            if isinstance(result, dict) and "error" in result:
                summary = f"error: {result['error']}"
            elif call.name == "search_pois":
                summary = f"{len(result['pois'])} POIs"
                for poi in result["pois"]:
                    state["pois"][poi["poi_id"]] = poi
                state["city"] = result["location"]
            elif call.name == "retrieve_guides":
                summary = f"{len(result)} chunks"
                state["chunks"].extend(result)
            else:
                summary = ""
 
            state["trace"].append({
                "step": step,
                "tool": call.name,
                "args": args,
                "result": summary,
                "seconds": round(time.time() - start, 2),
            })
 
            input_list.append({
                "type": "function_call_output",
                "call_id": call.call_id,
                "output": json.dumps(result, ensure_ascii=False),
            })
            report(f"→ {summary} ({round(time.time() - start, 2)} s)")
    state["error"] = "The planner needed too many steps. Try a simpler request."
    return None, state
 
def validate_itinerary(answer, pois):
    try:
        plan = json.loads(answer)
    except json.JSONDecodeError:
        return [], []
    ids = [b.get("poi_id") for d in plan.get("days", []) for b in d.get("blocks", [])]
 
    valid   = [pid for pid in ids if pid in pois]
    invalid = [pid for pid in ids if pid not in pois]
 
    return valid, invalid
 
 
# ---------- Persistence ----------
 
PERSISTED_KEYS = ("answer", "state", "history", "last_change")
 
def save_state():
    """Write everything worth keeping from session_state to disk."""
    data = {k: st.session_state[k] for k in PERSISTED_KEYS if k in st.session_state}
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
 
def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return None
    if isinstance(data, dict) and isinstance(data.get("answer"), str) and isinstance(data.get("state"), dict):
        return data
    return None
 
 
# ---------- Map ----------
 
def extract_stops(answer, pois):
    try:
        plan = json.loads(answer)
    except json.JSONDecodeError:
        return pd.DataFrame()
    rows = []
    for i, day in enumerate(plan.get("days", [])):
        day_num = int(day.get("day", i + 1))
        for order, block in enumerate(day.get("blocks", [])):
            poi = pois.get(block.get("poi_id"))
            if not poi or poi.get("lat") is None or poi.get("lon") is None:
                continue
            rows.append({
                "day": day_num,
                "order": order,
                "time": block.get("time", ""),
                "name": poi["name"],
                "category": poi["category"],
                "lat": poi["lat"],
                "lon": poi["lon"],
            })
    return pd.DataFrame(rows)
 
def compute_zoom(df):
    if len(df) < 2:
        return 15
    lat_mid = math.radians(df["lat"].mean())
    lon_span = df["lon"].max() - df["lon"].min()
    lat_span = (df["lat"].max() - df["lat"].min()) / math.cos(lat_mid)
    span = max(lon_span, lat_span, 1e-4)
    return max(3, min(16, math.log2(470 / span)))
 
def render_map(answer, pois):
    df = extract_stops(answer, pois)
    if df.empty:
        st.info("No verified places with coordinates to show on the map")
        return
    st.subheader("Map")
    col_day, col_style = st.columns([3, 1])
    days_available = sorted(df["day"].unique())
    choice = col_day.selectbox(
        "Show",
        ["All days"] + [f"Day {d}" for d in days_available],
        key="map_day",
    )
    dark = col_style.toggle("Dark map", key="map_dark")
    if choice != "All days":
        df = df[df["day"] == int(choice.split()[1])]
    df = df.copy()
    df["color"] = df["day"].apply(lambda d: DAY_COLORS[(d - 1) % len(DAY_COLORS)])
    paths = [
        {
            "day": int(d),
            "path": g.sort_values("order")[["lon", "lat"]].values.tolist(),
            "color": g["color"].iloc[0],
        }
        for d, g in df.groupby("day")
        if len(g) > 1
    ]
    layers = [
        pdk.Layer(
            "PathLayer", data=paths,
            get_path="path", get_color="color",
            width_min_pixels=3, width_max_pixels=6, joint_rounded=True, cap_rounded=True, pickable=False,
        ),
        pdk.Layer(
            "ScatterplotLayer", data=df,
            get_position="[lon, lat]", get_fill_color="color",
            get_radius=40, radius_min_pixels=6, radius_max_pixels=12,
            stroked=True, get_line_color=[255, 255, 255], line_width_min_pixels=1,
            pickable=True, auto_highlight=True, highlight_color=[255, 255, 255, 120],
        ),
    ]
    st.pydeck_chart(pdk.Deck(
        layers=layers,
        initial_view_state=pdk.ViewState(
            latitude=df["lat"].mean(),
            longitude=df["lon"].mean(),
            zoom=compute_zoom(df), min_zoom=3, max_zoom=18,
        ),
        views=[pdk.View(type="MapView", controller={"scrollZoom": {"smooth": True}, "inertia": True})],
        map_provider="carto",
        map_style="dark" if dark else "light",
        tooltip={"text": "Day {day} · {time}\n{name}\n{category}"},
    ), height=500)
 
 
# ---------- Refinement ----------
 
def days_by_number(plan):
    """{1: day_dict, 2: day_dict, ...}"""
    return {int(d.get("day", i + 1)): d for i, d in enumerate(plan.get("days", []))}
 
def refine_itinerary(answer, state, request, single_day=None, on_progress=None, agent_settings=None):
    """Returns (new_answer, new_state, note). new_answer is None if the refinement was rejected."""
    before = json.loads(answer)
 
    message = (
        f"Original trip request: {state.get('user_message', 'unknown')}\n\n"
        f"Current itinerary (JSON):\n{answer}\n\n"
        f"Refinement request: {request}\n\n"
        "Return the complete updated itinerary in the same JSON shape. "
        "Keep the poi_id of every place you keep. "
        "If the request calls for kinds of places that are not in the current itinerary "
        "(for example parks for 'outdoors', museums for 'more history'), you MUST first call search_pois "
        "with the matching interests (food, history, culture, outdoors) and replace places with ones it returns. "
        "Only use poi_ids returned by search_pois."
    )
    if single_day is not None:
        message += f" Only change day {single_day}. Copy every other day exactly as it is."

    new_answer, new_state = run_agent(message, on_progress=on_progress, require_pois=False, **(agent_settings or {}))
    if new_answer is None:
        return None, None, new_state["error"]
    try:
        after = json.loads(new_answer)
    except json.JSONDecodeError:
        return None, None, "The refined itinerary was not valid JSON, so nothing was changed."
 
    note = ""
    if single_day is not None:
        # Verify the other days are unchanged; if the model touched them, restore them.
        after_days = days_by_number(after)
        if single_day not in after_days:
            return None, None, f"The model didn't return day {single_day}, so nothing was changed."
        days_out, restored = [], False
        for n, day in days_by_number(before).items():
            if n == single_day:
                days_out.append(after_days[n])
            else:
                if after_days.get(n) != day:
                    restored = True
                days_out.append(day)
        after = {**before, "days": days_out}
        if restored:
            note = "The model also changed other days; those were restored to the previous version."
        new_answer = json.dumps(after, ensure_ascii=False)
 
    # Old POIs + newly found ones, so places kept from before still validate.
    pois = {**state["pois"], **new_state["pois"]}
    _, old_invalid = validate_itinerary(answer, state["pois"])
    _, invalid = validate_itinerary(new_answer, pois)
    new_bad = [p for p in invalid if p not in old_invalid]
    if new_bad:
        return None, None, (
            "Rejected: the refinement used places that search_pois never returned "
            f"({', '.join(map(str, new_bad))}). Nothing was changed."
        )
 
    seen = {c["chunk_id"] for c in state["chunks"]}
    merged_state = {
        "weather": state.get("weather"),
        "budget": state.get("budget"),
        "start_date": state.get("start_date"),
        "pois": pois,
        "chunks": state["chunks"] + [c for c in new_state["chunks"] if c["chunk_id"] not in seen],
        "city": new_state["city"] or state.get("city"),
        "trace": state.get("trace", []) + new_state["trace"],
        "user_message": state.get("user_message"),
        "destination": state.get("destination"),
    }
    return new_answer, merged_state, note
 
def show_comparison(before, after):
    """Side-by-side list of places for every day that changed."""
    try:
        b = days_by_number(json.loads(before))
        a = days_by_number(json.loads(after))
    except json.JSONDecodeError:
        return
    changed = [n for n in sorted(set(b) | set(a)) if b.get(n) != a.get(n)]
    if not changed:
        st.caption("No differences.")
        return
    for n in changed:
        st.markdown(f"**Day {n}**")
        col_b, col_a = st.columns(2)
        col_b.caption("Before")
        col_a.caption("After")
        for col, day in ((col_b, b.get(n)), (col_a, a.get(n))):
            for blk in (day or {}).get("blocks", []):
                col.write(f"{blk.get('time', '')}: {blk.get('place') or blk.get('activity', '')}")
 
def render_refine_panel(answer, state, agent_settings):
    st.divider()
    st.subheader("Refine your itinerary")
    try:
        day_nums = list(days_by_number(json.loads(answer)))
    except json.JSONDecodeError:
        st.caption("Refinement needs a valid JSON itinerary.")
        return
 
    with st.form("refine_form", clear_on_submit=True):
        request = st.text_input(
            "What should change?",
            placeholder="e.g. make it more outdoorsy, swap the museum on day 2 for a park",
        )
        scope = st.selectbox("Apply to", ["Whole trip"] + [f"Day {n}" for n in day_nums])
        refine_clicked = st.form_submit_button("Refine itinerary")

    if refine_clicked and not request.strip():
        st.warning("Describe what you'd like to change.")
    if len(request) > 300:
        st.warning("Keep the request under 300 characters.")
        refine_clicked = False
 
    history = st.session_state.get("history", [])
    if history and st.button(f"Undo last refinement ({len(history)} earlier version(s) saved)"):
        previous = history.pop()
        st.session_state["answer"] = previous["answer"]
        st.session_state["state"] = previous["state"]
        st.session_state["history"] = history
        st.session_state.pop("last_change", None)
        save_state()
        st.rerun()
 
    if refine_clicked and request.strip():
        single_day = None if scope == "Whole trip" else int(scope.split()[1])
        with st.status("Refining your trip...", expanded=True) as status:
            new_answer, new_state, note = refine_itinerary(
                answer, state, request, single_day, on_progress=status.write, agent_settings=agent_settings,
            )
            status.update(
                label="Refinement rejected" if new_answer is None else "Trip refined",
                state="error" if new_answer is None else "complete",
                expanded=False,
            )
        log_event("refine", scope=scope, success=new_answer is not None)
        if new_answer is None:
            st.session_state["refine_error"] = note
        else:
            history.append({"answer": answer, "state": state})   # keep the old version
            st.session_state["history"] = history
            st.session_state["answer"] = new_answer
            st.session_state["state"] = new_state
            st.session_state["last_change"] = {
                "request": request, "scope": scope,
                "before": answer, "after": new_answer, "note": note,
            }
            st.toast("Itinerary updated", icon="✏️")
            save_state()
        st.rerun()

UPVOTE_BOOST = 0.25
DOWNVOTE_PENALTY = -0.35

def city_key(display_name):
    return (display_name or "").split(",")[0].strip().lower()   # "københavn"

def read_feedback(city):
    df = db_query(
        "select city, poi_id, name, category, vote, widget from feedback where city = :city order by id",
        params={"city": city},
    )
    if df is not None:
        return df.to_dict("records")
    events = []                      # fallback: the local file
    try:
        with open(FEEDBACK_FILE, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    try:
                        e = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if e.get("city") == city:
                        events.append(e)
    except FileNotFoundError:
        pass
    return events

def latest_votes(city):
    latest = {}
    for e in read_feedback(city):
        latest[e["widget"]] = e
    return [e for e in latest.values() if e.get("vote") in (1, -1)]

def compute_boosts(city):
    boosts = {}
    for e in latest_votes(city):
        delta = UPVOTE_BOOST if e["vote"] == 1 else DOWNVOTE_PENALTY
        boosts[e["poi_id"]] = boosts.get(e["poi_id"], 0.0) + delta
    return boosts

def on_poi_feedback(widget_key, poi, city):
    value = st.session_state[widget_key]
    vote = {1: 1, 0: -1}.get(value, 0)
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "city": city,
        "poi_id": poi["poi_id"],
        "name": poi["name"],
        "category": poi["category"],
        "vote": vote,
        "widget": widget_key,
    }
    saved = db_execute(
        """insert into feedback (city, poi_id, name, category, vote, widget)
           values (:city, :poi_id, :name, :category, :vote, :widget)""",
        {k: v for k, v in entry.items() if k != "timestamp"},
    )
    if not saved:                    # no database: keep using the file
        with open(FEEDBACK_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

def render_feedback_stats(city):
    votes = latest_votes(city)
    if not votes:
        return
    df = pd.DataFrame(votes)
    stats = (df.groupby("name")["vote"]
               .agg(up=lambda v: (v == 1).sum(), down=lambda v: (v == -1).sum())
               .reset_index())
    stats["boost"] = stats["up"] * UPVOTE_BOOST + stats["down"] * DOWNVOTE_PENALTY
    with st.expander(f"Traveller feedback for {city.title()}"):
        st.dataframe(stats.sort_values("boost", ascending=False), hide_index=True)

def render_search_history():
    email = current_user()
    if email:
        where, params = "user_email = :key", {"key": email}
    else:
        where, params = "session_id = :key", {"key": SESSION_ID}
    df = db_query(
        f"""select created_at, destination, days, pace from searches
            where {where} and success order by created_at desc limit 10""",
        params=params,
    )
    if df is None or df.empty:
        return
    st.subheader("Your recent searches")
    for row in df.itertuples():
        st.caption(f"{row.created_at:%d %b %H:%M} · {row.destination} · {row.days} days · {row.pace}")

def render_analytics():
    with st.expander("📊 Usage analytics"):
        searches = db_query(
            "select created_at, destination, days, success, total_seconds, model, fast_mode "
            "from searches order by created_at desc", ttl=60)
        if searches is None:
            st.caption("Analytics need a database connection.")
            return
        if searches.empty:
            st.caption("No trips planned yet.")
            return
        ok = searches[searches["success"]]
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Trips planned", len(searches))
        c2.metric("Success rate", f"{searches['success'].mean():.0%}")
        c3.metric("Avg planning time", f"{ok['total_seconds'].mean():.0f} s" if not ok.empty else "–")
        c4.metric("Fast mode", f"{searches['fast_mode'].mean():.0%}")

        st.markdown("**Top destinations**")
        cities = searches["destination"].str.split(",").str[0].str.strip().str.title()
        st.bar_chart(cities.value_counts().head(10))

        events = db_query("select event, count(*) as n from events group by event order by n desc", ttl=60)
        if events is not None and not events.empty:
            st.markdown("**Actions**")
            st.bar_chart(events.set_index("event")["n"])

        st.markdown("**Recent searches (all users)**")
        st.dataframe(searches.head(20), hide_index=True)

def save_trip(answer, state):
    email = current_user()
    if not email:
        return False
    try:
        title = json.loads(answer).get("title")
    except json.JSONDecodeError:
        title = None
    return db_execute(
        """insert into trips (user_email, destination, title, answer, state)
           values (:email, :destination, :title, :answer, cast(:state as jsonb))""",
        {"email": email, "destination": state.get("destination"), "title": title,
         "answer": answer, "state": json.dumps(state, ensure_ascii=False)},
    )

def list_trips(email):
    return db_query(
        """select id, created_at, destination, title from trips
           where user_email = :email order by created_at desc""",
        params={"email": email},
    )

def load_trip(trip_id, email):
    df = db_query(
        "select answer, state from trips where id = :id and user_email = :email",
        params={"id": trip_id, "email": email},
    )
    if df is None or df.empty:
        return None
    row = df.iloc[0]
    state = row["state"]
    if isinstance(state, str):           # some drivers return jsonb as text
        state = json.loads(state)
    return row["answer"], state

def delete_trip(trip_id, email):
    return db_execute(
        "delete from trips where id = :id and user_email = :email",
        {"id": trip_id, "email": email},
    )

def render_my_trips():
    email = current_user()
    if not email:
        return
    st.subheader("My trips")
    trips = list_trips(email)
    if trips is None or trips.empty:
        st.caption("No saved trips yet.")
        return
    options = {int(r.id): f"{r.title or r.destination} · {r.created_at:%d %b}"
               for r in trips.itertuples()}
    trip_id = st.selectbox("Saved trips", list(options), format_func=options.get,
                           label_visibility="collapsed")
    c_open, c_del = st.columns(2)
    if c_open.button("Open", width="stretch"):
        trip = load_trip(trip_id, email)
        if trip:
            st.session_state["answer"], st.session_state["state"] = trip
            st.session_state["history"] = []
            st.session_state.pop("last_change", None)
            st.session_state.pop("comparison", None)
            save_state()
            log_event("open_trip")
            st.rerun()
    if c_del.button("Delete", width="stretch"):
        delete_trip(trip_id, email)
        log_event("delete_trip")
        st.rerun()

def render_trace(state):
    trace = state.get("trace", [])
    if not trace:
        return
    df = pd.DataFrame(trace)
    df["args"] = df["args"].apply(lambda a: json.dumps(a, ensure_ascii=False) if a else "")
    total = df["seconds"].sum()
    with st.expander(f"🔍 Execution trace · {len(df)} steps · {total:.1f} s"):
        c1, c2, c3 = st.columns(3)
        c1.metric("Model calls", int((df["tool"] == "model").sum()))
        c2.metric("Tool calls", int((df["tool"] != "model").sum()))
        c3.metric("Total time", f"{total:.1f} s")
        st.caption("Time per step type")
        st.bar_chart(df.groupby("tool")["seconds"].sum(), horizontal=True)
        st.dataframe(df[["step", "tool", "args", "result", "seconds"]],
                     hide_index=True, width="stretch")

def render_budget(answer, budget=None):
    try:
        plan = json.loads(answer)
    except (json.JSONDecodeError, TypeError):
        return
    day_totals = [sum(b.get("estimated_cost", 0) for b in d.get("blocks", [])) for d in plan.get("days", [])]
    total = sum(day_totals)
    if not total and not budget:
        return                          # old trip without costs and no budget set: show nothing

    st.subheader("Budget")
    c1, c2, c3 = st.columns(3)
    c1.metric("Estimated total", f"€{total:.0f}")
    if budget:
        c2.metric("Budget", f"€{budget:.0f}")
        c3.metric("Remaining", f"€{budget - total:.0f}", delta=f"{budget - total:.0f} €")
        st.progress(min(total / budget, 1.0))
        if total > budget:
            st.warning(f"The estimate is €{total - budget:.0f} over budget. Try refining: \"make it cheaper\".")
    st.bar_chart(pd.DataFrame({"Day": [f"Day {i + 1}" for i in range(len(day_totals))],
                               "EUR": day_totals}).set_index("Day"))
    st.caption("Costs are AI estimates per person, not live prices.")

def render_comparison():
    results = st.session_state.get("comparison")
    if not results:
        return
    st.subheader("Compare trip styles")
    cols = st.columns(len(results))
    for col, r in zip(cols, results):
        with col:
            st.markdown(f"#### {r['label']}")
            if r["answer"] is None:
                st.error(r["state"].get("error", "This variant failed."))
                continue
            plan = json.loads(r["answer"])
            pois = r["state"]["pois"]
            valid, invalid = validate_itinerary(r["answer"], pois)
            cost = sum(b.get("estimated_cost", 0) for d in plan["days"] for b in d["blocks"])
            seconds = sum(t["seconds"] for t in r["state"].get("trace", []))
            st.caption(f"{len(valid)}/{len(valid) + len(invalid)} verified · ≈ €{cost:.0f} · {seconds:.0f} s")
            for d in plan["days"]:
                st.markdown(f"**Day {d['day']}**: {d.get('theme', '')}")
                lines = []
                for b in d["blocks"]:
                    poi = pois.get(b.get("poi_id"))
                    name = poi["name"] if poi else f"{b.get('place', '?')} (unverified)"
                    lines.append(f"- {b.get('time', '')}: {name}")
                st.markdown("\n".join(lines))
            if st.button("Choose this plan", key=f"choose_{r['label']}"):
                st.session_state["answer"] = r["answer"]
                st.session_state["state"] = r["state"]
                st.session_state["history"] = []
                st.session_state.pop("last_change", None)
                st.session_state.pop("comparison", None)
                save_state()
                st.rerun()

def pdf_safe(text):
    """fpdf's built-in fonts only support Latin-1: swap common symbols, drop the rest (e.g. emoji)."""
    replacements = {"–": "-", "—": "-", "’": "'", "‘": "'", "“": '"', "”": '"', "…": "..."}
    for old, new in replacements.items():
        text = text.replace(old, new)
    return text.encode("latin-1", "ignore").decode("latin-1").strip()

def build_pdf(answer, pois, chunks, weather=None, city=""):
    plan = json.loads(answer)
    chunk_by_id = {c["chunk_id"]: c for c in chunks}
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 18)
    pdf.multi_cell(0, 9, pdf_safe(plan.get("title", "Your itinerary")), new_x="LMARGIN", new_y="NEXT")
    if city:
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(0, 6, pdf_safe(city), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)

    for d_idx, day in enumerate(plan.get("days", [])):
        pdf.set_font("Helvetica", "B", 14)
        heading = f"Day {day.get('day', d_idx + 1)}"
        if day.get("theme"):
            heading += f" - {day['theme']}"
        pdf.multi_cell(0, 8, pdf_safe(heading), new_x="LMARGIN", new_y="NEXT")

        if weather and d_idx < len(weather):
            w = weather[d_idx]
            pdf.set_font("Helvetica", "I", 10)
            pdf.cell(0, 6, pdf_safe(f"{w['date']}: {w['summary']}, {w['t_min']:.0f}-{w['t_max']:.0f} °C, "
                                    f"{w['rain_chance']}% chance of rain"), new_x="LMARGIN", new_y="NEXT")

        for block in day.get("blocks", []):
            pdf.ln(2)
            pdf.set_font("Helvetica", "B", 11)
            pdf.multi_cell(0, 6, pdf_safe(f"{block.get('time', '')}: {block.get('activity', '')}"),
                           new_x="LMARGIN", new_y="NEXT")
            pdf.set_font("Helvetica", "", 10)
            poi = pois.get(block.get("poi_id"))
            place = f"{poi['name']} ({poi['category']})" if poi else f"{block.get('place', '')} (unverified)"
            pdf.multi_cell(0, 5, pdf_safe(f"Place: {place}"), new_x="LMARGIN", new_y="NEXT")
            if block.get("explanation"):
                pdf.multi_cell(0, 5, pdf_safe(f"Why: {block['explanation']}"), new_x="LMARGIN", new_y="NEXT")
            if block.get("notes"):
                pdf.multi_cell(0, 5, pdf_safe(f"Notes: {block['notes']}"), new_x="LMARGIN", new_y="NEXT")
            if block.get("estimated_cost"):
                pdf.multi_cell(0, 5, f"Estimated cost: EUR {block['estimated_cost']:.0f}",
                               new_x="LMARGIN", new_y="NEXT")
            for s in block.get("sources", []):
                if s in chunk_by_id:
                    c = chunk_by_id[s]
                    pdf.set_text_color(40, 80, 200)
                    pdf.cell(0, 5, pdf_safe(f"Source: {c['title']} (Wikivoyage)"), link=c["source"],
                             new_x="LMARGIN", new_y="NEXT")
                    pdf.set_text_color(0, 0, 0)
        pdf.ln(5)

    pdf.set_font("Helvetica", "I", 8)
    pdf.multi_cell(0, 4, "Generated by AI Trip Planner. Place data (c) OpenStreetMap contributors, "
                         "travel tips from Wikivoyage (CC BY-SA).", new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())

def validate_inputs(destination, interests, constraints):
    errors = []
    destination = destination.strip()
    constraints = constraints.strip()
    if not destination:
        errors.append("Enter a destination.")
    elif len(destination) > 100:
        errors.append("The destination is too long (max 100 characters).")
    elif not re.search(r"[^\W\d_]", destination):
        errors.append("The destination must contain letters.")
    if not interests:
        errors.append("Pick at least one interest.")
    if len(constraints) > 500:
        errors.append("Keep constraints under 500 characters.")
    if not errors:
        try:
            if geocoder(destination) is None:
                errors.append(f"Couldn't find “{destination}”. Check the spelling or add the country, e.g. “Paris, France”.")
        except RuntimeError:
            errors.append("The map service isn't responding right now. Try again in a minute.")
    return destination, constraints, errors
 
# ---------- UI ----------

def session_state_file():
    sid = st.query_params.get("sid")
    if not sid or not re.fullmatch(r"[0-9a-f]{32}", sid):
        sid = uuid.uuid4().hex
        st.query_params["sid"] = sid
    return os.path.join(DATA_DIR, f"state_{sid}.json")
STATE_FILE = session_state_file()
SESSION_ID = st.query_params.get("sid", "")

MODELS = ["gpt-5.4-nano", "gpt-5.4-mini"]
PACE_STOPS = {"Relaxed": "2", "Moderate": "3", "Packed": "4–5"}
VARIANTS = {
    "Classic highlights": "For this variant, focus on the best-known, must-see places for the chosen interests.",
    "Local favourites": "For this variant, prefer lesser-known places that locals like over the big tourist sights.",
    "Mix of both": "For this variant, mix a few famous highlights with some local, lesser-known places.",
}

st.header("Trip Planner")
st.caption("Plan a day-by-day trip with real places from OpenStreetMap and tips from Wikivoyage.")
with st.expander("How it works"):
    st.markdown("""
1. **Describe your trip**: destination, length, pace and interests.
2. **The agent searches** OpenStreetMap for real places and Wikivoyage for tips. You can follow every step.
3. **Check the plan**: every place is verified against OpenStreetMap; unverified ones are marked.
4. **Refine** the whole trip or a single day in plain language.
5. **Rate places** 👍/👎: future trips to the same city favour places travellers liked.
""")
    
with st.sidebar:
    if auth_configured():
        if st.user.is_logged_in:
            st.caption(f"Logged in as **{st.user.name}**")
            st.button("Log out", on_click=st.logout)
            render_my_trips()
        else:
            st.button("Log in with Google", on_click=st.login,
                    help="Log in to save trips to your account.")
        st.divider()
    st.header("Settings")
    model = st.selectbox("Model", MODELS, 
        help="Smaller models are faster and cheaper; larger ones follow instructions better.")
    fast_mode = st.toggle("⚡ Fast mode", 
        help="One place search, no guide lookups, max 3 steps. Quicker, but less detailed.")
    max_steps = st.slider("Max agent steps", 2, 10, 5, disabled=fast_mode, 
        help="How many times the agent may think or call a tool before it must answer.")
    time_budget = st.slider("Time limit (seconds)", 30, 300, 120, step=30, 
        help="Planning stops with an error if it takes longer than this.")
    show_trace = st.checkbox("Show execution trace", value=True)
    st.divider()
    if st.button("Clear saved trip", help="Removes the current itinerary and its history"):
        for k in PERSISTED_KEYS:
            st.session_state.pop(k, None)
        if os.path.exists(STATE_FILE):
            os.remove(STATE_FILE)
        st.rerun()
    st.divider()
    render_search_history()

agent_settings = {
    "model": model, "fast": fast_mode, "max_steps": max_steps, "time_budget": time_budget
}

with st.form("trip_form"):
    destination = st.text_input("Destination", placeholder="e.g. Copenhagen", help="A city or town. Add the country if the name is ambiguous, e.g. 'Paris, Texas'.")
    days = st.number_input("Trip length (days)", min_value=1, max_value=7, value=2, help="1-7 days.")
    start_date = st.date_input("Start date", value=date.today() + timedelta(days=7),
        min_value=date.today(), help="Weather forecasts are available up to about 16 days ahead.")
    budget = st.number_input("Budget per person (EUR)", min_value=0, value=0, step=50,
        help="For food and activities over the whole trip, excluding travel and accommodation. 0 = no budget.")
    pace = st.selectbox("Pace", ["Relaxed", "Moderate", "Packed"], index=1, help="Relaxed ≈ 2 stops a day, Moderate ≈ 3, Packed ≈ 4–5.")
    interests = st.multiselect(
        "Interests",
        options=list(INTERESTS.keys()),
        default=["food"],
        help="Decides which kinds of places are searched for."
    )
    constraints = st.text_area(
        "Constraints",
        placeholder="e.g. low budget, wheelchair accessible, travelling with kids, vegetarian",
        help="Anything the plan must respect: budget, accessibility, diet, kids."
    )
    compare = st.checkbox("Compare 3 trip styles side by side",
        help="Plans three variants of the trip. Takes about 3× as long; Fast mode recommended.")
    submitted = st.form_submit_button("Generate itinerary")
 
if "answer" not in st.session_state:
    saved = load_state()
    if saved:
        st.session_state.update(saved)
 
errors = []
if submitted:
    with st.spinner("Checking destination..."):
        destination, constraints, errors = validate_inputs(destination, interests, constraints)
    for err in errors:
        st.error(err)

if submitted and not errors:
    user_message = (
        f"Plan a {days}-day trip to {destination}. "
        f"Pace: {pace} (about {PACE_STOPS[pace]} stops per day). "
        f"Interests: {', '.join(interests)}. "
        f"Constraints: {constraints or 'none'}. "
    )
    if budget:
        user_message += (f" Budget: about {budget} EUR per person for food and activities over the whole trip. "
                         "Stay within it and prefer free or cheap places when needed. ")
    lat, lon, _ = geocoder(destination)
    forecast = get_forecast(lat, lon, start_date, days)
    if forecast:
        weather_text = "; ".join(
            f"Day {i + 1} ({f['date']}): {f['summary']}, {f['t_min']:.0f}–{f['t_max']:.0f}°C, "
            f"{f['rain_chance']}% chance of rain"
            for i, f in enumerate(forecast))
        user_message += f" Weather forecast: {weather_text}. Prefer indoor activities on rainy days."
    t_start = time.time()
    if compare:
        results = []
        with st.status("Planning 3 variants...", expanded=True) as status:
            for label, instruction in VARIANTS.items():
                status.write(f"**{label}**")
                variant_message = (user_message + " " + instruction +
                                   " Keep the requested pace, interests and budget.")
                v_answer, v_state = run_agent(variant_message, on_progress=status.write, **agent_settings)
                if v_answer is not None:
                    v_state.update(user_message=variant_message, weather=forecast,
                                   start_date=start_date.isoformat(), budget=budget, destination=destination)
                results.append({"label": label, "answer": v_answer, "state": v_state})
            status.update(label="Variants planned", state="complete", expanded=False)
        st.session_state["comparison"] = results
        log_search(destination, days, pace, interests,
            any(r["answer"] for r in results), time.time() - t_start,
            model, fast_mode, compare=True)
    else:
        with st.status("Planning your trip...", expanded=True) as status:
            answer, state = run_agent(user_message, on_progress=status.write, **agent_settings)
            if answer is None:
                status.update(label="Planning failed", state="error", expanded=True)
            else:
                status.update(label="Trip planned", state="complete", expanded=False)
        log_search(destination, days, pace, interests, answer is not None,
            time.time() - t_start, model, fast_mode, compare=False)
        if answer is None:
            st.error(state["error"])
        else:
            state["user_message"] = user_message
            state["weather"] = forecast
            state["start_date"] = start_date.isoformat()
            state["budget"] = budget
            state["destination"] = destination
            st.session_state["answer"] = answer
            st.session_state["state"] = state
            st.session_state["history"] = []
            st.session_state.pop("last_change", None)
            st.session_state.pop("comparison", None)
            save_state()
            st.toast("Trip planned", icon="✅")

render_comparison()
 
if "answer" in st.session_state:
    answer = st.session_state["answer"]
    state = st.session_state["state"]
    if st.session_state.pop("trip_saved", False):
        st.toast("Trip saved", icon="💾")
 
    if "refine_error" in st.session_state:
        st.error(st.session_state.pop("refine_error"))
 
    last = st.session_state.get("last_change")
    if last:
        with st.expander(f"What changed: “{last['request']}” ({last['scope']})", expanded=True):
            if last.get("note"):
                st.info(last["note"])
            show_comparison(last["before"], last["after"])

    render_destination_header(state)
    render_itinerary(answer, state["pois"], state["chunks"], city_key(state.get("city")), weather=state.get("weather"))
    render_budget(answer, state.get("budget"))
 
    valid, invalid = validate_itinerary(answer, state['pois'])
    total = len(valid) + len(invalid)
    if total:
        st.caption(f"✅ {len(valid)} of {total} places verified against OpenStreetMap")
 
    render_map(answer, state["pois"])

    if show_trace:
        render_trace(state)
 
    try:
        plan = json.loads(answer)
        export = {"itinerary": plan, "pois": state["pois"], "sources": state["chunks"]}
        city = (state.get("city") or "trip").split(",")[0]
        col_json, col_pdf = st.columns(2)
        col_json.download_button(
            label="Download itinerary (JSON)",
            data=json.dumps(export, ensure_ascii=False, indent=2),
            file_name=f"itinerary_{city}.json".replace(" ", "_"),
            mime="application/json",
            on_click=log_event, args=("json_download",), kwargs={"city": city},
        )
        col_pdf.download_button(
            label="Download itinerary (PDF)",
            data=build_pdf(answer, state["pois"], state["chunks"],
                           weather=state.get("weather"), city=state.get("city") or ""),
            file_name=f"itinerary_{city}.pdf".replace(" ", "_"),
            mime="application/pdf",
            on_click=log_event, args=("pdf_download",), kwargs={"city": city},
        )
    except json.JSONDecodeError:
        st.warning("Itinerary is not valid JSON, so it can't be exported")

    if current_user():
        if st.button("💾 Save trip to my account"):
            if save_trip(answer, state):
                log_event("save_trip", destination=state.get("destination"))
                st.session_state["trip_saved"] = True
                st.rerun()
            else:
                st.error("Couldn't save the trip. Check the database connection.")
    elif auth_configured():
        st.caption("Log in (sidebar) to save this trip to your account.")

    render_refine_panel(answer, state, agent_settings)
    render_feedback_stats(city_key(state.get("city")))
render_analytics()
 



