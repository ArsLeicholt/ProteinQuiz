"""Verify the text-based content (sequence motifs, structure fundamentals) against PubMed.

Sequence motif: source_verified only if the cited PubMed abstract contains a sentence matching
the curated `evidence` regex; the matching sentence is stored as evidence. Otherwise pending.
Fundamentals: the IUPAC-IUB citation is looked up by query and accepted only if its PubMed title
contains the expected words; the statements themselves are author drafts.
Outputs: tables seq_motifs, fundamentals in tools/data_protein_quiz.sqlite.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, cached_get, connect, get_json, quote, write_table  # noqa: E402

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"


def abstract(pmid: str) -> str:
    data = cached_get("pubmed", f"{EUTILS}/efetch.fcgi?db=pubmed&rettype=abstract&retmode=text&id={pmid}",
                      min_interval=0.4)
    return re.sub(r"\s+", " ", data.decode())


def summary(pmid: str) -> dict:
    js = get_json("pubmed", f"{EUTILS}/esummary.fcgi?db=pubmed&retmode=json&id={pmid}", min_interval=0.4)
    r = js["result"][pmid]
    authors = ", ".join(a["name"] for a in r["authors"][:3]) + (" et al." if len(r["authors"]) > 3 else "")
    return {"citation": f"{authors} ({r['pubdate'][:4]}) {r['title']} {r['source']} {r.get('volume', '')}:"
                        f"{r.get('pages', '')}", "title": r["title"]}


def main() -> int:
    con = connect()
    sm = yaml.safe_load((ROOT / "tools/curation/sequence_motifs.yaml").read_text())
    rows = []
    for m in sm["motifs"]:
        status, evidence, citation = "pending", "", ""
        if m["pmid"] and m["evidence"]:
            text = abstract(m["pmid"])
            citation = summary(m["pmid"])["citation"]
            for sentence in re.split(r"(?<=[.;])\s", text):
                if re.search(m["evidence"], sentence):
                    evidence = re.sub(r"^\(#\)Contributed equally\s*", "", sentence.strip())[:400]
                    status = "source_verified"
                    break
        rows.append({"id": m["id"], "name": m["name"], "pattern": m["pattern"], "note": m["note"],
                     "pmid": m["pmid"], "citation": citation, "evidence_sentence": evidence,
                     "text_status": sm["text_status"], "status": status})
        print(f"{status:16s} {m['id']:16s} {evidence[:110]}")
    write_table(con, "seq_motifs", rows, script="tools/pipeline/text_content.py",
                inputs=["tools/curation/sequence_motifs.yaml", "PubMed efetch/esummary (input/databases/pubmed)"],
                params={})
    fu = yaml.safe_load((ROOT / "tools/curation/fundamentals.yaml").read_text())
    ids = get_json("pubmed", f"{EUTILS}/esearch.fcgi?db=pubmed&retmode=json&term={quote(fu['source_query'])}",
                   min_interval=0.4)["esearchresult"]["idlist"]
    cite, pmid = "", ""
    for i in ids:
        s = summary(i)
        if all(w in s["title"].lower() for w in fu["source_title_words"]):
            cite, pmid = s["citation"], i
            break
    print("fundamentals source:", pmid or "NOT FOUND", cite[:120])
    frows = [{"level": st["level"], "text": st["text"], "source_pmid": pmid, "citation": cite,
              "text_status": fu["text_status"], "status": "source_verified" if pmid else "pending"}
             for st in fu["statements"]]
    write_table(con, "fundamentals", frows, script="tools/pipeline/text_content.py",
                inputs=["tools/curation/fundamentals.yaml", "PubMed esearch/esummary"], params={})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
