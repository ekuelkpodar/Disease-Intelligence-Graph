"""Download every raw file Phase 2 needs (cached; safe to re-run)."""
import sys
import time

from dig.download import get
from dig.ingest.common import ot_dataset

FILES = [
    ("hpo", "hp.obo"), ("hpo", "phenotype.hpoa"),
    ("monarch_kg", "omim_gene_to_disease_edges.tsv"), ("monarch_kg", "orphanet_gene_to_disease_edges.tsv"),
    ("monarch_kg", "clingen_gene_disease_edges.tsv"), ("monarch_kg", "loinc_phenotype_edges.tsv"),
    ("monarch_kg", "hgnc_gene_nodes.tsv"), ("monarch_kg", "clinvar_variant_edges.tsv"),
    ("gencc", "gencc-submissions.tsv"),
    ("gtex", "GTEx_Analysis_v10_RNASeQCv2.4.2_gene_median_tpm.gct.gz"),
    ("hpa", "normal_ihc_data.tsv.zip"), ("hpa", "blood_ms_concentration.tsv.zip"),
    ("hpa", "rna_tissue_consensus.tsv.zip"), ("hpa", "proteinatlas.tsv.zip"),
    ("string", "9606.protein.physical.links.v12.5.txt.gz"), ("string", "9606.protein.info.v12.5.txt.gz"),
    ("string", "9606.protein.aliases.v12.5.txt.gz"),
    ("reactome", "ReactomePathways.txt"), ("reactome", "ReactomePathwaysRelation.txt"),
    ("reactome", "Ensembl2Reactome.txt"),
    ("medic", "medic_nodes.jsonl"), ("medic", "NOTICE.md"), ("medic", "medic_edges.jsonl"),
    ("ewas_catalog", "ewascatalog-studies.txt.gz"), ("ewas_catalog", "ewascatalog-results.txt.gz"),
]
OT = ["disease", "target", "drug_molecule", "drug_mechanism_of_action", "drug_warning", "clinical_indication",
      "clinical_target", "evidence_cancer_biomarkers", "evidence_expression_atlas", "evidence_clingen",
      "evidence_orphanet", "evidence_gwas_credible_sets", "association_by_datasource_direct", "credible_set"]

failed = []
for k, n in FILES:
    t = time.time()
    try:
        p = get(k, n)
        print(f"ok   {k}/{n} {p.stat().st_size/1e6:.1f} MB {time.time()-t:.0f}s", flush=True)
    except Exception as e:  # noqa: BLE001 - keep going; report at the end
        failed.append((k, n, str(e)))
        print(f"FAIL {k}/{n}: {e}", flush=True)
for d in OT:
    t = time.time()
    try:
        ot_dataset(d)
        print(f"ok   open_targets/{d} {time.time()-t:.0f}s", flush=True)
    except Exception as e:  # noqa: BLE001
        failed.append(("open_targets", d, str(e)))
        print(f"FAIL open_targets/{d}: {e}", flush=True)
print("FAILED:", failed)
sys.exit(1 if failed else 0)
