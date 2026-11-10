# Why web-tier launches fail again at night (mall-web-asg, eu-west-1)

## Short answer
The first two nights after the Graviton rollout worked because **two On-Demand Capacity Reservations (ODCRs) were held for m8g.24xlarge**. Each covered 100 instances, one per AZ. The customer's own `platform-admin/ops` role **cancelled both reservations on 2030-04-03 at 10:00–10:01 UTC**. From that same evening, the ASG launches m8g.24xlarge from the shared On-Demand pool. At the nightly peak (about 20:00–02:00 UTC) that pool does not have enough m8g.24xlarge in either AZ, so launches fail with `InsufficientInstanceCapacity`. Nothing new broke. The capacity guarantee was taken away before the demand it covered had gone away.

## Evidence (CloudTrail, 2030-03-31 → 2030-04-07)

| Time (UTC) | Event | Actor |
|---|---|---|
| 03-31 09:00 | CreateCapacityReservation `cr-0a1a1a1a1a1a1a1a1`, m8g.24xlarge ×100, eu-west-1a (euw1-az1) | platform-admin/ops |
| 03-31 09:02 | CreateCapacityReservation `cr-0b2b2b2b2b2b2b2b2`, m8g.24xlarge ×100, eu-west-1b (euw1-az2) | platform-admin/ops |
| 04-03 10:00 | **CancelCapacityReservation** `cr-0a1a…` (1a) | platform-admin/ops |
| 04-03 10:01 | **CancelCapacityReservation** `cr-0b2b…` (1b) | platform-admin/ops |
| 04-03 20:07 | First `Server.InsufficientInstanceCapacity` for m8g.24xlarge | AutoScaling (mall-web-asg) |

Launch results per night. A night runs from 19:00 to 05:00 UTC. All calls come from the Auto Scaling service role for `mall-web-asg`.

| Night starting | ODCRs active | m8g.24xl OK | m8g.24xl ICE | ICE share of 24xl tries | m8g.16xl OK |
|---|---|---|---|---|---|
| 04-01 | yes | 742 | 0 | 0% | 36 |
| 04-02 | yes | 709 | 0 | 0% | 34 |
| 04-03 | **cancelled that morning** | 392 | 258 | 40% | 253 |
| 04-04 | no | 380 | 246 | 39% | 269 |
| 04-05 | no | 399 | 277 | 41% | 261 |
| 04-06 | no | 431 | 261 | 38% | 267 |

What the data shows:
- **Both AZs fail about equally**: 1a/euw1-az1 had 574 errors and 1b/euw1-az2 had 468. This is a shortage of one instance type across the region at peak, not a problem with one subnet or AZ.
- **The time pattern repeats every night.** Errors only occur between about 20:00 and 02:00 UTC. They stop by 02:00, and early-morning launches succeed. This is peak-hour contention for m8g.24xlarge in the shared pool.
- **The failure is a capacity problem, not a configuration or permissions problem.** Every error is `InsufficientInstanceCapacity` for m8g.24xlarge. There are no other error codes.
- **The fallback works but is too narrow.** m8g.16xlarge never failed. After the cancellation, fallback launches rose from about 35 to about 260 per night, so the ASG is covering for the missing 24xlarge capacity. But a 16xlarge has two-thirds of the vCPU and memory of a 24xlarge. Unless the ASG uses instance weights, each fallback instance adds less capacity than the ASG counts it for. Failed launches also add retries and delay scale-out at the busiest time.

## What to do now

| # | Action | Owner |
|---|---|---|
| 1 | **Recreate ODCRs for m8g.24xlarge in eu-west-1a and eu-west-1b before tonight's 19:00 UTC scale-out.** Before the cancellation, 100 per AZ gave zero ICE errors, so use at least that. Size them to the real nightly peak from ASG metrics. Use `open` matching (as before) so the ASG uses them automatically, or `targeted` plus a reference in the launch template. If on-demand ODCR creation itself returns ICE, retry in smaller amounts and escalate (action 3). | Customer (platform/ops team, the owner of the `platform-admin` role) |
| 2 | **Widen the fallback in `mall-web-asg` right away.** Use a Mixed Instances Policy with several equivalent Graviton types, for example m8g.24xlarge, m8g.16xlarge, m7g.16xlarge, c8g/r8g of similar size, or attribute-based instance type selection. Use the `prioritized` (or `capacity-optimized-prioritized` with Spot) allocation strategy and **set instance weights** (e.g. 24xl = 3, 16xl = 2) so fallback instances count correctly against desired capacity. | Customer (web-tier/application team that owns the ASG) |
| 3 | **Ask AWS for help with m8g.24xlarge capacity in euw1-az1 and euw1-az2 at 20:00–02:00 UTC.** Open a support case or go through the account team (TAM/SA) to escalate the capacity request. Give **AZ IDs**, not AZ names, because AZ names map to different physical AZs in each account. | Customer opens it; the AWS account team (TAM/SA) drives it with EC2 capacity |
| 4 | Until 1–3 are done, **raise the ASG's minimum/desired capacity before 19:00 UTC with scheduled scaling**. Capacity obtained in the afternoon, when it is easier to get, is then already running before the peak. | Customer (web-tier team) |

## What to do differently next time

| # | Change | Owner |
|---|---|---|
| 1 | **Treat ODCRs for a new instance type as part of steady state, not as a launch-day crutch.** Before cancelling, check that peak demand fits in the shared pool, e.g. cancel one AZ for one night and watch for ICE, or set an end date that is reached only after a full traffic cycle has been watched. Here the reservations were dropped after 2 nights while nightly demand was unchanged. | Customer (platform/ops team) |
| 2 | **Put a check on CancelCapacityReservation.** Require change approval. Add an EventBridge rule on CloudTrail `CancelCapacityReservation` that alerts the web-tier owner, and an alarm on ASG launch failures and the `InsufficientInstanceCapacity` error rate. | Customer (platform/ops team plus web-tier team) |
| 3 | **Plan capacity for large or new instance types ahead of time.** Share the forecast with the AWS account team before the rollout. Use future-dated ODCRs or Capacity Reservation Fleets for planned demand. Use Savings Plans or Reserved Instances for the discount. They lower the price but **do not reserve capacity**, so keep ODCRs as well. | Customer, with the AWS account team (TAM/SA) |
| 4 | **Design the ASG to be flexible from the start.** Use several sizes and families, weights, and at least 3 AZs (add eu-west-1c) so that a shortage of one type in one AZ does not block scale-out. | Customer (web-tier/architecture team) |
| 5 | **Coordinate with AWS using AZ IDs** (euw1-az1, euw1-az2) in every capacity request and runbook. | Customer and AWS account team |

## Ownership summary
- **Customer platform/ops team** (`platform-admin/ops`): recreate and keep the ODCRs, add a change gate and alerting on reservation changes, and own capacity reservations in general.
- **Customer web-tier team** (owns `mall-web-asg`): mixed-instance and weighted fallback, more AZs, scheduled pre-scaling, ICE alarms.
- **AWS account team (TAM/SA) with EC2 capacity**: escalate the capacity request, advise on future-dated reservations and on how much capacity is likely obtainable. AWS cannot recreate the cancelled reservations. Only the customer can create or cancel ODCRs.

## Limits of this analysis
The export has no TerminateInstances events or ASG metrics, so it does not show how many instances were in service at peak. It also cannot show whether the ODCRs were fully used. Size the new reservations from the ASG's GroupInServiceInstances or desired-capacity peak, not only from the earlier figure of 100 per AZ.
