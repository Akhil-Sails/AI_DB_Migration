# Research: PII protection in database migration tools

**Date:** 2026-12-22
**Question:** How do existing migration and data-protection platforms find PII, let people choose a protection method, and gate the load? What should AgenticDBMigrator copy or improve?
**Method:** Web search of vendor documentation and standards pages (listed at the end), structured the way the BMAD technical-research skill lays out a study (landscape, options, practices, recommendation). I did not run that skill's interactive workflow. Findings come from search summaries, not full-page reads, so check the linked pages before quoting any figure or rule in a compliance document.

## 1. What comparable tools do

| Tool | Finds PII | Protection choices | Approval / gate | Notes |
| --- | --- | --- | --- | --- |
| AWS DMS | Separate step. An AWS walkthrough uses Amazon Macie to find PII, then builds transformation rules from the result | Column-level masking (since DMS 3.5.4): digit randomize, digit mask, hash | None built in; the person writes the rules | Hash suits key columns because it is consistent and unique. Masked columns are excluded from DMS data validation. |
| Microsoft SQL Server / Purview | Data Discovery & Classification scans column names and types and suggests labels; Purview can auto-label with rules | Labels and information types only. Dynamic Data Masking is configured separately | Label review in SSMS or Purview | Labels in SSMS and Purview do not sync. Dynamic Data Masking hides values at query time; it does not encrypt, and users with high privileges still see real values. |
| Google Sensitive Data Protection | Detectors (infoTypes) on the data itself | Redaction, masking, crypto-based tokenization (reversible), one-way hashing, date shifting, bucketing | Done by the caller in the job configuration | Date shifting keeps the order and spacing of events; generalizing a date to a year loses it. Deterministic encryption is recommended for tokens unless the original format must be kept. |
| Fivetran | Customer picks columns | Block (do not send) or hash (SHA-256 with a per-destination salt) | Configured per connector | Hashing applies to future syncs only. Primary-key columns can be neither blocked nor hashed. |
| PostgreSQL Anonymizer + pgcrypto | Rules are declared by the DBA with security labels | Masking functions, pseudonymization (hash), faker values, static masking that rewrites data, anonymous dumps | Not applicable (library) | Hashing and encryption are pseudonymization, not anonymization. Rules are not inherited by partitions. |
| Informatica, Delphix, Tonic, Immuta (test-data and masking suites) | Built-in discovery plus manual tagging | Wide menus incl. substitution, shuffling, tokenization, synthetic data | Policy-based workflows | Vendor comparison pages gave little detail on tokenization or format-preserving encryption. Not verified. |

## 2. Techniques and when each fits

- **Masking** (partial hiding, such as the last four characters). Keeps shape and length, loses the value. Fits display and test data, and PAN truncation.
- **Hashing.** One-way. A plain hash of a low-entropy value (SSN, phone, email) can be reversed by trying every candidate, so use a keyed hash (HMAC). The PCI council requires keyed hashes for stored card numbers from 31 March 2025. The same input gives the same output, so joins still work.
- **Encryption.** Reversible with the key. Needs key custody and a plan for who may decrypt. Output is longer than the input, so the target column must be wider.
- **Generalization** (date to year, address to region). Keeps analytic value, loses precision. Date shifting is the alternative when ordering matters.
- **Redaction / blocking.** Strongest protection, loses the value entirely.
- **Tokenization** (a lookup table replaces the value). Needs a vault. Not implemented here.
- **Regulatory point.** Hashing and encryption are pseudonymization, so the result is still personal data under GDPR. The EDPB published guidelines on pseudonymisation in January 2025; I did not read the full text.

## 3. Best practices that show up repeatedly

1. Discover first, then decide per column, and let a person correct the result. (AWS/Macie flow, Purview label review.)
2. Treat the choice as a type problem: a method must fit the destination column. (AWS restricts masking options by type; our `allowed` list does the same.)
3. Use keyed hashing for identifiers, and keep it consistent so keys still join. (AWS, Fivetran, PCI.)
4. Do not hash or mask primary and foreign key columns without thinking: uniqueness and references break. (Fivetran blocks it; AWS advises hashing only for key columns.)
5. Validate masked data differently: row counts, not values. (AWS excludes masked columns from validation.)
6. Keep keys out of source control and plan their custody. Reversible methods are only as safe as the key.
7. Record what was protected and when, as evidence for audits.

## 4. How AgenticDBMigrator compares after this change

| Capability | Status |
| --- | --- |
| Automatic discovery | By column name only; no data is read. Misses PII in generic columns ("notes", "value"). |
| Review and correction in a filterable table | Done (PII tab). |
| Method per column, limited by destination type | Done: keep, mask, hash (keyed SHA-256), encrypt (Fernet), generalize date to year, redact. |
| Mandatory approval before load | Done: stage stays at Approve, copy and pipeline start refuse (HTTP 409). Approval is undone by any mapping or classification change. |
| Validation | Count-based already, so protected columns do not cause false mismatches. |
| Audit trail | Only the stored plan and approval signature. No who/when record. |
| Key management | A local key file, git-ignored. No rotation, no external key store. |

## 5. Opportunities (ranked by value for this tool)

1. **Value-based detection, run locally.** Sample values on the source machine (never an LLM) and match patterns (card numbers with a checksum, SSN shape, email shape). Closes the biggest gap and fits the "no row data to the LLM" rule.
2. **Key columns guard.** Warn or block hashing and masking on primary and foreign keys, and offer a consistent keyed hash for both sides of a relationship.
3. **Date shifting** as an alternative to year-only generalization where event order matters.
4. **Audit record** of the approval (who, when, plan signature) shown in the run logs.
5. **External key store** (key vault) and key rotation for hash and encrypt.
6. **Per-migration PII plans.** The plan is one global file like the mapping, so two migrations share it.
7. **Format-preserving options** (keep length and character class) for legacy systems that validate shape.
8. **Policy presets** (PCI, GDPR, HIPAA) that pre-select methods per category.

## 6. Recommendation

Keep the current design: discover by name, review in a table, one method per column constrained by type, mandatory approval. Add value-based local detection first, then the key-column guard and an approval audit record. Do not claim anonymization: hash, encrypt and mask outputs are pseudonymized data and still need the same access controls.

## Sources

- AWS DMS data masking: https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Tasks.CustomizingTasks.TableMapping.SelectionTransformation.Masking.html
- AWS blog, masking PII with DMS and Macie: https://aws.amazon.com/blogs/database/mask-pii-data-using-aws-dms-and-amazon-macie-during-migration
- SQL Server data discovery and classification: https://learn.microsoft.com/azure/sql-database/sql-database-data-discovery-and-classification
- Microsoft Purview sensitivity labels in the Data Map: https://learn.microsoft.com/en-au/purview/data-map-sensitivity-labels
- SQL Server dynamic data masking: https://learn.microsoft.com/en-us/sql/relational-databases/security/dynamic-data-masking
- Google Sensitive Data Protection transformations: https://docs.cloud.google.com/sensitive-data-protection/docs/transformations-reference
- Google date shifting: https://docs.cloud.google.com/sensitive-data-protection/docs/concepts-date-shifting
- Fivetran data blocking and column hashing: https://fivetran.com/docs/using-fivetran/features/data-blocking-column-hashing
- PostgreSQL Anonymizer: https://postgresql-anonymizer.readthedocs.io/en/stable/configure/
- EDPB pseudonymisation guidelines 01/2025: https://www.edpb.europa.eu/public-consultations/guidelines-012025-on-pseudonymisation_fi
- PCI SSC FAQs on rendering PAN unreadable: https://www.pcisecuritystandards.org/faqs/1222/
