"""Índice de búsqueda ingenuo O(N * longitud_doc) por consulta, sin sincronización."""
import math
from collections import Counter

from .tokenizer import tokenize


class SearchIndex:
    def __init__(self):
        self._docs: dict[str, str] = {}

    def upsert(self, doc_id: str, text: str) -> None:
        self._docs[doc_id] = text

    def delete(self, doc_id: str) -> bool:
        return self._docs.pop(doc_id, None) is not None

    def count(self) -> int:
        return len(self._docs)

    def search(self, query: str, limit: int = 10) -> list[tuple[str, float]]:
        q_terms = set(tokenize(query))
        if not q_terms or not self._docs or limit <= 0:
            return []

        n_docs = len(self._docs)
        # Escaneo lineal: retokeniza todos los documentos en cada consulta
        tokenized_docs = {doc_id: tokenize(text) for doc_id, text in self._docs.items()}

        df: Counter[str] = Counter()
        for tokens in tokenized_docs.values():
            for t in set(tokens):
                if t in q_terms:
                    df[t] += 1

        scores: list[tuple[str, float]] = []
        for doc_id, tokens in tokenized_docs.items():
            if not tokens:
                continue
            tf = Counter(tokens)
            doc_len = len(tokens)
            score = 0.0
            for t in q_terms:
                if tf[t] > 0 and df[t] > 0:
                    idf = math.log((n_docs + 1) / (df[t] + 1)) + 1.0
                    score += (tf[t] / doc_len) * idf
            if score > 0.0:
                scores.append((doc_id, score))

        scores.sort(key=lambda item: (-item[1], item[0]))
        return scores[:limit]
