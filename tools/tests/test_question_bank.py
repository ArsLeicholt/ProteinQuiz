"""Invariants of the exported content database (output/content/proteinquiz_content.sqlite).

These tests re-derive the answer-validity rules independently of export_content.py and fail on
any violation. Run: .venv/bin/python -m pytest tools/tests -q
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from Bio.Data import CodonTable
from rdkit import Chem
from rdkit.Chem import rdMolDescriptors

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "output" / "content" / "proteinquiz_content.sqlite"
pytestmark = pytest.mark.skipif(not DB.exists(), reason="content database not built")


@pytest.fixture(scope="module")
def db():
    con = sqlite3.connect(DB)
    yield con
    con.close()


def items(db):
    return [json.loads(j) for (j,) in db.execute("SELECT json FROM items")]


def test_every_item_can_offer_four_distinct_options(db):
    for it in items(db):
        if it["kind"] == "aa_most_hydrophobic":
            continue
        texts = {d["text"] for d in it["distractors"]}
        assert it["correct"]["text"] not in texts, it["id"]
        if it["kind"] == "name_to_structure":
            assert len({d["concept_id"] for d in it["distractors"]}) >= 3, it["id"]
        else:
            assert len(texts) >= 3, it["id"]


def test_structure_distractors_respect_satisfies_and_confusability(db):
    sat = {f: set(json.loads(s)) for f, s in db.execute("SELECT file, satisfies FROM representatives")}
    conf = {frozenset(p) for p in db.execute("SELECT concept_a, concept_b FROM confusable")}
    types = dict(db.execute("SELECT id, type FROM concepts"))
    pool = {"repeat_domain": "domain"}
    for it in items(db):
        if it["kind"] not in ("structure_to_name", "name_to_structure"):
            continue
        cid = it["concept_id"]
        for d in it["distractors"]:
            assert d["concept_id"] != cid
            assert frozenset((cid, d["concept_id"])) not in conf, (it["id"], d)
            assert pool.get(types[cid], types[cid]) == pool.get(types[d["concept_id"]], types[d["concept_id"]])
            if it["kind"] == "structure_to_name":
                for f in it["correct"]["rep_files"]:
                    assert d["concept_id"] not in sat[f], (it["id"], f, d)
            else:
                assert cid not in sat[d["rep_file"]], (it["id"], d)


def test_structure_files_exist_and_match_checksums(db):
    import hashlib
    for f, sha in db.execute("SELECT file, sha256 FROM representatives"):
        p = DB.parent / "structures" / f
        assert p.exists(), f
        assert hashlib.sha256(p.read_bytes()).hexdigest() == sha, f


def test_amino_acids_codes_formulas_and_codons(db):
    table = CodonTable.unambiguous_rna_by_id[1].forward_table
    aas = [json.loads(j) for (j,) in db.execute("SELECT json FROM amino_acids")]
    std = [a for a in aas if a["standard"] == 1]
    assert len(std) == 20
    assert len({a["one_letter"] for a in aas}) == len(aas)
    assert len({a["three_letter"] for a in aas}) == len(aas)
    for a in aas:
        m = Chem.MolFromSmiles(a["smiles"])
        assert rdMolDescriptors.CalcMolFormula(m) == a["formula"], a["id"]
        for c in a["codons"]:
            assert table[c] == a["one_letter"], (a["id"], c)
    assert sum(len(a["codons"]) for a in std) == 61


def test_codon_items_have_exactly_one_correct_option(db):
    table = CodonTable.unambiguous_rna_by_id[1].forward_table
    names = {json.loads(j)["name"]: json.loads(j)["one_letter"] for (j,) in db.execute("SELECT json FROM amino_acids")}
    for it in items(db):
        if it["kind"] == "aa_to_codon":
            target = names[it["prompt"].split("encodes ")[1].split(" (")[0]]
            assert all(table[d["text"]] != target for d in it["distractors"]), it["id"]
        if it["kind"] == "codon_to_aa":
            codon = it["prompt"].split("5'-")[1][:3]
            assert names[it["correct"]["text"]] == table[codon]


def test_pka_and_charge_items_are_unambiguous(db):
    for it in items(db):
        if it["kind"] == "aa_to_pka":
            c = float(it["correct"]["text"])
            assert all(abs(float(d["text"]) - c) >= 0.95 for d in it["distractors"]), it["id"]
        if it["kind"] == "aa_charge_at_ph":
            assert "half" not in it["correct"]["text"].lower()


def test_only_verified_content_is_exported(db):
    assert db.execute("SELECT count(*) FROM representatives WHERE status != 'source_verified'").fetchone()[0] == 0
    live = {c for (c,) in db.execute("SELECT DISTINCT concept_id FROM representatives")}
    for it in items(db):
        if it["kind"] in ("structure_to_name", "name_to_structure"):
            assert it["concept_id"] in live


def test_each_shown_structure_satisfies_its_own_concept(db):
    """the satisfies guard must not be empty. Assemblies are checked at selection."""
    for f, cid, chain, sat in db.execute("SELECT file, concept_id, chain, satisfies FROM representatives"):
        assert cid in json.loads(sat), f


def test_no_buffer_ions_and_no_zinc_in_ubox(db):
    """only curated Zn/Ca ions are written; U-box has no Zn representative."""
    for (f,) in db.execute("SELECT file FROM representatives"):
        text = (DB.parent / "structures" / f).read_text()
        comps = {line.split()[5] for line in text.splitlines() if line.startswith("HETATM")}
        # name the forbidden ions explicitly
        assert not comps & {"NA", "K", "MG", "MN", "CL", "SO4", "PO4", "GOL", "EDO", "PEG", "HOH"}, (f, comps)
        assert not (f.startswith("dom_ubox") and "ZN" in comps), f


def test_charge_items_follow_henderson_hasselbalch(db):
    aas = {json.loads(j)["name"]: json.loads(j) for (j,) in db.execute("SELECT json FROM amino_acids")}

    def charge(a, ph):
        pka, kind = a["side_chain_pka_peptide"], a.get("side_chain_acid_base")
        if pka is None:
            return 0.0
        frac_deprot = 1 / (1 + 10 ** (pka - ph))
        return -frac_deprot if kind == "acid" else 1 - frac_deprot

    for it in items(db):
        if it["kind"] != "aa_charge_at_ph":
            continue
        want = "negative" if "negatively" in it["prompt"] else "positive"
        ph = float(it["prompt"].split("at pH ")[1].split(" ")[0])
        q = charge(aas[it["correct"]["text"]], ph)
        assert (q <= -0.97) if want == "negative" else (q >= 0.97), it["id"]
        for d in it["distractors"]:
            qd = charge(aas[d["text"]], ph)
            assert (qd > -0.03) if want == "negative" else (qd < 0.03), (it["id"], d)


def test_assemblies_contain_only_protein_chains(db):
    aa3 = {"ALA", "ARG", "ASN", "ASP", "CYS", "GLN", "GLU", "GLY", "HIS", "ILE", "LEU", "LYS", "MET", "PHE",
           "PRO", "SER", "THR", "TRP", "TYR", "VAL", "HYP", "MSE", "ACE", "NH2"}
    for (f,) in db.execute("SELECT file FROM representatives WHERE chain = '*'"):
        text = (DB.parent / "structures" / f).read_text()
        comps = {line.split()[5] for line in text.splitlines() if line.startswith("ATOM")}
        assert comps <= aa3, (f, comps - aa3)


def test_no_motif_questions(db):
    """Design decision: protein motifs are not quizzed (Atlas only)."""
    assert db.execute("SELECT count(*) FROM items WHERE module = 'motifs'").fetchone()[0] == 0
    kinds = {k for (k,) in db.execute("SELECT DISTINCT kind FROM items")}
    assert not {k for k in kinds if k.startswith("seqmotif")}
    motif_concepts = {c for (c,) in db.execute("SELECT id FROM concepts WHERE type = 'structural_motif'")}
    assert not motif_concepts & {c for (c,) in db.execute("SELECT DISTINCT concept_id FROM items")}
