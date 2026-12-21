# GlukoTracker AI

Glucose analytics: collecting glucose measurements into datasets and computing analytics over them.

## Language

**Dataset**:
A named collection of **Glucose Measurements** that analytics are computed over.

**Glucose Measurement**:
A single blood glucose value in mmol/L taken at a specific moment, belonging to exactly one **Dataset**. A **Dataset** has at most one **Glucose Measurement** per moment; the same instant written in different time zones is one moment.
_Avoid_: Reading, sample, point

**Bulk Ingestion**:
An all-or-nothing addition of several **Glucose Measurements** to one **Dataset**: either every measurement is stored or none is. Once stored, a measurement is indistinguishable from one added individually.
_Avoid_: Batch (as a stored thing), import, upload

## Flagged ambiguities

- "Batch" refers only to the payload carrying a **Bulk Ingestion**. It is not a stored entity: it has no identity and is not remembered. If the origin of measurements ever needs tracking (e.g. "which import did this point come from"), it will be a separate, explicitly modelled entity (e.g. **Import**) decided on its own.
