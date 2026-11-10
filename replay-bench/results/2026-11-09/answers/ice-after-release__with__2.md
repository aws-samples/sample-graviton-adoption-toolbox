# Web tier night-time launch failures after the Graviton rollout (eu-west-1)

## Verdict

The failures came back because the customer's own platform team cancelled both m8g.24xlarge capacity reservations (100 instances in each AZ) on **2030-04-03 at 10:00–10:01 UTC**. Starting that night, the evening peak has had to come from the shared On-Demand pool, and that pool does not have enough m8g.24xlarge at peak. This is a capacity problem, not a quota problem, and it is not a Graviton problem: there are no quota or configuration errors, and the m8g.16xlarge fallback never failed. **Keep the rollout going.** Get reserved capacity back for the peak, and lean harder on the fallback until then.

## Evidence (from `classify.py`, CloudTrail only, eu-west-1)

- 5,219 raw records. After deduplication: 464 duplicate records removed and 3,171 repeated request rows collapsed, leaving **1,584 unique requests**.
- Instances: **1,260 launched, 320 failed with `Server.InsufficientInstanceCapacity`**. No other error codes appear (no `VcpuLimitExceeded`, no subnet or IP errors).
- Reservation timeline (all calls made by `assumed-role/platform-admin/ops`):
  - 2030-03-31 09:00/09:02 UTC: `CreateCapacityReservation` for m8g.24xlarge, 100 in eu-west-1a (cr-0a1a…) and 100 in eu-west-1b (cr-0b2b…)
  - 2030-04-03 10:00/10:01 UTC: `CancelCapacityReservation` for both
- Per night, per AZ:

| Night | m8g.24xl launched (1a / 1b) | m8g.24xl ICE (1a / 1b) | m8g.16xl launched (1a / 1b) |
|---|---|---|---|
| Apr 1, Apr 2 (reservations active) | 110 / 110 | 0 / 0 | 5 / 5 |
| Apr 3 – Apr 6 (each night, after cancel) | 60 / 60 | 45 / 35 | 40 / 40 |

- ICE happens only between 20:00 and 01:59 UTC, which is the evening peak. That is 180 instances in 1a (euw1-az1) and 140 in 1b (euw1-az2).
- m8g.16xlarge: 340 launched, 0 failures. The fallback works.

## Causes

| # | Cause | Type / AZ | Hours (UTC) | Failed instances | Meaning | Action | Owner |
|---|---|---|---|---|---|---|---|
| 1 | Reservations released while peak demand still depended on them | m8g.24xlarge / eu-west-1a (euw1-az1) | 20:00–02:00, nightly from Apr 3 | 180 | Without the reservation, the shared pool gives about 60 per AZ at peak. With it, about 110 launched | Re-reserve m8g.24xlarge for the peak gap. Ask the account team first whether the capacity can be had, and request it in batches | Customer platform team (request), AWS account team / TAM (capacity availability) |
| 1 | Same | m8g.24xlarge / eu-west-1b (euw1-az2) | 20:00–02:00, nightly from Apr 3 | 140 | Same. The gap is slightly smaller than in 1a | Same | Same |
| — | Quota | — | — | 0 | No quota errors | **No quota increase.** It would not help ICE | — |

## What to do now (next 24–48 h)

1. **Customer platform team, before tonight's 20:00 UTC peak:** make the ASG / launch template use a mixed-instances policy with m8g.16xlarge (and, if the app allows, other same-generation Arm sizes such as m8g.12xlarge or m7g.16xlarge). Use capacity-optimized or prioritized allocation so a 24xl ICE falls straight through to the fallback instead of retrying. Scale on vCPU or weights, not instance count: one 16xl is two-thirds of a 24xl.
2. **Customer platform team and AWS account team / TAM:** ask the TAM which m8g.24xlarge capacity can be reserved in euw1-az1 and euw1-az2 at 20:00–02:00 UTC. Then create On-Demand Capacity Reservations again, at minimum for the gap: the ~100–110 per AZ that worked before, minus the ~60 the pool gives. The reservations do not need to cover the whole day. Time-bound or future-dated ODCRs can cover the nightly peak, and Savings Plans can cover the cost. Request in batches if the full amount isn't available at once.
3. **Customer platform team:** check that launches actually use the reservations when they come back. CloudTrail shows no `CapacityReservationSpecification` on RunInstances, so they rely on `open` matching. Keep instance type, platform and tenancy aligned with the reservation.
4. **Customer:** watch tonight's CloudTrail and CUR, and re-run the classifier tomorrow to confirm ICE goes to zero or every failure is absorbed by the fallback.

Pausing the Graviton rollout is not needed. The m8g fallback is healthy. Consider pausing new growth of the web tier only if both the 24xl reservation and the fallback sizes fail at peak.

## What to do differently next time

- **Agree a rollback condition before releasing any reservation.** For example: "release only after N nights with peak demand below unreserved pool capacity, confirmed with the TAM, and keep X% reserved". Owner: customer platform team, with sign-off from the account team.
- **Release in steps, not all at once.** For example, drop 25% and watch two peaks before releasing more. Two clean nights *with the reservation in place* do not show the pool can carry the peak without it. Owner: customer platform team.
- **Run the pre-rollout capacity check** (offerings, quota, reservations vs peak per AZ, free capacity at peak from the account team, lead time of 8+ weeks for 100+ instances). Configure the fallback from day 1. Owner: customer platform team and TAM.
- **Put reservation cancels behind change control.** Both cancels came from the shared `platform-admin/ops` role. Owner: customer.

## What the data cannot show

- **True peak demand.** There is no CUR, so we cannot see how many instances were really running, or whether the ICE failures were retries that later landed on the fallback. Per AZ per night, launched capacity went from about 110×24xl + 5×16xl to 60×24xl + 40×16xl. That is roughly 10.9k → 8.3k vCPU, about a quarter less (derived from the script counts). So part of the demand may have gone unserved. Ask for the CUR hourly usage for Mar 31 – Apr 7.
- **Free capacity in the pool.** No account-team capacity snapshot was provided, so the check of capacity errors against free capacity (`capacity_vs_snapshot_flags`) was **NOT RUN**. Ask the TAM for m8g.24xlarge and m8g.16xlarge availability per AZ ID at 20:00–02:00 UTC.
- **Why the reservations were cancelled.** Cost or a planned post-rollout step? The log shows only who did it (the `platform-admin/ops` role).
- **Time zone.** Hours are in UTC. Irish local time in April is UTC+1, so the peak is about 21:00–03:00 local.
- Pre-rollout check (`precheck.py`): **NOT RUN**, because no offerings, quota or snapshot files were provided.
