"""Curated evidence, word chunks, and FAISS cosine retrieval with safe vector snapshots."""

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from urllib.parse import urlparse

from ..risk_engine import RULES


class KnowledgeError(ValueError):
    pass


@dataclass(frozen=True)
class Chunk:
    id: str
    document_id: str
    text: str


class KnowledgeBase:
    def __init__(self, path: Path):
        raw = Path(path).read_bytes()
        if len(raw) > 100000:
            raise KnowledgeError("Knowledge base is too large.")
        value = json.loads(raw)
        self.fingerprint = hashlib.sha256(raw).hexdigest()
        self.documents, self.claims = {}, {}
        self.chunks = []
        documents = value["documents"]
        if not isinstance(documents, list) or not 1 <= len(documents) <= 20:
            raise KnowledgeError("Invalid curated corpus.")
        for document in documents:
            url = urlparse(document["url"])
            if (url.scheme != "https" or url.hostname not in {"docs.aws.amazon.com", "developer.hashicorp.com"}
                    or url.username or url.password or url.port or url.query):
                raise KnowledgeError("Only curated official documentation URLs are supported.")
            if document["id"] in self.documents:
                raise KnowledgeError("Duplicate document identifier.")
            self.documents[document["id"]] = document
            for claim in document["claims"]:
                if (claim["id"] in self.claims or claim["kind"] not in {"explanations", "impacts", "remediations"}
                        or not claim["rules"] or not set(claim["rules"]) <= RULES.keys()
                        or not isinstance(claim["text"], str) or not 1 <= len(claim["text"]) <= 500):
                    raise KnowledgeError("Invalid curated evidence statement.")
                self.claims[claim["id"]] = {**claim, "document_id": document["id"]}
            text = " ".join(claim["text"] for claim in document["claims"])
            self.chunks.extend(chunk_document(document["id"], text))
        if len(self.chunks) > 50:
            raise KnowledgeError("Curated chunk limit exceeded.")
        self.chunk_by_id = {chunk.id: chunk for chunk in self.chunks}

    def allowed_claims(self, chunk_ids, rule_ids):
        allowed = {}
        for chunk_id in chunk_ids:
            chunk = self.chunk_by_id[chunk_id]
            for claim_id, claim in self.claims.items():
                if (claim["document_id"] == chunk.document_id and claim["text"] in chunk.text
                        and set(claim["rules"]) & set(rule_ids)):
                    allowed[claim_id] = {**claim, "chunk_id": chunk.id}
        return allowed


def chunk_document(document_id: str, text: str, words: int = 80, overlap: int = 16):
    if not 1 <= words <= 200 or not 0 <= overlap < words:
        raise KnowledgeError("Invalid chunk bounds.")
    tokens = text.split()
    chunks = []
    for start in range(0, len(tokens), words - overlap):
        content = " ".join(tokens[start:start + words])
        identity = hashlib.sha256(f"{document_id}:{start}:{content}".encode()).hexdigest()[:16]
        chunks.append(Chunk(identity, document_id, content))
        if start + words >= len(tokens):
            break
    return chunks


class VectorIndex:
    def __init__(self, knowledge, vectors, model: str, dimensions: int):
        import faiss
        import numpy as np
        matrix = np.asarray(vectors, dtype="float32")
        if (matrix.shape != (len(knowledge.chunks), dimensions) or not np.isfinite(matrix).all()
                or np.any(np.abs(matrix) > 1000000)
                or np.any(np.linalg.norm(matrix, axis=1) == 0)):
            raise KnowledgeError("Invalid embedding matrix.")
        self.knowledge, self.model, self.dimensions = knowledge, model, dimensions
        self.vectors = np.ascontiguousarray(matrix.copy())
        faiss.normalize_L2(self.vectors)
        self.index = faiss.IndexFlatIP(dimensions)
        self.index.add(self.vectors)

    def search(self, vectors, top_k: int, minimum: float):
        import faiss
        import numpy as np
        matrix = np.asarray(vectors, dtype="float32")
        if (matrix.ndim != 2 or matrix.shape[1] != self.dimensions or not np.isfinite(matrix).all()
                or np.any(np.abs(matrix) > 1000000)
                or np.any(np.linalg.norm(matrix, axis=1) == 0)):
            raise KnowledgeError("Invalid query embeddings.")
        matrix = np.ascontiguousarray(matrix.copy())
        faiss.normalize_L2(matrix)
        scores, rows = self.index.search(matrix, min(top_k, len(self.knowledge.chunks)))
        return [[self.knowledge.chunks[int(row)].id for score, row in zip(group_scores, group_rows)
                 if row >= 0 and score >= minimum] for group_scores, group_rows in zip(scores, rows)]

    def save(self, directory: Path):
        import numpy as np
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        # Persist only bounded numeric arrays. Never deserialize native FAISS
        # files or pickle from uploaded data; rebuild the small IndexFlatIP.
        temporary = directory / "vectors.tmp.npy"
        np.save(temporary, self.vectors, allow_pickle=False)
        digest = hashlib.sha256(temporary.read_bytes()).hexdigest()
        metadata = {"version": 1, "corpus": self.knowledge.fingerprint, "model": self.model,
                    "dimensions": self.dimensions, "vector_sha256": digest}
        temporary.replace(directory / "vectors.npy")
        manifest = directory / "manifest.tmp.json"
        manifest.write_text(json.dumps(metadata), encoding="utf-8")
        manifest.replace(directory / "manifest.json")

    @classmethod
    def load(cls, directory: Path, knowledge, model: str, dimensions: int):
        import numpy as np
        directory = Path(directory)
        manifest_path, vector_path = directory / "manifest.json", directory / "vectors.npy"
        if manifest_path.stat().st_size > 4096 or vector_path.stat().st_size > 1000000:
            raise KnowledgeError("Index artifact exceeds its size limit.")
        metadata = json.loads(manifest_path.read_text())
        if (metadata["version"] != 1 or metadata["corpus"] != knowledge.fingerprint
                or metadata["model"] != model or metadata["dimensions"] != dimensions
                or metadata["vector_sha256"] != hashlib.sha256(vector_path.read_bytes()).hexdigest()):
            raise KnowledgeError("Index metadata or checksum mismatch; rebuild explicitly.")
        with vector_path.open("rb") as stream:
            version = np.lib.format.read_magic(stream)
            if version != (1, 0):
                raise KnowledgeError("Unsupported vector array format.")
            shape, fortran, dtype = np.lib.format.read_array_header_1_0(stream, max_header_size=4096)
            if shape != (len(knowledge.chunks), dimensions) or fortran or dtype != np.dtype("float32"):
                raise KnowledgeError("Invalid vector array header.")
        return cls(knowledge, np.load(vector_path, allow_pickle=False, max_header_size=4096), model, dimensions)
