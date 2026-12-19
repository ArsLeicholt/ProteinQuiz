import SwiftUI
import ProteinQuizCore

/// Shown after an answer; the session does not advance until the student asks for the next question.
struct FeedbackView: View {
    @Environment(AppModel.self) private var model
    let question: Question
    let chosen: Int
    let resetToken: Int

    @State private var compare: (String, String)?
    private var correct: Bool { chosen == question.correctIndex }
    private var right: AnswerOption { question.options[question.correctIndex] }
    private var picked: AnswerOption { question.options[chosen] }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Label(correct ? "Correct" : "Not correct", systemImage: correct ? "checkmark.seal.fill" : "xmark.octagon.fill")
                .font(.title3.bold()).foregroundStyle(correct ? .green : .red)
            Text("Answer: \(right.text)").font(.headline)
            if let c = concept(right) {
                ConceptSummary(concept: c, shownFile: question.promptStructureFile ?? right.structureFile)
            } else if let m = seqMotif {
                SequenceMotifFacts(motif: m)
            } else if question.item.kind == "fundamentals_level" {
                Text("Definitions follow the IUPAC-IUB Commission on Biochemical Nomenclature.").font(.caption)
                if let c = model.content?.fundamentalsCitation { Text(c).font(.caption2).foregroundStyle(.secondary) }
            } else if let aa = aminoAcid {
                AminoAcidFacts(aa: aa)
            }
            if !correct {
                Divider()
                Text("Your answer: \(picked.text)").font(.headline)
                if let c = concept(picked) {
                    Text(c.description).font(.callout)
                    if !c.features.isEmpty {
                        Text("Distinguishing features: " + c.features.joined(separator: "; ")).font(.callout).foregroundStyle(.secondary)
                    }
                } else if let aa = model.content?.aminoAcid(named: picked.text) {
                    AminoAcidFacts(aa: aa)
                } else {
                    Text(aaExplanationForWrongOption()).font(.callout)
                }
                if let a = right.structureFile ?? question.promptStructureFile, let b = picked.structureFile {
                    Button("Compare structures side by side") { compare = (a, b) }
                }
            }
        }
        .padding()
        .frame(maxWidth: .infinity, alignment: .leading)
        .font(.callout)
        // Fits at the default window size; if a long text exceeds a small window it can still be
        // scrolled, but no scroll bar is drawn.
        .wrappedInHiddenScroll()
        .background(RoundedRectangle(cornerRadius: 10).fill(Color(nsColor: .underPageBackgroundColor)))
        .sheet(isPresented: Binding(get: { compare != nil }, set: { if !$0 { compare = nil } })) {
            if let (a, b) = compare, let content = model.content {
                VStack(spacing: 10) {
                    Text("Correct (left) and your choice (right)").font(.headline)
                    HStack {
                        MolViewer(fileURL: content.structureURL(a), format: "mmcif", contextURL: content.contextURL(for: a),
                                  seed: nil, style: model.viewerStyle)
                        MolViewer(fileURL: content.structureURL(b), format: "mmcif", contextURL: content.contextURL(for: b),
                                  seed: nil, style: model.viewerStyle)
                    }
                    Button("Close") { compare = nil }.keyboardShortcut(.cancelAction)
                }
                .padding().frame(width: 1000, height: 600)
            }
        }
    }

    private func concept(_ o: AnswerOption) -> Concept? { o.conceptID.flatMap { model.content?.concepts[$0] } }

    private var seqMotif: SequenceMotif? {
        question.item.kind.hasPrefix("seqmotif") ? model.content?.sequenceMotifs.first { $0.id == question.item.conceptID } : nil
    }

    private var aminoAcid: AminoAcid? {
        guard let c = model.content else { return nil }
        if question.item.conceptID.hasPrefix("aa_") {
            return c.aminoAcids.first { "aa_" + $0.id == question.item.conceptID }
        }
        return c.aminoAcid(named: right.text)
    }

    private func aaExplanationForWrongOption() -> String {
        switch question.item.kind {
        case "aa_to_codon", "codon_to_aa":
            if let aa = model.content?.aminoAcids.first(where: { $0.codons.contains(picked.text) }) {
                return "\(picked.text) encodes \(aa.name) (\(aa.threeLetter))."
            }
        case "aa_to_pka": return "That value belongs to another ionizable side chain."
        default: break
        }
        return ""
    }
}

/// Description, features, classification and sources of a concept.
struct ConceptSummary: View {
    @Environment(AppModel.self) private var model
    let concept: Concept
    let shownFile: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(concept.description)
            if !concept.features.isEmpty {
                Text("Distinguishing features").font(.subheadline.bold())
                ForEach(concept.features, id: \.self) { Text("• " + $0).font(.callout) }
            }
            if let f = concept.functionNote { Text(f).font(.callout).italic() }
            if let d = concept.displayNote { Text(d).font(.caption).foregroundStyle(.secondary) }
            Text("Classification: \(concept.criterionLabel)").font(.caption)
            if let file = shownFile, let rep = model.content?.representative(file: file) {
                HStack(spacing: 4) {
                    Text("Shown: PDB \(rep.pdb.uppercased()) chain \(rep.chain == "*" ? "all (assembly)" : rep.chain), \(rep.methodLabel), \(rep.residues) residues.")
                    Link("RCSB entry", destination: rep.rcsbURL)
                }.font(.caption)
                Text("Selected from: \(rep.source)").font(.caption).foregroundStyle(.secondary)
            }
            ForEach(databaseLinks, id: \.0) { Link($0.0, destination: $0.1).font(.caption) }
        }
    }

    private var databaseLinks: [(String, URL)] {
        var out: [(String, URL)] = []
        if case .array(let accs)? = concept.criterion["pfam"] {
            for a in accs.compactMap(\.string) {
                out.append(("InterPro/Pfam \(a)", URL(string: "https://www.ebi.ac.uk/interpro/entry/pfam/\(a)/")!))
            }
        }
        if let f = concept.criterion["scope_fold"]?.string ?? concept.criterion["scope_class"]?.string {
            out.append(("SCOPe \(f)", URL(string: "https://scop.berkeley.edu/sccs=\(f)")!))
        }
        if let a = concept.criterion["cath_architecture"]?.string {
            out.append(("CATH \(a)", URL(string: "https://www.cathdb.info/version/latest/cathnode/\(a)")!))
        }
        return out
    }
}

struct SequenceMotifFacts: View {
    let motif: SequenceMotif
    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("\(motif.name): \(motif.pattern)").font(.callout.bold())
            Text(motif.note)
            Text("A sequence match alone does not prove the function; context and structure matter.").font(.caption)
            Text("Source: \(motif.citation)").font(.caption2).foregroundStyle(.secondary)
            Text("Supporting sentence: \u{201C}\(motif.evidence)\u{201D}").font(.caption2).foregroundStyle(.secondary)
            if !motif.pmid.isEmpty, let url = URL(string: "https://pubmed.ncbi.nlm.nih.gov/\(motif.pmid)/") {
                Link("PubMed \(motif.pmid)", destination: url).font(.caption)
            }
        }
    }
}

struct AminoAcidFacts: View {
    let aa: AminoAcid
    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("\(aa.name) · \(aa.threeLetter) · \(aa.oneLetter) · \(aa.formula) (free amino acid)").font(.callout.bold())
            Text("Side-chain labels: " + aa.classes.map { $0.replacingOccurrences(of: "_", with: " ") }.joined(separator: ", ")).font(.callout)
            if let p = aa.sideChainPKaPeptide, let g = aa.sideChainGroup {
                Text("Side-chain \(g) pKa \(String(format: "%.2f", p)) (\(source(aa.sideChainPKaSource))).").font(.callout)
            }
            if !aa.codons.isEmpty { Text("Codons (NCBI table 1): " + aa.codons.joined(separator: ", ")).font(.callout) }
            if let r = aa.recoding { Text(r).font(.callout) }
            Text("C-alpha configuration: \(aa.alphaCIP == "none" ? "achiral" : aa.alphaCIP) (CIP); L-amino acid. Stereocentres: \(aa.stereocentres).")
                .font(.caption)
            Link("PubChem CID \(aa.pubchemCID)", destination: URL(string: "https://pubchem.ncbi.nlm.nih.gov/compound/\(aa.pubchemCID)")!)
                .font(.caption)
        }
    }

    private func source(_ s: String?) -> String {
        switch s {
        case "thurlkill2006": "Thurlkill et al. 2006, Protein Sci 15:1214, alanine pentapeptides, 25 C"
        case "fitch2015": "Fitch et al. 2015, Protein Sci 24:752; textbooks often give about 12.5"
        default: s ?? ""
        }
    }
}

extension View {
    /// Scrollable only as a fallback for very small windows; never shows a scroll bar.
    func wrappedInHiddenScroll() -> some View {
        ScrollView(.vertical) { self }.scrollIndicators(.never)
    }
}
