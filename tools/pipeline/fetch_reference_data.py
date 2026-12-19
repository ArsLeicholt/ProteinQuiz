"""Download the bulk classification and mapping files the curation pipeline reads.

Each file goes to input/databases/<source>/<name>. A manifest (input/databases/MANIFEST.tsv)
records URL, bytes, SHA-256, server Last-Modified and download time. A download whose size
differs from Content-Length is refused (downloads can end early without an error).
Existing files are kept; pass --refresh to download a new copy (the old one is renamed).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
DEST = ROOT / "input" / "databases"
FILES = {
    "sifts": [
        "https://ftp.ebi.ac.uk/pub/databases/msd/sifts/flatfiles/tsv/pdb_pfam_mapping.tsv.gz",
        "https://ftp.ebi.ac.uk/pub/databases/msd/sifts/flatfiles/tsv/pdb_chain_uniprot.tsv.gz",
        "https://ftp.ebi.ac.uk/pub/databases/msd/sifts/flatfiles/tsv/pdb_chain_cath_uniprot.tsv.gz",
        "https://ftp.ebi.ac.uk/pub/databases/msd/sifts/flatfiles/tsv/pdb_chain_scop_uniprot.tsv.gz",
        "https://ftp.ebi.ac.uk/pub/databases/msd/sifts/flatfiles/tsv/pdb_chain_interpro.tsv.gz",
    ],
    "scope": [
        "https://scop.berkeley.edu/downloads/parse/dir.cla.scope.2.08-stable.txt",
        "https://scop.berkeley.edu/downloads/parse/dir.des.scope.2.08-stable.txt",
        "https://scop.berkeley.edu/downloads/scopeseq-2.08/astral-scopedom-seqres-gd-sel-gs-bib-40-2.08.fa",
    ],
    "cath": [
        "https://download.cathdb.info/cath/releases/latest-release/cath-classification-data/cath-domain-list.txt",
        "https://download.cathdb.info/cath/releases/latest-release/cath-classification-data/cath-domain-boundaries-seqreschopping.txt",
        "https://download.cathdb.info/cath/releases/latest-release/cath-classification-data/cath-names.txt",
    ],
    "wwpdb": [
        "https://files.wwpdb.org/pub/pdb/derived_data/index/resolu.idx",
        "https://files.wwpdb.org/pub/pdb/derived_data/pdb_entry_type.txt",
    ],
}


def fetch(source: str, url: str, refresh: bool) -> str:
    folder = DEST / source
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / url.rsplit("/", 1)[1]
    if target.exists() and not refresh:
        return f"kept\t{target.relative_to(ROOT)}"
    if target.exists():
        target.rename(target.with_name(target.name + ".old_" + dt.datetime.now().strftime("%Y%m%d%H%M%S")))
    tmp = target.with_name(target.name + ".part")
    with requests.get(url, stream=True, timeout=300) as r:
        r.raise_for_status()
        expected = r.headers.get("Content-Length")
        h = hashlib.sha256()
        n = 0
        with open(tmp, "wb") as fh:
            for chunk in r.iter_content(1 << 20):
                fh.write(chunk)
                h.update(chunk)
                n += len(chunk)
        if expected is not None and int(expected) != n:
            raise RuntimeError(f"{url}: got {n} of {expected} bytes; refusing the file ({tmp})")
        modified = r.headers.get("Last-Modified", "")
    tmp.rename(target)
    row = "\t".join([source, url, str(n), h.hexdigest(), modified,
                     dt.datetime.now().astimezone().isoformat(timespec="seconds")])
    manifest = DEST / "MANIFEST.tsv"
    if not manifest.exists():
        manifest.write_text("source\turl\tbytes\tsha256\tlast_modified\tdownloaded\n")
    with open(manifest, "a") as fh:
        fh.write(row + "\n")
    return f"new\t{target.relative_to(ROOT)}\t{n} bytes\t{modified}"


if __name__ == "__main__":
    refresh = "--refresh" in sys.argv
    for source, urls in FILES.items():
        for u in urls:
            print(fetch(source, u, refresh), flush=True)
