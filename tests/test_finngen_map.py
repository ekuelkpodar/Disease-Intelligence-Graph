"""FinnGen endpoint -> MONDO mapping on a synthetic definition table and ontology (no project data needed)."""
import zipfile

import polars as pl

from dig.ingest import finngen_map as F

XREFS = pl.DataFrame({"mondo": ["M:mi", "M:t2d_a", "M:t2d_b", "M:t2d_parent", "M:imm8", "M:asthma", "M:other"],
                      "xref": ["ICD10WHO:I21", "ICD10CM:E11.2", "ICD10CM:E11.9", "ICD10CM:E11.0", "ICD10CM:D83.8",
                               "ICD10CM:J45", "MESH:D000001"]})
ANC = {"M:t2d_a": {"M:t2d_parent"}, "M:t2d_b": {"M:t2d_parent"}}


def _defs():
    rows = [{"NAME": "MI", "HD_ICD_10": "I21|I22", "COD_ICD_10": "I21"},              # I22 has no MONDO class
            {"NAME": "T2D_ICD", "HD_ICD_10": "E11"},                                 # only finer codes in MONDO
            {"NAME": "T2D", "INCLUDE": "T2D_ICD|T2D_DRUGS", "CONDITIONS": "!T1D"},    # composite, conditional
            {"NAME": "T2D_DRUGS", "KELA_ATC": "A10B"},                               # registry only
            {"NAME": "IMM", "HD_ICD_10": "%D83[8-9]", "HD_ICD_10_EXCL": "D839"},
            {"NAME": "ASTHMA", "HD_ICD_10": "$!$", "COD_ICD_10": "J45"},              # falls back to cause of death
            {"NAME": "CVD", "HD_ICD_10": "I"},                                        # a whole chapter
            {"NAME": "RARE", "HD_ICD_10": "Q999"}]
    return F.definitions(rows)


def test_patterns_are_split_and_broad_ones_recognised():
    assert F.alternatives("I200|I21| %g403 |$!$") == ["I200", "I21", "G403"]
    assert F.is_broad("I") and F.is_broad("K8") and not F.is_broad("D83[8-9]") and not F.is_broad("I21")


def test_character_classes_are_written_out():
    assert F.expand("A7[0-4]") == ["A70", "A71", "A72", "A73", "A74"]
    assert F.expand("D83[89]") == ["D838", "D839"] and F.expand("I21") == ["I21"]
    assert F.expand("E1[0-1][0-1]") == ["E100", "E101", "E110", "E111"]
    assert F.expand("I2[^1]") == ["I2[^1]"] and F.expand("I2.") == ["I2."]            # other syntax: left as a pattern


def test_a_range_is_not_mistaken_for_the_one_code_mondo_has():
    who, cm = F.code_index(pl.DataFrame({"mondo": ["M:trachoma"], "xref": ["ICD10CM:A71"]}))
    m, _ = F.map_endpoints(F.definitions([{"NAME": "CHLAM", "HD_ICD_10": "A7[0-4]"}]), who, cm, {})
    assert m.select("mondo", "n_alternatives", "unmapped_alternatives").rows() == [("M:trachoma", 5, 4)]
    assert F.strict(m).height == 0


def test_mapping_known_answer():
    who, cm = F.code_index(XREFS)
    m, why = F.map_endpoints(_defs(), who, cm, ANC, ["MI", "T2D_ICD", "T2D", "T2D_DRUGS", "IMM", "ASTHMA", "CVD", "RARE", "GONE"])
    got = {(r["phenocode"], r["mondo"]): r for r in m.iter_rows(named=True)}
    assert set(got) == {("MI", "M:mi"), ("T2D_ICD", "M:t2d_parent"), ("T2D", "M:t2d_parent"), ("IMM", "M:imm8"),
                        ("ASTHMA", "M:asthma")}
    assert got[("MI", "M:mi")]["match"] == "exact" and got[("MI", "M:mi")]["scheme"] == "who"
    # E11: MONDO has E11.0, E11.2 and E11.9; the two children of the E11.0 class are dropped in favour of it
    assert got[("T2D_ICD", "M:t2d_parent")]["match"] == "narrower"
    assert got[("T2D", "M:t2d_parent")]["via"] == "include" and got[("T2D", "M:t2d_parent")]["conditional"]
    # D83.8 exists only as an ICD-10-CM subcode, and the endpoint has an exclusion column
    assert got[("IMM", "M:imm8")]["scheme"] == "cm_subcode" and got[("IMM", "M:imm8")]["has_exclusion"]
    assert got[("IMM", "M:imm8")]["unmapped_alternatives"] == 1                 # D83.9 has no class
    assert got[("ASTHMA", "M:asthma")]["scheme"] == "who"                       # three characters: same in WHO and CM
    assert why == {"chapter_or_block_only": 1, "mapped_exact": 3, "mapped_narrower": 2, "no_icd10_code": 1,
                   "no_mondo_class": 1, "not_in_definitions": 1}
    assert got[("MI", "M:mi")]["unmapped_alternatives"] == 1                  # I22 has no class: MI is broader than M:mi
    assert F.strict(m)["phenocode"].to_list() == ["ASTHMA"]
    m2 = m.with_columns((pl.col("phenocode") == "ASTHMA").alias("changed_since_R6"))
    assert F.strict(m2).height == 1 and F.strict(m2, "R6").height == 0           # definition changed since R6


def test_changed_definitions_are_found():
    old, new = _defs(), _defs()
    new["MI"] = {**new["MI"], "pattern": "I21"}
    new["T2D_ICD"] = {**new["T2D_ICD"], "pattern": "E11|E12"}
    assert F.changed_definitions(old, new) == {"MI", "T2D_ICD", "T2D"}           # T2D changes through its INCLUDE


def test_xlsx_reader_handles_shared_and_inline_strings(tmp_path):
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    shared = f'<sst {ns}><si><t>NAME</t></si><si><t>HD_ICD_10</t></si><si><r><t>I9</t></r><r><t>_MI</t></r></si></sst>'
    sheet = (f'<worksheet {ns}><sheetData>'
             '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="C1" t="s"><v>1</v></c></row>'
             '<row r="2"><c r="A2" t="s"><v>2</v></c><c r="C2" t="inlineStr"><is><t>I21|I22</t></is></c><c r="D2"><v>7</v></c></row>'
             '<row r="3"><c r="C3" t="inlineStr"><is><t> </t></is></c></row>'
             '</sheetData></worksheet>')
    p = tmp_path / "defs.xlsx"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("xl/sharedStrings.xml", shared)
        z.writestr("xl/worksheets/sheet1.xml", sheet)
    assert F.read_xlsx(p) == [{"NAME": "I9_MI", "HD_ICD_10": "I21|I22"}, {}]       # column D has no header: ignored
