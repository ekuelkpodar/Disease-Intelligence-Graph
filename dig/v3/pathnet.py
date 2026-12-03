"""v3 Phase 5b: path-based knowledge-graph completion (NBFNet / BioPathNet, re-implemented in plain PyTorch).

Neural Bellman-Ford networks (Zhu et al., NeurIPS 2021; BioPathNet: Yue et al. 2024) score a query (disease h,
relation r, candidate t) from the paths between h and t: the representation of every node is the generalised sum
over paths from h of the product of query-conditioned relation vectors (DistMult messages, sum aggregation,
boundary condition = query vector at h). Both reference implementations need TorchDrug, which no longer installs on
current torch, so this is a compact re-implementation (no code copied; MIT-licensed references cited).

Graph (per split and fold group, from TRAINING knowledge only):
  gene-gene        the DIG interactome (STRING-consensus core, as every other scorer)
  gene-pathway     Reactome PARTICIPATES_IN
  disease-disease  MONDO IS_A
  disease-gene     gene task: the split's training genes (fold_train); drug task: the split's own disease genes on a
                   time split (split.genes_all, i.e. the training release), direct (unpropagated) current genes
                   otherwise (zero-shot and production, where the hidden labels are indications, not genes)
  drug-gene        drug targets (drug tasks)
  disease-drug     training indications of the fold group (drug tasks)
Every relation also has its inverse. During training, the query edges of the batch are removed from the graph.

Zero-shot protocol: the split has 21 category folds; one model per fold does not fit the time budget on an 8 GB
laptop, so folds are merged into FOLD_GROUPS groups and each group's model is trained on the INTERSECTION of its
folds' training labels (every label hidden from any fold in the group is hidden). This is stricter than per-fold
training (less training data), never looser.

Zero-shot training (ZERO_SHOT_TRAINING): at test time a zero-shot disease has no indication edge at all, and neither
has any disease of its MONDO lineage. A model trained with only the query edge removed learns to lean on "the other
drugs of this disease", a path that never exists at test time. So on the zero-shot split every training query also
removes all indication edges of the query disease and of its ancestors and descendants (lineage_edges), which makes
the training queries look like the test queries. This uses training labels and the ontology only.

Paths: for top predictions, edge importance = gradient of the score w.r.t. a per-edge gate (all ones); the best
paths (length <= 3) are found by beam search over edges ranked by importance and exported for PathExplainer.
"""
from __future__ import annotations

import hashlib
import json
import time
from collections import defaultdict
from dataclasses import dataclass

import numpy as np
import polars as pl
import torch
from torch import nn

from ..eval.baselines import Scorer
from ..eval.common import CACHE, SEED
from ..eval.splits import Split
from ..netsci import common as nc

DIM, LAYERS, BATCH, NEG, STEPS, LR = 32, 3, 4, 32, 600, 5e-3
# Apple-silicon GPU when present (1.0 s/step vs 1.6 s on CPU for the gene graph); batch 8 swaps on an 8 GB machine
DEVICE = "mps" if torch.backends.mps.is_available() else "cpu"
FOLD_GROUPS = 4
TARGET = {"gene": "disease_gene", "drug": "disease_drug"}
MODEL_DIR = CACHE / "pathnet"
ZERO_SHOT_TRAINING = ("zero_shot_disease",)   # splits trained with the head's lineage indications removed
CACHE_TAG = "v2"                              # part of cache_tag(); bump when the training code changes


# ---------------------------------------------------------------- graph
@dataclass
class KG:
    nodes: list[str]
    index: dict[str, int]
    src: torch.Tensor
    dst: torch.Tensor
    rel: torch.Tensor
    relations: list[str]
    cand_nodes: np.ndarray          # node index of each split candidate
    target: int                     # relation id of the predicted relation

    @property
    def n(self) -> int:
        return len(self.nodes)


def build_graph(split: Split, train: dict[str, set[int]]) -> KG:
    I = nc.interactome()
    genes = list(I.names)
    e = nc.edges()
    nodes, index = [], {}

    def node(x):
        if x not in index:
            index[x] = len(nodes)
            nodes.append(x)
        return index[x]
    for g in genes:
        node(g)
    trip: dict[str, list[tuple[int, int]]] = defaultdict(list)
    A = I.A.tocoo()
    trip["gene_gene"] = [(a, b) for a, b in zip(A.row.tolist(), A.col.tolist()) if a < b]
    gset = set(genes)
    for g, p in e.filter(pl.col("predicate") == "PARTICIPATES_IN").select("subject", "object").iter_rows():
        if g in gset:
            trip["gene_pathway"].append((index[g], node(p)))
    for a, b in e.filter((pl.col("predicate") == "IS_A") & pl.col("subject").str.starts_with("MONDO:")
                         & pl.col("object").str.starts_with("MONDO:")).select("subject", "object").iter_rows():
        trip["disease_isa"].append((node(a), node(b)))
    if split.task == "gene":
        for d, s in sorted(train.items()):
            for g in sorted(s):
                trip["disease_gene"].append((node(d), int(g)))
        cand = np.array([index[c] for c in split.candidates])
    else:
        # a time split must not see disease genes newer than its training release
        dg = split.genes_all if split.meta.get("train_release") else nc.disease_genes(propagate=False)
        for d, s in sorted(dg.items()):
            for g in sorted(s):
                trip["disease_gene"].append((node(d), int(g)))
        cand = np.array([node(x) for x in split.candidates])
        for j, t in enumerate(split.targets):
            for g in t:
                trip["drug_gene"].append((int(cand[j]), int(g)))
        for d, s in sorted(train.items()):
            for j in sorted(s):
                trip["disease_drug"].append((node(d), int(cand[j])))
    for d in split.diseases:
        node(d)
    trip = {k: sorted(set(v)) for k, v in trip.items()}
    rels = sorted(trip)
    src, dst, rel = [], [], []
    for r, name in enumerate(rels):
        x = np.array(trip[name], dtype=np.int64).reshape(-1, 2)
        src += [x[:, 0], x[:, 1]]
        dst += [x[:, 1], x[:, 0]]
        rel += [np.full(len(x), 2 * r), np.full(len(x), 2 * r + 1)]  # forward, inverse
    relations = [f"{n}{s}" for n in rels for s in ("", "^-1")]
    return KG(nodes, index, torch.from_numpy(np.concatenate(src)), torch.from_numpy(np.concatenate(dst)),
              torch.from_numpy(np.concatenate(rel)), relations, cand, 2 * rels.index(TARGET[split.task]))


def on(kg: KG, dev: str) -> KG:
    return KG(kg.nodes, kg.index, kg.src.to(dev), kg.dst.to(dev), kg.rel.to(dev), kg.relations, kg.cand_nodes, kg.target)


# ---------------------------------------------------------------- model
class Layer(nn.Module):
    def __init__(self, R: int, d: int):
        super().__init__()
        self.rel = nn.Linear(d, R * d)
        self.lin = nn.Linear(2 * d, d)
        self.norm = nn.LayerNorm(d)

    def forward(self, x, q, boundary, src, dst, rel, norm, gate=None):
        B, _, d = x.shape
        r = self.rel(q).view(B, -1, d)
        msg = x[:, src] * r[:, rel] * norm[None, :, None]
        if gate is not None:
            msg = msg * gate[None, :, None]
        agg = torch.zeros_like(x).index_add_(1, dst, msg) + boundary
        return x + torch.relu(self.norm(self.lin(torch.cat([agg, x], -1))))


class NBFNet(nn.Module):
    def __init__(self, R: int, d: int = DIM, layers: int = LAYERS):
        super().__init__()
        self.q = nn.Embedding(R, d)
        self.layers = nn.ModuleList(Layer(R, d) for _ in range(layers))
        self.mlp = nn.Sequential(nn.Linear(2 * d, d), nn.ReLU(), nn.Linear(d, 1))

    def forward(self, kg: KG, h: torch.Tensor, r: torch.Tensor, mask: torch.Tensor | None = None, gate=None):
        src, dst, rel = kg.src, kg.dst, kg.rel
        if mask is not None:
            src, dst, rel = src[mask], dst[mask], rel[mask]
            if gate is not None:
                gate = gate[mask]
        dev = self.q.weight.device
        deg = torch.zeros(kg.n, device=dev).index_add_(0, dst, torch.ones(len(dst), device=dev))
        norm = 1 / deg.clamp(min=1).sqrt()[dst]
        q = self.q(r)
        B = len(h)
        boundary = torch.zeros(B, kg.n, q.shape[1], device=dev)
        boundary[torch.arange(B, device=dev), h] = q
        x = boundary
        for layer in self.layers:
            x = layer(x, q, boundary, src, dst, rel, norm, gate)
        return self.mlp(torch.cat([x, q[:, None].expand(-1, kg.n, -1)], -1)).squeeze(-1)  # B x N


def lineage_edges(kg: KG, relatives: dict[int, set[int]]) -> dict[int, np.ndarray]:
    """head node -> positions of every target-relation edge (and inverse) whose disease end is the head or one of
    its relatives. relatives: node -> related nodes (ancestors and descendants); heads without an entry drop only
    their own edges."""
    s_, d_, r_ = kg.src.numpy(), kg.dst.numpy(), kg.rel.numpy()
    by_dis: dict[int, list[int]] = defaultdict(list)
    for i in np.flatnonzero((r_ == kg.target) | (r_ == kg.target + 1)):
        by_dis[int(s_[i]) if r_[i] == kg.target else int(d_[i])].append(int(i))
    out = {}
    for h in by_dis:
        fam = {h, *relatives.get(h, ())}
        out[h] = np.array(sorted(i for x in fam for i in by_dis.get(x, ())), dtype=np.int64)
    return out


def train(kg: KG, train_pairs: list[tuple[int, int]], steps: int = STEPS, seed: int = SEED, log: bool = False,
          head_drop: dict[int, np.ndarray] | None = None) -> NBFNet:
    """train_pairs: (disease node, candidate node) labels of the target relation (also edges in kg).
    head_drop: head node -> edge positions removed whenever that head is queried (zero-shot training)."""
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    dev = DEVICE
    m = NBFNet(len(kg.relations)).to(dev)
    kgd = on(kg, dev)
    opt = torch.optim.Adam(m.parameters(), lr=LR)
    by_h = defaultdict(list)
    for h, t in train_pairs:
        by_h[h].append(t)
    heads = np.array(sorted(by_h))
    # (h, t) -> edge positions of that label and its inverse, so a batch can drop its own query edges
    tgt = (kg.rel == kg.target) | (kg.rel == kg.target + 1)
    pos_e = torch.nonzero(tgt).ravel().numpy()
    key = defaultdict(list)
    s_, d_ = kg.src.numpy(), kg.dst.numpy()
    for i in pos_e:
        a, b = int(s_[i]), int(d_[i])
        key[(a, b) if kg.rel[i] == kg.target else (b, a)].append(i)
    cand = kg.cand_nodes
    t0 = time.time()
    for step in range(steps):
        hb = rng.choice(heads, BATCH, replace=len(heads) < BATCH)
        tb = np.array([rng.choice(by_h[h]) for h in hb])
        drop = [i for h, t in zip(hb, tb, strict=True) for i in key[(int(h), int(t))]]
        mask = torch.ones(len(kg.src), dtype=torch.bool)
        mask[drop] = False
        if head_drop is not None:
            for h in hb:
                mask[head_drop.get(int(h), ())] = False
        logits = m(kgd, torch.from_numpy(hb).to(dev), torch.full((BATCH,), kg.target, device=dev), mask.to(dev))
        neg = torch.from_numpy(cand[rng.integers(len(cand), size=(BATCH, NEG))]).to(dev)
        pos = logits[torch.arange(BATCH, device=dev), torch.from_numpy(tb).to(dev)]
        ng = torch.gather(logits, 1, neg)
        loss = nn.functional.softplus(-pos).mean() + nn.functional.softplus(ng).mean()
        opt.zero_grad()
        loss.backward()
        opt.step()
        if log and step % 100 == 0:
            print(f"  step {step} loss {loss.item():.3f} {time.time() - t0:.0f}s", flush=True)
    return m.cpu()


@torch.no_grad()
def predict(m: NBFNet, kg: KG, heads: list[int], batch: int = 8) -> np.ndarray:
    dev = DEVICE
    m = m.to(dev).eval()
    kgd = on(kg, dev)
    cand = torch.from_numpy(kg.cand_nodes).to(dev)
    out = []
    for k in range(0, len(heads), batch):
        h = torch.tensor(heads[k:k + batch], device=dev)
        out.append(m(kgd, h, torch.full((len(h),), kg.target, device=dev))[:, cand].cpu().numpy())
    m.cpu()
    return np.vstack(out) if out else np.zeros((0, len(kg.cand_nodes)))


# ---------------------------------------------------------------- paths
def top_paths(m: NBFNet, kg: KG, h: int, t: int, k: int = 3, max_len: int = 3, beam: int = 20) -> list[dict]:
    """Edge importance = d score / d edge gate; beam search for the k highest-importance h -> t paths."""
    m = m.cpu().eval()
    gate = torch.ones(len(kg.src), requires_grad=True)
    s = m(kg, torch.tensor([h]), torch.tensor([kg.target]), gate=gate)[0, t]
    (g,) = torch.autograd.grad(s, gate)
    w = g.numpy()
    keep = np.argsort(-w)[: max(2000, beam * 50)]
    keep = keep[w[keep] > 0]
    out_e = defaultdict(list)
    src, dst = kg.src.numpy(), kg.dst.numpy()
    for i in keep:
        out_e[int(src[i])].append(int(i))
    paths = [(0.0, [h], [])]
    done = []
    for _ in range(max_len):
        nxt = []
        for sc, nodes_, edges_ in paths:
            for i in out_e.get(nodes_[-1], ()):
                v = int(dst[i])
                if v in nodes_:
                    continue
                item = (sc + float(w[i]), nodes_ + [v], edges_ + [i])
                (done if v == t else nxt).append(item)
        paths = sorted(nxt, key=lambda x: -x[0])[:beam]
    done = sorted(done, key=lambda x: -x[0] / len(x[2]))[:k]
    return [{"score": sc / len(es), "nodes": [kg.nodes[i] for i in ns], "relations": [kg.relations[int(kg.rel[i])] for i in es]}
            for sc, ns, es in done]


# ---------------------------------------------------------------- scorer
def fold_groups(split: Split, n: int = FOLD_GROUPS) -> list[list[str]]:
    """Greedy balance of folds into n groups by evaluated-disease count."""
    cnt = defaultdict(int)
    for d in split.diseases:
        cnt[split.folds[d]] += 1
    groups = [[] for _ in range(min(n, len(cnt)))]
    load = [0] * len(groups)
    for f in sorted(cnt, key=lambda f: -cnt[f]):
        i = int(np.argmin(load))
        groups[i].append(f)
        load[i] += cnt[f]
    return groups


def intersect_train(split: Split, folds: list[str]) -> dict[str, set[int]]:
    ts = [split.fold_train[f] for f in folds]
    keys = set.intersection(*(set(t) for t in ts))
    return {d: set.intersection(*(set(t[d]) for t in ts)) for d in keys}


def _zero_shot_drop(kg: KG) -> dict[int, np.ndarray]:
    """lineage_edges with MONDO ancestors and descendants as relatives."""
    anc = nc.ancestors()
    rel: dict[int, set[int]] = defaultdict(set)
    for d, ups in anc.items():
        if d in kg.index:
            for a in ups:
                if a in kg.index:
                    rel[kg.index[d]].add(kg.index[a])
                    rel[kg.index[a]].add(kg.index[d])
    return lineage_edges(kg, rel)


def cache_tag(kg: KG, tr: dict[str, set[int]], steps: int, zero_shot: bool = False) -> str:
    """Fingerprint of the training graph, labels, hyper-parameters and training mode (zero-shot or not, and
    CACHE_TAG for changes to the training code): a cached model or score matrix is reused only if none of them
    changed (a stale cache would silently report an old graph's or an old training scheme's numbers)."""
    h = hashlib.sha1()
    h.update(json.dumps([kg.relations, kg.n, DIM, LAYERS, BATCH, NEG, steps, LR, SEED, CACHE_TAG, bool(zero_shot)]).encode())
    # by node name, sorted: independent of node numbering and of the row order the split happened to load in
    names = np.array(kg.nodes)
    fwd = (kg.rel % 2 == 0).numpy()
    trip = np.char.add(np.char.add(names[kg.src.numpy()[fwd]], "|"), np.char.add(names[kg.dst.numpy()[fwd]], "|"))
    trip = np.sort(np.char.add(trip, np.array(kg.relations)[kg.rel.numpy()[fwd]]))
    h.update("\n".join(trip.tolist()).encode())
    h.update(json.dumps(sorted((d, sorted(int(j) for j in s)) for d, s in tr.items())).encode())
    return h.hexdigest()[:10]


class PathNet(Scorer):
    name = "pathnet"
    kind = "path"
    description = "NBFNet-style path-based KG completion (query-conditioned Bellman-Ford over the training graph)"

    def __init__(self, steps: int = STEPS):
        self.steps = steps
        self.models: dict = {}   # split name -> list of (folds, kg, model), kept for path export
        self.meta: dict = {}

    def score(self, split):
        """Trains (or loads) one model per fold group; models and scores are cached under CACHE/pathnet."""
        if split.name == "random_edge":  # legacy split (leaks time): not worth a training run; skipped
            return np.full((len(split.diseases), len(split.candidates)), np.nan)
        torch.set_num_threads(8)
        MODEL_DIR.mkdir(parents=True, exist_ok=True)
        out = np.zeros((len(split.diseases), len(split.candidates)), dtype=np.float32)
        runs, meta, seconds = [], [], 0.0
        zs = split.name in ZERO_SHOT_TRAINING
        for g, folds in enumerate(fold_groups(split)):
            tr = intersect_train(split, folds)
            kg = build_graph(split, tr)
            tag = cache_tag(kg, tr, self.steps, zs)
            f = MODEL_DIR / f"{split.name}_g{g}_{tag}.pt"
            fs, ft = f.with_suffix(".scores.npy"), f.with_suffix(".json")
            rows = [i for i, d in enumerate(split.diseases) if split.folds[d] in folds]
            t0 = time.time()
            if f.exists():
                m = NBFNet(len(kg.relations))
                m.load_state_dict(torch.load(f, map_location="cpu"))
            else:
                pairs = [(kg.index[d], int(kg.cand_nodes[j])) for d, s in sorted(tr.items()) if d in kg.index for j in sorted(s)]
                m = train(kg, pairs, self.steps, log=True, head_drop=_zero_shot_drop(kg) if zs else None)
                torch.save(m.state_dict(), f)
            if fs.exists():
                out[rows] = np.load(fs)
            else:
                out[rows] = predict(m, kg, [kg.index[split.diseases[i]] for i in rows])
                np.save(fs, out[rows])
                ft.write_text(json.dumps({"seconds": round(time.time() - t0)}))
            seconds += json.loads(ft.read_text())["seconds"] if ft.exists() else 0  # time of the run that trained it
            runs.append((folds, kg, m))
            meta.append({"folds": folds, "train_pairs": int(sum(len(v) for v in tr.values())), "evaluated": len(rows),
                         "cache_tag": tag})
        self.models[split.name] = runs
        kg0 = runs[0][1]
        self.meta[split.name] = {"groups": meta, "nodes": kg0.n, "edges": len(kg0.src), "relations": kg0.relations,
                                 "dim": DIM, "layers": LAYERS, "steps": self.steps, "zero_shot_training": zs, "seconds": round(seconds)}
        return out
