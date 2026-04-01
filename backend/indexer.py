import re
import shutil
import sqlite3
from os import getenv
from pathlib import Path

import faiss
import numpy as np
import tree_sitter_python
from dotenv import load_dotenv
from git import Repo
from sentence_transformers import SentenceTransformer
from tree_sitter import Language, Parser

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
INDEX_DIR = Path(getenv("INDEX_DIR", str(BASE_DIR / "indexes")))
REPO_DIR = Path(getenv("REPO_DIR", str(BASE_DIR / "repos")))

# TODO: swap all-MiniLM-L6-v2 -> CodeBERT for better code understanding
EMBEDDING_MODEL = SentenceTransformer("all-MiniLM-L6-v2")

try:
    PY_LANGUAGE = Language(tree_sitter_python.language())
except TypeError:
    PY_LANGUAGE = Language(tree_sitter_python.language(), "python")

PARSER = Parser()
PARSER.set_language(PY_LANGUAGE)


def _slugify_repo_url(repo_url):
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", repo_url.strip().lower()).strip("-")
    if not slug:
        raise ValueError("Invalid repo_url: cannot derive repo_id")
    return slug


def _extract_definitions(file_path, repo_root):
    try:
        source_bytes = file_path.read_bytes()
    except Exception as exc:
        raise RuntimeError(f"Failed to read source file {file_path}: {exc}") from exc

    try:
        tree = PARSER.parse(source_bytes)
    except Exception as exc:
        raise RuntimeError(f"Failed to parse file with tree-sitter {file_path}: {exc}") from exc

    results = []

    def walk(node):
        if node.type in {"function_definition", "class_definition"}:
            name_node = node.child_by_field_name("name")
            node_name = ""
            if name_node is not None:
                node_name = source_bytes[name_node.start_byte : name_node.end_byte].decode(
                    "utf-8", errors="replace"
                )

            code_content = source_bytes[node.start_byte : node.end_byte].decode(
                "utf-8", errors="replace"
            )
            chunk_size = node.end_point[0] - node.start_point[0]
            if chunk_size < 15:
                return
            results.append(
                {
                    "file_path": str(file_path.relative_to(repo_root)),
                    "start_line": node.start_point[0] + 1,
                    "end_line": node.end_point[0] + 1,
                    "node_type": node.type,
                    "node_name": node_name,
                    "code_content": code_content,
                }
            )

        for child in node.children:
            walk(child)

    walk(tree.root_node)
    return results


def _ensure_schema(db_path):
    try:
        conn = sqlite3.connect(db_path)
    except Exception as exc:
        raise RuntimeError(f"Failed to open SQLite database {db_path}: {exc}") from exc

    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS chunks(
                id INTEGER PRIMARY KEY,
                repo_id TEXT,
                file_path TEXT,
                start_line INT,
                end_line INT,
                node_type TEXT,
                node_name TEXT,
                code_content TEXT
            )
            """
        )
        conn.commit()
    except Exception as exc:
        raise RuntimeError(f"Failed to initialize SQLite schema in {db_path}: {exc}") from exc
    finally:
        conn.close()


def index_repo(repo_url):
    if not repo_url:
        raise ValueError("repo_url is required")

    repo_id = _slugify_repo_url(repo_url)

    try:
        INDEX_DIR.mkdir(parents=True, exist_ok=True)
        REPO_DIR.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        raise RuntimeError(f"Failed to create index/repo directories: {exc}") from exc

    repo_path = REPO_DIR / repo_id
    index_path = INDEX_DIR / f"{repo_id}.faiss"
    db_path = INDEX_DIR / f"{repo_id}.db"

    if repo_path.exists():
        try:
            shutil.rmtree(repo_path)
        except Exception as exc:
            raise RuntimeError(f"Failed to clear existing repo directory {repo_path}: {exc}") from exc

    try:
        Repo.clone_from(repo_url, repo_path, depth=1)
    except Exception as exc:
        raise RuntimeError(f"Failed to clone repository {repo_url}: {exc}") from exc

    chunks = []
    for py_file in repo_path.rglob("*.py"):
        parts = py_file.parts
        if any(p in ("tests", "test", "examples", "docs") for p in parts):
            continue
        chunks.extend(_extract_definitions(py_file, repo_path))

    if not chunks:
        _ensure_schema(db_path)
        try:
            conn = sqlite3.connect(db_path)
            cursor = conn.cursor()
            cursor.execute("DELETE FROM chunks")
            conn.commit()
        except Exception as exc:
            raise RuntimeError(f"Failed to clear stale chunk metadata in {db_path}: {exc}") from exc
        finally:
            conn.close()

        if index_path.exists():
            try:
                index_path.unlink()
            except Exception as exc:
                raise RuntimeError(f"Failed to remove stale FAISS index {index_path}: {exc}") from exc

        return {"repo_id": repo_id, "count": 0}

    try:
        embeddings = EMBEDDING_MODEL.encode([chunk["code_content"] for chunk in chunks])
        vectors = np.array(embeddings, dtype=np.float32)
        faiss_index = faiss.IndexFlatL2(vectors.shape[1])
        faiss_index.add(vectors)
    except Exception as exc:
        raise RuntimeError(f"Failed to generate embeddings/FAISS index for {repo_id}: {exc}") from exc

    try:
        faiss.write_index(faiss_index, str(index_path))
    except Exception as exc:
        raise RuntimeError(f"Failed to write FAISS index to {index_path}: {exc}") from exc

    _ensure_schema(db_path)

    try:
        conn = sqlite3.connect(db_path, timeout=30)
    except Exception as exc:
        raise RuntimeError(f"Failed to open SQLite database {db_path}: {exc}") from exc

    try:
        cursor = conn.cursor()
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute("DELETE FROM chunks")

        rows = []
        for idx, chunk in enumerate(chunks):
            rows.append(
                (
                    idx,
                    repo_id,
                    chunk["file_path"],
                    chunk["start_line"],
                    chunk["end_line"],
                    chunk["node_type"],
                    chunk["node_name"],
                    chunk["code_content"],
                )
            )

        cursor.executemany(
            """
            INSERT OR REPLACE INTO chunks(
                id, repo_id, file_path, start_line, end_line,
                node_type, node_name, code_content
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        conn.commit()
    except Exception as exc:
        raise RuntimeError(f"Failed to write chunk metadata to {db_path}: {exc}") from exc
    finally:
        conn.close()

    return {"repo_id": repo_id, "count": len(chunks)}
