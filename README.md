# ProteinQuiz

ProteinQuiz is a native macOS app for learning protein structure. It quizzes you on folds and
architectures, protein domains, the levels of protein structure and the 20 amino acids, with
interactive 3D structures (Mol*) taken from real experimental PDB entries. Everything works offline,
progress stays on your Mac, and there are no accounts, adverts or tracking.

Status: 0.1.0 development version.

## Features

- Four-option questions in both directions (structure to name, name to structure), with feedback that
  explains the answer and links to the source database entries.
- 124 structure concepts (structural classes, CATH architectures, SCOPe folds, Pfam domains) shown with
  485 verified experimental structures; 22 amino acids (20 standard, selenocysteine, pyrrolysine) with
  2D drawings, 3D conformers, codes, codons, side-chain pKa values and charge states.
- Spaced repetition per concept and per question direction, Daily Review, a Daily Challenge with an
  optional daily reminder (off by default), Mixed Practice, statistics and a searchable Atlas with
  side-by-side comparison.
- Answers are checked by a validation pipeline: no question offers two defensible answers, and
  structures that look alike are never offered as alternatives for each other.

## Install

ProteinQuiz is built on your own Mac from this repository. It takes six steps and about
35 minutes, most of it waiting while the scientific data are downloaded and checked.
Afterwards the app works offline.

### What you need

- A Mac with **macOS 15 (Sequoia) or later**.
- **Xcode 27 or later** (free, from the Mac App Store). Open it once after installing and accept the licence.
- **Python 3.13** (the version ProteinQuiz is tested with). Check with `python3 --version`; if it is
  missing or older, install the current 3.13 release from [python.org](https://www.python.org/downloads/macos/).
- About **1.5 GB of free disk space** and an internet connection during the installation.

All commands below are typed in the **Terminal** app (Applications > Utilities > Terminal).
Copy each grey block, paste it into Terminal and press Return. Wait until the command has finished
(the prompt reappears) before you paste the next block.

### Step 1: check the tools

```bash
xcodebuild -version
python3 --version
```

You should see `Xcode 27` or later and `Python 3.13`. If not, see *Troubleshooting* below.

### Step 2: download ProteinQuiz

```bash
cd ~/Downloads
git clone https://github.com/ArsLeicholt/ProteinQuiz.git
cd ProteinQuiz
```

All further steps are run inside this `ProteinQuiz` folder. If you close Terminal in between, go back
with `cd ~/Downloads/ProteinQuiz`.

### Step 3: install the Python tools (about 1 minute)

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

This installs the tools into a private folder (`.venv`) inside ProteinQuiz; nothing else on your Mac
is changed.

### Step 4: download and prepare the scientific data (about 30 minutes)

```bash
tools/fetch_molstar.sh
.venv/bin/snakemake -s tools/Snakefile -c1
```

This downloads the 3D viewer, the classification databases (SIFTS, SCOPe, CATH), the protein
structures from the Protein Data Bank and the amino acid records from PubChem, and builds and checks
the question bank. It is finished when the last line reads `... steps (100%) done`.

### Step 5: build the app (under a minute)

```bash
tools/build_app.sh
```

It ends with `Built output/app/ProteinQuiz.app`.

### Step 6: install and open the app

```bash
cp -R output/app/ProteinQuiz.app /Applications/
open /Applications/ProteinQuiz.app
```

ProteinQuiz is now in your Applications folder and can be started like any other app. You can delete
the `~/Downloads/ProteinQuiz` folder afterwards if you want the disk space back (keep it if you want to
update later).

### Updating to a newer version

```bash
cd ~/Downloads/ProteinQuiz
git pull
.venv/bin/snakemake -s tools/Snakefile -c1
tools/build_app.sh
cp -R output/app/ProteinQuiz.app /Applications/
```

Quit ProteinQuiz before you run these commands. Your learning progress is kept.

### Troubleshooting

| What you see | What to do |
|---|---|
| `xcodebuild: error: ... requires Xcode` | Install Xcode from the App Store, open it once, then run `sudo xcode-select -s /Applications/Xcode.app/Contents/Developer` (asks for your Mac password). |
| `You have not agreed to the Xcode license` | Run `sudo xcodebuild -license accept`. |
| `python3: command not found` or a version older than 3.13 | Install Python 3.13 from [python.org](https://www.python.org/downloads/macos/), then open a new Terminal window. |
| A download fails or the internet connection drops in step 4 | Run the step 4 commands again; finished downloads are reused. |
| `ProteinQuiz is running ... quit it first` | Quit ProteinQuiz (ProteinQuiz menu > Quit) and run the command again. |

### For developers

Run the app's logic tests with `swift test` (after step 4). The data pipeline's own checks run as the
last step of `snakemake`.

## Credits and data sources

ProteinQuiz would not exist without these resources. Please cite them when you use ProteinQuiz content.

- **Protein Data Bank** - coordinates of every structure shown.
  Berman HM, Westbrook J, Feng Z et al. (2000) The Protein Data Bank. *Nucleic Acids Res* 28:235-242. PMID 10592235.
- **SIFTS (PDBe)** - residue-level mapping of PDB chains to Pfam, CATH, SCOP and UniProt.
  Velankar S, Dana JM, Jacobsen J et al. (2013) SIFTS: Structure Integration with Function, Taxonomy and
  Sequences resource. *Nucleic Acids Res* 41:D483-D489. PMID 23203869.
  Dana JM, Gutmanas A, Tyagi N et al. (2019) SIFTS: updated Structure Integration with Function, Taxonomy and
  Sequences resource allows 40-fold increase in coverage of structure-based annotations for proteins.
  *Nucleic Acids Res* 47:D482-D489. PMID 30445541.
- **SCOPe 2.08** - structural classes and folds.
  Chandonia JM, Guan L, Lin S et al. (2022) SCOPe: improvements to the structural classification of
  proteins - extended database to facilitate variant interpretation and machine learning.
  *Nucleic Acids Res* 50:D553-D559. PMID 34850923.
- **CATH v4.4.0** - architectures and topologies (CC BY 4.0).
  Sillitoe I, Bordin N, Dawson N et al. (2021) CATH: increased structural coverage of functional space.
  *Nucleic Acids Res* 49:D266-D273. PMID 33237325.
- **Pfam and InterPro** - protein domain families.
  Mistry J, Chuguransky S, Williams L et al. (2021) Pfam: The protein families database in 2021.
  *Nucleic Acids Res* 49:D412-D419. PMID 33125078.
  Blum M, Andreeva A, Florentino LC et al. (2025) InterPro: the protein sequence classification resource
  in 2025. *Nucleic Acids Res* 53:D444-D456. PMID 39565202.
- **PubChem** - amino acid records and 3D conformers.
  Kim S, Chen J, Cheng T et al. (2025) PubChem 2025 update. *Nucleic Acids Res* 53:D1516-D1525. PMID 39558165.
- **Side-chain pKa values**
  Thurlkill RL, Grimsley GR, Scholtz JM, Pace CN (2006) pK values of the ionizable groups of proteins.
  *Protein Sci* 15:1214-1218. PMID 16597822.
  Fitch CA, Platzer G, Okon M et al. (2015) Arginine: its pKa value revisited. *Protein Sci* 24:752-761. PMID 25808204.
- **Hydropathy scale**
  Kyte J, Doolittle RF (1982) A simple method for displaying the hydropathic character of a protein.
  *J Mol Biol* 157:105-132. PMID 7108955.
- **Levels of protein structure** - IUPAC-IUB Commission on Biochemical Nomenclature (1970) Abbreviations
  and symbols for the description of the conformation of polypeptide chains. *Biochemistry* 9:3471-3479. PMID 5509841.
- **Mol\*** - 3D viewer (MIT licence).
  Sehnal D, Bittrich S, Deshpande M et al. (2021) Mol* Viewer: modern web app for 3D visualization and
  analysis of large biomolecular structures. *Nucleic Acids Res* 49:W431-W437. PMID 33956157.
- **Biopython** - codon table and hydropathy values in the data pipeline.
  Cock PJ, Antao T, Chang JT et al. (2009) Biopython: freely available Python tools for computational
  molecular biology and bioinformatics. *Bioinformatics* 25:1422-1423. PMID 19304878.
- **Other software used to build the data**: RDKit, gemmi, Polars, Snakemake, Playwright (licences below).

All references above were checked against PubMed. Sequence-motif sources are listed with each motif in
the app's Atlas.

## Licence

- **Code**: MIT licence (`LICENSE`).
- **ProteinQuiz content** (curated texts in `tools/curation/`, the question bank and the derived structure and
  amino acid files produced by the pipeline): Creative Commons Attribution 4.0 (CC BY 4.0,
  https://creativecommons.org/licenses/by/4.0/). Attribution: "ProteinQuiz contributors", plus the data
  sources above.
- **Data sources keep their own terms**: PDB coordinates CC0 1.0; Pfam and InterPro CC0 1.0; CATH CC BY 4.0;
  SCOPe data "freely available to all users"; SIFTS under the EMBL-EBI terms of use (attribution expected);
  PubChem data created by NCBI are in the public domain (acknowledgement requested). The repository contains
  no copies of these databases: the pipeline downloads them from the providers.
- **Third-party software**: the Mol* viewer (MIT licence, `App/Resources/viewer/molstar/LICENSE`) is downloaded
  at build time by `tools/fetch_molstar.sh` and checked against a pinned SHA-256. The data pipeline uses
  Biopython, RDKit (BSD), gemmi (MPL 2.0), Polars, Snakemake, requests, PyYAML (MIT/Apache) and Playwright
  (Apache 2.0); versions in `requirements.txt`. The seeded random-number generators follow the public-domain
  SplitMix64 and mulberry32 algorithms.

## Repository layout

```
Package.swift, Sources/, Tests/   Swift package: ProteinQuizCore (logic), ProteinQuizUI (views), ProteinQuiz (app)
App/                              Info.plist template, app icon, Mol* viewer page (viewer.html, viewer.js)
tools/curation/                   hand-written concept criteria and texts (YAML)
tools/pipeline/                   data pipeline (Python); tools/Snakefile runs it in order
tools/tests/                      tests of the exported content (pytest)
tools/build_app.sh, make_icon.swift, fetch_molstar.sh, viewer_snapshot.py   build and check scripts
```
