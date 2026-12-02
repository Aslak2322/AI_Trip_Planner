# AI Trip Planner
 
A Streamlit app that plans day-by-day trips with an AI agent. The agent searches **OpenStreetMap** for real places and **Wikivoyage** for travel tips, then builds an itinerary where every stop is checked against the map data.
 
## Features
 
- **Agentic planning:** an OpenAI model decides which tools to call (`search_pois`, `retrieve_guides`) and writes a structured JSON itinerary.
- **Verified places:** every stop carries an OpenStreetMap `poi_id` and is checked against the search results; anything unverified is marked.
- **RAG travel tips:** Wikivoyage guides are split into chunks, indexed with TF-IDF, and cited per block with source links.
- **Interactive map:** PyDeck map with day-coloured markers, routes in visiting order, a day filter, auto-zoom, tooltips and a light/dark style.
- **Refinement:** change the whole trip or a single day in plain language ("make it more outdoorsy"). Other days are guaranteed unchanged, a before/after comparison is shown, and every version can be undone.
- **Feedback loop:** 👍/👎 per place. Votes are stored per city and boost (+0.25) or penalise (−0.35) places in future searches.
- **Execution trace:** every model call and tool call with timings and token usage.
- **Fast Mode:** a single place search, no guide lookups, and at most 3 steps, for quicker results.
- **Persistence:** the current itinerary, its refinement history and the feedback survive page refreshes and restarts.
- **JSON export** of the itinerary, places and sources.
## Setup
 
**Requirements:** Python 3.10+ and an OpenAI API key.
 
```bash
git clone https://github.com/Aslak2322/AI_Trip_Planner.git
cd AI_Trip_Planner
pip install -r requirements.txt
```
 
`requirements.txt`:
```
streamlit
openai
python-dotenv
requests
scikit-learn
pandas
pydeck
```
 
Create a `.env` file in the project folder:
```
OPENAI_API_KEY=sk-...
USER_AGENT="trip-planner-capstone/1.0 (your-email@example.com)"
```
`USER_AGENT` is required by the [Nominatim usage policy](https://operations.osmfoundation.org/policies/nominatim/): it should identify the app and give a contact.
 
Run the app:
```bash
streamlit run app.py
```
 
## How it works
 
```
User input ──► validate_inputs ──► run_agent ──┬──► search_pois ──► Nominatim (geocoding)
                                                │                  └► Overpass (places) + feedback boosts
                                                ├──► retrieve_guides ──► Wikivoyage ──► TF-IDF index
                                                └──► check_plan (JSON validation)
                                                          │
                     itinerary + map + trace ◄────────────┘
```
 
1. **Input validation:** the destination is geocoded before the agent starts, so typos fail fast and cost nothing.
2. **Agent loop (`run_agent`):** the model calls tools; each result is sent back with a matching `call_id` until the model returns the final itinerary.
3. **Validation (`check_plan`):** the itinerary must be valid JSON with the expected shape. If it isn't, the model gets one chance to fix it.
4. **Rendering:** day tabs with time blocks, place info, an explanation and sources for each stop, then the map, the trace and the export.
## Configuration
 
Set in the sidebar:
 
| Setting | Default | Effect |
|---|---|---|
| Model | `gpt-5.4-nano` | Which OpenAI model plans the trip |
| Fast mode | off | 1 tool call, no RAG, max 3 steps |
| Max agent steps | 5 | Upper limit on model turns |
| Time limit | 120 s | The whole run is stopped after this |
| Show execution trace | on | Shows the trace viewer |
 
## Error handling
 
| Situation | Handling |
|---|---|
| Unknown destination | Caught before the agent runs, with a suggestion to add the country |
| Rate limits / server errors | Exponential backoff (1, 2, 4, 8 s), respects `Retry-After`, Overpass server rotation, OpenAI SDK retries |
| Permanent HTTP errors (4xx) | No pointless retries |
| No matching places | Search radius widened ×3, then a clear error to the model and the user |
| Invalid JSON from the model | One automatic repair attempt, then a readable error with the raw output |
| Slow calls | 60 s per OpenAI call, plus an overall time budget for the whole run |
| Malformed API responses | Missing keys or bad JSON count as a failed attempt; tool crashes are passed to the model as errors |
| Corrupt save file | Ignored; the app starts fresh |
 
## Performance
 
- `@st.cache_data` on geocoding, place searches (24 h TTL) and the Wikivoyage index. Repeat searches for the same city are close to instant.
- Failed lookups raise instead of returning `None`, so failures are **not** cached and are retried next time.
- Fast Mode removes RAG and enforces a one-call tool limit in code, not just in the prompt.
## Data files
 
Created automatically in `data/` (add it to `.gitignore`):
 
| File | Contents |
|---|---|
| `app_state.json` | The current itinerary, its state, refinement history and the last change |
| `feedback.jsonl` | One vote per line: timestamp, city, `poi_id`, name, vote |
 
## Project structure
 
| Section | Functions |
|---|---|
| Data sources | `geocoder`, `find_pois`, `search_pois`, `fetch_vikivoyage`, `build_index`, `search_chunks` |
| Agent | `run_agent`, `check_plan`, `validate_itinerary`, `tool_schemas` |
| Refinement | `refine_itinerary`, `days_by_number`, `show_comparison`, `render_refine_panel` |
| Feedback | `on_poi_feedback`, `latest_votes`, `compute_boosts`, `render_feedback_stats` |
| UI | `render_itinerary`, `render_map`, `render_trace`, `validate_inputs` |
| Persistence | `save_state`, `load_state` |
 
## Limitations
 
- Place data depends on OpenStreetMap coverage: small towns may have few or no results.
- Wikivoyage guides only exist for some destinations, and only in English here.
- Feedback is stored locally in one file and isn't separated by user.
- Opening hours, prices and travel times between stops aren't considered.
## Data sources
 
- [OpenStreetMap](https://www.openstreetmap.org/copyright) via Nominatim and Overpass. © OpenStreetMap contributors, ODbL.
- [Wikivoyage](https://en.wikivoyage.org/), CC BY-SA.
