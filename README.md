# Sunvale Smart City Citizen Services Portal (DEMO)

A classroom prototype for a **fictional city**. Citizens report road damage, streetlight failures, garbage, water leaks,
blocked drains and other civic issues. A simulated municipal admin can manage them.

> **Everything here is demo data.** Not a real government system. No one is dispatched, no repairs are scheduled,
> no payments are taken. The admin PIN screen is a classroom simulation and is **not** production security.

## What is in the folder

| File | Job |
|---|---|
| `index.html`, `styles.css`, `app.js` | The pages people see (one page, five screens) |
| `server.py` | Flask web server and all `/api/...` routes, validation, uploads, CSV export |
| `ai_features.py` | Groq calls (complaint analysis + FAQ assistant), JSON validation, fallbacks |
| `database.py` | SQLite tables, one-time CSV seeding, safe queries |
| `demo_data/` | `complaints.csv` (30), `status_history.csv` (93 rows), `categories_and_routing.csv`, `approved_faq.csv`, `officers.csv` |
| `tests/test_portal.py` | 13 automated functional tests |
| `.env.example` | Template for your private settings |

## Setup

You need Python 3.10 or newer.

### Windows (PowerShell, inside the project folder)

```powershell
py -m venv venv
venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
notepad .env
python server.py
```
If PowerShell blocks activation, run once: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

### Mac (Terminal, inside the project folder)

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
open -e .env
python server.py
```

Then open **http://127.0.0.1:5000** in your browser. Stop the server with `Ctrl + C`.

### Get a free Groq key (optional)

1. Create a free account at https://console.groq.com/keys and make a key.
2. Paste it after `GROQ_API_KEY=` in `.env` and save. Restart `python server.py`.
3. The terminal prints `AI: Groq key found`. Without a key it prints `manual fallback mode` and the portal still works.

The key stays on the server. It is never sent to the browser, and `.env` is listed in `.gitignore`.
If you ever paste a key into a chat, a screenshot or Git, delete it on the Groq site and make a new one.

### Demo admin PIN

Default: **`demo1234`** (change `DEMO_ADMIN_PIN` in `.env`). Open **Demo Admin** in the menu.

## Importing the CSV files

The first time the server starts, it creates `smartcity.db` and imports every file in `demo_data/` once.
Restarting does **not** duplicate anything (a `seeded` marker is stored in the database).

To re-import (this **deletes** new complaints and admin changes):

```
python database.py --reset
```

To use your own CSV files: replace the files in `demo_data/` keeping the same column names, then run the reset command.

| File | Columns |
|---|---|
| `complaints.csv` | complaint_id, created_at, citizen_name, contact_email, service_area, description, category, department, priority, status, assigned_officer |
| `status_history.csv` | complaint_id, changed_at, status, note, updated_by |
| `categories_and_routing.csv` | category, department, default_priority, description |
| `approved_faq.csv` | faq_id, question, answer, keywords |
| `officers.csv` | department, officer_name |

Rules checked on import: status must be Submitted / Under Review / Assigned / In Progress / Resolved; priority must be
Low / Medium / High / Urgent; category must exist in the routing file. The department stored for each complaint is
always taken from `categories_and_routing.csv`, even if the complaints CSV says something different.

> Note: the CSV files you mentioned were not in the project folder when this was built, so these five files were
> **generated** with the column layout above (30 complaints, no invented street addresses - only fictional service
> areas and the citizen's own words). If you have your own files, drop them in and reset.

## Which features are live AI and which are simulated

| Feature | Type |
|---|---|
| Suggested category, priority, neutral summary, clarification questions | **Live AI (Groq)**, then validated by the server. Falls back to keyword rules (labelled "not AI"). |
| Department | **Rules** from `categories_and_routing.csv`. The AI never decides it. |
| Citizen assistant | **Live AI picks which approved FAQ matches.** The reply text is the approved FAQ answer word for word, never AI-written. If nothing matches it says it does not have that information. Without Groq it uses keyword matching. |
| Emergency warning on a complaint | **Rules** (keyword list). Always shows the emergency banner on every page too. |
| Complaint IDs, timestamps, status history | Real records in the local SQLite database |
| Admin sign-in, officers, status changes, notes | **Simulated.** Demo PIN, fictional officers, no real department is contacted |
| Statuses and progress of the 30 sample complaints | **Simulated** demo data |
| Dispatch, repair work, emergency response, payments | **Not provided at all** |

## How a complaint moves through the portal

1. **Describe** (name, demo email, area, description, optional photo).
2. **AI analysis** suggests category / priority / summary / questions. Nothing is saved.
3. **Add details** (only if questions were returned). Suggestions refresh.
4. **Review.** Original text sits beside the suggestions. Category, priority and summary are editable. Department
   follows the category automatically because routing rules decide it.
5. **Confirm and submit.** Only now are the ID (e.g. `SC-1031`) and timestamp created, plus the first history entry.

If Groq is down, slow, or returns broken JSON, you still reach the review step with a keyword guess or an empty choice,
and can finish by hand.

## Safety and privacy choices

- Server-side validation of every field; AI JSON is checked field by field (unknown category -> rejected -> fallback).
- Complaint text is sent to the AI as quoted data with instructions to ignore commands inside it.
- Text with 10+ digits in a row (phone, ID, card numbers) is rejected to avoid collecting sensitive data.
- Photos: JPG / PNG / WEBP only, max 2 MB, real file signature checked, saved under a random name (`<32 hex>.png`).
  Only a signed-in demo admin can view them. Photos uploaded but never submitted stay in `uploads/` (delete them by hand).
- Citizens tracking a complaint never see names or emails. Admin CSV export leaves them out too, and neutralises cells
  starting with `= + - @` so spreadsheets do not run them.
- Admin actions need a JSON request and a login cookie. Simple per-address rate limits protect the free AI quota.
- Only the admin screen can change a status; no AI output is ever written to a status.

## Sample demo inputs

| Use | Input |
|---|---|
| Name / email | `Demo Citizen` / `demo@example.com` |
| Pothole | Area `Riverside`: "A deep pothole near the bus stop is making bikes swerve into traffic." |
| Streetlights | Area `Harbor Point`: "Three streetlights on the walking path have been off for a week." |
| Vague (triggers questions) | "The road is bad." |
| Emergency wording | "I can smell gas near the broken pipe." (shows the emergency warning) |
| Blocked by validation | description containing `call me on 98765 43210` |
| Track IDs | `SC-1001` ... `SC-1030` |
| Assistant | "How do I track my complaint?", "What does Assigned mean?", "Who won the cricket match?" (not available) |

## Test cases

### Automated (13 tests)

```
python -m unittest discover -s tests -v
```
They use a temporary database and a pretend Groq, so they never use your API quota or change your data.
Covered: seeding once (30 complaints, 93 history rows), AI validation, malformed AI JSON, Groq unavailable,
confirmation before submit, unique IDs, routing enforcement, tracking, admin PIN, status history, filters, CSV export
and formula safety, upload rules, FAQ-only assistant, key never exposed, emergency warning.

### Manual (do these in the browser)

| # | Steps | Expected result |
|---|---|---|
| 1 | Open Home. | Banner says DEMO DATA; 30 total complaints; charts show statuses and categories. |
| 2 | Report a Problem, submit the form with everything blank. | Clear messages list each missing field; nothing is sent. |
| 3 | Enter the pothole sample and press Get suggestions. | Loading message, then (with a key) AI suggestions or (without) a "NOT AI" notice. |
| 4 | Type "The road is bad." | Clarification questions appear; add details and press Update suggestions. |
| 5 | On Review, change the category to Water Leakage. | Department box changes to Water Supply Department. |
| 6 | Try to submit without ticking the confirm box. | Blocked with a message. Admin list still has 30 complaints. |
| 7 | Tick the box and submit. | Complaint ID `SC-1031` and a UTC time appear with a printable receipt; Print receipt opens print preview showing only the receipt. |
| 8 | Track Complaint, enter `SC-1031`, then `SC-9999`, then `abc`. | Status plus history; "no complaint found"; "ID looks like SC-1001". |
| 9 | Remove `GROQ_API_KEY` from `.env`, restart, submit a new complaint. | Yellow warning that AI is off; you can still finish by hand. |
| 10 | Demo Admin, wrong PIN, then `demo1234`. | Wrong PIN is rejected; correct PIN opens the dashboard with KPIs and four charts. |
| 11 | Filter Status = Resolved and Category = Water Leakage, then Export. | Table shrinks; downloaded CSV has only those rows and a DEMO DATA column. |
| 12 | Manage `SC-1003`: pick an officer, set Assigned, add a note, Save. | History gains one entry; Track `SC-1003` shows it. |
| 13 | Assistant: ask "Can I upload a photo?" and "What is the weather?". | First answers from the FAQ with its ID; second says it has no approved information. |
| 14 | Upload a `.txt` file renamed to `.png`; then a 5 MB image. | Both rejected with simple messages. |
| 15 | Restart the server twice. | Still 30 sample complaints plus your new ones (no duplicates). |

## Troubleshooting

- **`python` not found on Windows:** use `py` instead. On Mac use `python3`.
- **Port 5000 busy (common on Mac):** add `PORT=5001` to `.env` and open `http://127.0.0.1:5001`.
- **"AI service rejected the API key":** re-copy the key into `.env` with no spaces or quotes; restart.
- **Changed `.env` but nothing happened:** restart `python server.py`.
- **Want a clean slate:** `python database.py --reset`.

## Known limits (honest list)

- Built and tested with the 13 automated tests and API calls; the screens were reviewed in code but not clicked through
  in a real browser by the author, so please do the manual list above on your machine.
- The Groq model name (`llama-3.3-70b-versatile`) can be changed in `.env` if Groq retires it.
- Rate limits and the admin session are in memory, so they reset when the server restarts.
- Uses Flask's development server on `127.0.0.1` only; do not host it on the internet.
