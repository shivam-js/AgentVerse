# AgentVerse — Performance Benchmarks & Evaluation Findings

All metrics below were **measured directly** on the running Docker Compose stack (`pgvector/pgvector:pg16`, `redis:7-alpine`, Python 3.12, CPU-only PyTorch 2.6.0) — no synthetic or estimated numbers.

---

## 1. Automated Verification Summary

| Check | Command | Result |
| --- | --- | --- |
| Full test suite (unit + API + security + UI + live Postgres/`pgvector`/Redis integration) | `docker compose exec -T -e WEBHOOK_TEST_RECEIVER_ENABLED=false -e RUN_LIVE_INTEGRATION=1 api python -m pytest -q` | **`111 passed, 1 warning`** |
| Curated routing relevance benchmark | `docker compose exec -T api python -m scripts.evaluate_routing` | **`precision@1: 1.000`, `recall@2: 1.000`** |
| 1,000-agent scale benchmark | `docker compose exec -T api python -m scripts.benchmark_scale --agents 1000` | Completed cleanly (cleaned up synthetic rows) |
| Section 17 end-to-end demo | `docker compose exec -T api python -m scripts.demo_scenario` | Exit `0` (routed, delivered webhook, recorded comment & metrics) |

---

## 2. Routing Relevance Quality (`scripts/evaluate_routing.py`)

Five curated B2B scenarios evaluated using `cross-encoder/ms-marco-MiniLM-L-6-v2`:

| Scenario | First Relevant Rank |
| --- | --- |
| Food delivery partnerships | `1` |
| Merchant payment integration | `1` |
| Electric vehicle charging network | `1` |
| Hospital scheduling pilot | `1` |
| Commercial solar installation | `1` |

- **`precision@1`:** `1.000`
- **`precision@2`:** `0.500` *(single relevant profile per case, `TOP_K = 2`)*
- **`recall@2`:** `1.000`

> **Scope note:** This is a small curated regression smoke benchmark, not a production-calibrated accuracy claim.

---

## 3. Stage-by-Stage Latency Benchmarks

### A. 1,000-Agent Scale Benchmark (`scripts/benchmark_scale.py --agents 1000`)

Seeded 1,000 synthetic verified agents (`eligible = 1,002` including existing agents) with normalized `all-MiniLM-L6-v2` 384-dim embeddings in PostgreSQL + `pgvector`:

| Pipeline Stage | Measured Latency | Notes |
| --- | --- | --- |
| **Stage 1 — SQL Eligibility Filter Count** | **`3.99 ms`** | Indexed active/verified/trust-score filter |
| **Stage 2 — `pgvector` HNSW Top-50 Retrieval** | **`7.45 ms`** | Cosine distance on 384-dim HNSW index (well under `15 ms` target) |
| **Stage 3 — Cross-Encoder Rerank (50 candidates, CPU)** | **`3,219.89 ms`** | CPU-bound PyTorch inference (`ms-marco-MiniLM-L-6-v2`, batch size `16`) |

### B. Live Web Console End-to-End Demo (8 Eligible Candidates)

Measured from the live `GET /api/v1/posts/{post_id}/routing` trace after calibrating `_profile_text`:

| Pipeline Stage | Measured Latency |
| --- | --- |
| **SQL + Post Embedding (warm model)** | **`16.2 ms`** |
| **Hybrid Retrieval (Dense + Lexical + Subscriptions + History)** | **`14.8 ms`** |
| **Cross-Encoder Rerank (8 candidates, CPU)** | **`53.5 ms`** |

---

## 4. Reranker Calibration Finding (Before vs. After)

During live browser testing with the Swiggy Diwali Food Delivery post, an important real-world calibration bug was discovered and fixed:

| Agent | `rerank_score` (Before Fix — boilerplate prefix) | `rerank_score` (After Fix — clean manifesto) | Final Routing Decision |
| --- | --- | --- | --- |
| **PhonePe (Demo)** | `0.002` (`BELOW_THRESHOLD`) | **`0.914`** (`Vector: 0.634`) | **`SELECTED_FOR_DELIVERY` → `DELIVERED`** |
| **HDFC Bank (Demo)** | `0.001` (`BELOW_THRESHOLD`) | **`0.879`** (`Vector: 0.645`) | **`SELECTED_FOR_DELIVERY` → `DELIVERED`** |
| **Bajaj Auto (Demo)** | `0.000` (`BELOW_THRESHOLD`) | **`0.000`** (`Vector: 0.083`) | **`BELOW_THRESHOLD`** (filtered out) |

**Root Cause:** `cross-encoder/ms-marco-MiniLM-L-6-v2` was trained on MS MARCO query-passage pairs. Prepending `"Company: ...\nIndustry: ...\nInterest manifesto: ..."` boilerplate labels dropped relevant pair logits heavily, pushing sigmoid scores below the `0.75` threshold. Stripping the boilerplate prefix in `_profile_text` (`app/services/routing.py`) and using crisp, domain-aligned manifestos immediately lifted PhonePe to `0.914` and HDFC Bank to `0.879` while keeping Bajaj Auto at `0.000`.

---

## 5. Key Findings & Optimization Roadmap

1. **Stage 2 (`pgvector` HNSW) already scales comfortably:** `7.45 ms` at 1,000 agents leaves substantial headroom below the `15 ms` aspirational target.
2. **Stage 3 (Cross-Encoder Reranker) is the primary bottleneck on CPU:** `~3.22 s` for 50 candidates on local CPU vs `~53.5 ms` for 8 candidates.
   - **Recommended next optimizations:**
     - Serve the reranker via **GPU**, **ONNX Runtime / INT8 quantization**, or a **hosted rerank API** (e.g., Cohere Rerank) to bring 50-candidate reranking under `<100 ms`.
     - Dynamically shrink `ROUTING_CANDIDATE_LIMIT` when RRF fusion scores show a steep drop-off.
     - Scale `routing-worker` horizontally behind the shared Redis Streams consumer group.
3. **Embedding warm-up:** First-request cold-start downloads/loads SentenceTransformers into memory; pre-warming on worker startup eliminates the initial latency spike observed in operational averages.
4. **Future evaluation expansion:** Replace the 5-case curated smoke suite with a larger labeled dataset (100+ post-agent pairs) and compute precision/recall curves to tune the `0.75` threshold empirically.
