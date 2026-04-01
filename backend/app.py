from flask import Flask, jsonify, request
from dotenv import load_dotenv

import indexer
import retriever

load_dotenv()

app = Flask(__name__)


@app.after_request
def add_cors_headers(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type,Authorization"
    response.headers["Access-Control-Allow-Methods"] = "GET,POST,OPTIONS"
    return response


@app.route("/health", methods=["GET"])
def health_endpoint():
    return jsonify({"status": "ok"})


@app.route("/index", methods=["POST", "OPTIONS"])
def index_endpoint():
    if request.method == "OPTIONS":
        return ("", 204)

    data = request.get_json(silent=True) or {}
    repo_url = data.get("repo_url")

    if not repo_url:
        return jsonify({"error": "repo_url is required"}), 400

    try:
        result = indexer.index_repo(repo_url)
        return jsonify(
            {
                "status": "ok",
                "repo_id": result["repo_id"],
                "chunks_indexed": result["count"],
            }
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/query", methods=["POST", "OPTIONS"])
def query_endpoint():
    if request.method == "OPTIONS":
        return ("", 204)

    data = request.get_json(silent=True) or {}
    repo_id = data.get("repo_id")
    question = data.get("question")

    if not repo_id or not question:
        return jsonify({"error": "repo_id and question are required"}), 400

    try:
        result = retriever.query(repo_id, question)
        return jsonify({"answer": result["answer"], "sources": result["sources"]})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except TimeoutError as exc:
        return jsonify({"error": str(exc)}), 504
    except ConnectionError as exc:
        return jsonify({"error": str(exc)}), 502
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
