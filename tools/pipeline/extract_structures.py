"""Download mmCIF files for the representatives and cut out the shown region.

For every row of `representative_candidates`:
  1. mmCIF from RCSB (cached in input/structures/mmcif/, SHA-256 recorded);
  2. residue segments: from the candidate row, or for CATH-architecture rows from the PDBe
     SIFTS API (author numbering, insertion codes);
  3. model 1 only; hydrogens, waters and alternate conformers (first kept) removed;
  4. residues of the segment(s) in author numbering, in chain order; only the ions the curation
     file lists for the concept (metals: [ZN]/[CA]) within 3.0 A of the kept atoms are kept;
  5. secondary-structure records are NOT written, so the viewer assigns secondary structure
     the same way for every structure (no answer can differ by annotation source);
  6. checks: chain present, boundary residues present, observed fraction >= 0.85,
     chain breaks counted (C-N > 2.0 A), minimum length, chain count for assemblies.
Output: output/data/structures/<concept>__<pdb>_<chain>.cif and table `representatives`.
"""
from __future__ import annotations

import difflib
import gzip
import json
import sys
from pathlib import Path

import gemmi
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, cached_get, connect, get_json, sha256_bytes, write_table  # noqa: E402

MMCIF_DIR = ROOT / "input" / "structures" / "mmcif"
OUT = ROOT / "output" / "data" / "structures"
PDBE = "https://www.ebi.ac.uk/pdbe/api"
KEEP_PER_CONCEPT = 4


def fetch_mmcif(pdb: str) -> tuple[Path, str]:
    MMCIF_DIR.mkdir(parents=True, exist_ok=True)
    path = MMCIF_DIR / f"{pdb}.cif.gz"
    if not path.exists():
        data = cached_get("rcsb_files", f"https://files.rcsb.org/download/{pdb.upper()}.cif.gz",
                          min_interval=0.2)
        gzip.decompress(data)  # refuse a truncated archive before it is stored
        path.write_bytes(data)
    return path, sha256_bytes(path.read_bytes())


def cath_segments(pdb: str, domain: str) -> list[dict] | None:
    js = get_json("pdbe_api", f"{PDBE}/mappings/cath/{pdb}", allow_404=True)
    if not js:
        return None
    segs = []
    for code, rec in js[pdb]["CATH"].items():
        for m in rec["mappings"]:
            if m["domain"] == domain:
                segs.append({"chain": m["chain_id"], "start": m["start"]["author_residue_number"],
                             "start_ins": m["start"]["author_insertion_code"].strip(),
                             "end": m["end"]["author_residue_number"],
                             "end_ins": m["end"]["author_insertion_code"].strip(), "segment_id": m["segment_id"]})
    return sorted(segs, key=lambda s: s["segment_id"]) or None


def seq_key(res: gemmi.Residue) -> tuple[int, str]:
    return res.seqid.num, res.seqid.icode.strip()


def select_segment(chain: gemmi.Chain, seg: dict) -> tuple[list[gemmi.Residue], list[str]]:
    poly = [r for r in chain if r.entity_type == gemmi.EntityType.Polymer]
    notes = []
    if seg.get("start") is None:
        return poly, notes
    keys = [seq_key(r) for r in poly]
    s, e = (seg["start"], seg.get("start_ins", "")), (seg["end"], seg.get("end_ins", ""))
    if s in keys:
        i = keys.index(s)
    else:
        i = next((k for k, kk in enumerate(keys) if kk[0] >= s[0]), None)
        notes.append(f"start {s} not observed; first observed residue used")
    if e in keys:
        j = keys.index(e)
    else:
        j = max((k for k, kk in enumerate(keys) if kk[0] <= e[0]), default=None)
        notes.append(f"end {e} not observed; last observed residue used")
    if i is None or j is None or j < i:
        return [], notes + ["segment not found"]
    return poly[i:j + 1], notes


def chain_breaks(residues: list[gemmi.Residue]) -> int:
    n = 0
    for a, b in zip(residues, residues[1:]):
        c, nn = a.find_atom("C", "*"), b.find_atom("N", "*")
        if c is None or nn is None or c.pos.dist(nn.pos) > 2.0:
            n += 1
    return n


def main() -> int:
    con = connect()
    rows = [dict(zip([d[0] for d in cur.description], r)) for cur in [con.execute(
        "SELECT * FROM representative_candidates ORDER BY concept_id, rank")] for r in cur.fetchall()]
    OUT.mkdir(parents=True, exist_ok=True)
    curation = yaml.safe_load((ROOT / "tools/curation/structure_concepts.yaml").read_text())
    keep_metals = {c["id"]: set(c.get("metals", [])) for c in curation["concepts"]}
    forbid_metals = {c["id"]: set(c.get("forbid_metals", [])) for c in curation["concepts"]}
    concept_type = {c["id"]: c["type"] for c in curation["concepts"]}
    out = []
    passed: dict[str, int] = {}
    for r in rows:
        if passed.get(r["concept_id"], 0) >= KEEP_PER_CONCEPT:
            continue
        problems, notes = [], []
        segs = json.loads(r["segments"]) if r["segments"] else None
        if segs is None and r["cath_domain"]:
            segs = cath_segments(r["pdb"], r["cath_domain"])
            if segs is None:
                problems.append("CATH domain segments not found in the PDBe API")
        path, digest = fetch_mmcif(r["pdb"])
        st = gemmi.read_structure(str(path))
        st.setup_entities()
        title = st.info["_struct.title"] if "_struct.title" in st.info else ""
        while len(st) > 1:
            del st[1]
        orig_seq = None
        if segs and segs[0]["chain"] == "*" and segs[0].get("entity_chain"):
            oc = st[0].find_chain(segs[0]["entity_chain"])
            if oc is not None:
                orig_seq = tuple(x.name for x in oc if x.entity_type == gemmi.EntityType.Polymer)
        if segs and segs[0]["chain"] == "*" and st.assemblies:
            # Biological assembly 1 from the entry's own operators (pdbx_struct_assembly),
            # built before any clean-up because the operators refer to every subchain.
            asm_name = f"{st.assemblies[0].name} ({st.assemblies[0].oligomeric_details or 'n/a'})"
            asm_model = gemmi.make_assembly(st.assemblies[0], st[0], gemmi.HowToNameCopiedChain.AddNumber)
            del st[0]
            st.add_model(asm_model)
            notes.append(f"biological assembly {asm_name}")
        elif segs and segs[0]["chain"] == "*":
            notes.append("no assembly record; asymmetric unit used")
        st.remove_hydrogens()
        st.remove_waters()
        st.remove_alternative_conformations()
        model = st[0]
        assembly = bool(segs and segs[0]["chain"] == "*")
        kept_chains: list[tuple[str, list[gemmi.Residue]]] = []
        if assembly:
            # only chains similar in sequence to the classified chain (>= 0.6 SequenceMatcher ratio):
            # no DNA, no partner proteins; collagen-model chains may differ slightly
            for ch in model:
                poly = [x for x in ch if x.entity_type == gemmi.EntityType.Polymer]
                similar = orig_seq is None or difflib.SequenceMatcher(
                    None, [x.name for x in poly], list(orig_seq), autojunk=False).ratio() >= 0.6
                if len(poly) >= 5 and similar:
                    kept_chains.append((ch.name, poly))
            if orig_seq is None:
                problems.append("classified chain not found; cannot restrict the assembly to it")
        elif segs:
            by_chain: dict[str, list[gemmi.Residue]] = {}
            expected = 0
            internal_breaks = 0
            for seg in segs:
                ch = model.find_chain(seg["chain"])
                if ch is None:
                    problems.append(f"chain {seg['chain']} not in model 1")
                    continue
                sel, n = select_segment(ch, seg)
                notes += n
                if not sel:
                    problems.append(f"segment {seg} has no observed residues")
                by_chain.setdefault(ch.name, []).extend(sel)
                internal_breaks += chain_breaks(sel)
                if sel:   # span in label_seq numbering: counts unobserved residues, immune to insertion codes
                    expected += sel[-1].label_seq - sel[0].label_seq + 1 if sel[0].label_seq and sel[-1].label_seq else len(sel)
            kept_chains = list(by_chain.items())
        n_res = sum(len(s) for _, s in kept_chains)
        if assembly or not segs:
            expected = 0
            internal_breaks = 0
        observed_fraction = (n_res / expected) if expected else 1.0
        if expected and observed_fraction < 0.85:
            problems.append(f"only {n_res} of {expected} residues observed ({observed_fraction:.2f})")
        # junctions between segments of a discontinuous domain count as breaks too
        breaks = sum(chain_breaks(s) for _, s in kept_chains)
        if r["concept_id"] == "fold_collagen_triple_helix":
            if len(kept_chains) != 3:
                problems.append(f"collagen model needs 3 chains, has {len(kept_chains)}")
            if any(len(s) < 18 for _, s in kept_chains):
                problems.append("collagen model chains shorter than 18 residues")
        if r["concept_id"] == "fold_parallel_coiled_coil":
            if len(kept_chains) < 2:
                problems.append(f"coiled coil needs >= 2 chains, has {len(kept_chains)}")
            # parallel: every chain's N->C CA vector points the same way as the first chain's
            vecs = []
            for _, res in kept_chains:
                cas = [x.find_atom("CA", "*") for x in res]
                cas = [a for a in cas if a is not None]
                if len(cas) >= 2:
                    vecs.append(cas[-1].pos - cas[0].pos)
            if any(v.dot(vecs[0]) <= 0 for v in vecs[1:]):
                problems.append("coiled-coil chains are not all parallel")
        if not assembly and n_res < 20 and concept_type.get(r["concept_id"]) != "structural_motif":
            problems.append(f"too short: {n_res} residues")
        if internal_breaks > 1:   # junctions of discontinuous domains are not counted here
            problems.append(f"{internal_breaks} chain breaks inside segments (more than 1)")

        # build the output structure
        new = gemmi.Structure()
        new.cell, new.spacegroup_hm = st.cell, st.spacegroup_hm
        new_model = gemmi.Model("1")
        for name, residues in kept_chains:
            ch = gemmi.Chain(name)
            for res in residues:
                ch.add_residue(res)
            new_model.add_chain(ch)
        ns = gemmi.NeighborSearch(new_model, st.cell, 5).populate()
        metals = []
        for ch in model:
            for res in ch:
                if res.name in forbid_metals.get(r["concept_id"], set()) and len(res) == 1 \
                        and ns.find_atoms(res[0].pos, "\0", radius=3.0):
                    problems.append(f"{res.name} bound to the domain, which the concept excludes")
        for ch in model:
            for res in ch:
                if res.name in keep_metals.get(r["concept_id"], set()) and len(res) == 1 and ns.find_atoms(res[0].pos, "\0", radius=3.0):
                    target = new_model.find_last_chain(ch.name)
                    if target is None:
                        target = new_model.add_chain(gemmi.Chain(ch.name))
                    target.add_residue(res)
                    metals.append(res.name)
        new.add_model(new_model)
        new.setup_entities()
        new.name = r["pdb"].upper()
        new.info["_struct.title"] = title
        fname = f"{r['concept_id']}__{r['pdb']}_{r['chain'].replace('*', 'all')}_{r['rank']}.cif"
        groups = gemmi.MmcifOutputGroups(True)
        groups.struct_conf = False
        groups.struct_sheet = False
        doc = new.make_mmcif_document(groups)
        doc.write_file(str(OUT / fname))
        # Context for motifs: the surrounding residues of the same chain, written to a second file
        # that the viewer draws muted and transparent behind the motif.
        context_file = None
        ctx = json.loads(r["context_segments"]) if r.get("context_segments") else None
        if ctx and not problems:
            cst = gemmi.Structure()
            cst.cell, cst.spacegroup_hm = st.cell, st.spacegroup_hm
            cmodel = gemmi.Model("1")
            for seg in ctx:
                ch = model.find_chain(seg["chain"])
                if ch is None:
                    continue
                poly = [x for x in ch if x.entity_type == gemmi.EntityType.Polymer
                        and seg["start"] <= x.seqid.num <= seg["end"]]
                cch = gemmi.Chain(seg["chain"])
                for x in poly:
                    cch.add_residue(x)
                cmodel.add_chain(cch)
            cst.add_model(cmodel)
            cst.setup_entities()
            context_file = fname.replace(".cif", "__context.cif")
            cst.make_mmcif_document(groups).write_file(str(OUT / context_file))
        out.append({
            "concept_id": r["concept_id"], "rank": r["rank"], "pdb": r["pdb"], "chain": r["chain"],
            "segments": segs, "method": r["method"], "resolution": r["resolution"], "title": title,
            "source": r["source"], "residues": n_res, "expected_residues": expected,
            "observed_fraction": round(observed_fraction, 3), "chain_breaks": breaks,
            "chains_kept": [c for c, _ in kept_chains], "metals": metals, "file": fname, "context_file": context_file,
            "file_sha256": sha256_bytes((OUT / fname).read_bytes()), "source_mmcif_sha256": digest,
            "source_url": f"https://files.rcsb.org/download/{r['pdb'].upper()}.cif.gz",
            "license": "PDB data: CC0 1.0 (wwPDB)", "notes": notes,
            "problems": problems, "status": "rejected" if problems else "source_verified"})
        if not problems:
            passed[r["concept_id"]] = passed.get(r["concept_id"], 0) + 1
        flag = "OK " if not problems else "REJ"
        print(f"{flag} {fname:55s} {n_res:4d} res, obs {observed_fraction:.2f}, breaks {breaks}, "
              f"metals {','.join(metals) or '-'} {('; '.join(problems)) if problems else ''}", flush=True)
    write_table(con, "representatives", out, script="tools/pipeline/extract_structures.py",
                inputs=["table representative_candidates", "RCSB mmCIF files (input/structures/mmcif)",
                        "PDBe API /mappings/cath"], params={"metal_radius_A": 3.0, "min_observed": 0.85})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
