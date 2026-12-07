# AI Trip Planner

**[Live demo](https://aslak-trip-planner.streamlit.app)**

A Streamlit app that plans day-by-day trips with an AI agent. The agent searches **OpenStreetMap** data for real places and **Wikivoyage** for travel tips, then builds an itinerary where every stop is verified against the map data.

![Itinerary](docs/itinerary.png)

## Demo video

https://github.com/user-attachments/assets/bd804891-e05a-43fe-9c7b-761ccfa66eef


## Features

- **Agentic planning:** an OpenAI model decides which tools to call (`search_pois`, `retrieve_guides`) and writes a structured JSON itinerary.
- **Verified places only:** every stop carries an OpenStreetMap `poi_id` and is checked against the search results. If no real places can be loaded, no itinerary is produced at all.
- **Two place sources with failover:** [Photon](https://photon.komoot.io/) is queried first (fast), with the public Overpass API as a fallback. Both return the same OSM IDs, so verification and feedback work regardless of the source.
- **RAG travel tips:** Wikivoyage guides are split into chunks, indexed with TF-IDF, and cited per block with source links.
- **Interactive map:** PyDeck map with day-coloured markers, routes in visiting order, a day filter, auto-zoom, tooltips and a light/dark style.
- **Refinement:** change the whole trip or a single day in plain language ("make it more outdoorsy"). Other days are guaranteed unchanged, a before/after comparison is shown, and every version can be undone.
- **Feedback loop:** 👍/👎 per place. Votes are stored per city and boost (+0.25) or penalise (−0.35) places in future searches.
- **Execution trace:** every model call and tool call with timings and token usage.
- **Fast Mode:** one place search, no guide lookups, at most 3 steps.
- **Weather forecast:** for trips starting within about 16 days, the daily forecast from Open-Meteo is shown per day and given to the agent, which prefers indoor activities on rainy days.
- **Budget tracking:** set a budget per person; the agent estimates the cost of every block, and the app shows totals per day, the remaining budget and a warning when the plan goes over.
- **Compare trip styles:** plan three variants side by side (classic highlights, local favourites, a mix) with verified places, cost and planning time, then pick one to continue with.
- **Destination images:** a photo from the destination's Wikivoyage page (credited to Wikimedia Commons), plus an optional AI-generated illustration that is clearly labelled and capped at 3 per session.
- **Google login and saved trips:** log in with Google to save trips to your account and open or delete them later, on any device. The app works fully without logging in.
- **Database and usage analytics:** searches, actions and feedback are stored in Postgres (Supabase). A built-in analytics view shows trips planned, success rate, average planning time, top destinations and the most used features.
- **Search history:** your recent searches in the sidebar, per account when logged in, otherwise per session.
- **Per-session persistence:** the current trip survives page refreshes (via a session ID in the URL).
- **Export** to PDF (day by day, with weather, costs and source links) or JSON (itinerary, places and sources).

## Screenshots

| Map with day routes | Refinement: before / after | Execution trace |
|---|---|---|
| ![Map](docs/map.png) | ![Refine](docs/refine.png) | ![Trace](docs/trace.png) |

## Example use cases

**1. A food and history weekend in Copenhagen (Fast Mode)**
Input: Copenhagen · 2 days · Moderate · food + history.
The agent made one `search_pois` call (60 places in about 2 s via Photon) and wrote a 2-day plan mixing cafés, restaurants and museums such as Nationalmuseet and Thorvaldsens Museum. Total time was about 11 s, most of it spent in the model calls.

**2. Refining a single day**
Request: "make it more outdoorsy" for Day 1. The agent searches again with the `outdoors` interest, swaps places on Day 1 for parks, and the comparison view shows Day 1 changed while Day 2 stays exactly the same.

**3. Normal mode vs Fast Mode**
Normal mode lets the agent also call `retrieve_guides` for Wikivoyage tips, adding cited sources to the blocks. Fast Mode skips guide lookups and enforces a one-call tool limit in code, so results arrive in a single search.

## How it works

```mermaid
flowchart LR
    U[User input] --> V[validate_inputs]
    V -->|geocode check| N[(Nominatim)]
    V --> M[(Open-Meteo<br/>forecast)]
    M --> A
    V --> A[run_agent]
    A -->|tool call| S[search_pois]
    S --> N
    S --> P[(Photon)]
    P -. fallback .-> O[(Overpass)]
    S --> F[(Supabase<br/>feedback boosts)]
    A -->|tool call| R[retrieve_guides]
    R --> W[(Wikivoyage)] --> T[TF-IDF index]
    A --> C[check_plan]
    C --> UI[Itinerary · Map · Trace]
    UI -->|👍/👎| F
    UI -->|refine| A
    UI -->|save trip / log events| D[(Supabase<br/>trips · searches · events)]
```

1. **Input validation:** the destination is geocoded before the agent starts, so typos fail fast and cost nothing.
2. **Agent loop (`run_agent`):** the model calls tools; each result is sent back with a matching `call_id` until the model returns the final itinerary.
3. **Validation (`check_plan`):** the itinerary must be valid JSON with the expected shape. If it isn't, the model gets one chance to fix it. An itinerary with no real places is rejected.
4. **Rendering:** day tabs with time blocks, place info, an explanation and sources for each stop, then the map, the trace and the export.

## Setup

**Requirements:** Python 3.10+ and an OpenAI API key. The database and Google login are optional: without them the app still works, but nothing is saved between restarts and the login button is hidden.

```bash
git clone https://github.com/Aslak2322/AI_Trip_Planner.git
cd AI_Trip_Planner
pip install -r requirements.txt
```

Create a `.env` file in the project folder:
```
OPENAI_API_KEY=sk-...
USER_AGENT="trip-planner-capstone/1.0 (your-email@example.com)"
```
`USER_AGENT` identifies the app to the OpenStreetMap services, as their usage policies require.

**Optional: database and login.** Create `.streamlit/secrets.toml` (it is in `.gitignore`, never commit it):
```toml
[connections.db]
url = "postgresql+psycopg2://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres"

[auth]
redirect_uri = "http://localhost:8501/oauth2callback"
cookie_secret = "<output of: python -c 'import secrets; print(secrets.token_hex(32))'>"
client_id = "<id>.apps.googleusercontent.com"
client_secret = "<secret>"
server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"
```
- **Database:** create a free [Supabase](https://supabase.com) project, run [`docs/schema.sql`](docs/schema.sql) in the SQL Editor, and copy the **Session pooler** connection string (the direct connection is IPv6-only, which Streamlit Cloud can't reach).
- **Login:** in Google Cloud, create an OAuth client (*Web application*) under **Google Auth Platform → Clients**, and add `http://localhost:8501/oauth2callback` and your deployed URL + `/oauth2callback` as authorized redirect URIs.

Run the app (from the project folder, so `.streamlit/` is found):
```bash
streamlit run app.py
```

### Deploying to Streamlit Community Cloud

1. Create an app from this repo (main file: `app.py`).
2. Under **Settings → Secrets**, add the values in TOML format. Plain keys first, then the sections:
   ```toml
   OPENAI_API_KEY = "sk-..."
   USER_AGENT = "trip-planner-capstone/1.0 (your-email@example.com)"

   [connections.db]
   url = "postgresql+psycopg2://..."

   [auth]
   redirect_uri = "https://<your-app>.streamlit.app/oauth2callback"
   cookie_secret = "..."
   client_id = "..."
   client_secret = "..."
   server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"
   ```
   The `[auth]` section is the same as locally, except `redirect_uri`.
3. Use a dedicated API key with a **monthly hard spend limit**, since every visitor's requests use it.

## Configuration

Set in the sidebar:

| Setting | Default | Effect |
|---|---|---|
| Model | `gpt-5.4-nano` | Which OpenAI model plans the trip |
| Fast mode | off | 1 tool call, no RAG, max 3 steps |
| Max agent steps | 5 | Upper limit on model turns |
| Time limit | 120 s | The whole run is stopped after this |
| Show execution trace | on | Shows the trace viewer |

## API requirements and rate limits

| Service | Key needed | Limits | How the app handles them |
|---|---|---|---|
| OpenAI | Yes (`OPENAI_API_KEY`) | Depends on account tier; billed per token | 3 SDK retries with backoff, 60 s timeout per call, overall time budget, readable error messages |
| Nominatim (geocoding) | No, but an identifying `User-Agent` is required | Max 1 request per second, no heavy use | Results cached; the destination is geocoded once and reused |
| Photon (places, primary) | No | Public fair-use API | Results cached for 24 h; on failure the app falls back to Overpass |
| Overpass (places, fallback) | No | Shared public servers, often at capacity; rejects requests without an identifying `User-Agent` (406) | 3 mirror servers tried in turn, short timeouts, `Retry-After` respected on 429 |
| Wikivoyage | No | MediaWiki API etiquette | Index and destination photos cached; failures are not cached |
| Open-Meteo (weather) | No | Free for non-commercial use; forecasts up to 16 days | Cached for 1 h; trips further ahead simply get no forecast |
| OpenAI Images | Same key | Billed per image | Only on button click, max 3 per session, each destination generated once and reused |
| Supabase (Postgres) | Connection string | Free tier: 500 MB | All database calls are wrapped: if the database is unreachable, the app keeps working and falls back to local files |
| Google login | OAuth client ID + secret | Testing mode: up to 100 test users | Login is optional; without `[auth]` the login button is hidden |

## Error handling

| Situation | Handling |
|---|---|
| Unknown destination | Caught before the agent runs, with a suggestion to add the country |
| Rate limits / server errors | Backoff with `Retry-After`, server rotation, Photon → Overpass failover, OpenAI SDK retries |
| Permanent HTTP errors (4xx) | No pointless retries |
| No matching places | Search radius widened ×3, then a clear error to the model and the user |
| No real places loaded at all | No itinerary is produced; the user gets a clear error instead of unverified places |
| Invalid JSON from the model | One automatic repair attempt, then a readable error with the raw output |
| Slow calls | 60 s per OpenAI call, plus an overall time budget for the whole run |
| Malformed API responses | Missing keys or bad JSON count as a failed attempt; tool crashes are passed to the model as errors |
| Missing API key / corrupt save file | Clear error message / ignored and the app starts fresh |

## Performance

- `@st.cache_data` on geocoding, place searches (24 h TTL) and the Wikivoyage index. Repeat searches for the same city are close to instant.
- Failed lookups raise errors instead of returning `None`, so failures are **not** cached and are retried next time.
- Switching to Photon as the primary place source cut a typical place search from about 45–50 s (waiting on overloaded Overpass servers) to about 2 s.
- Fast Mode removes RAG and enforces a one-call tool limit in code, not just in the prompt.

## Data storage

**Database (Supabase Postgres, schema in [`docs/schema.sql`](docs/schema.sql)).** Row-level security is enabled on every table, so Supabase's public API can't read them; the app connects as the database owner.

| Table | Contents | Used for |
|---|---|---|
| `searches` | One row per planning run: destination, days, pace, interests, model, Fast Mode, success, duration | Search history and analytics |
| `events` | One row per action (`refine`, `pdf_download`, `save_trip`, `ai_image`, …) with JSON details | Usage analytics |
| `feedback` | 👍/👎 per place and city | Feedback boosts in future searches |
| `trips` | Saved trips per Google account (itinerary + full state as JSON) | My trips |

**Local files in `data/`** (ignored by git):

| File | Contents |
|---|---|
| `state_<session-id>.json` | One per visitor: the current itinerary, its state, refinement history and the last change |
| `feedback.jsonl` | Fallback for votes when no database is configured |
| `images/` | Generated AI illustrations, one per destination |

See [PRIVACY.md](PRIVACY.md) for what is stored about users.

## Project structure

| Section | Functions |
|---|---|
| Data sources | `geocoder`, `find_pois_photon`, `find_pois`, `search_pois`, `fetch_vikivoyage`, `build_index`, `search_chunks` |
| Agent | `run_agent`, `check_plan`, `validate_itinerary`, `tool_schemas` |
| Refinement | `refine_itinerary`, `days_by_number`, `show_comparison`, `render_refine_panel` |
| Feedback | `on_poi_feedback`, `latest_votes`, `compute_boosts`, `render_feedback_stats` |
| UI | `render_itinerary`, `render_map`, `render_trace`, `validate_inputs` |
| Persistence | `session_state_file`, `save_state`, `load_state` |
| Weather, budget, images | `get_forecast`, `render_budget`, `destination_photo`, `generate_destination_image`, `render_destination_header` |
| Comparison and export | `render_comparison`, `build_pdf`, `pdf_safe` |
| Database and analytics | `get_db`, `db_execute`, `db_query`, `log_event`, `log_search`, `render_search_history`, `render_analytics` |
| Login and saved trips | `auth_configured`, `current_user`, `save_trip`, `list_trips`, `load_trip`, `delete_trip`, `render_my_trips` |

## Limitations

- Place data depends on OpenStreetMap coverage: small towns may have few or no results.
- Photon is a text search, so it can miss some places that a full Overpass query would return, and it does not provide website links.
- Wikivoyage guides only exist for some destinations, and only in English here.
- On Streamlit Community Cloud, `data/` is not permanent: the *current* trip (per session) and generated images are lost when the app restarts. Saved trips, feedback and analytics live in the database and are kept.
- Costs are AI estimates, not live prices. Opening hours and travel times between stops aren't considered.
- Weather forecasts only cover about the next 16 days.
- While the Google app is in Testing mode, only added test users can log in.

## Data sources

- [OpenStreetMap](https://www.openstreetmap.org/copyright) via Photon, Nominatim and Overpass. © OpenStreetMap contributors, ODbL.
- [Wikivoyage](https://en.wikivoyage.org/), CC BY-SA. Destination photos via [Wikimedia Commons](https://commons.wikimedia.org/).
- Weather by [Open-Meteo](https://open-meteo.com/), CC BY 4.0.
