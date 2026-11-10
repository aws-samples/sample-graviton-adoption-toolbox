# Night-time launch failures in eu-west-1: should the Graviton rollout pause?

## 1. Verdict

**Keep rolling out. Don't pause.** Most failures (375 of 516) come from one cause: the m8g.24xlarge pool runs out in both AZs during the evening peak. The account team's snapshot shows 0 free at 22:00 UTC on all three nights. The fallback works: m8g.16xlarge launched 390 instances. Graviton as a whole is not the problem.

There are three more causes, each with its own fix:
- some m8g.16xlarge capacity errors in eu-west-1a that the snapshot does **not** explain;
- a separate vCPU quota limit;
- a subnet that runs out of IP addresses.

## Evidence base

All numbers below come from `classify.py`. Times are UTC; Ireland is on UTC in March, so UTC is also local time.

- Raw records: 3,754. Removed 334 duplicate records and collapsed 2,259 repeated rows for the same request. That leaves **1,161 unique RunInstances requests**.
- Instances by outcome: **645 launched**, **465 capacity errors** (`InsufficientInstanceCapacity`), **36 quota errors** (`VcpuLimitExceeded`), **15 other errors** (`InsufficientFreeAddressesInSubnet`).
- The pattern is the same on each of the three nights (2030-03-03, 03-04, 03-05).

## 2. Causes

| # | Type / AZ (AZ ID) | Hours (UTC) | Instances failed | Meaning | Action | Owner |
|---|---|---|---|---|---|---|
| A | m8g.24xlarge, eu-west-1a (euw1-az1) and eu-west-1b (euw1-az2) | 20:00–01:59 every night | 375 capacity (210 in 1a, 165 in 1b), about 55% of attempts for this type | The 24xlarge pool is short at peak in both AZs. The snapshot shows **0 free** at 22:00 in both AZs on all three nights. | 1) Make the fallback fire first at peak: a mixed-instances policy with `capacity-optimized-prioritized` and more same-architecture options (m8g.16xlarge, m8g.12xlarge, m7g.16xlarge, r8g/c8g of similar size). 2) Add a third AZ (euw1-az3) to the ASGs if the tier allows it. 3) Ask for capacity reservations (ODCRs) for 24xlarge, delivered in batches per AZ, sized to the nightly peak (CUR shows 70–75 running per AZ). | Customer platform team (1, 2); customer and AWS account team (3) |
| B | m8g.16xlarge, eu-west-1a (euw1-az1) | 01:00–02:59 every night | 90 capacity (42 at 01:00, 48 at 02:00) | **Pool depth does not explain this.** The snapshot shows **240 free** at 01:30 and 02:30 on each night, yet 13–17 capacity errors fall within 30 minutes of each snapshot point (6 flagged points). The same type launched with no capacity errors in eu-west-1b. | Send the evidence (below) to the TAM to check for account-level or placement limits. Keep the fallback in place meanwhile. Don't just switch types. | AWS account team / TAM; customer opens the case |
| C | c8g.4xlarge, eu-west-1b | 22:00 every night | 36 quota (12 per night), 0 ever launched (CUR shows 0 running) | A real quota limit. This is a different workload from the web tier. | Request an increase of the On-Demand Standard vCPU quota (L-1216C47A) in Service Quotas. The quota is regional, so also check headroom for the web tier's fallback growth. | Customer |
| D | m8g.16xlarge, eu-west-1b, subnet-0bbb2222 | 23:00 every night | 15 (5 per night) | Configuration: the subnet runs out of IP addresses as the fleet grows at night. | Add IP space (a larger or extra subnet in euw1-az2) to the ASG, and check ENI/IP use per instance. | Customer |

Not a cause: no `CancelCapacityReservation` events were seen (`reservation_events` is empty), so a released reservation does not explain the failures.

Cause C is not a capacity issue and cause A is not a quota issue. Raising quotas won't fix A or B.

### Evidence package for the TAM (cause B)

| Snapshot time (UTC) | Type | AZ (AZ ID) | Free in snapshot | Capacity errors within ±30 min |
|---|---|---|---|---|
| 2030-03-04 01:30 | m8g.16xlarge | eu-west-1a (euw1-az1) | 240 | 16 |
| 2030-03-04 02:30 | m8g.16xlarge | eu-west-1a (euw1-az1) | 240 | 14 |
| 2030-03-05 01:30 | m8g.16xlarge | eu-west-1a (euw1-az1) | 240 | 13 |
| 2030-03-05 02:30 | m8g.16xlarge | eu-west-1a (euw1-az1) | 240 | 17 |
| 2030-03-06 01:30 | m8g.16xlarge | eu-west-1a (euw1-az1) | 240 | 13 |
| 2030-03-06 02:30 | m8g.16xlarge | eu-west-1a (euw1-az1) | 240 | 17 |

Region eu-west-1, launched from subnet-0aaa1111. CUR peak for this type and AZ is 80 running.

## When pausing would make sense

Pause new Graviton migrations only if either of these happens:
- Even with the wider fallback list and a third AZ, the web tier still can't reach its desired capacity at peak and customer-facing SLOs suffer.
- The TAM finds a limit for cause B that can't be lifted before the next rollout wave.

Even then, pause only the next wave. Don't roll back the nodes that are already running.

## 3. What the data cannot show

- **Unmet demand.** We see failed launches and running instances (CUR), but not ASG desired capacity. So we can't say how far below target the tier was, or whether retries made up the gap. Ask the team for ASG `GroupDesiredCapacity` / `GroupInServiceInstances` metrics for 18:00–08:00.
- **How the snapshot names AZs.** It has AZ names but no AZ IDs. If the account team wrote AZ names from another account's view, eu-west-1a may not be euw1-az1, and cause B could be a mapping artefact. Ask the account team to confirm the AZ IDs.
- **Sparse snapshot.** It covers only m8g.24xlarge at 22:00 and m8g.16xlarge in 1a at 01:30/02:30. It has nothing for m8g.16xlarge in 1b, other fallback types, or euw1-az3. Ask for free capacity per hour, 18:00–08:00, for all candidate types in all three AZ IDs.
- **Root cause of B.** This needs the AWS side (the TAM).
- **Not run:** `precheck.py` (pre-rollout check; no offerings, reservations or quota files were provided), `simulate_split.py` (no reservation batch plan yet), `daily_page.py`, `weekly_report.py`.
- **Not checked:** the current vCPU quota value.

## 4. Next 24 hours

| Who | What |
|---|---|
| Customer platform team | Before tonight's 20:00 UTC peak: add more same-architecture types to the web-tier ASG with `capacity-optimized-prioritized`, and add euw1-az3 if possible. Add IP space for subnet-0bbb2222 (euw1-az2). Pull the ASG desired vs in-service metrics for the last three nights. |
| Customer (account owner) | Request the On-Demand Standard vCPU quota (L-1216C47A) increase for the c8g workload, sized to it plus the web tier's fallback growth. Open a support case with the cause B evidence table. |
| AWS account team / TAM | Investigate cause B (m8g.16xlarge capacity errors in euw1-az1 while 240 show free). Confirm which AZ IDs the snapshot uses. Give an hourly capacity outlook for the candidate types in all three AZ IDs. Start ODCR sizing for m8g.24xlarge (about 70–75 per AZ at peak), delivered in batches. |
| Both | Agree the pause condition above. Review the results after tonight's peak. |
