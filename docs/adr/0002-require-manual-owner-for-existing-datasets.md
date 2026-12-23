# Require a manually assigned owner for existing Datasets

Every **Dataset** must belong to a **User**, but **Datasets** created before **Users** existed have no owner, and no **User** exists yet when the schema changes. The change is therefore split into two revisions. The first adds users and an optional owner; the second makes the owner mandatory and deliberately fails while any **Dataset** has none. In between, someone registers and assigns the existing **Datasets** by hand.

## Considered Options

- **Keep the owner optional forever:** needs no manual step, but the database would not guarantee that every **Dataset** has an owner.
- **Assign a placeholder User:** migrates in one step, but leaves a fictitious person owning real health data, and nothing forces anyone to correct it.
- **Delete Datasets without an owner:** loses data.

## Consequences

- A plain `alembic upgrade head` fails on a database that still has **Datasets** without an owner. All pending revisions run in one transaction, so nothing is applied. Upgrade to the first revision explicitly, assign the owners, then continue.
- An empty database, as in CI, upgrades in one step.
- Until an owner is assigned, an existing **Dataset** is "not found" for every **User**.
