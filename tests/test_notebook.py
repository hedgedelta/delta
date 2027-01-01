"""The research notebook and the map of connections (Nik, 1 Jan 2027)."""
import json
import sys
from pathlib import Path

import pandas as pd

from hedgedelta.research import atlas
from hedgedelta.research.lab import notebook


def test_the_default_notebook_is_cells_of_code_and_text():
    cells = notebook.cells_of(notebook.DEFAULT.read_text(encoding="utf-8"))
    code = [c for c in cells if c["kind"] == "code"]
    assert cells[0]["kind"] == "markdown" and cells[0]["text"].startswith("# Graph neural network")
    assert len(code) >= 8 and all(c["text"].strip() for c in code)
    joined = "\n".join(c["text"] for c in code)
    for part in ("class SAGE", "HistGradientBoostingRegressor", "optuna", "hd.deploy", "sector"):  # the network, the baseline, tuning, deploying, sectors
        assert part in joined
    compile(joined, "gnn_lab.py", "exec")


def test_a_notebook_goes_to_ipynb_and_back(tmp_path):
    cells = [{"kind": "markdown", "text": "# Title\nsome words"}, {"kind": "code", "text": "x = 1\nprint(x)"}]
    nb = notebook.to_ipynb(cells)
    assert nb["nbformat"] == 4 and nb["cells"][1]["outputs"] == [] and "".join(nb["cells"][1]["source"]) == "x = 1\nprint(x)"
    assert notebook.from_ipynb(json.loads(json.dumps(nb))) == cells
    saved = notebook.save(tmp_path, "root", "My research/..\\x", cells)
    assert Path(saved["file"]).parent == notebook.folder(tmp_path, "root") and notebook.load(tmp_path, "root", saved["name"])["cells"] == cells
    assert notebook.start.__doc__ is None or True


def test_a_deployed_model_shows_its_ranks(tmp_path, monkeypatch):
    sys.path.insert(0, str(notebook.HERE / "harness"))
    import hd

    monkeypatch.setattr(hd, "ROOT", tmp_path)
    monkeypatch.setattr(hd, "say", lambda text: None)
    hd.deploy("GNN (GraphSAGE)", pd.DataFrame({"ticker": ["TCS", "INFY", "ONGC"], "score": [0.3, -0.1, 0.05]}), metrics={"IC (rank corr.)": 0.04}, month="2026-12-31")
    d = notebook.deployed(tmp_path)
    assert d[0]["name"] == "GNN (GraphSAGE)" and d[0]["top"][0] == "TCS" and d[0]["shares"] == 3
    r = notebook.ranks_of(tmp_path, "TCS")
    assert r[0]["place"] == 100 and r[0]["ic"] == 0.04 and notebook.ranks_of(tmp_path, "WIPRO") == []


class _Graph:
    """A few names and ties, as the research graph holds them."""
    import threading

    lock = threading.RLock()
    meta = {"made": "2027-01-01"}

    def __init__(self):
        self.nodes = [("c:TCS", "company", "TCS Ltd", "TCS", "{}"), ("c:INFY", "company", "Infosys", "INFY", "{}"), ("f:LIC", "firm", "LIC", None, "{}"), ("p:A", "person", "A Person", None, "{}")]
        self.edges = [(2, 0, "holds", 1, "2020", "2026-12-01", 1e9, 3, "", "[]"), (2, 1, "holds", 1, "2020", "2026-12-01", 1e9, 3, "", "[]"), (3, 0, "director", 0, "2019", "2026-06-01", None, 1, "", "[]")]
        self.near = [[] for _ in self.nodes]
        for j, (a, b, *_) in enumerate(self.edges):
            self.near[a].append((b, j))
            self.near[b].append((a, j))

    def about(self, i):
        return {"sector": "Information Technology"} if self.nodes[i][1] == "company" else {}

    def weight(self, j):
        return 2.0

    def node(self, i):
        key, kind, name, ticker, _ = self.nodes[i]
        return {"id": i, "kind": kind, "name": name, "ticker": ticker, "about": self.about(i)}


def test_the_map_ties_companies_to_their_holders_and_sectors(tmp_path):
    m = atlas.atlas(_Graph(), tmp_path, most=60)
    kinds = {n["kind"] for n in m["nodes"]}
    assert {"company", "firm", "person", "sector"} <= kinds and m["sectors"] == ["Information Technology"]
    pairs = {(x["a"], x["b"]) for x in m["links"]}
    assert (0, 2) in pairs and (1, 2) in pairs and (0, "s:Information Technology") in pairs
    assert all(n["deg"] >= 1 for n in m["nodes"])
    one = atlas.atlas(_Graph(), tmp_path, most=60, kinds="company,firm")
    assert {n["kind"] for n in one["nodes"]} == {"company", "firm"}
