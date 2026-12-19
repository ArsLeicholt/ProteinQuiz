"""Choose representative structures for every structure-level concept.

Representatives come from the classification databases, never from memory:
  class / fold     SCOPe 2.08 domains in the ASTRAL 40 % identity subset (diverse by design),
                   one per superfamily first, best resolution first
  architecture     CATH v4.4 domains of that architecture, one per topology first
  domain (Pfam)    SIFTS Pfam mappings, one per UniProt accession, best resolution first;
                   instance length 0.8-1.25 x the family median (no fragments)
  repeat domain    runs of >= min_copies Pfam hits on one chain, neighbours <= max_gap apart

Every concept criterion is checked against the database's own name for it (expected_name /
expected_names in the curation file); a mismatch rejects the concept.

Outputs (tools/data_protein_quiz.sqlite): concept_checks, representative_candidates.
"""
from __future__ import annotations

import gzip
import re
import sys
from collections import defaultdict
from pathlib import Path

import polars as pl
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, connect, write_table  # noqa: E402

DB = ROOT / "input" / "databases"
CURATION = ROOT / "tools" / "curation" / "structure_concepts.yaml"
MAX_REPS = 8  # candidates; extraction keeps the first 4 that pass
MAX_RES_XRAY = 2.5
SEGMENT_RE = re.compile(r"^([^:]+):(?:(-?\d+[A-Za-z]?)-(-?\d+[A-Za-z]?))?$")


def split_resnum(s: str) -> tuple[int, str]:
    m = re.fullmatch(r"(-?\d+)([A-Za-z]?)", s)
    return int(m.group(1)), m.group(2)


def load_entries() -> dict[str, dict]:
    """PDB id (lower case) -> {'res': float|None, 'type': prot/..., 'method': ...}."""
    out: dict[str, dict] = {}
    for line in open(DB / "wwpdb" / "pdb_entry_type.txt"):
        pid, typ, method = line.split()
        out[pid.lower()] = {"type": typ, "method": method, "res": None}
    started = False
    for line in open(DB / "wwpdb" / "resolu.idx"):
        if line.startswith("------"):
            started = True
            continue
        if started and ";" in line:
            pid, res = [x.strip() for x in line.split(";")]
            if pid.lower() in out and res:
                r = float(res)
                out[pid.lower()]["res"] = r if r > 0 else None
    return out


def quality_key(e: dict) -> tuple:
    """Sort key: diffraction <= MAX_RES first (by resolution), then EM, then NMR."""
    if e["method"] == "diffraction" and e["res"] is not None and e["res"] <= MAX_RES_XRAY:
        return (0, e["res"])
    if e["method"] == "EM" and e["res"] is not None and e["res"] <= 3.5:
        return (1, e["res"])
    if e["method"] == "NMR":
        return (2, 0.0)
    return (9, 99.0)


def load_scope():
    des = {}
    for line in open(DB / "scope" / "dir.des.scope.2.08-stable.txt"):
        if line.startswith("#"):
            continue
        sunid, level, sccs, sid, desc = line.rstrip("\n").split("\t")
        if level in ("cl", "cf", "sf"):
            des[(level, sccs)] = desc
    astral40 = set()
    for line in open(DB / "scope" / "astral-scopedom-seqres-gd-sel-gs-bib-40-2.08.fa"):
        if line.startswith(">"):
            astral40.add(line[1:].split()[0])
    cla = []
    for line in open(DB / "scope" / "dir.cla.scope.2.08-stable.txt"):
        if line.startswith("#"):
            continue
        sid, pdb, region, sccs, px, hier = line.rstrip("\n").split("\t")
        cla.append({"sid": sid, "pdb": pdb.lower(), "region": region, "sccs": sccs})
    return des, astral40, cla


def parse_scope_region(region: str) -> list[dict] | None:
    segs = []
    for part in region.split(","):
        m = SEGMENT_RE.match(part.strip())
        if not m:
            return None
        chain, a, b = m.groups()
        if a is None:
            segs.append({"chain": chain, "start": None, "end": None})
        else:
            (sa, ia), (sb, ib) = split_resnum(a), split_resnum(b)
            segs.append({"chain": chain, "start": sa, "start_ins": ia, "end": sb, "end_ins": ib})
    return segs


def load_cath():
    names = {}
    for line in open(DB / "cath" / "cath-names.txt"):
        if line.startswith("#"):
            continue
        code, rest = line.split(None, 1)
        names[code] = rest.split(":", 1)[1].strip() if ":" in rest else ""
    doms = []
    for line in open(DB / "cath" / "cath-domain-list.txt"):
        if line.startswith("#"):
            continue
        f = line.split()
        doms.append({"domain": f[0], "pdb": f[0][:4].lower(), "chain": f[0][4:-2],
                     "C": f[1], "A": f[2], "T": f[3], "H": f[4], "length": int(f[10]),
                     "res": float(f[11])})
    return names, doms


def pfam_table() -> pl.DataFrame:
    return (pl.scan_csv(DB / "sifts" / "pdb_pfam_mapping.tsv.gz", separator="\t", skip_rows=1,
                        infer_schema=False)
            .select(pl.col("PDB").str.to_lowercase().alias("pdb"), pl.col("CHAIN").alias("chain"),
                    pl.col("PFAM_ACCESSION").alias("pfam"), pl.col("PFAM_NAME").alias("pfam_name"),
                    pl.col("AUTH_PDBRES_START").alias("s"), pl.col("AUTH_PDBRES_START_INS_CODE").alias("si"),
                    pl.col("AUTH_PDBRES_END").alias("e"), pl.col("AUTH_PDBRES_END_INS_CODE").alias("ei"),
                    pl.col("UNIPROT_ACCESSION").alias("uniprot"),
                    pl.col("PDB_START").cast(pl.Int64).alias("seq_s"), pl.col("PDB_END").cast(pl.Int64).alias("seq_e"))
            .collect())


MMCIF_DIR = ROOT / "input" / "structures" / "mmcif"


def ss_element_candidates(crit: dict, entries: dict) -> list[dict]:
    """Helices, strands or hairpins from the deposited struct_conf / struct_sheet records of the
    mmCIF files already downloaded (X-ray <= 2.0 A only). One element per entry and chain."""
    import gemmi
    out = []
    kind = crit["ss_element"]
    for path in sorted(MMCIF_DIR.glob("*.cif.gz")):
        pdb = path.name[:4]
        e = entries.get(pdb)
        if not e or e["method"] != "diffraction" or e["res"] is None or e["res"] > 2.0:
            continue
        block = gemmi.cif.read(str(path)).sole_block()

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
        found = None
        if kind == "alpha_helix":
            for ch, b, en, cls in table("_struct_conf.", ["beg_auth_asym_id", "beg_auth_seq_id", "end_auth_seq_id",
                                                           "pdbx_PDB_helix_class"]):
                b, en = num(b), num(en)
                if b is not None and en is not None and cls == "1" and crit["min_len"] <= en - b + 1 <= crit["max_len"]:
                    found = (ch, b, en)
                    break
        else:
            ranges = {(sh, rid): (ch, num(b), num(en)) for sh, rid, ch, b, en in table(
                "_struct_sheet_range.", ["sheet_id", "id", "beg_auth_asym_id", "beg_auth_seq_id", "end_auth_seq_id"])}
            if kind == "beta_strand":
                # a strand that forms a hairpin with a neighbour would show that hairpin in its
                # context, making "beta hairpin" a second defensible answer: skip those
                in_hairpin = set()
                for sh, r1, r2, sense in table("_struct_sheet_order.", ["sheet_id", "range_id_1", "range_id_2", "sense"]):
                    a, b2 = ranges.get((sh, r1)), ranges.get((sh, r2))
                    if sense == "anti-parallel" and a and b2 and None not in (a[1], a[2], b2[1], b2[2]):
                        first, second = sorted([a, b2], key=lambda x: x[1])
                        if second[1] - first[2] - 1 <= 8:
                            in_hairpin |= {(sh, r1), (sh, r2)}
                for (sh, rid), (ch, b, en) in sorted(ranges.items()):
                    if (sh, rid) in in_hairpin:
                        continue
                    if b is not None and en is not None and crit["min_len"] <= en - b + 1 <= crit["max_len"]:
                        found = (ch, b, en)
                        break
            else:   # hairpin: adjacent antiparallel strands in one sheet joined by a short loop
                for sh, r1, r2, sense in table("_struct_sheet_order.", ["sheet_id", "range_id_1", "range_id_2", "sense"]):
                    if sense != "anti-parallel":
                        continue
                    a, b2 = ranges.get((sh, r1)), ranges.get((sh, r2))
                    if not a or not b2 or a[0] != b2[0] or None in (a[1], a[2], b2[1], b2[2]):
                        continue
                    first, second = sorted([a, b2], key=lambda x: x[1])
                    loop = second[1] - first[2] - 1
                    lens = [first[2] - first[1] + 1, second[2] - second[1] + 1]
                    if 2 <= loop <= crit["max_loop"] and all(crit["min_len"] <= n <= crit["max_len"] for n in lens):
                        found = (first[0], first[1], second[2])
                        break
        if found:
            ch, b, en = found
            out.append({"pdb": pdb, "chain": ch, "group": pdb,
                        "segments": [{"chain": ch, "start": b, "start_ins": "", "end": en, "end_ins": ""}],
                        "source": f"deposited {kind.replace('_', ' ')} record, {pdb.upper()} chain {ch} {b}-{en}"})
    return out


def pick_diverse(cands: list[dict], group_key: str, entries: dict) -> list[dict]:
    """Best-quality candidate per group first (round-robin over groups), distinct PDB entries."""
    groups: dict[str, list[dict]] = defaultdict(list)
    for c in sorted(cands, key=lambda c: (quality_key(entries[c["pdb"]]), c["pdb"], c["chain"])):
        groups[c[group_key]].append(c)
    order = sorted(groups, key=lambda g: quality_key(entries[groups[g][0]["pdb"]]))
    out, used_pdb = [], set()
    rnd = 0
    while len(out) < MAX_REPS and any(len(groups[g]) > rnd for g in order):
        for g in order:
            if len(out) >= MAX_REPS:
                break
            for c in groups[g][rnd:rnd + 1]:
                if c["pdb"] not in used_pdb:
                    out.append(c)
                    used_pdb.add(c["pdb"])
        rnd += 1
    return out


def main() -> int:
    cur = yaml.safe_load(CURATION.read_text())
    entries = load_entries()
    scope_des, astral40, scope_cla = load_scope()
    cath_names, cath_doms = load_cath()
    pf = pfam_table()

    checks, reps = [], []

    def usable(pdb: str) -> bool:
        e = entries.get(pdb)
        return e is not None and e["type"] == "prot" and quality_key(e)[0] < 9

    for c in cur["concepts"]:
        crit = c["criterion"]
        cid = c["id"]
        cands: list[dict] = []
        if "scope_class" in crit or "scope_fold" in crit:
            level, code = ("cl", crit["scope_class"]) if "scope_class" in crit else ("cf", crit["scope_fold"])
            db_name = scope_des.get((level, code))
            ok = db_name == crit["expected_name"]
            checks.append({"concept_id": cid, "check": "criterion_name", "passed": int(ok),
                           "detail": f"SCOPe {code}: database '{db_name}' vs expected '{crit['expected_name']}'"})
            prefix = code + "."
            in_astral = [d for d in scope_cla if d["sccs"].startswith(prefix) and d["sid"] in astral40]
            # ASTRAL 40 % sets contain classes a-g only; other classes fall back to all domains
            pool = in_astral or [d for d in scope_cla if d["sccs"].startswith(prefix)]
            restrict = crit.get("restrict_to")
            if restrict:   # canonical members only; prefix match at a dot boundary
                pool = [d for d in pool if any(d["sccs"] == r or d["sccs"].startswith(r + ".") for r in restrict)]
            assembly = "biological assembly" in c.get("display_note", "") or \
                "all three chains" in c.get("display_note", "")
            for d in pool:
                if not usable(d["pdb"]):
                    continue
                segs = parse_scope_region(d["region"])
                if not segs:
                    continue
                if assembly:   # remember the classified chain: only copies of its sequence are shown
                    segs = [{"chain": "*", "start": None, "end": None, "entity_chain": segs[0]["chain"]}]
                group = d["sccs"].rsplit(".", 2)[0] if "scope_class" in crit else ".".join(d["sccs"].split(".")[:3])
                if not in_astral:
                    group = d["pdb"]
                cands.append({"pdb": d["pdb"], "chain": segs[0]["chain"], "segments": segs,
                              "group": group, "source": f"SCOPe 2.08 {d['sid']} {d['sccs']}"})
        elif "cath_architecture" in crit:
            code = crit["cath_architecture"]
            db_name = cath_names.get(code)
            ok = db_name == crit["expected_name"]
            checks.append({"concept_id": cid, "check": "criterion_name", "passed": int(ok),
                           "detail": f"CATH {code}: database '{db_name}' vs expected '{crit['expected_name']}'"})
            C, A = code.split(".")
            for d in cath_doms:
                if d["C"] == C and d["A"] == A and usable(d["pdb"]) and 0 < d["res"] <= 2.0 \
                        and 60 <= d["length"] <= 300:
                    cands.append({"pdb": d["pdb"], "chain": d["chain"], "segments": None,
                                  "cath_domain": d["domain"], "group": f"{C}.{A}.{d['T']}",
                                  "source": f"CATH v4.4 {d['domain']} {C}.{A}.{d['T']}.{d['H']}"})
        elif "pfam" in crit:
            ok = True
            for acc, exp in zip(crit["pfam"], crit["expected_names"]):
                names = pf.filter(pl.col("pfam") == acc)["pfam_name"].unique().to_list()
                this_ok = names == [exp]
                ok &= this_ok
                checks.append({"concept_id": cid, "check": "criterion_name", "passed": int(this_ok),
                               "detail": f"Pfam {acc}: SIFTS names {names} vs expected '{exp}'"})
            rows = pf.filter(pl.col("pfam").is_in(crit["pfam"])).to_dicts()
            rep = crit.get("repeat")
            if rep:
                by_chain = defaultdict(list)
                for r in rows:
                    by_chain[(r["pdb"], r["chain"])].append(r)
                for (pdb, chain), hits in by_chain.items():
                    hits = [h for h in hits if h["s"] is not None and h["e"] is not None]
                    if not usable(pdb) or not hits:
                        continue
                    hits.sort(key=lambda r: r["seq_s"])
                    run = [hits[0]]
                    runs = []
                    for h in hits[1:]:
                        if h["seq_s"] - run[-1]["seq_e"] <= rep["max_gap"]:
                            run.append(h)
                        else:
                            runs.append(run)
                            run = [h]
                    runs.append(run)
                    best = max(runs, key=len)
                    if len(best) >= rep["min_copies"]:
                        cands.append({"pdb": pdb, "chain": chain, "group": best[0]["uniprot"],
                                      "segments": [{"chain": chain, "start": int(best[0]["s"]),
                                                    "start_ins": (best[0]["si"] or "").strip(),
                                                    "end": int(best[-1]["e"]), "end_ins": (best[-1]["ei"] or "").strip()}],
                                      "copies": len(best),
                                      "source": f"SIFTS Pfam {crit['pfam'][0]} x{len(best)}"})
            else:
                lengths = sorted(r["seq_e"] - r["seq_s"] + 1 for r in rows)
                med = lengths[len(lengths) // 2] if lengths else 0
                for r in rows:
                    n = r["seq_e"] - r["seq_s"] + 1
                    if r["s"] is None or r["e"] is None:   # boundary residue not observed
                        continue
                    if not usable(r["pdb"]) or not (0.8 * med <= n <= 1.25 * med):
                        continue
                    cands.append({"pdb": r["pdb"], "chain": r["chain"], "group": r["uniprot"],
                                  "segments": [{"chain": r["chain"], "start": int(r["s"]), "start_ins": (r["si"] or "").strip(),
                                                "end": int(r["e"]), "end_ins": (r["ei"] or "").strip()}],
                                  "source": f"SIFTS Pfam {r['pfam']} {r['pfam_name']} (median length {med})"})
        elif "ss_element" in crit:
            ok = True
            checks.append({"concept_id": cid, "check": "criterion_name", "passed": 1,
                           "detail": f"deposited secondary-structure records ({crit['expected_name']})"})
            cands = ss_element_candidates(crit, entries)
        else:
            raise ValueError(f"{cid}: unknown criterion {crit}")

        picked = pick_diverse(cands, "group", entries) if ok else []
        checks.append({"concept_id": cid, "check": "candidates_found", "passed": int(len(picked) > 0),
                       "detail": f"{len(cands)} candidates, {len(picked)} picked"})
        for i, p in enumerate(picked):
            e = entries[p["pdb"]]
            pad = c.get("context")
            context = None
            if pad and p["segments"] and p["segments"][0].get("start") is not None:
                context = [{"chain": sg["chain"], "start": sg["start"] - pad, "start_ins": "",
                            "end": sg["end"] + pad, "end_ins": ""} for sg in p["segments"]]
            reps.append({"concept_id": cid, "rank": i + 1, "pdb": p["pdb"], "chain": p["chain"],
                         "segments": p["segments"], "context_segments": context, "cath_domain": p.get("cath_domain"),
                         "copies": p.get("copies"), "group_key": p["group"], "method": e["method"],
                         "resolution": e["res"], "source": p["source"]})
        print(f"{cid:28s} {'OK ' if ok else 'BAD'} {len(cands):6d} candidates -> "
              + ", ".join(f"{p['pdb']}{p['chain']}" for p in picked))

    con = connect()
    write_table(con, "concept_checks", checks, script="tools/pipeline/select_representatives.py",
                inputs=[str(CURATION.relative_to(ROOT)), "input/databases/{sifts,scope,cath,wwpdb}"],
                params={"max_reps": MAX_REPS, "max_res_xray": MAX_RES_XRAY})
    write_table(con, "representative_candidates", reps, script="tools/pipeline/select_representatives.py",
                inputs=[str(CURATION.relative_to(ROOT)), "input/databases/{sifts,scope,cath,wwpdb}"],
                params={"max_reps": MAX_REPS, "max_res_xray": MAX_RES_XRAY})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
