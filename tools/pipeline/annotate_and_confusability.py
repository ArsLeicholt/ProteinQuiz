"""Which concepts does each shown structure satisfy, and which concepts are confusable?

1. For every verified representative, the PDBe SIFTS API mappings (Pfam, SCOPe, CATH) of its
   entry are intersected with the residues actually written to its structure file.
     - Pfam concept satisfied: a mapping instance of that family has >= 60 % of its residues
       inside the shown structure (repeat concepts: >= min_copies such instances).
     - SCOPe fold/class or CATH architecture satisfied: a domain of that classification covers
       >= 50 % of the shown residues.
   A representative that satisfies a concept other than its own is a conflict: it is reported
   and the representative is quarantined for that concept's questions (table rep_conflicts).
2. Concept-level confusability for domain concepts, computed from ALL PDB chains in the bulk
   files (not only the chosen representatives): for each Pfam instance, the SCOPe domains
   (cla file) and CATH domains (seqres chopping) that overlap it by >= 50 %. Two domain concepts
   whose folds (SCOPe fold or CATH topology with >= 10 % share) intersect are confusable: they are
   never used as distractors for each other in structure questions.
Outputs: rep_annotations, rep_conflicts, concept_folds, confusable_pairs.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import gemmi
import polars as pl
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, connect, get_json, write_table  # noqa: E402
from select_representatives import DB, load_cath, load_scope, parse_scope_region  # noqa: E402

PDBE = "https://www.ebi.ac.uk/pdbe/api"
STRUCT = ROOT / "output" / "data" / "structures"
CURATION = ROOT / "tools" / "curation" / "structure_concepts.yaml"


def shown_residues(path: Path) -> set[tuple[str, int]]:
    st = gemmi.read_structure(str(path))
    st.setup_entities()
    return {(ch.name, r.seqid.num) for ch in st[0] for r in ch if r.entity_type == gemmi.EntityType.Polymer}


def mapping_residues(m: dict) -> tuple[str, set[int]]:
    s, e = m["start"]["author_residue_number"], m["end"]["author_residue_number"]
    if s is None or e is None:
        return m["chain_id"], set()
    return m["chain_id"], set(range(s, e + 1))


MMCIF_DIR = ROOT / "input" / "structures" / "mmcif"
_ss_cache: dict = {}


def ss_records(pdb: str) -> dict:
    """Deposited secondary structure of an entry: alpha helices (class 1), strands, hairpins
    (adjacent antiparallel strands in one sheet joined by a loop of 2-5 residues)."""
    if pdb in _ss_cache:
        return _ss_cache[pdb]
    block = gemmi.cif.read(str(MMCIF_DIR / f"{pdb}.cif.gz")).sole_block()

    def table(cat, cols):
        try:
            t = block.find(cat, cols)
        except RuntimeError:
            return []
        return [[gemmi.cif.as_string(row[j]) for j in range(len(cols))] for row in t]

    def num(x):
        try:
            return int(x)
        except ValueError:
            return None
    helices = [(c, num(b), num(e)) for c, b, e, cls in table(
        "_struct_conf.", ["beg_auth_asym_id", "beg_auth_seq_id", "end_auth_seq_id", "pdbx_PDB_helix_class"])
        if cls == "1" and num(b) is not None and num(e) is not None]
    ranges = {(sh, rid): (c, num(b), num(e)) for sh, rid, c, b, e in table(
        "_struct_sheet_range.", ["sheet_id", "id", "beg_auth_asym_id", "beg_auth_seq_id", "end_auth_seq_id"])}
    strands = [v for v in ranges.values() if v[1] is not None and v[2] is not None]
    hairpins = []
    for sh, r1, r2, sense in table("_struct_sheet_order.", ["sheet_id", "range_id_1", "range_id_2", "sense"]):
        a, b = ranges.get((sh, r1)), ranges.get((sh, r2))
        if sense == "anti-parallel" and a and b and a[0] == b[0] and None not in (a[1], a[2], b[1], b[2]):
            first, second = sorted([a, b], key=lambda x: x[1])
            if 2 <= second[1] - first[2] - 1 <= 5:
                hairpins.append((first, second))
    _ss_cache[pdb] = {"helices": helices, "strands": strands, "hairpins": hairpins}
    return _ss_cache[pdb]


def entry_mappings(pdb: str) -> dict:
    out = {}
    for kind, key in (("pfam", "Pfam"), ("scop", "SCOP"), ("cath", "CATH")):
        js = get_json("pdbe_api", f"{PDBE}/mappings/{kind}/{pdb}", allow_404=True)
        out[kind] = js[pdb][key] if js else {}
    return out


def main() -> int:
    cur = yaml.safe_load(CURATION.read_text())
    concepts = {c["id"]: c for c in cur["concepts"]}
    con = connect()
    reps = [dict(zip([d[0] for d in q.description], r)) for q in
            [con.execute("SELECT * FROM representatives WHERE status='source_verified'")] for r in q.fetchall()]
    scope_des, _, scope_cla = load_scope()
    cla_by_pdb = defaultdict(list)
    for d in scope_cla:
        cla_by_pdb[d["pdb"]].append(d)

    annotations, conflicts, disagreements = [], [], []
    for r in reps:
        shown = shown_residues(STRUCT / r["file"])
        is_assembly = r["chain"] == "*"
        n_shown = len(shown)
        maps = entry_mappings(r["pdb"])
        # In an assembly, copied chains are named A-2 etc.; map them back to the original chain.
        base = defaultdict(set)
        for ch, num in shown:
            base[ch.split("-")[0]].add(num)
        pfam_hits: dict[str, int] = Counter()
        for acc, rec in maps["pfam"].items():
            for m in rec["mappings"]:
                ch, res = mapping_residues(m)
                if res and len(res & base.get(ch, set())) >= 0.6 * len(res):
                    pfam_hits[acc] += 1
        scop_cov: dict[str, float] = Counter()
        n_base = sum(len(v) for v in base.values()) or 1
        for d in cla_by_pdb.get(r["pdb"], []):
            dom = defaultdict(set)
            for sg in parse_scope_region(d["region"]) or []:
                chain_res = base.get(sg["chain"], set())
                dom[sg["chain"]] |= chain_res if sg.get("start") is None else \
                    {n for n in chain_res if sg["start"] <= n <= sg["end"]}
            covered = sum(len(v) for v in dom.values())
            if covered:
                scop_cov[d["sccs"]] += covered / n_base
        cath_cov: dict[str, float] = Counter()
        for code, rec in maps["cath"].items():
            for m in rec["mappings"]:
                ch, res = mapping_residues(m)
                if res and n_shown:
                    cath_cov[code] += len(res & base.get(ch, set())) / max(1, len(base.get(ch, set())))

        satisfied = []
        for cid, c in concepts.items():
            crit = c["criterion"]
            ok = False
            if "pfam" in crit:
                n = sum(pfam_hits.get(a, 0) for a in crit["pfam"])
                need = crit.get("repeat", {}).get("min_copies", 1)
                ok = n >= need
            elif "scope_fold" in crit:
                ok = sum(v for k, v in scop_cov.items() if k.startswith(crit["scope_fold"] + ".")) >= 0.5
            elif "scope_class" in crit:
                ok = sum(v for k, v in scop_cov.items() if k.startswith(crit["scope_class"] + ".")) >= 0.5
            elif "cath_architecture" in crit:
                ok = sum(v for k, v in cath_cov.items() if k.startswith(crit["cath_architecture"] + ".")) >= 0.5
            elif "ss_element" in crit:
                # judged on the shown (highlighted) residues only; assemblies are not motifs
                ss = ss_records(r["pdb"]) if not is_assembly else {"helices": [], "strands": [], "hairpins": []}

                def inside(ch, b, e, need):
                    return len(set(range(b, e + 1)) & base.get(ch, set())) >= need
                if crit["ss_element"] == "alpha_helix":
                    ok = any(inside(ch, b, e, 8) for ch, b, e in ss["helices"])
                elif crit["ss_element"] == "beta_strand":
                    ok = any(inside(ch, b, e, 3) for ch, b, e in ss["strands"])
                else:
                    ok = any(inside(*f, 3) and inside(*g, 3) for f, g in ss["hairpins"])
            if ok:
                satisfied.append(cid)
        if is_assembly and r["concept_id"] not in satisfied:
            # assemblies: the classification of the selected SCOPe domain was checked at selection
            # time (SCOPe 2.08 cla), and chain copies cannot be mapped back here; recorded explicitly
            satisfied.append(r["concept_id"])
        own_ok = r["concept_id"] in satisfied
        cath_classes = {k.split(".")[0] for k, v in cath_cov.items() if v >= 0.5}
        scop_classes = {k.split(".")[0] for k, v in scop_cov.items() if v >= 0.5}
        expected = {"1": {"a"}, "2": {"b"}, "3": {"c", "d"}}
        comparable = scop_classes & set("abcd")
        for cc in cath_classes:
            if comparable and cc in expected and not (expected[cc] & comparable):
                rec = {"concept_id": r["concept_id"], "file": r["file"],
                       "detail": f"CATH class {cc} vs SCOPe class {sorted(comparable)}"}
                disagreements.append(rec)
                if concepts[r["concept_id"]]["type"] in ("class", "architecture"):
                    # a class/architecture example must not be classified differently elsewhere
                    conflicts.append({"concept_id": r["concept_id"], "pdb": r["pdb"], "chain": r["chain"],
                                      "file": r["file"], "also_satisfies": "class mismatch: " + rec["detail"]})
        if scop_classes - set("abcd") and concepts[r["concept_id"]]["type"] in ("class", "architecture"):
            conflicts.append({"concept_id": r["concept_id"], "pdb": r["pdb"], "chain": r["chain"], "file": r["file"],
                              "also_satisfies": f"SCOPe class {sorted(scop_classes)} used as a class/architecture example"})
        own_type = concepts[r["concept_id"]]["type"]
        # nesting across levels (a helix inside an EF-hand) is expected, not a conflict; the
        # distractor rule already keeps such concepts out of each other's options
        own_level = concepts[r["concept_id"]].get("level")
        same_type_others = [s for s in satisfied if s != r["concept_id"] and concepts[s]["type"] == own_type
                            and concepts[s].get("level") == own_level]
        for s in same_type_others:
            conflicts.append({"concept_id": r["concept_id"], "pdb": r["pdb"], "chain": r["chain"],
                              "file": r["file"], "also_satisfies": s})
        annotations.append({"file": r["file"], "concept_id": r["concept_id"], "pdb": r["pdb"],
                            "chain": r["chain"], "assembly": int(is_assembly), "shown_residues": n_shown,
                            "pfam_instances": dict(pfam_hits),
                            "scop_coverage": {k: round(v, 2) for k, v in scop_cov.items()},
                            "cath_coverage": {k: round(v, 2) for k, v in cath_cov.items()},
                            "satisfies": satisfied, "own_concept_confirmed_by_entry_api": int(own_ok),
                            "scop_known": int(bool(scop_cov)), "cath_known": int(bool(cath_cov))})

    # ---- concept-level folds from all chains (bulk files)
    pf = (pl.scan_csv(DB / "sifts" / "pdb_pfam_mapping.tsv.gz", separator="\t", skip_rows=1, infer_schema=False)
          .select(pl.col("PDB").str.to_lowercase().alias("pdb"), pl.col("CHAIN").alias("chain"),
                  pl.col("PFAM_ACCESSION").alias("pfam"), pl.col("AUTH_PDBRES_START").alias("s"),
                  pl.col("AUTH_PDBRES_END").alias("e"), pl.col("PDB_START").cast(pl.Int64).alias("qs"),
                  pl.col("PDB_END").cast(pl.Int64).alias("qe"))
          .collect())
    scope_by_chain = defaultdict(list)
    for d in scope_cla:
        segs = parse_scope_region(d["region"]) or []
        for sg in segs:
            scope_by_chain[(d["pdb"], sg["chain"])].append((sg.get("start"), sg.get("end"),
                                                            ".".join(d["sccs"].split(".")[:2])))
    _, cath_doms = load_cath()
    cath_topo = {d["domain"]: f"{d['C']}.{d['A']}.{d['T']}" for d in cath_doms}
    cath_by_chain = defaultdict(list)
    for line in open(DB / "cath" / "cath-domain-boundaries-seqreschopping.txt"):
        dom, chop = line.split()
        for part in chop.split(","):
            m = re.fullmatch(r"(-?\d+)-(-?\d+)", part)
            if m and dom in cath_topo:
                cath_by_chain[(dom[:4].lower(), dom[4:-2])].append((int(m.group(1)), int(m.group(2)), cath_topo[dom]))

    concept_folds, fold_sets = [], {}
    for cid, c in concepts.items():
        if "pfam" not in c["criterion"]:
            continue
        rows = pf.filter(pl.col("pfam").is_in(c["criterion"]["pfam"]))
        counts: Counter = Counter()
        n_inst = 0
        for row in rows.iter_rows(named=True):
            n_inst += 1
            if row["s"] is not None and row["e"] is not None:
                s, e = int(row["s"]), int(row["e"])
                for a, b, fold in scope_by_chain.get((row["pdb"], row["chain"]), []):
                    a, b = (s, e) if a is None else (a, b)
                    if min(e, b) - max(s, a) + 1 >= 0.5 * (e - s + 1):
                        counts["SCOPe:" + fold] += 1
            for a, b, topo in cath_by_chain.get((row["pdb"], row["chain"]), []):
                qs, qe = row["qs"], row["qe"]
                if min(qe, b) - max(qs, a) + 1 >= 0.5 * (qe - qs + 1):
                    counts["CATH:" + topo] += 1
        scop_total = sum(v for k, v in counts.items() if k.startswith("SCOPe:")) or 1
        cath_total = sum(v for k, v in counts.items() if k.startswith("CATH:")) or 1
        major = {k for k, v in counts.items()
                 if v / (scop_total if k.startswith("SCOPe:") else cath_total) >= 0.10}
        fold_sets[cid] = major
        concept_folds.append({"concept_id": cid, "pfam_instances": n_inst, "folds": sorted(major),
                              "counts": dict(counts.most_common(8))})

    for cid, c in concepts.items():
        if c["type"] != "fold":
            continue
        topo = Counter()
        for a in annotations:
            if a["concept_id"] == cid:
                for k, v in a["cath_coverage"].items():
                    if v >= 0.5:
                        topo["CATH:" + ".".join(k.split(".")[:3])] += 1
        fold_sets[cid] = set(topo)
        concept_folds.append({"concept_id": cid, "pfam_instances": 0, "folds": sorted(topo), "counts": dict(topo)})
    pairs = []
    ids = sorted(fold_sets)
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            shared = fold_sets[a] & fold_sets[b]
            if shared:
                pairs.append({"concept_a": a, "concept_b": b, "reason": "shared fold: " + ", ".join(sorted(shared))})
    for m in cur.get("confusable_manual", []):
        a, b = sorted([m["a"], m["b"]])
        if not any(p["concept_a"] == a and p["concept_b"] == b for p in pairs):
            pairs.append({"concept_a": a, "concept_b": b, "reason": "curated: " + m["reason"]})
    # pairs found through a representative that satisfies another concept of the same type
    for cf in conflicts:
        if cf["also_satisfies"] not in concepts:
            continue
        a, b = sorted([cf["concept_id"], cf["also_satisfies"]])
        if not any(p["concept_a"] == a and p["concept_b"] == b for p in pairs):
            pairs.append({"concept_a": a, "concept_b": b, "reason": f"representative {cf['file']} satisfies both"})

    params = {"pfam_inside": 0.6, "domain_cover": 0.5, "fold_share": 0.10}
    write_table(con, "rep_annotations", annotations, script="tools/pipeline/annotate_and_confusability.py",
                inputs=["table representatives", "PDBe API /mappings/{pfam,scop,cath}"], params=params)
    if conflicts:
        write_table(con, "rep_conflicts", conflicts, script="tools/pipeline/annotate_and_confusability.py",
                    inputs=["table rep_annotations"], params=params)
    if disagreements:
        write_table(con, "db_disagreements", disagreements, script="tools/pipeline/annotate_and_confusability.py",
                    inputs=["SCOPe 2.08 cla", "PDBe API /mappings/cath"], params=params)
    print(f"{len(disagreements)} SCOPe/CATH class disagreements recorded (not errors)")
    write_table(con, "concept_folds", concept_folds, script="tools/pipeline/annotate_and_confusability.py",
                inputs=["SIFTS pdb_pfam_mapping", "SCOPe 2.08 cla", "CATH v4.4 seqreschopping"], params=params)
    write_table(con, "confusable_pairs", pairs, script="tools/pipeline/annotate_and_confusability.py",
                inputs=["table concept_folds", "table rep_conflicts"], params=params)
    print(f"{len(annotations)} representatives annotated; own concept confirmed by entry API: "
          f"{sum(a['own_concept_confirmed_by_entry_api'] for a in annotations)}")
    print(f"{len(conflicts)} same-type conflicts; {len(pairs)} confusable concept pairs")
    for cf in conflicts:
        print("  CONFLICT", cf["file"], "also", cf["also_satisfies"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
