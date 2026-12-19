"""Export the app's read-only content database and the validated question bank.

Question items are generated HERE, not in the app: each item names its correct answer and the
complete pool of eligible distractors. The app only samples 3 distractors from the pool,
shuffles, and picks a representative structure. All answer-validity rules therefore live in
one place and are tested by tools/tests/test_question_bank.py.

Structure rules
  - answer pools by concept type: class | architecture | fold | domain (domain + repeat_domain)
  - distractor concept != correct concept, status verified, >= 1 verified representative
  - domain pools: confusable pairs (shared SCOPe fold / CATH topology) are never combined
  - structure->name: the shown representative must not satisfy the distractor concept
  - name->structure: a distractor representative must not satisfy the asked concept
  - an item needs >= 3 eligible distractors, else it is not exported (reported)
Amino acid rules
  - property questions only for unambiguous labels (QUESTION_LABELS); distractors lack the label
  - pKa questions: distractor values differ from the correct one by >= 1.0 pH unit
  - charge questions: only at pH values >= 1.5 units from the pKa (>= 97 % in one state)
  - hydropathy questions: options differ by >= 1.0 on the Kyte-Doolittle scale
  - codon questions: exactly one option is a codon of the asked amino acid (NCBI table 1)

Outputs: output/content/proteinquiz_content.sqlite (+ copied structure and amino acid files),
         output/reports/validation_report.md, table question_bank_summary in the working DB.
"""
from __future__ import annotations

import datetime as dt
import itertools
import json
import shutil
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, connect, sha256_file, write_table  # noqa: E402

OUT = ROOT / "output" / "content"
REPORT = ROOT / "output" / "reports" / "validation_report.md"
POOL = {"class": "class", "architecture": "architecture", "fold": "fold", "domain": "domain",
        "repeat_domain": "domain", "structural_motif": "structural_motif"}
MODULE = {"class": "structures", "architecture": "structures", "fold": "structures",
          "domain": "domains", "repeat_domain": "domains", "structural_motif": "motifs"}
QUESTION_LABELS = {  # label -> question text ("Which amino acid ...")
    "aromatic": "has an aromatic side chain?",
    "acidic": "has an acidic side chain (carboxylate at pH 7)?",
    "basic": "has a side chain that is basic (proton acceptor) in typical biochemistry conventions?",
    "amide": "has a side-chain amide group?",
    "hydroxyl": "has a side-chain hydroxyl group?",
    "sulfur_containing": "contains sulfur in its side chain?",
    "branched_chain": "is a branched-chain aliphatic amino acid?",
    "achiral": "is achiral (no stereocentre)?",
    "cyclic": "has a side chain bonded back to its own backbone nitrogen?",
    "two_stereocentres": "has two stereocentres?",
}
LABEL_NAMES = {"aromatic": "Aromatic", "acidic": "Acidic (carboxylate side chain)",
               "basic": "Basic (amine, guanidinium or imidazole side chain)", "amide": "Amide",
               "hydroxyl": "Hydroxyl-containing", "sulfur_containing": "Sulfur-containing",
               "branched_chain": "Branched-chain aliphatic", "cyclic": "Cyclic (imino acid)"}


def rows(con, sql):
    q = con.execute(sql)
    cols = [d[0] for d in q.description]
    return [dict(zip(cols, r)) for r in q.fetchall()]


def main() -> int:
    work = connect()
    cur = yaml.safe_load((ROOT / "tools/curation/structure_concepts.yaml").read_text())
    concepts = {c["id"]: c for c in cur["concepts"]}
    reps = rows(work, "SELECT r.*, a.satisfies FROM representatives r JOIN rep_annotations a "
                      "ON a.file = r.file WHERE r.status = 'source_verified'")
    has_conflicts = work.execute("SELECT 1 FROM sqlite_master WHERE name='rep_conflicts'").fetchone()
    excluded = {f for (f,) in work.execute("SELECT file FROM rep_conflicts")} if has_conflicts else set()
    reps = [r for r in reps if r["file"] not in excluded]
    for r in reps:
        r["satisfies"] = json.loads(r["satisfies"])
    confusable = {frozenset((p["concept_a"], p["concept_b"])) for p in rows(work, "SELECT * FROM confusable_pairs")}
    aas = rows(work, "SELECT * FROM amino_acids WHERE status = 'source_verified'")
    reps_by_concept = defaultdict(list)
    for r in reps:
        reps_by_concept[r["concept_id"]].append(r)
    live = {cid for cid in concepts if reps_by_concept[cid]}

    items, rejected = [], []

    # ------------------------------------------------------------ structure items
    for cid in sorted(live):
        c = concepts[cid]
        pool = [d for d in sorted(live) if d != cid and POOL[concepts[d]["type"]] == POOL[c["type"]]
                and frozenset((cid, d)) not in confusable]
        # structure -> name: distractors must not be satisfied by ANY shown representative
        s2n = [d for d in pool if not any(d in r["satisfies"] for r in reps_by_concept[cid])]
        if len(s2n) >= 3:
            items.append({"id": f"s2n:{cid}", "module": MODULE[c["type"]], "kind": "structure_to_name",
                          "concept_id": cid, "difficulty": c["difficulty"],
                          "prompt": "Which name describes this structure?",
                          "correct": {"concept_id": cid, "text": c["name"],
                                      "rep_files": [r["file"] for r in reps_by_concept[cid]]},
                          "distractors": [{"concept_id": d, "text": concepts[d]["name"]} for d in s2n]})
        else:
            rejected.append((f"s2n:{cid}", f"only {len(s2n)} eligible distractors"))
        # name -> structure: distractor representatives must not satisfy the asked concept
        dreps = [r for d in pool for r in reps_by_concept[d] if cid not in r["satisfies"]]
        if len({r["concept_id"] for r in dreps}) >= 3:
            items.append({"id": f"n2s:{cid}", "module": MODULE[c["type"]], "kind": "name_to_structure",
                          "concept_id": cid, "difficulty": c["difficulty"],
                          "prompt": f"Which structure is: {c['name']}?",
                          "correct": {"concept_id": cid, "text": c["name"],
                                      "rep_files": [r["file"] for r in reps_by_concept[cid]]},
                          "distractors": [{"concept_id": r["concept_id"], "text": concepts[r["concept_id"]]["name"],
                                           "rep_file": r["file"]} for r in dreps]})
        else:
            rejected.append((f"n2s:{cid}", "fewer than 3 distractor concepts"))

    # ------------------------------------------------------------ amino acid items
    std = [a for a in aas if a["standard"] == 1]
    for a in aas:
        a["classes"] = json.loads(a["classes"])
        a["codons"] = json.loads(a["codons"])
        if a["stereocentres"] == 0 and "achiral" not in a["classes"]:
            a["classes"] = a["classes"] + ["achiral"]

    def aa_item(iid, kind, a, prompt, correct_text, distractor_texts, difficulty, show=None):
        uniq = sorted(set(distractor_texts) - {correct_text})
        if len(uniq) < 3:
            rejected.append((iid, f"only {len(uniq)} distinct distractors"))
            return
        items.append({"id": iid, "module": "amino_acids", "kind": kind, "concept_id": f"aa_{a['id']}",
                      "difficulty": difficulty, "prompt": prompt, "show": show,
                      "correct": {"text": correct_text}, "distractors": [{"text": t} for t in uniq]})

    for a in std:
        others = [b for b in std if b["id"] != a["id"]]
        aa_item(f"aa_s2n:{a['id']}", "aa_structure_to_name", a, "Which amino acid is shown?", a["name"],
                [b["name"] for b in others], 2, show={"svg": a["svg_zwitterion"], "sdf": a["sdf_3d"]})
        items.append({"id": f"aa_n2s:{a['id']}", "module": "amino_acids", "kind": "aa_name_to_structure",
                      "concept_id": f"aa_{a['id']}", "difficulty": 2,
                      "prompt": f"Which structure is {a['name']} (as the zwitterion at pH 7)?",
                      "correct": {"text": a["name"], "svg": a["svg_zwitterion"]},
                      "distractors": [{"text": b["name"], "svg": b["svg_zwitterion"]} for b in others]})
        aa_item(f"aa_1to_name:{a['id']}", "aa_one_letter_to_name", a,
                f"Which amino acid has the one-letter code {a['one_letter']}?", a["name"], [b["name"] for b in others], 1)
        aa_item(f"aa_3to_name:{a['id']}", "aa_three_letter_to_name", a,
                f"Which amino acid has the three-letter code {a['three_letter']}?", a["name"], [b["name"] for b in others], 1)
        aa_item(f"aa_name_to1:{a['id']}", "aa_name_to_one_letter", a,
                f"What is the one-letter code of {a['name']}?", a["one_letter"], [b["one_letter"] for b in others], 1)
        aa_item(f"aa_name_to3:{a['id']}", "aa_name_to_three_letter", a,
                f"What is the three-letter code of {a['name']}?", a["three_letter"], [b["three_letter"] for b in others], 1)
        aa_item(f"aa_s2one:{a['id']}", "aa_structure_to_one_letter", a,
                "What is the one-letter code of the amino acid shown?", a["one_letter"],
                [b["one_letter"] for b in others], 2, show={"svg": a["svg_zwitterion"], "sdf": a["sdf_3d"]})
        # side-chain classification: correct label the residue has, distractor labels it lacks
        for lab in [l for l in a["classes"] if l in LABEL_NAMES]:
            aa_item(f"aa_class:{a['id']}:{lab}", "aa_to_side_chain_class", a,
                    f"Which label applies to the side chain of {a['name']}?", LABEL_NAMES[lab],
                    [LABEL_NAMES[l] for l in LABEL_NAMES if l not in a["classes"]], 2)
        # codon -> amino acid and amino acid -> codon
        for codon in a["codons"]:
            aa_item(f"aa_codon_to_aa:{codon}", "codon_to_aa", a,
                    f"Which amino acid does the codon 5'-{codon}-3' encode (standard genetic code)?",
                    a["name"], [b["name"] for b in others], 3)
        other_codons = sorted(c for b in others for c in b["codons"])
        if a["codons"]:
            items.append({"id": f"aa_aa_to_codon:{a['id']}", "module": "amino_acids", "kind": "aa_to_codon",
                          "concept_id": f"aa_{a['id']}", "difficulty": 3,
                          "prompt": f"Which codon encodes {a['name']} (standard genetic code)?",
                          "correct_any": [{"text": c} for c in a["codons"]],
                          "correct": {"text": a["codons"][0]},
                          "distractors": [{"text": c} for c in other_codons]})
    # property -> amino acid
    for lab, text in QUESTION_LABELS.items():
        have = [a for a in std if lab in a["classes"]]
        lack = [a for a in std if lab not in a["classes"]]
        for a in have:
            aa_item(f"aa_prop:{lab}:{a['id']}", "property_to_aa", a, "Which amino acid " + text, a["name"],
                    [b["name"] for b in lack], 2 if lab not in ("two_stereocentres", "cyclic") else 4)
    # side-chain pKa (peptide values, Thurlkill 2006 / Fitch 2015)
    ion = [a for a in std if a["side_chain_pka_peptide"] is not None]
    for a in ion:
        dis = [f"{b['side_chain_pka_peptide']:.1f}" for b in ion
               if abs(b["side_chain_pka_peptide"] - a["side_chain_pka_peptide"]) >= 1.0]
        aa_item(f"aa_pka:{a['id']}", "aa_to_pka", a,
                f"Approximate side-chain pKa of {a['name']} ({a['side_chain_group']}) as an intrinsic, unperturbed value "
                f"(model peptide or model compound)?",
                f"{a['side_chain_pka_peptide']:.1f}", dis, 4)
    # charge state at a given pH: "which of these side chains is X at pH Y?" with four amino acids.
    # States come from Henderson-Hasselbalch with the cited pKa values; an amino acid is used
    # only at pH values >= 1.5 units from its pKa (>= 97 % in one state); side chains without an
    # ionizable group count as uncharged.
    def state(a, ph):
        pka = a["side_chain_pka_peptide"]
        if pka is None:
            return "neutral"
        if abs(ph - pka) < 1.5:
            return None
        if a["side_chain_acid_base"] == "acid":
            return "negative" if ph > pka else "neutral"
        return "positive" if ph < pka else "neutral"
    words = {"negative": "negatively charged", "positive": "positively charged", "neutral": "uncharged"}
    for ph in (2.0, 7.0, 12.0):
        for want in ("negative", "positive"):
            have = [a for a in std if state(a, ph) == want]
            other = [a for a in std if state(a, ph) not in (None, want)]
            for a in have:
                aa_item(f"aa_charge:{want}:{ph:g}:{a['id']}", "aa_charge_at_ph", a,
                        f"Which side chain is predominantly {words[want]} at pH {ph:g} (residue in an unfolded peptide)?",
                        a["name"], [b["name"] for b in other], 3 if ph == 7.0 else 4)
    # hydropathy (Kyte-Doolittle): "most hydrophobic among four" handled by the app from the pool
    items.append({"id": "aa_hydropathy_scale", "module": "amino_acids", "kind": "aa_most_hydrophobic",
                  "concept_id": "aa_scale_kd", "difficulty": 3,
                  "prompt": "Which of these is the most hydrophobic (Kyte-Doolittle hydropathy)?",
                  "values": {a["name"]: a["kyte_doolittle"] for a in std}, "min_gap": 1.0,
                  "correct": {"text": ""}, "distractors": []})

    # ------------------------------------------------------------ sequence motifs and fundamentals
    seq = rows(work, "SELECT * FROM seq_motifs WHERE status = 'source_verified'")
    for m in seq:
        others = [o for o in seq if o["id"] != m["id"]]
        items.append({"id": f"seq_p2n:{m['id']}", "module": "motifs", "kind": "seqmotif_pattern_to_name",
                      "concept_id": m["id"], "difficulty": 3,
                      "prompt": f"Which sequence motif has the consensus pattern {m['pattern']}?",
                      "correct": {"text": m["name"]}, "distractors": [{"text": o["name"]} for o in others]})
        items.append({"id": f"seq_n2p:{m['id']}", "module": "motifs", "kind": "seqmotif_name_to_pattern",
                      "concept_id": m["id"], "difficulty": 3,
                      "prompt": f"Which consensus pattern describes the {m['name']}?",
                      "correct": {"text": m["pattern"]}, "distractors": [{"text": o["pattern"]} for o in others]})
    fund = rows(work, "SELECT * FROM fundamentals WHERE status = 'source_verified'")
    levels = ["Primary structure", "Secondary structure", "Tertiary structure", "Quaternary structure"]
    for i, f in enumerate(fund):
        items.append({"id": f"fund:{i}", "module": "structures", "kind": "fundamentals_level",
                      "concept_id": "fund_" + f["level"].split()[0].lower(), "difficulty": 1,
                      "prompt": f"Which level of protein structure does this describe? “{f['text']}”",
                      "correct": {"text": f["level"]},
                      "distractors": [{"text": l} for l in levels if l != f["level"]]})

    # ------------------------------------------------------------ design decision
    # Protein motifs are not quizzed: motif items (structural and sequence motifs) are not
    # exported as questions; the motif concepts stay in the content database for the Atlas.
    dropped_motif_items = [it["id"] for it in items if it["module"] == "motifs"]
    items = [it for it in items if it["module"] != "motifs"]
    rejected = [(i, why) for i, why in rejected if not i.split(":", 1)[-1].startswith("motif_")]

    # ------------------------------------------------------------ validation of the bank
    problems = []
    for it in items:
        if it["kind"] == "aa_most_hydrophobic":
            continue
        texts = [d["text"] for d in it["distractors"]]
        if it["correct"]["text"] in texts:
            problems.append(f"{it['id']}: correct answer text appears among distractors")
        if it.get("correct_any"):
            ok_texts = {c["text"] for c in it["correct_any"]}
            if ok_texts & set(texts):
                problems.append(f"{it['id']}: a correct codon appears among distractors")
        if len({t for t in texts}) < 3 and it["kind"] != "name_to_structure":
            problems.append(f"{it['id']}: fewer than 3 distinct distractor texts")
    if problems:
        for p in problems:
            print("INVALID", p)
        raise SystemExit("question bank failed validation; nothing exported")

    # ------------------------------------------------------------ write the content database
    if OUT.exists():
        arch = ROOT / "output" / "archive" / f"content_{dt.datetime.now():%Y%m%d_%H%M%S}"
        arch.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(OUT), str(arch))
    (OUT / "structures").mkdir(parents=True)
    (OUT / "amino_acids").mkdir(parents=True)
    db = sqlite3.connect(OUT / "proteinquiz_content.sqlite")
    db.executescript("""
      CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
      CREATE TABLE concepts(id TEXT PRIMARY KEY, name TEXT, synonyms TEXT, type TEXT, module TEXT,
        criterion TEXT, difficulty INTEGER, description TEXT, features TEXT, function_note TEXT,
        display_note TEXT, text_status TEXT, status TEXT);
      CREATE TABLE representatives(file TEXT PRIMARY KEY, concept_id TEXT REFERENCES concepts(id),
        pdb TEXT, chain TEXT, segments TEXT, method TEXT, resolution REAL, title TEXT, residues INTEGER,
        chain_breaks INTEGER, metals TEXT, source TEXT, source_url TEXT, license TEXT, sha256 TEXT,
        satisfies TEXT, status TEXT, context_file TEXT);
      CREATE TABLE seq_motifs(id TEXT PRIMARY KEY, name TEXT, pattern TEXT, note TEXT, pmid TEXT,
        citation TEXT, evidence_sentence TEXT, text_status TEXT);
      CREATE TABLE fundamentals(level TEXT, text TEXT, citation TEXT, text_status TEXT);
      CREATE TABLE confusable(concept_a TEXT, concept_b TEXT, reason TEXT);
      CREATE TABLE amino_acids(id TEXT PRIMARY KEY, json TEXT NOT NULL);
      CREATE TABLE items(id TEXT PRIMARY KEY, module TEXT, kind TEXT, concept_id TEXT, difficulty INTEGER,
        json TEXT NOT NULL);
    """)
    version = cur["dataset_version"]
    import gzip as _gz
    sifts_header = _gz.open(ROOT / "input/databases/sifts/pdb_pfam_mapping.tsv.gz", "rt").readline().strip("# \n")
    cath_version = next(l.split(":", 1)[1].strip() for l in open(ROOT / "input/databases/cath/cath-names.txt")
                        if l.startswith("# CATH VERSION"))
    molstar_version = next(l for l in open(ROOT / "tools/fetch_molstar.sh") if l.startswith("VERSION=")).split('"')[1]
    pubchem_dates = sorted({json.loads(p.read_text())["retrieved"][:10]
                            for p in (ROOT / "input/databases/pubchem").glob("*.json")})
    meta = {"dataset_version": version, "built": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "sources": json.dumps({"SIFTS": sifts_header, "SCOPe": "2.08-stable (dir.cla/dir.des 2.08)",
                                   "CATH": cath_version, "PubChem": "retrieved " + ", ".join(pubchem_dates),
                                   "Mol*": molstar_version})}
    db.executemany("INSERT INTO meta VALUES (?,?)", meta.items())
    for cid, c in concepts.items():
        db.execute("INSERT INTO concepts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (cid, c["name"], json.dumps(c.get("synonyms", [])), c["type"], MODULE[c["type"]],
                    json.dumps(c["criterion"]), c["difficulty"], c["description"], json.dumps(c.get("features", [])),
                    c.get("function_note"), c.get("display_note"), cur["text_status"],
                    "source_verified" if cid in live else "pending"))
    for r in reps:
        shutil.copy2(ROOT / "output/data/structures" / r["file"], OUT / "structures" / r["file"])
        if r.get("context_file"):
            shutil.copy2(ROOT / "output/data/structures" / r["context_file"], OUT / "structures" / r["context_file"])
        db.execute("INSERT INTO representatives VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (r["file"], r["concept_id"], r["pdb"], r["chain"], r["segments"], r["method"], r["resolution"],
                    r["title"], r["residues"], r["chain_breaks"], r["metals"], r["source"], r["source_url"],
                    r["license"], sha256_file(OUT / "structures" / r["file"]), json.dumps(r["satisfies"]), r["status"],
                    r.get("context_file")))
    for m in seq:
        db.execute("INSERT INTO seq_motifs VALUES (?,?,?,?,?,?,?,?)", (m["id"], m["name"], m["pattern"], m["note"],
                   m["pmid"], m["citation"], m["evidence_sentence"], m["text_status"]))
    for f in fund:
        db.execute("INSERT INTO fundamentals VALUES (?,?,?,?)", (f["level"], f["text"], f["citation"], f["text_status"]))
    db.executemany("INSERT INTO confusable VALUES (?,?,?)",
                   [(p["concept_a"], p["concept_b"], p["reason"]) for p in rows(work, "SELECT * FROM confusable_pairs")])
    for a in aas:
        for f in (a["svg_neutral"], a["svg_zwitterion"], a["sdf_3d"]):
            shutil.copy2(ROOT / "output/data/amino_acids" / f, OUT / "amino_acids" / f)
        db.execute("INSERT INTO amino_acids VALUES (?,?)", (a["id"], json.dumps(a)))
    for it in items:
        db.execute("INSERT INTO items VALUES (?,?,?,?,?,?)",
                   (it["id"], it["module"], it["kind"], it["concept_id"], it["difficulty"], json.dumps(it)))
    db.commit()
    db.close()

    # ------------------------------------------------------------ report
    by_kind = Counter(it["kind"] for it in items)
    variations = 0
    for it in items:
        n = len(it["distractors"])
        reps_n = len(it["correct"].get("rep_files", [])) or 1
        variations += reps_n * (n * (n - 1) * (n - 2) // 6 if n >= 3 else 1)
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"# ProteinQuiz scientific validation report", "",
             f"Dataset version {version}, built {meta['built']}.", "",
             "## Concepts", "",
             f"- Structure-level concepts curated: {len(concepts)}; with verified representatives: {len(live)}",
             f"- Verified representative structures: {len(reps)}",
             f"- Confusable domain pairs (never combined): {len(confusable)}",
             f"- Amino acids verified: {len(aas)} ({len(std)} standard)",
             f"- Concept texts: {cur['text_status']} (not reviewed by a person)", "",
             "## Question items", "",
             f"- Question items (distinct answer keys): {len(items)}",
             f"- Upper bound of combinations (distractor triples x representatives; NOT distinct teaching content): {variations}",
             f"- Representatives excluded for classification conflicts: {len(excluded)}",
             f"- Motif question items not exported (design decision: no motif quizzes): {len(dropped_motif_items)}",
             f"- Concepts curated but without a verified representative (pending): "
             f"{', '.join(sorted(set(concepts) - live)) or 'none'}", ""]
    lines += [f"- {k}: {v}" for k, v in sorted(by_kind.items())]
    lines += ["", "## Items not exported", ""] + ([f"- {i}: {why}" for i, why in rejected] or ["- none"])
    lines += ["", "## Representatives rejected by extraction checks", ""]
    lines += [f"- {r['file']}: {r['problems']}" for r in rows(work, "SELECT file, problems FROM representatives WHERE status='rejected'")]
    REPORT.write_text("\n".join(lines) + "\n")
    write_table(work, "question_bank_summary", [{"kind": k, "items": v} for k, v in sorted(by_kind.items())],
                script="tools/pipeline/export_content.py", inputs=["tables representatives, rep_annotations, "
                "confusable_pairs, amino_acids", "tools/curation/structure_concepts.yaml"],
                params={"content_db": "output/content/proteinquiz_content.sqlite", "items": len(items)})
    print(f"{len(items)} items exported, {len(rejected)} not exported, {variations} variations")
    print(f"report: {REPORT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
