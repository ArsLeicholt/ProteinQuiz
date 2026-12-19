"""Build the verified amino acid table and depictions.

Inputs : tools/curation/amino_acids.yaml, PubChem PUG-REST / PUG-View (cached under
         input/databases/pubchem/), NCBI translation table 1 and the Kyte-Doolittle scale
         (both from Biopython).
Outputs: table `amino_acids` and `amino_acid_checks` in tools/data_protein_quiz.sqlite,
         output/data/amino_acids/<id>_neutral.svg, <id>_zwitterion.svg, <id>_3d.sdf.

Every check that fails sets the entry's status to "rejected" and is written to
`amino_acid_checks`; nothing is dropped silently.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml
from Bio.Data import CodonTable
from Bio.SeqUtils.ProtParamData import kd as KYTE_DOOLITTLE
from rdkit import Chem, rdBase
from rdkit.Chem import AllChem, rdCIPLabeler, rdDepictor, rdMolDescriptors
from rdkit.Chem.Draw import rdMolDraw2D

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, SEED, connect, get_json, cached_get, quote, sha256_bytes, write_table  # noqa: E402

CURATION = ROOT / "tools" / "curation" / "amino_acids.yaml"
OUT = ROOT / "output" / "data" / "amino_acids"
PUG = "https://pubchem.ncbi.nlm.nih.gov/rest/pug"
PUG_VIEW = "https://pubchem.ncbi.nlm.nih.gov/rest/pug_view"

# Backbone template used to orient every 2D drawing the same way: N-CA-C(=O)O.
BACKBONE = Chem.MolFromSmarts("[NX3,NX4+]-[CX4]-[CX3](=[OX1])-[OX2H1,OX1-]")


def pubchem_record(query: str) -> dict:
    cids = get_json("pubchem", f"{PUG}/compound/name/{quote(query)}/cids/JSON")["IdentifierList"]["CID"]
    cid = cids[0]
    props = get_json(
        "pubchem",
        f"{PUG}/compound/cid/{cid}/property/Title,IUPACName,MolecularFormula,MolecularWeight,"
        f"SMILES,ConnectivitySMILES,InChI,InChIKey/JSON")["PropertyTable"]["Properties"][0]
    xrefs = get_json("pubchem", f"{PUG}/compound/cid/{cid}/xrefs/RegistryID/JSON", allow_404=True)
    reg = xrefs["InformationList"]["Information"][0].get("RegistryID", []) if xrefs else []
    chebi = sorted({r for r in reg if re.fullmatch(r"CHEBI:\d+", r)}, key=lambda s: int(s.split(":")[1]))
    sdf3d = cached_get("pubchem", f"{PUG}/compound/cid/{cid}/record/SDF?record_type=3d", allow_404=True)
    view = get_json("pubchem", f"{PUG_VIEW}/data/compound/{cid}/JSON?heading=Dissociation+Constants",
                    allow_404=True)
    return {"cid": cid, "all_cids_for_name": cids, "props": props, "chebi": chebi,
            "sdf3d": sdf3d, "dissociation": parse_dissociation(view)}


def parse_dissociation(view: dict | None) -> list[dict]:
    """Return every 'Dissociation Constants' string PubChem shows, with its reference number."""
    if not view:
        return []
    out = []
    refs = {r["ReferenceNumber"]: r for r in view.get("Record", {}).get("Reference", [])}

    def walk(sections):
        for s in sections:
            for info in s.get("Information", []):
                for swm in info.get("Value", {}).get("StringWithMarkup", []):
                    ref = refs.get(info.get("ReferenceNumber"), {})
                    out.append({"text": swm["String"], "source": ref.get("SourceName", ""),
                                "source_id": ref.get("SourceID", ""), "url": ref.get("URL", ""),
                                "reference": info.get("Reference", [])})
            walk(s.get("Section", []))
    walk(view.get("Record", {}).get("Section", []))
    return out


def alpha_carbon_cip(mol: Chem.Mol) -> tuple[str, dict]:
    rdCIPLabeler.AssignCIPLabels(mol)
    labels = {a.GetIdx(): a.GetProp("_CIPCode") for a in mol.GetAtoms() if a.HasProp("_CIPCode")}
    match = mol.GetSubstructMatch(BACKBONE)
    if not match:
        raise ValueError("no amino acid backbone found")
    return labels.get(match[1], "none"), labels


def zwitterion(mol: Chem.Mol, side_chain_charge: str) -> Chem.Mol:
    """Free amino acid as drawn at pH ~7: alpha-NH3+ and alpha-COO-. Side chains: Asp/Glu COO-,
    Lys NH3+, Arg guanidinium+, everything else as in the PubChem record (His drawn neutral,
    pKa about 6). Only formal charges and H counts change; the skeleton is the record's."""
    rw = Chem.RWMol(Chem.Mol(mol))
    n, ca, c, o_dbl, o_h = rw.GetSubstructMatch(BACKBONE)
    changed = [n, o_h]
    rw.GetAtomWithIdx(n).SetFormalCharge(1)
    rw.GetAtomWithIdx(o_h).SetFormalCharge(-1)
    if side_chain_charge == "acid":   # the other carboxyl: any COOH not in the backbone
        for m in rw.GetSubstructMatches(Chem.MolFromSmarts("[CX3](=O)[OX2H1]")):
            if m[2] != o_h:
                rw.GetAtomWithIdx(m[2]).SetFormalCharge(-1)
                changed.append(m[2])
    elif side_chain_charge == "lys":
        for m in rw.GetSubstructMatches(Chem.MolFromSmarts("[NX3;H2;!$(N-C-C(=O))]")):
            rw.GetAtomWithIdx(m[0]).SetFormalCharge(1)
            changed.append(m[0])
    elif side_chain_charge == "arg":
        m = rw.GetSubstructMatch(Chem.MolFromSmarts("[NX3]C(=[NX2])[NX3]"))
        rw.GetAtomWithIdx(m[2]).SetFormalCharge(1)  # protonate the imine N
        changed.append(m[2])
    for i in changed:
        a = rw.GetAtomWithIdx(i)
        a.SetNoImplicit(False)
        a.SetNumExplicitHs(0)
    out = rw.GetMol()
    Chem.SanitizeMol(out)
    return out


def draw(mol: Chem.Mol, path: Path) -> None:
    """One drawing convention for all: RDKit CoordGen, backbone N-CA-C horizontal, CA wedges,
    black atoms except heteroatom labels in RDKit's default CPK colours, fixed size and font."""
    rdDepictor.SetPreferCoordGen(True)
    m = Chem.Mol(mol)
    rdDepictor.Compute2DCoords(m)
    match = m.GetSubstructMatch(BACKBONE)
    if match:
        conf = m.GetConformer()
        import math
        p_n, p_c = conf.GetAtomPosition(match[0]), conf.GetAtomPosition(match[2])
        ang = math.atan2(p_c.y - p_n.y, p_c.x - p_n.x)
        cos, sin = math.cos(-ang), math.sin(-ang)
        for i in range(m.GetNumAtoms()):
            p = conf.GetAtomPosition(i)
            conf.SetAtomPosition(i, (p.x * cos - p.y * sin, p.x * sin + p.y * cos, 0))
        # side chain up: if the CB (or ring atom) lies below the backbone, mirror vertically
        ca = conf.GetAtomPosition(match[1])
        side = [nb.GetIdx() for nb in m.GetAtomWithIdx(match[1]).GetNeighbors()
                if nb.GetIdx() not in match and nb.GetAtomicNum() > 1]
        if side and conf.GetAtomPosition(side[0]).y < ca.y:
            for i in range(m.GetNumAtoms()):
                p = conf.GetAtomPosition(i)
                conf.SetAtomPosition(i, (p.x, -p.y, 0))
    Chem.AssignChiralTypesFromBondDirs(m)
    Chem.WedgeMolBonds(m, m.GetConformer())
    d = rdMolDraw2D.MolDraw2DSVG(360, 300)
    o = d.drawOptions()
    o.addStereoAnnotation = False
    o.padding = 0.08
    o.clearBackground = False
    o.bondLineWidth = 2
    o.minFontSize = 14
    rdMolDraw2D.PrepareAndDrawMolecule(d, m)
    d.FinishDrawing()
    path.write_text(d.GetDrawingText())


def main() -> int:
    rdBase.DisableLog("rdApp.warning")
    cur = yaml.safe_load(CURATION.read_text())
    pka_src = cur["pka_sources"]
    table1 = CodonTable.unambiguous_rna_by_id[1]
    codons_by_aa: dict[str, list[str]] = {}
    for codon, aa in table1.forward_table.items():
        codons_by_aa.setdefault(aa, []).append(codon)
    OUT.mkdir(parents=True, exist_ok=True)

    rows, checks = [], []
    for e in cur["amino_acids"]:
        rec = pubchem_record(e["query"])
        p = rec["props"]
        problems: list[str] = []
        warnings: list[str] = []

        def check(name: str, ok: bool, detail: str, severity: str = "error") -> None:
            checks.append({"aa_id": e["id"], "check": name, "passed": int(ok), "severity": severity,
                           "detail": detail})
            if not ok:
                (problems if severity == "error" else warnings).append(f"{name}: {detail}")

        mol = Chem.MolFromSmiles(p["SMILES"])
        check("smiles_parses", mol is not None, p["SMILES"])
        if mol is None:
            continue
        rd_formula = rdMolDescriptors.CalcMolFormula(mol)
        check("formula_matches_rdkit", rd_formula == p["MolecularFormula"],
              f"PubChem {p['MolecularFormula']} vs RDKit {rd_formula}")
        alpha, labels = alpha_carbon_cip(mol)
        check("alpha_cip", alpha == e["expected_alpha_cip"],
              f"expected {e['expected_alpha_cip']}, found {alpha}; all {labels}")
        n_stereo = len(Chem.FindMolChiralCenters(mol, includeUnassigned=True, useLegacyImplementation=False))
        check("stereocentres_all_assigned",
              all(v != "?" for _, v in Chem.FindMolChiralCenters(mol, includeUnassigned=True,
                                                                  useLegacyImplementation=False)),
              f"{n_stereo} stereocentres")
        check("chiral_vs_glycine", (n_stereo == 0) == (e["id"] == "gly"), f"{n_stereo} stereocentres")
        check("two_stereocentres_label", ("two_stereocentres" in e["classes"]) == (n_stereo == 2),
              f"{n_stereo} stereocentres")
        check("aromatic_label", ("aromatic" in e["classes"]) ==
              any(a.GetIsAromatic() for a in mol.GetAtoms()), "RDKit aromaticity of the record")
        check("pubchem_3d_conformer", rec["sdf3d"] is not None,
              "PubChem 3D record (an RDKit conformer is computed when it is missing)", "warning")
        check("chebi_xref", bool(rec["chebi"]),
              ",".join(rec["chebi"]) or "no ChEBI id in the PubChem cross-references", "warning")

        codons = sorted(codons_by_aa.get(e["one"], [])) if e["standard"] else []
        if e["standard"]:
            check("codons_from_table1", len(codons) >= 1, ",".join(codons))

        ion = e.get("ionizable")
        pka = None
        if ion:
            src = pka_src[ion["source"]]
            pka = src["values"][e["one"]]
        sc = {"asp": "acid", "glu": "acid", "lys": "lys", "arg": "arg"}.get(e["id"], "none")
        zw = zwitterion(mol, sc)
        draw(mol, OUT / f"{e['id']}_neutral.svg")
        draw(zw, OUT / f"{e['id']}_zwitterion.svg")
        sdf_path = OUT / f"{e['id']}_3d.sdf"
        if rec["sdf3d"]:
            sdf_bytes = rec["sdf3d"]
            conf_src = f"PubChem computed 3D conformer of CID {rec['cid']}"
        else:
            mh = Chem.AddHs(mol)
            ps = AllChem.ETKDGv3()
            ps.randomSeed = SEED
            if AllChem.EmbedMolecule(mh, ps) != 0:
                raise RuntimeError(f"conformer embedding failed for {e['id']}")
            if AllChem.MMFFHasAllMoleculeParams(mh):
                AllChem.MMFFOptimizeMolecule(mh)
            else:
                AllChem.UFFOptimizeMolecule(mh)
            mh.SetProp("_Name", f"{e['name']} RDKit ETKDGv3 conformer seed {SEED} from CID {rec['cid']}")
            sdf_bytes = Chem.MolToMolBlock(mh).encode() + b"$$$$\n"
            conf_src = f"RDKit ETKDGv3 conformer (seed {SEED}) from the SMILES of PubChem CID {rec['cid']}"
        sdf_path.write_bytes(sdf_bytes)
        m3 = Chem.MolFromMolBlock(sdf_bytes.decode(), removeHs=False)
        if m3 is not None:
            Chem.AssignStereochemistryFrom3D(m3)
        check("3d_matches_record", m3 is not None and Chem.MolToInchiKey(m3) == p["InChIKey"],
              "InChIKey of the 3D structure (stereo read from 3D coordinates) vs the record")

        rows.append({
            "id": e["id"], "name": e["name"], "alt_names": e.get("alt_names", []),
            "one_letter": e["one"], "three_letter": e["three"], "standard": int(e["standard"]),
            "pubchem_cid": rec["cid"], "pubchem_title": p["Title"], "iupac_name": p["IUPACName"],
            "formula": p["MolecularFormula"], "molecular_weight": float(p["MolecularWeight"]),
            "smiles": p["SMILES"], "inchikey": p["InChIKey"], "chebi": rec["chebi"],
            "zwitterion_smiles": Chem.MolToSmiles(zw),
            "zwitterion_net_charge": Chem.GetFormalCharge(zw),
            "alpha_cip": alpha, "stereocentres": n_stereo, "cip_labels": labels,
            "classes": e["classes"], "kyte_doolittle": KYTE_DOOLITTLE.get(e["one"]),
            "codons": codons, "recoding": e.get("recoding"),
            "side_chain_group": ion["group"] if ion else None,
            "side_chain_acid_base": ion["type"] if ion else None,
            "side_chain_pka_peptide": pka, "side_chain_pka_source": ion["source"] if ion else None,
            "free_aa_dissociation_pubchem": rec["dissociation"],
            "svg_neutral": f"{e['id']}_neutral.svg", "svg_zwitterion": f"{e['id']}_zwitterion.svg",
            "sdf_3d": sdf_path.name, "sdf_sha256": sha256_bytes(sdf_bytes),
            "conformer_source": conf_src,
            "status": "rejected" if problems else "source_verified",
            "problems": problems, "warnings": warnings,
        })

    con = connect()
    params = {"pka_sources": {k: v["values"] for k, v in pka_src.items()}, "codon_table": 1,
              "hydropathy": "Kyte-Doolittle (Biopython ProtParamData.kd)"}
    write_table(con, "amino_acids", rows, script="tools/pipeline/amino_acids.py",
                inputs=[str(CURATION.relative_to(ROOT)), "PubChem PUG-REST/PUG-View (input/databases/pubchem)"],
                params=params)
    write_table(con, "amino_acid_checks", checks, script="tools/pipeline/amino_acids.py",
                inputs=["table amino_acids"], params={})
    bad = [r for r in rows if r["status"] == "rejected"]
    print(f"{len(rows)} amino acids, {len(rows) - len(bad)} source_verified, {len(bad)} rejected")
    for r in bad:
        print(" REJECTED", r["id"], r["problems"])
    (OUT / "amino_acids_summary.json").write_text(json.dumps(
        [{k: r[k] for k in ("id", "pubchem_cid", "formula", "alpha_cip", "stereocentres", "chebi",
                            "codons", "status")} for r in rows], indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
