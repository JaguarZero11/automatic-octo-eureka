"""Auswertung auf dem Graphen. Erste Stufe: Cluster aus Kanten ab einem Vertrauenswert."""


def clusters(edges: list[dict], min_conf: float) -> dict[str, int]:
    """Union-Find ueber alle Kanten mit Vertrauenswert >= min_conf. Ergebnis: Knoten-ID -> Cluster-Nummer."""
    parent: dict[str, str] = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for e in edges:
        if e["c"] >= min_conf:
            parent[find(e["src"])] = find(e["dst"])
    roots: dict[str, int] = {}
    return {n: roots.setdefault(find(n), len(roots)) for n in list(parent)}
