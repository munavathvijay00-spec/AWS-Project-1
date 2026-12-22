# PulseLens V9
Stop the old server before upgrading. From the extracted directory run bash upgrade-v6.sh with the existing installation folder as its argument. It backs up replaced files and the default SQLite database. Restart from that existing directory with bash start.sh. A fresh install can use bash start.sh immediately.

GitHub issues and comments (including PR comments) and Hacker News keyword search scan up to three 100-item pages per check, stopping after a page overlaps previously saved IDs. App Store uses one page. Large gaps can miss records. IDs are scoped by connector and target. First observed text wins. Edits to known IDs are skipped. Existing records from before V9 have no IDs until first matched by content. Identical text from the same source and timestamp can still collapse. Public source access depends on availability and rate limits. Set 5 minutes or longer for multiple feeds and monitor errors. No automatic subscriptions.

The live counter tracks actual new non-demo SQLite inserts over the past minute starting after upgrade. Issue flags are English pattern estimates with evidence, independent of sentiment. Review before acting. NLP uses cleaned text for Studio imports while original text remains searchable. Old records gain display flags without rescoring sentiment. Only new high/critical Studio or intake records trigger severity notifications. Quick import uses the legacy route. External tests used controlled responses.
For existing Mac installs stop the old server. From the extracted V8 folder run bash upgrade-v6.sh "$HOME/Downloads/PulseLens-V6" (or pass your actual V7 directory). Then run bash start.sh inside the upgraded folder. New installations can run bash start.sh directly in V8. Keep one server running and the computer awake.

Open http://127.0.0.1:8000 in one tab and http://127.0.0.1:8000/submit in another. Use the workspace, not the isolated sample. Submit real feedback and watch the arrival number and report refresh. POST /api/intake accepts a JSON object with source and text plus optional product, rating and ISO timestamp. It returns a queue ID. Submissions without a timestamp get the current UTC time. Use a stable timestamp on retries for deduplication.

Imports → GitHub issues or App Store → enter a public target → choose frequency → Start live sync. The first check runs immediately. Existing schedules retain their frequency until changed. Sync now requests another check. Failures defer automatic checks for at least five minutes. Stop schedule prevents future checks. Choose Once only for a single import (does not cancel an existing schedule). No feed is preselected for automatic collection.

The UI checks SQLite every two seconds while open. Background tabs may be throttled. The stream shows six recent workspace inserts by arrival order. The report uses original source dates and respects pinned filters. Follow all live data resets filters. Repeated external snapshots may yield zero new records.  GitHub pulls are excluded. Feeds are subject to provider limits. For each public target only the most recent two raw batches are retained after a successful nonempty run. Normalized feedback remains stored.

Start in a fresh folder with bash start.sh. Open http://127.0.0.1:8000. NLP lab analyzes text without saving it. To save data choose CSV / XLSX in Imports and run the pipeline. Try fresh.csv, inspect Sentiment analysis and View analysis. A single example cannot trigger drift. Use Synthetic demo separately for the drift test.

Hybrid mode combines VADER with TF-IDF unigram and bigram features and logistic regression trained locally on 90 small authored examples in training.tsv. The classifier intervenes only when VADER is neutral and the strongest class is polar with probability at least .56. These values are estimates with no calibration or external accuracy evaluation. Aspect clauses use hybrid mode, even under optional RoBERTa. Topic and emotion tags remain lexical. Inspect NLP recomputes a review with the current model. Existing stored records are not automatically rescored. Repeated files skip duplicates.

Optional settings: copy .env.example to .env and set GITHUB_TOKEN only for GitHub issue requests. Use a read-only public repository token. Never share the file. The local model and Apple public feed need no credentials. No LLM API is used. To activate transformer inference after the first installation, stop the server, run bash enable-model.sh and restart bash start.sh. Requires internet, PyTorch and Hugging Face weights. The installer tests inference before switching the configuration. Revert by setting PULSE_NLP=hybrid in .env. No real token or transformer download was tested in the build environment. Model validation and public-feed availability are separate from local app tests.


On Mac extract the archive, open Terminal in its folder and run bash start.sh. Uses pyenv Python 3.12.5 or python3.12. Open http://127.0.0.1:8000 after startup. Windows users with the Python launcher can run run.bat. Stop any earlier server first. No Node build is required. To modify the compiled React UI edit studio.jsx and theme.css and run bash build.sh. The fixed graph uses React and SVG. Run .venv/bin/python -m unittest -v to test. A simulated offline error is expected in the retry test.

## Walkthrough
1. Choose Synthetic demo and Run pipeline. It reads example.csv in an isolated demo partition. Do not manually upload example.csv unless you intend to populate the real workspace.
2. Inspect the validation and rejection nodes. Of 422 inputs, line 422 has an invalid date, and line 423 repeats a review. 420 unique rows survive. Subsequent runs skip stored records.
3. Use the stage selector under Imports to inspect NLP results. Configured local sentiment, keyword topics and keyword emotion estimates share a batch and execute sequentially. The emotion heuristic cannot reliably interpret negation or sarcasm.
4. View analysis compares 210 reviews per week. Negative sentiment increases from 20% to 46.67%. Check the evidence for reliability problems. Drivers are hypotheses, not established causes. Use Alerts to resolve or reopen a warning.
5. Run history shows the latest 30 runs plus outstanding jobs. Select a historical execution for its snapshots. View analysis recomputes the latest report. The alerts tab includes the last 50 warnings across both partitions with origin labels.

## Sources and processing
Use Imports CSV / XLSX for a combined export with source, timestamp and text, optional product and rating (1 to 5). Use ISO date or datetime, UTC if timezone omitted. Set source to Customer reviews, Social media or Support tickets. Other labels are retained. Social posts and tickets require exports. The public GitHub connector accepts owner/repository and fetches one page of up to 100 recent issues, excluding pull requests. Apple accepts country/numericID and fetches the latest public reviews page. These require network access and can fail or throttle. They are not verified live. Public feed text is truncated to 4000 characters. Hourly polling requires the server to remain running. Stopping a schedule does not cancel queued work.

Imports accepts up to 5,000 rows per file, 5 MB uploaded, 20 MB expanded workbook, first sheet. Use trusted data. Structural file errors abort the batch. Invalid record values are quarantined. The raw archive contains parsed fields before cleaning, not the original binary. Normalization trims whitespace and standardizes Unicode. Matching source, product, UTC timestamp and text are duplicates. The main SQLite write commits before analytics. Pause takes effect between stages. Resume, retry and crash recovery restart from ingestion. A retry may refetch public sources. Correct malformed files and submit as new runs.

Quick import, direct JSON feedback and optional watch.py are separate legacy entry points for basic ingestion. They do not create Imports runs or emotion tags. Quick import rejects the whole batch on invalid rows. Use Imports for all 15 stages. API schema at /docs.

## Interpreting results
Drift compares the latest two adjacent seven-day windows across workspace data or the feed target. A two-sided Fisher test requires p below .05, at least 30 reviews on each side and a change of 10 percentage points. High starts at +20. Detailed aspect analysis uses the latest 1,000 reviews per window and Bonferroni adjustment across five aspects. Recurring negative themes use TF-IDF and NMF. Repeated checks can generate repeated alerts. Recommendations are predefined actions. 

## Data
Single-user, one Uvicorn worker, localhost only. No authentication, encryption or automatic retention limit. Use sanitized inputs. Files and text may persist in pulse.sqlite3 including archives, rejected data and job metadata. Use a fresh folder to avoid mixing versions of synthetic data. Preserve older folders. Reimport real exports through Imports for full results.
FastAPI Swagger UI
Open API documentationView and test available backend endpoints.

Live ingestion status
Open live ingestion APIInspect worker status, scheduled feeds and recent records.

Pipeline execution details
Open pipeline APIInspect ingestion jobs, their stages, alerts and feed schedules.
