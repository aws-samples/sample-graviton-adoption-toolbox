# Nightly ASG launch failures in eu-west-1: analysis and recommendation

## Short answer

**Don't pause the Graviton rollout.** Pausing it won't fix the web tier. The failures have four separate causes. Only one of them depends on the instance type: the web tier asks for one very large size, in only two AZs, at the time of night when everyone else is also scaling out. That is a capacity-planning problem, and the fix is to diversify and reserve capacity, not to roll back. One condition: don't move any *more* web-tier capacity onto `m8g.24xlarge` until actions 1–3 below are in place.

## What the data shows

Source: 3,754 RunInstances calls, nights of 3, 4 and 5 March 2030 (about 19:00–05:00 UTC). Every call came from the Auto Scaling service-linked role, with MinCount=MaxCount=1. 1,687 calls failed (45%).

| # | Error | ASG / type / subnet (AZ) | When (UTC, every night) | Calls (3 nights) | Owner of the cause |
|---|---|---|---|---|---|
| 1 | `Server.InsufficientInstanceCapacity` | mall-web-asg, **m8g.24xlarge** (primary), **both** subnets (eu-west-1a/euw1-az1 and eu-west-1b/euw1-az2) | 20:00–01:59 | 1,194 (649 in 1a, 545 in 1b) | AWS (pool capacity) + customer (narrow config) |
| 2 | `Server.InsufficientInstanceCapacity` | mall-web-asg, **m8g.16xlarge** (fallback), subnet-0aaa1111 / eu-west-1a (euw1-az1) only | 01:00–02:59 | 323 | AWS (pool capacity) + customer (narrow config) |
| 3 | `InsufficientFreeAddressesInSubnet` | mall-web-asg, m8g.16xlarge, **subnet-0bbb2222** / eu-west-1b | 23:00–23:59 | 49 | **Customer** (VPC IP space) |
| 4 | `VcpuLimitExceeded` (limit 1,024 vCPU) | **batch-etl-asg**, c8g.4xlarge, subnet-0bbb2222 | 22:00–22:59 | 121 | **Customer** (account quota) |

The pattern is identical on all three nights.

Other context:
- **This is a nightly scale-out, not a steady state.** The CUR shows the web fleet at 100 instances (8,320 vCPU) during the day. Each night it ramps from 19:00 to about 315 instances (24,800 vCPU) by 04:00, then drops back at 06:00. Every failure falls inside that ramp.
- **The primary type is effectively unavailable during the peak hours.** The account team's own snapshot shows `free: 0` for m8g.24xlarge in both AZs at 22:00 every night, which matches cause 1. During those hours the ASG only gets capacity through the 16xlarge fallback.
- **The fleet does eventually reach its peak.** The CUR shows the same ~315-instance peak by 03:00–04:00 every night, so failed launches are being retried and capacity arrives late rather than never. The data doesn't include desired capacity, so the shortfall during the ramp can't be measured directly. The platform team should check `GroupDesiredCapacity` against `GroupInServiceInstances` for 20:00–03:00.
- **The fallback runs out exactly when the primary does.** Between 01:00 and 01:59, both 24xlarge and 16xlarge fail in eu-west-1a. At that point eu-west-1a has no usable type and the whole scale-out depends on eu-west-1b. eu-west-1b has its own problem at 23:00 (cause 3).

### The capacity snapshot contradicts the logs

The snapshot reports **240 free m8g.16xlarge in "eu-west-1a" at 01:30 and 02:30** on every night. At exactly those times, the customer's eu-west-1a (euw1-az1) returned 323 ICE errors for m8g.16xlarge. AZ *names* map to physical zones differently in each AWS account. The snapshot is keyed by AZ name, not AZ ID, so it almost certainly uses another account's mapping. The 240 free hosts are probably in the zone this customer calls eu-west-1b (euw1-az2), where 16xlarge launches were succeeding at that time. **Don't use this snapshot to make placement decisions** until the account team re-issues it keyed by AZ ID (`euw1-az1`, `euw1-az2`, `euw1-az3`). It also has no rows for m8g.16xlarge in eu-west-1b and no data for the third AZ.

### On the batch quota error (cause 4)

batch-etl-asg is a separate workload. It only collides in time (22:00) with the web scale-out. This account's web fleet already runs about 24,800 vCPU of M-family On-Demand at night without hitting a quota. So the 1,024-vCPU limit that batch-etl hits is probably a different quota from the On-Demand Standard one, for example the Spot "All Standard Spot Instance Requests" quota if batch-etl uses Spot. The CloudTrail export doesn't include market options, so this is unconfirmed. Check it in Service Quotas before filing the increase.

## What to do, and who owns it

| # | Action | Owner | Fixes |
|---|---|---|---|
| 1 | Diversify the web ASG's mixed instances policy beyond two sizes of one family. Add equivalent Graviton types (e.g. m7g.16xlarge/24xlarge, m8g.metal-24xl, c8g/r8g sizes the app tolerates), or use attribute-based instance type selection (vCPU/memory ranges, `arm64`). Use the `price-capacity-optimized` allocation strategy, or `prioritized` with a deep list. If the app is ready for multi-arch, an x86 last resort (m7i/m7a) is a safety net, not a rollback. | Customer platform team | 1, 2 |
| 2 | Add a third AZ (euw1-az3): create a subnet there and attach it to the ASG. Today the tier only spans two zones, and both are short of 24xlarge at the same hours. | Customer platform/network team | 1, 2, 3 |
| 3 | Reserve the predictable nightly peak. Use On-Demand Capacity Reservations for the ~215 extra instances needed 20:00–04:00: future-dated or scheduled ODCRs, or Capacity Blocks if eligible, targeted at the ASG. Combine with **scheduled or predictive scaling** that starts the ramp earlier, e.g. 18:00–18:30, before other tenants' demand peaks. | Customer requests and pays; **AWS account team** helps secure and size the reservation with the EC2 capacity team | 1, 2 |
| 4 | Fix IP exhaustion in subnet-0bbb2222. Enlarge it, or add a secondary VPC CIDR and new subnets. Check for leaked ENIs. Leave headroom for the full 315+ instance peak plus batch-etl, which shares this subnet. | Customer network team | 3 |
| 5 | Find out which quota batch-etl-asg is hitting (1,024 vCPU) and request an increase through Service Quotas (or ask the TAM/account team to expedite). Optionally move the batch window away from 22:00. | Customer (batch-etl owners) requests; AWS approves | 4 |
| 6 | Re-issue the capacity snapshot keyed by **AZ ID**. Cover m8g.16xlarge and m8g.24xlarge (and any added types) in all three AZs for 19:00–05:00 UTC. Give the customer forward-looking guidance on m8g large-size supply in eu-west-1. | **AWS account team** | Fixes the bad data behind decisions |
| 7 | Add alerting on ASG `Failed`/`Cancelled` scaling activities and on the in-service vs. desired gap, so delays show up before customers notice. | Customer platform team | Visibility |

## Bottom line for the platform team

Keep the Graviton rollout going. Pausing it doesn't add capacity or IP addresses, and it doesn't raise the batch quota. Don't increase the web tier's dependence on m8g.24xlarge until the ASG has more instance types, a third AZ and a capacity reservation for the 20:00–04:00 peak. Fix the eu-west-1b subnet IP space and the batch-etl vCPU quota now; neither one is related to Graviton. Ask the account team to redo the capacity snapshot by AZ ID, because the current one points at the wrong zone.
