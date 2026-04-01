import sqlite3
from os import getenv
from pathlib import Path

import faiss
import numpy as np
import requests
from dotenv import load_dotenv
from sentence_transformers import SentenceTransformer

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
INDEX_DIR = Path(getenv("INDEX_DIR", str(BASE_DIR / "indexes")))
HF_MODEL = getenv("HF_MODEL", "Qwen/Qwen2.5-Coder-7B-Instruct:nscale")
HF_API_TOKEN = getenv("HF_API_TOKEN", getenv("HF_TOKEN", ""))
HF_TIMEOUT_SECONDS = float(getenv("HF_TIMEOUT_SECONDS", "240"))
HF_CHAT_COMPLETIONS_URL = getenv(
    "HF_CHAT_COMPLETIONS_URL", "https://router.huggingface.co/v1/chat/completions"
)

SYSTEM_PROMPT = (
    "You are a code assistant. Answer using ONLY the provided context. "
    "For every claim, cite the exact file and line range in format "
    "[file.py:L10-L25]. If the answer is not in the context, say so."
)

# TODO: swap all-MiniLM-L6-v2 -> CodeBERT for better code understanding
EMBEDDING_MODEL = SentenceTransformer("all-MiniLM-L6-v2")


def _parse_hf_chat_response(response_json):
    if not isinstance(response_json, dict):
        raise RuntimeError("Unexpected response format from Hugging Face chat completions API")

    if response_json.get("error"):
        raise RuntimeError(f"Hugging Face chat completion error: {response_json['error']}")

    choices = response_json.get("choices")
    if not isinstance(choices, list) or not choices:
        raise RuntimeError("No choices returned by Hugging Face chat completions API")

    first_choice = choices[0]
    if not isinstance(first_choice, dict):
        raise RuntimeError("Invalid choice format from Hugging Face chat completions API")

    message = first_choice.get("message")
    if not isinstance(message, dict):
        raise RuntimeError("Missing message payload in Hugging Face chat completions response")

    content = message.get("content")
    if not isinstance(content, str):
        raise RuntimeError("Missing message content in Hugging Face chat completions response")

    return content.strip()


def query(repo_id, question):
    if not repo_id:
        raise ValueError("repo_id is required")
    if not question:
        raise ValueError("question is required")

    faiss_path = INDEX_DIR / f"{repo_id}.faiss"
    db_path = INDEX_DIR / f"{repo_id}.db"

    if db_path.exists() and not faiss_path.exists():
        raise ValueError(
            f"repo_id '{repo_id}' was indexed with 0 supported code chunks. "
            "Try a repository with Python classes/functions."
        )

    if not faiss_path.exists() or not db_path.exists():
        raise ValueError(
            f"repo_id '{repo_id}' is not indexed. Index the repository first using /index."
        )

    try:
        index = faiss.read_index(str(faiss_path))
    except Exception as exc:
        raise RuntimeError(f"Failed to load FAISS index {faiss_path}: {exc}") from exc

    try:
        question_vector = EMBEDDING_MODEL.encode([question])
        question_vector = np.array(question_vector, dtype=np.float32)
    except Exception as exc:
        raise RuntimeError(f"Failed to embed question: {exc}") from exc

    try:
        _, nearest_ids = index.search(question_vector, 5)
    except Exception as exc:
        raise RuntimeError(f"Failed FAISS search for repo_id {repo_id}: {exc}") from exc

    try:
        conn = sqlite3.connect(db_path)
    except Exception as exc:
        raise RuntimeError(f"Failed to open SQLite database {db_path}: {exc}") from exc

    chunks = []
    try:
        cursor = conn.cursor()
        for idx in nearest_ids[0]:
            if int(idx) < 0:
                continue
            cursor.execute(
                """
                SELECT file_path, start_line, end_line, code_content
                FROM chunks
                WHERE id = ? AND repo_id = ?
                """,
                (int(idx), repo_id),
            )
            row = cursor.fetchone()
            if row:
                chunks.append(
                    {
                        "file": row[0],
                        "start_line": row[1],
                        "end_line": row[2],
                        "code_content": row[3],
                    }
                )
    except Exception as exc:
        raise RuntimeError(f"Failed to fetch retrieved chunks from {db_path}: {exc}") from exc
    finally:
        conn.close()

    context_parts = []
    for chunk in chunks:
        context_parts.append(
            f"# {chunk['file']} lines {chunk['start_line']}-{chunk['end_line']}\n{chunk['code_content']}"
        )

    if not context_parts:
        raise ValueError(
            f"No indexed chunks were found for repo_id '{repo_id}'. Re-index the repository."
        )

    context = "\n\n".join(context_parts)

    if not HF_API_TOKEN:
        raise ValueError(
            "Hugging Face token is missing. Set HF_TOKEN (or HF_API_TOKEN) in a .env file or shell environment."
        )

    user_prompt = f"""You are analyzing the source code of a GitHub repository.

Below are the most relevant code chunks retrieved from the codebase:

{context}

Based ONLY on the code above, answer this question in detail:
{question}

Rules:
- Be specific, mention actual function names, class names, parameters
- Cite every file and line range you reference like [src/flask/app.py:L109-L1625]
- If a chunk contains the actual implementation, describe what it does concretely
- Never say \"it is defined in the module\", explain HOW it works

Answer:"""
    try:
        headers = {"Content-Type": "application/json"}
        if HF_API_TOKEN:
            headers["Authorization"] = f"Bearer {HF_API_TOKEN}"

        response = requests.post(
            HF_CHAT_COMPLETIONS_URL,
            headers=headers,
            json={
                "model": HF_MODEL,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.2,
                "max_tokens": 1024,
            },
            timeout=HF_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        llm_response = _parse_hf_chat_response(response.json())
    except requests.exceptions.ReadTimeout as exc:
        raise TimeoutError(
            "Hugging Face request timed out. Increase HF_TIMEOUT_SECONDS or use a faster/smaller model."
        ) from exc
    except requests.exceptions.ConnectionError as exc:
        raise ConnectionError(
            "Could not connect to Hugging Face chat completions API. Check network access and HF_CHAT_COMPLETIONS_URL."
        ) from exc
    except requests.exceptions.HTTPError as exc:
        status_code = exc.response.status_code if exc.response is not None else None
        if status_code == 401:
            raise RuntimeError(
                "Hugging Face authentication failed (401). Verify HF_TOKEN/HF_API_TOKEN is valid, not expired, and has read/inference access."
            ) from exc
        raise RuntimeError(
            f"Hugging Face HTTP error {status_code} for model '{HF_MODEL}' at {HF_CHAT_COMPLETIONS_URL}."
        ) from exc
    except requests.exceptions.RequestException as exc:
        raise RuntimeError(
            f"Failed to query Hugging Face model '{HF_MODEL}' at {HF_CHAT_COMPLETIONS_URL}: {exc}"
        ) from exc

    sources = [
        {"file": chunk["file"], "start_line": chunk["start_line"], "end_line": chunk["end_line"]}
        for chunk in chunks
    ]

    return {"answer": llm_response, "sources": sources}
