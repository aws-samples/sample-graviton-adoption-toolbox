# Why night-time launches of mall-web-asg fail again (eu-west-1)

## Short answer

The Graviton rollout itself didn't break. The first two nights were clean because two On-Demand Capacity Reservations (ODCRs) were holding m8g.24xlarge capacity. Both were cancelled on the morning of 2030-04-03. From that evening on, every night the primary type (m8g.24xlarge) gets `InsufficientInstanceCapacity` (ICE) in both AZs during the evening peak. Nothing replaced the reservations when they were released, so the web tier went back to competing for on-demand capacity at the busiest time of day.

## Evidence (CloudTrail, account 111122223333)

**Reservation lifecycle** (all calls by `assumed-role/platform-admin/ops`):

| Time (UTC) | Action | Reservation | AZ (AZ ID) | Type × count |
|---|---|---|---|---|
| 2030-03-31 09:00 | CreateCapacityReservation | cr-0a1a1a1a1a1a1a1a1 | eu-west-1a (euw1-az1) | m8g.24xlarge × 100 |
| 2030-03-31 09:02 | CreateCapacityReservation | cr-0b2b2b2b2b2b2b2b2 | eu-west-1b (euw1-az2) | m8g.24xlarge × 100 |
| **2030-04-03 10:00** | **CancelCapacityReservation** | cr-0a1a1a1a1a1a1a1a1 | eu-west-1a | 100 |
| **2030-04-03 10:01** | **CancelCapacityReservation** | cr-0b2b2b2b2b2b2b2b2 | eu-west-1b | 100 |

No new reservation was created after that.

**RunInstances by mall-web-asg, per night** (each night is about 19:00–05:00 UTC):

| Night | m8g.24xlarge OK | m8g.24xlarge ICE | ICE rate | m8g.16xlarge OK (fallback) | ICE window (UTC) |
|---|---|---|---|---|---|
| 04-01 (ODCRs active) | 742 | 0 | 0% | 36 | none |
| 04-02 (ODCRs active) | 709 | 0 | 0% | 34 | none |
| 04-03 (ODCRs cancelled 10:00) | 392 | 258 | 40% | 253 | 20:07 → 01:55 |
| 04-04 | 380 | 246 | 39% | 269 | 20:05 → 01:58 |
| 04-05 | 399 | 277 | 41% | 261 | 20:01 → 01:58 |
| 04-06 | 431 | 261 | 38% | 267 | 20:07 → 01:54 |

- **Timing:** ICE starts the first evening after the cancellation and comes back every night. It happens only between about 20:00 and 02:00 UTC. The 19:00 hour and 02:00–05:00 are always clean.
- **Both AZs are hit.** 1a has 574 ICE errors and 1b has 468. Moving between the two current AZs doesn't help at peak.
- **Only m8g.24xlarge is short.** All 1,042 ICE errors are for m8g.24xlarge. The fallback m8g.16xlarge had 0 failures, and its use went up about 7× (≈35 → ≈260 per night).
- **Impact:** the fallback is keeping the tier up, but it's smaller. Launched capacity fell from about 73.5k vCPU on 04-01 to about 54k on 04-03, roughly 25–30% less. Total successful launches also dropped, from about 750–780 to about 650–700 per night. These are launch counts, not fleet size, so check the ASG's in-service capacity and the "fulfilled vs desired" figures to confirm any real shortfall. Users would see a smaller or slower-to-scale fleet at peak.
- The ICE error message itself says capacity exists elsewhere in the region. The ASG only uses two AZs (subnet-0aaa1111 → 1a, subnet-0bbb2222 → 1b) and two instance types.

## What to do now

| # | Action | Owner |
|---|---|---|
| 1 | **Restore reserved capacity before tonight's peak (by about 19:00 UTC).** Recreate ODCRs for m8g.24xlarge in eu-west-1a and eu-west-1b, sized to peak demand: before the cancellation, 100 per AZ meant zero ICE. Use `instanceMatchCriteria=open` so the ASG's launches use them automatically, or target them from the launch template. Add an `EndDate` and tags (owner, purpose=mall-web-asg peak). Create them while capacity is available, which is daytime and outside 20:00–02:00. If cost was why they were cancelled, at least reserve the evening window: create them each afternoon with an EndDate around 02:30 UTC, and accept that a same-day create can itself hit ICE. | Customer platform team (the `platform-admin` role that created and cancelled them) |
| 2 | **Diversify the ASG so it doesn't depend on one type in two AZs.** Add a third AZ subnet (eu-west-1c). Add more equivalent types to the mixed-instances policy, e.g. m7g.24xlarge, m8g.metal-24xl, c8g/r8g.24xlarge if the workload fits, and m8g.12xlarge. Set **instance weights by vCPU** so 16xlarge/12xlarge fallbacks count correctly toward desired capacity. Use the `price-capacity-optimized` (or `capacity-optimized-prioritized`) allocation strategy. | Customer web-tier / infrastructure team |
| 3 | **Pre-scale ahead of the peak.** Add scheduled scaling (around 19:00 UTC) or predictive scaling, and optionally a warm pool, so the instances are launched before 20:00 when capacity is tight. | Customer web-tier team |
| 4 | **Engage AWS capacity.** Open a support case or go through the account team (TAM/SA) with the AZ IDs **euw1-az1 and euw1-az2**, the type, the peak count and the 20:00–02:00 UTC window. Ask for a capacity-planning review and whether m8g.24xlarge supply in those AZs is improving. AWS can't guarantee on-demand capacity without a reservation, so this complements #1 and doesn't replace it. | AWS account team (TAM/SA), with the customer opening the case |

## What to do differently next time

| # | Practice | Owner |
|---|---|---|
| 1 | **Don't release a reservation without a replacement.** Treat ODCR cancellation as a production change: confirm which workloads depend on it, check its utilization at peak (not at 10:00 in the morning, when it looks idle), and have the replacement (longer-term reservation, future-dated ODCR, diversified ASG) in place first. "Two clean nights" showed the reservation was working, not that it was no longer needed. | Customer platform team, with sign-off from the web-tier owner |
| 2 | **Plan capacity as part of instance-type migrations.** For any move to a new or large instance type, write down the expected peak count per AZ and how it will be secured (ODCR / future-dated ODCR plus Savings Plans to offset cost), and how long that will last. Share it with the AWS account team before launch. | Customer web-tier team + AWS account team |
| 3 | **Alert on it.** Set an EventBridge rule on `CancelCapacityReservation` / `ModifyCapacityReservation` that notifies the web-tier owner. Add CloudWatch alarms on ODCR `InstanceUtilization`/`AvailableInstanceCount` and on ASG failed launches / `InsufficientInstanceCapacity`. | Customer platform / observability team |
| 4 | **Make diversification the default.** Every production ASG should have at least 3 AZs, at least 3–4 weighted instance types, and a capacity-aware allocation strategy, so a single-type shortage turns into a small mix change instead of failed launches. | Customer web-tier / infrastructure team |
| 5 | **Tag and time-box reservations.** Every ODCR gets owner/purpose tags and an explicit EndDate that matches the plan, so a release is a decision someone made on purpose. | Customer platform team |

## Notes

- AZ names are account-specific. Use the AZ IDs (euw1-az1 = eu-west-1a, euw1-az2 = eu-west-1b) when talking to AWS.
- The data shows launches only, not terminations or the ASG's desired capacity, so the exact peak fleet size isn't known. Size the new ODCRs from the ASG's in-service peak at about 20:00–02:00 UTC. Before the cancellation, 100 per AZ was enough.
