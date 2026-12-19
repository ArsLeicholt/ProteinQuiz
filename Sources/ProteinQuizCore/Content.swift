import Foundation

/// A structure-level concept (class, architecture, fold or domain).
public struct Concept: Sendable, Identifiable, Hashable {
    public let id: String
    public let name: String
    public let synonyms: [String]
    public let type: String
    public let module: String
    public let difficulty: Int
    public let description: String
    public let features: [String]
    public let functionNote: String?
    public let displayNote: String?
    public let textStatus: String
    public let criterion: [String: AnyCodableValue]

    /// Human-readable database criterion, e.g. "SCOPe 2.08 fold c.1".
    public var criterionLabel: String {
        if case .string(let v)? = criterion["scope_fold"] { return "SCOPe 2.08 fold \(v)" }
        if case .string(let v)? = criterion["scope_class"] { return "SCOPe 2.08 class \(v)" }
        if case .string(let v)? = criterion["cath_architecture"] { return "CATH v4.4 architecture \(v)" }
        if case .array(let v)? = criterion["pfam"] {
            return "Pfam " + v.compactMap { if case .string(let s) = $0 { s } else { nil } }.joined(separator: ", ")
        }
        return ""
    }
}

/// One verified structure file shown for a concept.
public struct Representative: Sendable, Identifiable, Hashable {
    public var id: String { file }
    public let file: String
    public let conceptID: String
    public let pdb: String
    public let chain: String
    public let method: String
    public let resolution: Double?
    public let title: String
    public let residues: Int
    public let source: String
    public let sourceURL: String
    public let contextFile: String?

    public var rcsbURL: URL { URL(string: "https://www.rcsb.org/structure/\(pdb.uppercased())")! }
    public var methodLabel: String {
        switch method {
        case "diffraction": resolution.map { String(format: "X-ray, %.2f \u{212B}", $0) } ?? "X-ray"
        case "EM": resolution.map { String(format: "cryo-EM, %.2f \u{212B}", $0) } ?? "cryo-EM"
        case "NMR": "solution NMR (model 1)"
        default: method
        }
    }
}

/// Small JSON value type for the loosely structured fields of the content database.
public enum AnyCodableValue: Codable, Sendable, Hashable {
    case string(String), number(Double), bool(Bool), array([AnyCodableValue]), object([String: AnyCodableValue]), null

    public init(from decoder: Decoder) throws {
        let c = try decoder.singleValueContainer()
        if c.decodeNil() { self = .null }
        else if let v = try? c.decode(Bool.self) { self = .bool(v) }
        else if let v = try? c.decode(Double.self) { self = .number(v) }
        else if let v = try? c.decode(String.self) { self = .string(v) }
        else if let v = try? c.decode([AnyCodableValue].self) { self = .array(v) }
        else { self = .object(try c.decode([String: AnyCodableValue].self)) }
    }

    public func encode(to encoder: Encoder) throws {
        var c = encoder.singleValueContainer()
        switch self {
        case .string(let v): try c.encode(v)
        case .number(let v): try c.encode(v)
        case .bool(let v): try c.encode(v)
        case .array(let v): try c.encode(v)
        case .object(let v): try c.encode(v)
        case .null: try c.encodeNil()
        }
    }

    public var string: String? { if case .string(let s) = self { s } else { nil } }
    public var double: Double? { if case .number(let d) = self { d } else { nil } }
}

/// An amino acid record (subset of the pipeline's table that the app uses).
public struct AminoAcid: Codable, Sendable, Identifiable, Hashable {
    public let id: String
    public let name: String
    public let oneLetter: String
    public let threeLetter: String
    public let standard: Int
    public let pubchemCID: Int
    public let formula: String
    public let molecularWeight: Double
    public let classes: [String]
    public let kyteDoolittle: Double?
    public let codons: [String]
    public let sideChainGroup: String?
    public let sideChainPKaPeptide: Double?
    public let sideChainPKaSource: String?
    public let alphaCIP: String
    public let stereocentres: Int
    public let svgZwitterion: String
    public let svgNeutral: String
    public let sdf3d: String
    public let conformerSource: String
    public let recoding: String?

    enum CodingKeys: String, CodingKey {
        case id, name, standard, formula, classes, codons, stereocentres, recoding
        case oneLetter = "one_letter", threeLetter = "three_letter", pubchemCID = "pubchem_cid"
        case molecularWeight = "molecular_weight", kyteDoolittle = "kyte_doolittle"
        case sideChainGroup = "side_chain_group", sideChainPKaPeptide = "side_chain_pka_peptide"
        case sideChainPKaSource = "side_chain_pka_source", alphaCIP = "alpha_cip"
        case svgZwitterion = "svg_zwitterion", svgNeutral = "svg_neutral", sdf3d = "sdf_3d"
        case conformerSource = "conformer_source"
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        func decodeList(_ k: CodingKeys) throws -> [String] {
            // the pipeline stores lists either as JSON arrays or as JSON-encoded strings
            if let v = try? c.decode([String].self, forKey: k) { return v }
            let s = try c.decode(String.self, forKey: k)
            return try JSONDecoder().decode([String].self, from: Data(s.utf8))
        }
        id = try c.decode(String.self, forKey: .id)
        name = try c.decode(String.self, forKey: .name)
        oneLetter = try c.decode(String.self, forKey: .oneLetter)
        threeLetter = try c.decode(String.self, forKey: .threeLetter)
        standard = try c.decode(Int.self, forKey: .standard)
        pubchemCID = try c.decode(Int.self, forKey: .pubchemCID)
        formula = try c.decode(String.self, forKey: .formula)
        molecularWeight = try c.decode(Double.self, forKey: .molecularWeight)
        classes = try decodeList(.classes)
        kyteDoolittle = try c.decodeIfPresent(Double.self, forKey: .kyteDoolittle)
        codons = try decodeList(.codons)
        sideChainGroup = try c.decodeIfPresent(String.self, forKey: .sideChainGroup)
        sideChainPKaPeptide = try c.decodeIfPresent(Double.self, forKey: .sideChainPKaPeptide)
        sideChainPKaSource = try c.decodeIfPresent(String.self, forKey: .sideChainPKaSource)
        alphaCIP = try c.decode(String.self, forKey: .alphaCIP)
        stereocentres = try c.decode(Int.self, forKey: .stereocentres)
        svgZwitterion = try c.decode(String.self, forKey: .svgZwitterion)
        svgNeutral = try c.decode(String.self, forKey: .svgNeutral)
        sdf3d = try c.decode(String.self, forKey: .sdf3d)
        conformerSource = try c.decode(String.self, forKey: .conformerSource)
        recoding = try c.decodeIfPresent(String.self, forKey: .recoding)
    }
}

/// A question item exactly as the pipeline exported it (the answer key and distractor pool).
public struct QuestionItem: Codable, Sendable, Identifiable {
    public struct Option: Codable, Sendable, Hashable {
        public let text: String
        public let conceptID: String?
        public let repFile: String?
        public let repFiles: [String]?
        public let svg: String?
        enum CodingKeys: String, CodingKey {
            case text, svg
            case conceptID = "concept_id", repFile = "rep_file", repFiles = "rep_files"
        }
    }
    public struct Show: Codable, Sendable, Hashable { public let svg: String?; public let sdf: String? }

    public let id: String
    public let module: String
    public let kind: String
    public let conceptID: String
    public let difficulty: Int
    public let prompt: String
    public let correct: Option
    public let correctAny: [Option]?
    public let distractors: [Option]
    public let show: Show?
    public let values: [String: Double]?
    public let minGap: Double?

    enum CodingKeys: String, CodingKey {
        case id, module, kind, difficulty, prompt, correct, distractors, show, values
        case conceptID = "concept_id", correctAny = "correct_any", minGap = "min_gap"
    }

    /// Item kinds whose prompt is a structure and whose options are names (or codes).
    public var showsStructureInPrompt: Bool {
        ["structure_to_name", "aa_structure_to_name", "aa_structure_to_one_letter"].contains(kind)
    }
    /// Item kinds whose options are structures.
    public var optionsAreStructures: Bool { ["name_to_structure", "aa_name_to_structure"].contains(kind) }
}

/// A sequence motif with the sentence from its cited abstract that supports it.
public struct SequenceMotif: Sendable, Identifiable, Hashable {
    public let id: String
    public let name: String
    public let pattern: String
    public let note: String
    public let pmid: String
    public let citation: String
    public let evidence: String
}

/// Read-only access to the bundled content database and its files.
public final class ContentStore: Sendable {
    public let root: URL
    public let concepts: [String: Concept]
    public let representatives: [String: [Representative]]
    public let items: [QuestionItem]
    public let aminoAcids: [AminoAcid]
    public let meta: [String: String]
    public let confusable: Set<Set<String>>
    public let sequenceMotifs: [SequenceMotif]
    public let fundamentalsCitation: String?

    public init(root: URL) throws {
        self.root = root
        let db = try SQLiteDatabase(path: root.appendingPathComponent("proteinquiz_content.sqlite").path, readOnly: true)
        let dec = JSONDecoder()
        func list(_ s: Any?) -> [String] {
            guard let s = s as? String, let a = try? dec.decode([String].self, from: Data(s.utf8)) else { return [] }
            return a
        }
        var cs: [String: Concept] = [:]
        for r in try db.query("SELECT * FROM concepts WHERE status = 'source_verified'") {
            let id = r["id"] as! String
            let crit = (try? dec.decode([String: AnyCodableValue].self, from: Data((r["criterion"] as? String ?? "{}").utf8))) ?? [:]
            cs[id] = Concept(id: id, name: r["name"] as! String, synonyms: list(r["synonyms"]),
                             type: r["type"] as! String, module: r["module"] as! String,
                             difficulty: Int(r["difficulty"] as? Int64 ?? 1),
                             description: r["description"] as? String ?? "", features: list(r["features"]),
                             functionNote: r["function_note"] as? String, displayNote: r["display_note"] as? String,
                             textStatus: r["text_status"] as? String ?? "", criterion: crit)
        }
        concepts = cs
        var reps: [String: [Representative]] = [:]
        for r in try db.query("SELECT * FROM representatives WHERE status = 'source_verified' ORDER BY file") {
            let rep = Representative(file: r["file"] as! String, conceptID: r["concept_id"] as! String,
                                     pdb: r["pdb"] as! String, chain: r["chain"] as! String,
                                     method: r["method"] as? String ?? "", resolution: r["resolution"] as? Double,
                                     title: r["title"] as? String ?? "", residues: Int(r["residues"] as? Int64 ?? 0),
                                     source: r["source"] as? String ?? "", sourceURL: r["source_url"] as? String ?? "",
                                     contextFile: r["context_file"] as? String)
            reps[rep.conceptID, default: []].append(rep)
        }
        representatives = reps
        items = try db.query("SELECT json FROM items ORDER BY id").map {
            try dec.decode(QuestionItem.self, from: Data(($0["json"] as! String).utf8))
        }
        aminoAcids = try db.query("SELECT json FROM amino_acids ORDER BY id").map {
            try dec.decode(AminoAcid.self, from: Data(($0["json"] as! String).utf8))
        }.sorted { $0.name < $1.name }
        var m: [String: String] = [:]
        for r in try db.query("SELECT key, value FROM meta") { m[r["key"] as! String] = r["value"] as? String }
        meta = m
        sequenceMotifs = try db.query("SELECT * FROM seq_motifs ORDER BY name").map {
            SequenceMotif(id: $0["id"] as! String, name: $0["name"] as! String, pattern: $0["pattern"] as! String,
                          note: $0["note"] as? String ?? "", pmid: $0["pmid"] as? String ?? "",
                          citation: $0["citation"] as? String ?? "", evidence: $0["evidence_sentence"] as? String ?? "")
        }
        fundamentalsCitation = try db.query("SELECT citation FROM fundamentals LIMIT 1").first?["citation"] as? String
        confusable = Set(try db.query("SELECT concept_a, concept_b FROM confusable").map {
            Set([$0["concept_a"] as! String, $0["concept_b"] as! String])
        })
    }

    public func structureURL(_ file: String) -> URL { root.appendingPathComponent("structures/\(file)") }
    public func aminoAcidURL(_ file: String) -> URL { root.appendingPathComponent("amino_acids/\(file)") }
    public func representative(file: String) -> Representative? {
        representatives.values.lazy.flatMap { $0 }.first { $0.file == file }
    }
    public func aminoAcid(named name: String) -> AminoAcid? { aminoAcids.first { $0.name == name } }
    public func contextURL(for file: String) -> URL? {
        representative(file: file)?.contextFile.map { structureURL($0) }
    }
}
