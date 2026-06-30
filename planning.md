# Planning Document: Provenance Guard Backend

This document outlines the system architecture, core classification mechanics, error handling strategies, and implementation milestones for **Provenance Guard**—a multi-signal AI content classification backend.

---

## Architecture

### System Architecture Diagram
```text
==========================================================================================
                         PROVENANCE GUARD SYSTEM ARCHITECTURE
==========================================================================================

[ Flow 1: CONTENT SUBMISSION PIPELINE ]

  POST /submit
 (Text, Creator)
       │
       ▼
 ┌───────────┐       No (< 50 chars)   ┌───────────────────────────┐
 │ Length    ├────────────────────────►│  400 Bad Request Error    │
 │ Guard     │                         └───────────────────────────┘
 └─────┬─────┘
       │ Yes (>= 50 chars)
       ▼
 ┌─────────────────────────────────────────────────────────────────┐
 │                  MULTI-SIGNAL DETECTION PIPELINE                │
 │                                                                 │
 │   ┌────────────────────────┐       ┌────────────────────────┐   │
 │   │    SIGNAL 1: GROQ      │       │  SIGNAL 2: HEURISTICS  │   │
 │   │   Llama 3.3 Engine     │       │ Sentence Length Var.   │   │
 │   │ (Semantic Coherence)   │       │  (Structural Rhythm)   │   │
 │   └───────────┬────────────┘       └───────────┬────────────┘   │
 │               │ S_llm (0.0-1.0)                │ S_heur (0.0-1.0) │
 └───────────────┼────────────────────────────────┼────────────────┘
                 │                                │
                 └───────────────┬────────────────┘
                                 ▼
                     ┌───────────────────────┐
                     │   CALIBRATION ENGINE  │
                     │  & SAFEGUARD OVERRIDE │ ◄─── Applied if S_llm > 0.7 
                     └───────────┬───────────┘      and S_heur < 0.3
                                 │
                                 ▼ S_final (0.0 - 1.0)
                     ┌───────────────────────┐
                     │ LABEL RESOLUTION UNIT │
                     │  (Maps to UX Text)    │
                     └───────────┬───────────┘
                                 │
                                 ▼
                     ┌───────────────────────┐
                     │   STRUCTURED LOGGING  │ ──► Writes to: audit_log.db
                     │ (SQLite Database/JSON)│     (Status: "classified")
                     └───────────┬───────────┘
                                 │
                                 ▼
                       200 OK JSON Response
                 (content_id, label, score, status)


──────────────────────────────────────────────────────────────────────────────────────────


[ Flow 2: CREATOR APPEALS LIFE-CYCLE ]

  POST /appeal
(content_id, reason)
       │
       ▼
 ┌───────────┐       No (Not found)    ┌───────────────────────────┐
 │ Database  ├────────────────────────►│  404 Content Not Found    │
 │ Lookup    │                         └───────────────────────────┘
 └─────┬─────┘
       │ Yes (Valid content_id)
       ▼
 ┌───────────────────────────┐
 │   STATE MUTATION ENGINE   │
 │                           │
 │ * Mutates Status flag     │
 │   from "classified" to    │
 │   "under_review"          │
 │ * Appends creator_reason  │
 └─────────────┬─────────────┘
               │
               ▼
 ┌───────────────────────────┐
 │    SQLITE AUDIT APPEND    │ ──► Persists update into audit_log.db
 └─────────────┬─────────────┘
               │
               ▼
       200 OK Confirmation
        (status: "under_review")

# Provenance Guard Specification & Implementation Blueprint

## Architectural Narrative

### Submission Path
Content arrives via `POST /submit` and is evaluated by a 50-character minimum length restriction. Once verified, the text branches concurrently or sequentially into a multi-signal pipeline: a holistic semantic evaluation via the Groq API (`llama-3.3-70b-versatile`) producing score $S_{llm}$, and a structural pace evaluation via Python Sentence Length Variance heuristics producing score $S_{heur}$. These are combined by a calibration engine that applies a creator-first safeguard override to minimize false positives. The final score ($S_{final}$) maps to a descriptive transparency label, writes a structured record to the database log, and outputs the response.

### Appeal Path
When a creator contests a classification via `POST /appeal`, the engine searches records by its unique `content_id`. If valid, the engine updates the record state from `"classified"` to `"under_review"`, appends the creator's written reasoning, logs the submission's exact chronological execution timestamp (`created_at`), and responds with a success confirmation.

---

## 🔬 Detection Signals & Calibration Pipeline

### Signal 1: Groq LLM Holistic Classification ($S_{llm}$)
* **What it Measures:** Structural predictability, robotic transitions, macro-level prose habits, and semantic choice coherence.
* **Why it Differs:** AI text outputs typically rely on token probability tracks, creating clean, predictable, and occasionally repetitive transitions ("Furthermore," "In conclusion," "It is important to note").
* **Blind Spot:** The LLM cannot reliably distinguish between AI-generated text and human writing that naturally mimics formal or academic register — ESL writers, legal prose, and technical documentation can all score falsely high. It also cannot explain *why* it assigned a score, making it a black-box signal that cannot be audited at the sentence level.
* **System Prompt:**
  > "You are an AI content detection engine. Analyze the provided text and evaluate the probability that it was generated by an artificial intelligence model.
  >
  > Respond with exactly one numeric float value between 0.0 and 1.0, where:
  > * 0.0 means absolute certainty the text is human-written.
  > * 1.0 means absolute certainty the text is AI-generated.
  >
  > DO NOT include any introductory text, explanations, markdown formatting, or trailing characters. Your entire response must be a single float value."

### Signal 2: Stylometric Sentence Length Heuristics ($S_{heur}$)
* **What it Measures:** Structural rhythm and variety by calculating the standard deviation of word counts across sentences.
* **Why it Differs:** Large Language Models optimize for balanced text density, flattening sentences to highly uniform lengths. Human creative writers organically shift pacing, contrasting quick punchy clauses with lengthy descriptive sentences.
* **Blind Spot:** This signal is purely structural — it cannot detect semantically robotic text that happens to vary sentence length. A human who lightly edits AI output (adding a short interjection or breaking a long sentence) can defeat it entirely. It is also blind to vocabulary and word choice, so it cannot catch AI writing that uses unusual or deliberate pacing.
* **The Normalization Logic:**
  1. Split text using delimiters (`.`, `!`, `?`).
  2. Count words in each sentence block.
  3. Compute the standard deviation. High variance values map to `0.0` (human-like variability), while low variance values map to `1.0` (robotic uniformity).

### Combined Calibration Engine & Safeguard Override
Because a false positive (accusing a human writer of using AI) degrades platform trust, our scoring prioritizes creator defense:

* **The Normalization Blend:** In normal states, the system sets a standard average of the signals: 
  $$S_{final} = \frac{S_{llm} + S_{heur}}{2}$$
* **The Core Human-Trust Safeguard Override:** If the LLM claims a text is high-confidence AI ($S_{llm} > 0.7$) but structural metrics demonstrate rich human-like variance ($S_{heur} < 0.3$), the calibration engine triggers an override. The conflict forces the final evaluation score directly into the **Uncertain** category ($0.55$), stripping away the high-confidence AI flag.
* **Human Confirmed Priority:** If the LLM is confident the text is human-written ($S_{llm} < 0.2$), we trust this verdict entirely and do not let statistical uniformity artificially raise the final score.

---

## 🎚️ Uncertainty Representation & Thresholds

Raw calibrated scores ($S_{final}$) convert to end-user percentages and clear classification brackets using the following exact bounds:

| Score Range | Classification Bracket |
| :--- | :--- |
| $0.0 \le S_{final} < 0.4$ | High-Confidence Human |
| $0.4 \le S_{final} \le 0.7$ | Uncertain (Mixed Signals) |
| $0.7 < S_{final} \le 1.0$ | High-Confidence AI |

---

## 🏷️ Transparency Label Design

The backend passes verbatim textual descriptions down to front-end integration blocks depending on the computed category:

* **High-Confidence Human Label:**
  > "Verified Original: This text shows a 0% to 40% match with AI writing patterns. The structural variety and style strongly indicate this is original human creation."
* **Uncertain Label:**
  > "Mixed Signals: This text shows a 40% to 70% match with AI writing patterns. The system detected a blend of natural human style and uniform automated characteristics in nearly equal proportions."
* **High-Confidence AI Label:**
  > "AI-Pattern Detected: This text shows a 70% to 100% match with AI writing patterns. The highly consistent sentence structure and phrasing strongly align with automated generation."

---

## 📑 Appeals Workflow & State Management

* **Who Can File:** Any creator whose content gets analyzed by the pipeline can contest the classification using the returned unique identifier.
* **Inputs Required:** Payload requests require a valid `content_id` and a `creator_reasoning` string text detailing the context of their composition.
* **Database Updates & Logs:** Upon execution, the tracking engine flags the corresponding database record, mutates the status column from `"classified"` to `"under_review"`, appends the creator's note, and tags a `created_at` timestamp.
* **Reviewer Interface:** When a human moderator logs into the review pipeline, they read an unresolved queue showing the text, the original signal conflict values ($S_{llm}$ vs $S_{heur}$), the assigned system classification label, and the creator's explanation text block.

---

## ⚠️ Anticipated Edge Cases & Structural Fallbacks

* **Short Submissions / One-Sentence Layouts:** If text meets the 50-character limit but contains only one sentence, computing sentence-to-sentence standard deviation is mathematically impossible. 
  * *Fallback Strategy:* The heuristics signal bypasses computation and defaults to a neutral `0.5` value, leaving primary evaluation to the Groq LLM engine.
* **Highly Uniform Human Prose (Technical Instruction):** Technical manuals, procedural documentation, or academic abstracts naturally lean heavily on clear, uniform sentences and repetitive structural styles. This pattern would normally trick the heuristics pipeline into identifying it as AI text. 
  * *Mitigation:* The calibration logic checks the LLM; if the LLM marks it as human ($S_{llm} < 0.2$), it overrides the uniform heuristics flag to protect the text from an AI classification.

---

## 🌐 API Surface

| Endpoint | Method | Request Fields | Response Fields |
| :--- | :--- | :--- | :--- |
| `/submit` | POST | `text` (string), `creator_id` (string) | `content_id`, `attribution`, `confidence`, `label`, `status` |
| `/appeal` | POST | `content_id` (string), `creator_reasoning` (string) | `content_id`, `status`, `message` |
| `/log` | GET | — (query param `limit` optional, default 20) | `{"entries": [...]}` array of structured audit records |

The `/log` endpoint is read-only and returns the most recent audit entries sorted by `created_at` descending. Each entry exposes: `content_id`, `creator_id`, `timestamp`, `attribution`, `confidence`, `llm_score`, `heur_score`, `status`, and `appeal_reasoning` (null if no appeal filed). In production this endpoint would require authentication; here it exists for documentation and grading visibility.

---

## ⏱️ Rate Limiting Plan

Rate limiting is applied to `POST /submit` only (the computationally expensive, Groq-API-consuming endpoint).

**Chosen limits:** `10 per minute` and `100 per day` per IP address.

**Reasoning:**
* **10 per minute:** A real creator submitting their own work — a poem, a short story excerpt — would realistically submit once or twice per session. Ten per minute is generous enough to allow rapid testing while blocking any automated script that floods the endpoint. At 10/min, a full flood attempt hits the cap in 60 seconds and stops.
* **100 per day:** A single human user publishing on a creative platform would rarely submit more than a handful of pieces in a day. 100 allows power users and integration testing while making large-scale programmatic abuse (scraping the classifier for training data, or probing the decision boundary with thousands of variants) infeasible within the free Groq tier limits.
* **False-positive asymmetry note:** Rate limits are set at the IP level. A creator behind a shared NAT or VPN who hits the cap gets a 429 with a `Retry-After` header — the response body will include a message directing them to wait or contact support, not just a raw error code.

---

## 🤖 AI Tool Execution Plan

### Milestone 3: Server Skeleton & First Signal
* **Spec Inputs Provided:** Architecture diagram + Signal 1 definition.
* **Prompt Instructions:** `"Generate a modular Flask server utilizing flask-limiter config blocks. Set up an operational stub endpoint for POST /submit that enforces a 50-character length guard. Provide a separate core module file wrapping the Groq API SDK using llama-3.3-70b-versatile that parses string text to return a raw floating-point score based on the system prompt spec."`
* **Verification Logic:** Spin up the local server, run curl scripts with text under 50 characters to confirm error blocks, and print out raw LLM numbers to verify float parsing works without throwing formatting syntax errors.

### Milestone 4: Heuristics Integration & Calibration Logic
* **Spec Inputs Provided:** Signal 2 documentation + Combined Calibration Engine logic.
* **Prompt Instructions:** `"Write a pure Python utility function evaluating string inputs to split sentences and compute word count standard deviation. Map high standard deviations to 0.0 and zero standard deviation to 1.0, defaulting to 0.5 if fewer than two sentences are present. Integrate this with the existing Groq signal, writing conditional rules implementing the human-trust override boundaries."`
* **Verification Logic:** Submit the 4 course-provided test inputs to confirm that borderline texts drop securely into the intermediate category, and ensure the logs document individual signal tracks.

### Milestone 5: Production Features
* **Spec Inputs Provided:** Transparency labels + Appeals workflow architecture block.
* **Prompt Instructions:** `"Build a SQLite database helper script tracking schema fields (content_id, creator_id, text, llm_score, heur_score, final_score, status, creator_reasoning, created_at). Build the complete POST /appeal endpoint that looks up records by content_id, updates the state from 'classified' to 'under_review', logs the creator response text, and captures the timestamp."`
* **Verification Logic:** Trigger rapid requests to test the 429 rate-limiting responses, send a follow-up appeal payload using a valid content_id, and call GET /log to confirm everything is recorded correctly.

---

## 🌟 Stretch Features

Tracked here per spec requirement: planning.md must be updated before starting each stretch feature.

| Feature | Status | Notes |
| :--- | :--- | :--- |
| **Ensemble detection** (3+ signals with documented weighting) | Not started | Would add a third signal — e.g., type-token ratio (vocabulary diversity) — and replace the simple average with a weighted vote. Weights documented in this section before implementation. |
| **Provenance certificate** ("verified human" credential) | Not started | Would require an additional verification step (e.g., a creator attesting with a signed payload) and a `verified_human` flag surfaced in `/submit` responses and the audit log. |
| **Analytics dashboard** | Not started | A `GET /analytics` endpoint returning: total submissions, appeal rate (appeals / submissions), and average confidence score distribution across the three label tiers. |
| **Multi-modal support** | Not started | Would extend `/submit` to accept an optional `metadata` field (structured JSON describing an image — title, alt text, tags) and run the heuristics signal over the flattened metadata string while routing the LLM signal with a modified prompt. |