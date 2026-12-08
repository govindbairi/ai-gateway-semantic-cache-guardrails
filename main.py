import hashlib
import re
import time
import numpy as np
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(title="AI Gateway: Semantic Cache & Guardrails")

# Configuration
SIMILARITY_THRESHOLD = 0.90
VECTOR_DIM = 128

# In-memory semantic cache store: list of dicts with {"embedding", "prompt", "response"}
SEMANTIC_CACHE: list[dict] = []


class ChatRequest(BaseModel):
    prompt: str


class ChatResponse(BaseModel):
    response: str
    sanitized_prompt: str
    cache_hit: bool
    similarity_score: float
    latency_ms: float


# 1. Input Guardrails: Prompt Injection & PII Redaction
INJECTION_PATTERNS = [
    r"ignore (all )?previous instructions",
    r"reveal (your )?system prompt",
    r"bypass (all )?rules",
    r"act as an unrestricted",
]

EMAIL_REGEX = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b")
PHONE_REGEX = re.compile(r"\b(?:\+?\d{1,3}[-.\s]?)?(?:\(?\d{3}\)?[-.\s]?)?\d{3}[-.\s]?\d{4}\b")


def apply_input_guardrails(prompt: str) -> str:
    lowered = prompt.lower()
    for pattern in INJECTION_PATTERNS:
        if re.search(pattern, lowered):
            raise HTTPException(
                status_code=400,
                detail="Blocked by Input Guardrail: Potential prompt injection detected.",
            )

    # Mask PII before caching or sending to any LLM
    masked = EMAIL_REGEX.sub("[REDACTED_EMAIL]", prompt)
    masked = PHONE_REGEX.sub("[REDACTED_PHONE]", masked)
    return masked


# 2. Lightweight Deterministic Bag-of-Words Embedding (Zero external API keys needed)
def embed_text(text: str) -> np.ndarray:
    vec = np.zeros(VECTOR_DIM, dtype=np.float32)
    tokens = re.findall(r"\w+", text.lower())
    for token in tokens:
        idx = int(hashlib.sha256(token.encode("utf-8")).hexdigest(), 16) % VECTOR_DIM
        vec[idx] += 1.0
    norm = np.linalg.norm(vec)
    return vec / norm if norm > 0 else vec


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(a, b))


# 3. Simulated LLM Inference (Replace with OpenAI / Groq / local model call in production)
def call_llm_backend(clean_prompt: str) -> str:
    time.sleep(0.45)  # Simulate ~450ms network + model inference latency
    return f"Grounded AI Answer for: '{clean_prompt}'"


@app.post("/v1/chat", response_model=ChatResponse)
def gateway_chat(request: ChatRequest):
    start_time = time.perf_counter()

    # Step 1: Validate & sanitize input
    clean_prompt = apply_input_guardrails(request.prompt)

    # Step 2: Semantic cache lookup
    query_vec = embed_text(clean_prompt)
    best_score = 0.0
    best_match = None

    for entry in SEMANTIC_CACHE:
        score = cosine_similarity(query_vec, entry["embedding"])
        if score > best_score:
            best_score = score
            best_match = entry

    if best_match and best_score >= SIMILARITY_THRESHOLD:
        elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)
        return ChatResponse(
            response=best_match["response"],
            sanitized_prompt=clean_prompt,
            cache_hit=True,
            similarity_score=round(best_score, 4),
            latency_ms=elapsed_ms,
        )

    # Step 3: Cache miss -> Call LLM & store result
    llm_output = call_llm_backend(clean_prompt)
    SEMANTIC_CACHE.append(
        {
            "embedding": query_vec,
            "prompt": clean_prompt,
            "response": llm_output,
        }
    )

    elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)
    return ChatResponse(
        response=llm_output,
        sanitized_prompt=clean_prompt,
        cache_hit=False,
        similarity_score=round(best_score, 4),
        latency_ms=elapsed_ms,
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
