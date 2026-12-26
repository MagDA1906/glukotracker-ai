# GlukoTracker AI

Glucose analytics: collecting glucose measurements into datasets and computing analytics over them.

## Language

**User**:
A registered person who owns **Datasets**. Not necessarily the person whose glucose was measured: a parent can keep a child's data.
_Avoid_: Account, patient, client

**Dataset**:
A named collection of **Glucose Measurements** that analytics are computed over. It belongs to exactly one **User**, and only that **User** can access it.

**Glucose Measurement**:
A single blood glucose value in mmol/L taken at a specific moment, belonging to exactly one **Dataset**. A **Dataset** has at most one **Glucose Measurement** per moment; the same instant written in different time zones is one moment.
_Avoid_: Reading, sample, point

**Bulk Ingestion**:
An all-or-nothing addition of several **Glucose Measurements** to one **Dataset**: either every measurement is stored or none is. Once stored, a measurement is indistinguishable from one added individually.
_Avoid_: Batch (as a stored thing), import, upload

**Data Range**:
The moments of the first and the last **Glucose Measurement** in a **Dataset**. It says nothing about gaps in between.
_Avoid_: Range (alone), Coverage

**Target Range**:
The glucose limits, in mmol/L, that values are compared with: 3.9 to 10.0 unless the **User** names others.
_Avoid_: Range (alone), normal range

**Time in Range**:
The share of the covered time in a period that glucose spent within the **Target Range**. It describes the whole period only as far as its **Coverage** allows.

**Coverage**:
The share of a requested period that **Glucose Measurements** account for. A measurement accounts for a limited time after it, so longer gaps are not covered.
_Avoid_: Data Range, completeness

## Flagged ambiguities

- "Batch" refers only to the payload carrying a **Bulk Ingestion**. It is not a stored entity: it has no identity and is not remembered. If the origin of measurements ever needs tracking (e.g. "which import did this point come from"), it will be a separate, explicitly modelled entity (e.g. **Import**) decided on its own.
- Whose glucose a **Dataset** describes is not recorded. Owning a **Dataset** says who may access it, not who was measured. If the measured person ever matters, it will be a separate, explicitly modelled entity.
