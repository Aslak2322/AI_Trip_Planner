# AI Trip Planner

**[Live demo](https://aslak-trip-planner.streamlit.app)** ·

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
- **Per-session persistence:** each visitor gets their own saved trip (via a session ID in the URL), which survives page refreshes.
- **JSON export** of the itinerary, places and sources.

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
    V --> A[run_agent]
    A -->|tool call| S[search_pois]
    S --> N
    S --> P[(Photon)]
    P -. fallback .-> O[(Overpass)]
    S --> F[(feedback.jsonl<br/>boosts)]
    A -->|tool call| R[retrieve_guides]
    R --> W[(Wikivoyage)] --> T[TF-IDF index]
    A --> C[check_plan]
    C --> UI[Itinerary · Map · Trace]
    UI -->|👍/👎| F
    UI -->|refine| A
```

1. **Input validation:** the destination is geocoded before the agent starts, so typos fail fast and cost nothing.
2. **Agent loop (`run_agent`):** the model calls tools; each result is sent back with a matching `call_id` until the model returns the final itinerary.
3. **Validation (`check_plan`):** the itinerary must be valid JSON with the expected shape. If it isn't, the model gets one chance to fix it. An itinerary with no real places is rejected.
4. **Rendering:** day tabs with time blocks, place info, an explanation and sources for each stop, then the map, the trace and the export.

## Setup

**Requirements:** Python 3.10+ and an OpenAI API key.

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

Run the app:
```bash
streamlit run app.py
```

### Deploying to Streamlit Community Cloud

1. Create an app from this repo (main file: `app.py`).
2. Under **Settings → Secrets**, add the same two values in TOML format:
   ```toml
   OPENAI_API_KEY = "sk-..."
   USER_AGENT = "trip-planner-capstone/1.0 (your-email@example.com)"
   ```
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
| Wikivoyage | No | MediaWiki API etiquette | Index cached per destination; failures are not cached |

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

## Data files

Created automatically in `data/` (ignored by git):

| File | Contents |
|---|---|
| `state_<session-id>.json` | One per visitor: the current itinerary, its state, refinement history and the last change |
| `feedback.jsonl` | One vote per line: timestamp, city, `poi_id`, name, vote. Shared by all visitors |

## Project structure

| Section | Functions |
|---|---|
| Data sources | `geocoder`, `find_pois_photon`, `find_pois`, `search_pois`, `fetch_vikivoyage`, `build_index`, `search_chunks` |
| Agent | `run_agent`, `check_plan`, `validate_itinerary`, `tool_schemas` |
| Refinement | `refine_itinerary`, `days_by_number`, `show_comparison`, `render_refine_panel` |
| Feedback | `on_poi_feedback`, `latest_votes`, `compute_boosts`, `render_feedback_stats` |
| UI | `render_itinerary`, `render_map`, `render_trace`, `validate_inputs` |
| Persistence | `session_state_file`, `save_state`, `load_state` |

## Limitations

- Place data depends on OpenStreetMap coverage: small towns may have few or no results.
- Photon is a text search, so it can miss some places that a full Overpass query would return, and it does not provide website links.
- Wikivoyage guides only exist for some destinations, and only in English here.
- On Streamlit Community Cloud, `data/` is not permanent: saved trips and feedback are lost when the app restarts or sleeps.
- Opening hours, prices and travel times between stops aren't considered.

## Data sources

- [OpenStreetMap](https://www.openstreetmap.org/copyright) via Photon, Nominatim and Overpass. © OpenStreetMap contributors, ODbL.
- [Wikivoyage](https://en.wikivoyage.org/), CC BY-SA.
