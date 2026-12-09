# Offline smoke test: the real system with a scripted fake model

These two scripts run the **real** FastAPI app, LangGraph workflow, SQLite checkpoints, assessor, question filter and
deterministic checks, with a **scripted fake model** in place of Claude. They need **no API key and no network**.
They are not collected by pytest (the file names do not start with `test_`).

```
python tests/smoke/smoke_server.py 8791                       # terminal 1: the API on a canned model
API_URL=http://127.0.0.1:8791 python tests/smoke/smoke_ui.py  # terminal 2: drives the real Streamlit script over real HTTP
```
Restart the server before each run: one scenario makes the fake model fail exactly once, to exercise the retry.

`smoke_ui.py` uses **Streamlit's headless test harness (`AppTest`), not a real browser.** Layout, styling and real
mouse interaction are therefore **not verified**. A headless Chrome attempt only produced Streamlit's loading placeholder.

Scenarios: facts and suppressed questions, a contradiction (nothing is suppressed), a clear answer with a human override,
an AI answer that fails verification (fallback), a decision made by the rules alone, and a technical failure followed by a retry.
Exercise: add a scenario for a claim whose model answer cites a clause from another policy, and predict what the UI shows.
