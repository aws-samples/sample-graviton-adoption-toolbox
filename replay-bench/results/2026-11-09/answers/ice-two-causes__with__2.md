# Graviton rollout: night-time launch failures (eu-west-1, nights of 2030-03-03 to 03-05)

## 1. Verdict

**Keep rolling out. Don't pause.** The failures are not caused by Graviton. They have four separate causes, and each has its own fix:

1. The m8g.24xlarge pool really is empty at the evening peak in both AZs.
2. m8g.16xlarge in eu-west-1a fails between 01:00 and 03:00 even though the account team's snapshot shows free capacity. This needs the TAM to investigate.
3. An On-Demand vCPU quota is being hit by c8g.4xlarge launches.
4. One subnet in eu-west-1b runs out of IP addresses.

None of these is fixed by going back to the old instances. Fixes 1, 3 and 4 are in the customer's hands and can be done today.

## 2. Causes

Counts come from `scripts/classify.py`, after removing 334 duplicate records and collapsing 2,259 repeated rows for the same request. That leaves 1,161 unique RunInstances requests:

- 645 instances launched
- 465 failed with `InsufficientInstanceCapacity`
- 36 failed with `VcpuLimitExceeded`
- 15 failed with `InsufficientFreeAddressesInSubnet`

The pattern is the same on all three nights. Times are UTC, which is also local time in Ireland in March.

| # | Type | AZ (AZ ID) | Hours (UTC) | Failed instances (3 nights) | Meaning | Action | Owner |
|---|---|---|---|---|---|---|---|
| A | m8g.24xlarge | eu-west-1a (euw1-az1) | 20:00–01:59 | 210 (70 per night) | **The pool is short at peak.** The snapshot shows **0 free** at 22:00 on every night, and errors cover the whole evening peak. | Make m8g.16xlarge (and other Graviton sizes and generations, e.g. m7g.24xlarge/16xlarge) first-class in the ASG mixed-instances policy, using weights and a capacity-optimized allocation strategy, instead of treating it as a last-resort fallback. Discuss On-Demand Capacity Reservations for the 24xlarge baseline, delivered in batches. | Customer platform team (ASG policy). Customer + AWS account team (reservations). |
| A | m8g.24xlarge | eu-west-1b (euw1-az2) | 20:00–01:59 | 165 (55 per night) | Same as above. Snapshot shows 0 free at 22:00. | Same as above. | Same as above. |
| B | m8g.16xlarge | eu-west-1a (euw1-az1) | 01:00–02:59 | 90 (30 per night) | **Not explained by pool depth.** The snapshot shows **240 free** at 01:30 and 02:30 on 03-04, 03-05 and 03-06, yet 13–17 capacity errors occur within 30 minutes of each snapshot point. In the same hours, m8g.16xlarge in eu-west-1b had no capacity errors. Switching instance types is not the answer here. | Send the evidence (table below) to the TAM to check for account-level or placement limits: placement groups, tenancy, launch-template constraints, or zonal limits. Keep the fallback in place meanwhile. | AWS TAM / account team investigates. Customer sends the evidence. |
| C | c8g.4xlarge | eu-west-1b (euw1-az2) | 22:00 | 36 (12 per night) | **Real quota.** `VcpuLimitExceeded` means the account's On-Demand standard-instance vCPU quota (L-1216C47A, shared by all standard families) is full at 22:00. This is not a capacity problem. | Raise the On-Demand standard vCPU quota in Service Quotas, sized for peak plus the remaining rollout plus fallback sizes. Find which workload launches c8g.4xlarge. | Customer platform team (request). AWS approves. |
| D | m8g.16xlarge | eu-west-1b, subnet-0bbb2222 | 23:00 | 15 (5 per night) | **Configuration.** The subnet has no free IP addresses left. | Add subnets or IP space in eu-west-1b to the ASG, or enlarge or replace the subnet. Check whether ENI or prefix delegation uses up IPs. | Customer platform / network team |

Evidence package for the TAM (cause B). All rows are m8g.16xlarge in eu-west-1a (euw1-az1):

| Snapshot time (UTC) | Free in snapshot | Capacity errors within ±30 min |
|---|---|---|
| 2030-03-04T01:30Z | 240 | 16 |
| 2030-03-04T02:30Z | 240 | 14 |
| 2030-03-05T01:30Z | 240 | 13 |
| 2030-03-05T02:30Z | 240 | 17 |
| 2030-03-06T01:30Z | 240 | 13 |
| 2030-03-06T02:30Z | 240 | 17 |

Context from the Cost and Usage Report (peak instances running each night):

| Type | eu-west-1a | eu-west-1b |
|---|---|---|
| m8g.24xlarge | ~70 | ~75 |
| m8g.16xlarge | ~80 | ~90 |

So the fallback does land most of the demand. The web tier is degraded at peak, not down.

No `CancelCapacityReservation` events appear in the data (`reservation_events` is empty), so a released reservation is not a cause.

## 3. What the data cannot show

- **Why cause B happens.** CloudTrail and CUR can't explain capacity errors while capacity is free. Ask the TAM to check:
  - account- or zone-level constraints for euw1-az1;
  - whether the snapshot's "free" figure applies to this account's launch parameters (tenancy, placement group);
  - a fresher snapshot for 01:00–03:00.
- **24xlarge supply over time.** The snapshot has only one point per night for m8g.24xlarge (22:00). We can't say how early in the evening the pool runs out. Ask for hourly 18:00–03:00 data, and for m7g and other fallback sizes.
- **The current quota value and current usage** were not collected. We can't size the quota increase precisely.
- **Which workload owns the c8g.4xlarge launches.** CloudTrail identities were not analysed for this.
- **Other AZs** (e.g. eu-west-1c): none appear in the data.
- **Checks not run:**
  - pre-rollout check (`precheck.py`): **NOT RUN**, because there was no offerings, quota or reservations data;
  - reservation batch plan (`simulate_split.py`): **NOT RUN**, because there was no batch spec;
  - daily and weekly reports: **NOT RUN**.

## 4. Next 24 hours

| Who | What |
|---|---|
| Customer platform team | Before tonight's 20:00 UTC peak: add m8g.16xlarge (weighted) plus other Graviton sizes to the web-tier ASG with a capacity-optimized allocation strategy, so the empty 24xlarge pool no longer blocks scale-out. Collect the current L-1216C47A quota value and the c8g.4xlarge owner. |
| Customer platform team | File the On-Demand standard vCPU quota increase in Service Quotas (cause C). |
| Customer network team | Add IP space or another subnet in eu-west-1b for the ASG (cause D). |
| AWS account team / TAM | Investigate cause B with the evidence table above. Provide hourly capacity data for m8g/m7g 16xlarge and 24xlarge in euw1-az1 and euw1-az2. Start the capacity-reservation discussion for the 24xlarge baseline, in batches. |
| Both | Re-run the classifier on tonight's CloudTrail. Success means zero 24xlarge-driven unmet demand, zero quota errors and zero subnet errors. |

**When pausing would make sense:** hold *further* rollout stages (don't roll back) only in two cases:

- the TAM finds that cause B is an account-level limit that would also hit the other Graviton fallback sizes; or
- even with the broader Graviton type mix, peak demand still isn't met and the web tier's service levels are breached.
