# Screenshots of the scripted-model demo

**Every screenshot here shows the SCRIPTED-MODEL demo.** The page banner says so, and so does this note: the recommendation, confidence figure and evidence in these images
were canned by a script (`tests/smoke/smoke_server.py`), **not produced by a real AI model**. They show the workflow and the review screen. They say nothing about accuracy.
All text is synthetic, and the claim processed ("CLEAR: rear-ended at a junction.") is a keyword that selects a canned answer.

| File | What it shows |
|---|---|
| `scripted-demo-1-first-load.png` | A new visitor: the scripted-model banner at the top, the keyword hint instead of sample claims, and an empty queue. The Process claim button is greyed out because the box is empty. |
| `scripted-demo-2-covered-awaiting-review.png` | A processed claim awaiting human review: extracted fields, the canned "Covered" recommendation with its source ("the AI model", meaning the scripted one), the uncalibrated-confidence note and the cited policy clauses. |
| `scripted-demo-3-closed-after-override.png` | The reviewer overrode the recommendation with a justification. The claim is closed, and the original AI recommendation stays visible next to the human decision. |
| `scripted-demo-4-second-browser-isolated.png` | A **second, separate browser** opened the same address while the first browser's claim existed: its queue is empty, because each browser session sees only its own claims. It is **pixel-identical to image 1 on purpose**: a second visitor must see exactly what a brand-new visitor sees. |

**How they were made:** real Google Chrome 159 (headless), driven by `tests/smoke/browser_check.py` against `docker compose -f docker-compose.demo.yml up --build` on 2026-12-29
(branch `completion/final-evaluation`, image built from the hash-locked `requirements.lock`). The same run passed all 15 browser checks. The screenshots are unedited. Re-create them with:

```bash
docker compose -f docker-compose.demo.yml up --build -d
pip install playwright          # and have Google Chrome installed
python tests/smoke/browser_check.py http://localhost:8501 docs/media
```
(the script names its files `1-first-load.png` and so on; rename them to match the table).
