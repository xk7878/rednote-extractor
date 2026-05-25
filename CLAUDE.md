# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Run

```bash
./venv/bin/uvicorn app:app --host 0.0.0.0 --port 8000
```

## Architecture

**FastAPI + Jinja2 + SQLite** application for extracting Xiaohongshu (RED) note data, with DeepSeek-powered AI content optimization and script analysis.

### Extraction pipeline

`app.py` → `engine/extractor.py` (orchestrator) → `engine/justone_extractor.py` (HTTP to Just One API)

- `justone_extractor.py` tries API versions in order: v5 → v3 → v1 (line 49, `_extract_by_note_id`).
- `_map_response` (line 121) normalizes different response shapes across API versions. v1 wraps data differently from v3/v5 (e.g., `note_list` unwrapping, user/interact nested paths).
- `engine/parsers.py` contains legacy parsers for direct HTTP scraping (`parse_api_response`, `parse_dom_initial_state`) — currently unused but kept as fallback.

### Database (database.py)

Raw SQLite via `sqlite3` with manual `get_db()` → `conn.close()` pattern (no ORM). Five tables:

| Table | Purpose |
|---|---|
| `users` | bcrypt-hashed auth credentials |
| `api_config` | Singleton config row (token, deepseek_key, proxy_url) — `is_active=1` |
| `notes` | Note master records, `note_id` is the 24-char hex RED note ID |
| `extraction_snapshots` | Append-only history of each extraction (interaction counts, raw JSON) |
| `ai_generations` | DeepSeek output history (optimize / script_analysis) |

`_migrate` handles schema evolution from older `extraction_history` table format.

`_upsert_config` uses dynamic field names — SQL injection is mitigated because `field` comes from internal constants, not user input.

### Auth (auth.py)

Session-based via Starlette `SessionMiddleware`. Default user `admin` / `admin123` created on first init. Password changes via bcrypt.

### AI (engine/ai_optimizer.py)

Calls DeepSeek API (`deepseek-chat` model) for three tasks:
- `generate_keywords` — returns `list[str]`
- `optimize` — returns `{"title": "...", "content": "..."} `
- `analyze_script` — returns 7-dimension script breakdown

All responses go through `_parse_json` which strips markdown code fences and falls back to regex extraction.

### Templates

6 Jinja2 pages: `login.html`, `index.html` (extract + AI tools), `history.html` (note list), `detail.html` (note detail + AI tools), `settings.html`, `base.html` (layout + navbar).

## Key patterns

- **Server-to-JS data**: When injecting Jinja2 values into JavaScript strings, use `|tojson` (not `|e`). The `|e` filter produces HTML entities that the browser decodes before JS execution, which breaks strings containing quotes.
- **Image URLs**: Never run `escHtml()` on `src` attributes — it corrupts URL query parameters. Use raw values with `referrerpolicy="no-referrer"` to bypass RED's CDN hotlinking protection.
- **The `tojson` filter** wraps output in JSON quotes automatically, so use it bare: `title: {{ note.note_title | tojson }}` without surrounding quotes.
