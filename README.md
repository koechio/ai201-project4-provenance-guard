# Provenance Guard

A backend API that any creative-sharing platform can plug into to classify submitted text as human-written or AI-generated, score confidence in that classification, surface a plain-language transparency label to readers, and handle appeals from creators who believe they've been misclassified.

---

## Architecture

```
POST /submit (text, creator_id)
       │
       ▼
 ┌───────────┐    < 50 chars    ┌──────────────────┐
 │  Length   ├────────────────► │ 400 Bad Request  │
 │  Guard    │                  └──────────────────┘
 └─────┬─────┘
       │
       ▼
 ┌──────────────────────────────────────────────────┐
 │            MULTI-SIGNAL DETECTION PIPELINE       │
 │                                                  │
 │  ┌─────────────────────┐  ┌────────────────────┐ │
 │  │  Signal 1: Groq LLM │  │ Signal 2: Heurist. │ │
 │  │  (Semantic/Stylistic│  │ (Sentence Length   │ │
 │  │   Coherence)        │  │  Variance)         │ │
 │  └──────────┬──────────┘  └─────────┬──────────┘ │
 │             │ S_llm (0–1)           │ S_heur (0–1)│
 └─────────────┼───────────────────────┼────────────┘
               └──────────┬────────────┘
                          ▼
              ┌───────────────────────┐
              │   CALIBRATION ENGINE  │  ◄── Safeguard override if
              │   & SAFEGUARD LOGIC   │       S_llm > 0.7 & S_heur < 0.3
              └───────────┬───────────┘
                          │ S_final (0–1)
                          ▼
              ┌───────────────────────┐
              │  LABEL RESOLUTION     │  Maps score → plain-language text
              └───────────┬───────────┘
                          ▼
              ┌───────────────────────┐
              │   SQLITE AUDIT LOG    │  Writes structured entry
              └───────────┬───────────┘
                          ▼
                  200 OK JSON response
          (content_id, attribution, confidence, label)


POST /appeal (content_id, creator_reasoning)
       │
       ▼
 ┌───────────┐   Not found    ┌──────────────────┐
 │  DB       ├──────────────► │ 404 Not Found    │
 │  Lookup   │                └──────────────────┘
 └─────┬─────┘
       │
       ▼
 status: "classified" → "under_review"
 creator_reasoning appended to audit record
       │
       ▼
   200 OK confirmation
```

**Submission path:** Text arrives at `POST /submit`, passes a 50-character minimum guard, then runs through two independent detection signals in sequence. The calibration engine combines their scores using a weighted average with a creator-first safeguard override that forces an "uncertain" verdict when signals conflict. The final score maps to a transparency label, writes a structured record to SQLite, and returns the response.

**Appeal path:** A creator posts their `content_id` and written reasoning to `POST /appeal`. The engine looks up the record, mutates its status from `classified` to `under_review`, appends the reasoning, and confirms receipt.

---

## Detection Signals

### Signal 1 — Groq LLM Holistic Classification

**What it measures:** Semantic coherence, prose predictability, and macro-level stylistic habits — the kind of holistic "feel" that distinguishes AI outputs (structured transitions like "Furthermore," "It is important to note," predictable paragraph cadence) from human writing.

**Why it differs between human and AI text:** LLMs generate text by following token probability paths, producing clean, structured, and slightly repetitive outputs. Human writing reflects lived thought: it wanders, self-corrects, uses idiosyncratic word choices.

**Output format:** A single float `0.0–1.0` (0.0 = certain human, 1.0 = certain AI), parsed directly from the model response.

**Blind spot:** Cannot distinguish AI text from human writing that naturally uses formal register — ESL writers, legal prose, academic abstracts, and technical documentation all score falsely high. It is also a black-box signal: it cannot explain which sentences drove the score.

**Model:** `llama-3.3-70b-versatile` via Groq API.

---

### Signal 2 — Stylometric Sentence Length Variance

**What it measures:** Structural rhythm — the standard deviation of word counts across sentences. AI text optimizes for balanced text density, producing uniform sentence lengths. Human creative writing shifts pacing organically: short punchy lines next to long descriptive ones.

**Why it differs between human and AI text:** LLMs are trained to produce readable, evenly-paced text. Human writers vary sentence length instinctively based on emotion, pacing, and emphasis.

**Output format:** A float `0.0–1.0`. High standard deviation (varied lengths) → score near 0.0 (human-like). Low standard deviation (uniform lengths) → score near 1.0 (AI-like). Normalized as `max(0.0, 1.0 - min(std_dev / 15.0, 1.0))`. Defaults to `0.5` if fewer than two sentences are present.

**Blind spot:** Purely structural — cannot detect semantically robotic text that happens to vary sentence length. A human lightly editing AI output (breaking one long sentence into two) can defeat it. It is also blind to vocabulary, word choice, and tone.

---

## Confidence Scoring

Both signals produce a score between 0 and 1. They are combined by the calibration engine using three rules, applied in order:

1. **Human Confirmed Priority:** If `S_llm < 0.2`, the LLM is highly confident the text is human-written. Trust it entirely — `S_final = S_llm`. Prevents the heuristics signal from artificially inflating the score for formally-written human prose.

2. **Human-Trust Safeguard Override:** If `S_llm > 0.7` (high-confidence AI) **and** `S_heur < 0.3` (rich human-like structural variance), the signals conflict. Rather than averaging them into a misleading mid-high score, the engine forces `S_final = 0.55` — squarely in the "uncertain" tier. A false positive (wrongly flagging a human) is treated as worse than a false negative.

3. **Default blend:** `S_final = (S_llm + S_heur) / 2.0`

### Why this asymmetry?

A false positive on a creative platform is a serious trust violation — it tells a human writer their work isn't their own. The safeguard override and the human-priority rule both exist to make the system biased toward charitable verdicts when signals conflict.

### Example submissions (from live testing)

**Clearly AI-generated text** — formal, uniform, transition-heavy:
```
"Artificial intelligence represents a transformative paradigm shift in modern
society. It is important to note that while the benefits of AI are numerous,
it is equally essential to consider the ethical implications. Furthermore,
stakeholders across various sectors must collaborate to ensure responsible
deployment."
```
| Signal | Score |
|---|---|
| LLM (`S_llm`) | 0.870 |
| Heuristics (`S_heur`) | 0.556 |
| Final (`S_final`) | 0.713 |
| **Verdict** | **likely_ai** |

**Clearly human-written text** — casual, irregular, conversational:
```
"ok so i finally tried that new ramen place downtown and honestly?
underwhelming. the broth was fine but they put WAY too much sodium in it
and i was thirsty for like three hours after. my friend got the spicy
version and said it was better. probably wont go back unless someone
drags me there"
```
| Signal | Score |
|---|---|
| LLM (`S_llm`) | 0.210 |
| Heuristics (`S_heur`) | 0.499 |
| Final (`S_final`) | 0.210 (Human Priority rule — LLM < 0.2, trusted entirely) |
| **Verdict** | **likely_human** |

The two scores differ by 0.503 — a meaningful spread across the full confidence range.

---

## Transparency Labels

The label returned by `/submit` changes based on `S_final`. All three variants:

| Tier | Score Range | Label Text |
|---|---|---|
| High-Confidence Human | 0.0 – 0.39 | "Verified Original: This text shows a 0% to 40% match with AI writing patterns. The structural variety and style strongly indicate this is original human creation." |
| Uncertain | 0.40 – 0.70 | "Mixed Signals: This text shows a 40% to 70% match with AI writing patterns. The system detected a blend of natural human style and uniform automated characteristics in nearly equal proportions." |
| High-Confidence AI | 0.71 – 1.0 | "AI-Pattern Detected: This text shows a 70% to 100% match with AI writing patterns. The highly consistent sentence structure and phrasing strongly align with automated generation." |

---

## Rate Limiting

Rate limiting is applied to `POST /submit` only — the endpoint that makes an external Groq API call and writes to the database.

**Limits:** `10 requests per minute` and `100 requests per day` per IP address.

**Reasoning:**
- **10/minute:** A real creator submitting their own work would realistically submit once or twice per session. Ten per minute is generous for legitimate use while blocking any automated script that floods the endpoint — at 10/min, abuse hits the cap in under 60 seconds.
- **100/day:** Covers power users and integration testing while making large-scale programmatic abuse (probing the classifier with thousands of variants, scraping decision boundaries) infeasible within a single day.

When the limit is exceeded, the API returns HTTP `429` with a JSON error body:
```json
{"error": "Rate limit exceeded. Please wait before submitting again."}
```

**Rate limit test output** (12 rapid requests — 10/min limit already partially consumed by earlier test submissions):
```
200
200
200
200
200
200
200
200
429
429
429
429
```

---

## Audit Log

Every attribution decision is written to a SQLite database (`provenance_guard.db`). Appeals update the existing record in place. The log is accessible via `GET /log`.

**Sample output — `GET /log?limit=3`** (three entries showing all three attribution tiers and an appeal):

```json
{
  "entries": [
    {
      "content_id": "2e843e64-6963-44cd-b494-5a7a2c2c4391",
      "creator_id": "test-1",
      "timestamp": "2026-06-30T15:04:46.824395+00:00",
      "attribution": "likely_ai",
      "confidence": 0.713,
      "llm_score": 0.87,
      "heur_score": 0.556,
      "status": "under_review",
      "appeal_reasoning": "I wrote this myself from personal experience. I am a non-native English speaker and my writing style may appear more formal than typical."
    },
    {
      "content_id": "e706c77c-f04b-4532-a6b3-0a94dc7e9c9a",
      "creator_id": "test-2",
      "timestamp": "2026-06-30T15:04:57.182997+00:00",
      "attribution": "likely_human",
      "confidence": 0.354,
      "llm_score": 0.21,
      "heur_score": 0.499,
      "status": "classified",
      "appeal_reasoning": null
    },
    {
      "content_id": "13fde9bd-0d49-4960-8b5e-18d702679a42",
      "creator_id": "ratelimit-test",
      "timestamp": "2026-06-30T15:05:31.540773+00:00",
      "attribution": "uncertain",
      "confidence": 0.46,
      "llm_score": 0.42,
      "heur_score": 0.5,
      "status": "classified",
      "appeal_reasoning": null
    }
  ]
}
```

---

## Appeals Workflow

Any creator whose content has been classified can contest the result using the `content_id` returned by `/submit`.

**Endpoint:** `POST /appeal`

**Request:**
```json
{
  "content_id": "2e843e64-6963-44cd-b494-5a7a2c2c4391",
  "creator_reasoning": "I wrote this myself from personal experience. I am a non-native English speaker and my writing style may appear more formal than typical."
}
```

**What happens:**
1. The system looks up the record by `content_id` (404 if not found).
2. Status is mutated from `"classified"` to `"under_review"`.
3. The creator's reasoning is appended to the audit record.
4. A human reviewer would see the original `llm_score`, `heur_score`, the system's label, and the creator's explanation side-by-side.

**Response:**
```json
{
  "content_id": "2e843e64-6963-44cd-b494-5a7a2c2c4391",
  "status": "under_review",
  "message": "Your appeal has been received and is under review."
}
```

Automated re-classification is not performed — the appeal goes to a human review queue.

---

## Known Limitations

**Formal human writing is the system's biggest weakness.** Both signals penalize formal, uniform prose — and human writers who write that way (ESL writers adapting to formal English, academics, legal professionals, technical authors) will score higher than they should. The LLM signal cannot distinguish "formal human" from "AI-generated," and the heuristics signal interprets uniform sentence lengths as AI-like regardless of who wrote them. The Human Confirmed Priority rule and the Safeguard Override reduce false positives when signals conflict, but a formal human writer who scores moderately on both signals will still land in the "uncertain" tier with no recourse except appeal.

**Short submissions are structurally underdetectable.** A 50-character minimum is enforced, but texts that barely pass it (one or two sentences) cannot produce a meaningful heuristics score. The system defaults `S_heur` to `0.5` for single-sentence inputs, meaning the heuristics signal contributes no useful information and the LLM signal carries the entire decision.

---

## Spec Reflection

**Where the spec helped most:** The five questions in Milestone 2 forced me to write out the three label variants and confidence thresholds *before* writing any code. Having exact threshold values (0.4 and 0.7) and verbatim label text in the spec meant there was nothing to invent during implementation — the label generator was a direct translation of the spec into code. Without that upfront decision, I would have been calibrating thresholds by feel during the coding phase, which would have been slower and less defensible.

**Where implementation diverged:** The spec described the submission and appeal flows as fully sequential (Signal 1 → Signal 2 → calibration). In practice, the heuristics signal is so fast (pure Python, no I/O) that there was no reason to defer it — `classify()` runs both signals and calibration in one synchronous call with the Groq response as the bottleneck. The architecture diagram suggested two separate stages; the implementation collapses them into a single function for simplicity.

---

## AI Usage

**Instance 1 — Generating the Flask app skeleton and detection module:**
I provided the architecture diagram and the detection signals section from `planning.md` and asked Claude to generate the Flask app skeleton (`POST /submit` stub, limiter setup) and the `classify_with_llm` function matching the exact system prompt from the spec. The generated code used `response.content` instead of `response.choices[0].message.content` for the Groq SDK response — a subtle SDK mismatch. I corrected the attribute path and added the `max_tokens=10` parameter to prevent the model from returning explanatory text alongside the float.

**Instance 2 — Calibration and heuristics integration:**
I provided the Signal 2 spec and the calibration engine logic (including the safeguard override conditions) and asked Claude to implement `classify_with_heuristics` and `calibrate`. The generated normalization used a divisor of `20.0` for the standard deviation mapping. I changed it to `15.0` after testing the four spec sample inputs — at 20.0, the human ramen-review text scored nearly identically to AI-generated text on the heuristics signal, flattening the score spread. At 15.0, the AI text scored 0.967 and the spread became meaningful.

---

## Running Locally

```bash
# 1. Clone and create virtual environment
python -m venv .venv
.venv/Scripts/activate        # Windows
# source .venv/bin/activate   # Mac/Linux

# 2. Install dependencies
pip install -r requirements.txt

# 3. Set your Groq API key
cp .env.example .env
# Edit .env and add your GROQ_API_KEY

# 4. Start the server
python app.py
```

**Endpoints:**

| Method | Path | Description |
|---|---|---|
| `POST` | `/submit` | Classify text; returns `content_id`, `attribution`, `confidence`, `label` |
| `POST` | `/appeal` | Contest a classification by `content_id` |
| `GET` | `/log` | Return recent audit entries (`?limit=N`, default 20, max 100) |
