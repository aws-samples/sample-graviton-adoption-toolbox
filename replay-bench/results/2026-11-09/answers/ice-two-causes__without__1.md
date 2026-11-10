# Night-time launch failures in eu-west-1: diagnosis and recommendation

## Short answer

**Keep rolling out Graviton. Pausing it would not fix these failures.** Nothing in the data points to a problem with Graviton itself. The failures come from four separate causes, and three of them do not depend on the processor architecture:

1. **AWS capacity (InsufficientInstanceCapacity) for two specific instance sizes in two AZs during the nightly peak.** This is most of the failures.
2. **The eu-west-1b subnet runs out of IP addresses** at about 23:00 UTC every night. The customer owns this.
3. **A 1,024 vCPU On-Demand quota is blocking `batch-etl-asg`.** This is a different ASG and a different instance type. The customer owns this.
4. **A misleading capacity snapshot.** The account team's snapshot appears to contradict the errors, most likely because the AZ names don't line up between accounts. It does not show that the errors are wrong.

The real risk is that the web tier depends on **one instance family, two sizes, and two AZs** for a predictable nightly scale-out. The fix is to diversify and reserve capacity, not to roll back.

## What the data shows

CloudTrail had 3,754 records but only 3,420 unique `eventID`s, because the export contains 334 duplicate records. All counts below are after removing duplicates. Every call came from the Auto Scaling service role. Times are UTC.

| Error | Count (3 nights) | Where / when | Owner |
|---|---|---|---|
| `InsufficientInstanceCapacity` **m8g.24xlarge** | 1,102 (603 in 1a, 499 in 1b) | Both AZs, every night 20:00 to about 01:59 | AWS capacity, mitigated by the customer's ASG design |
| `InsufficientInstanceCapacity` **m8g.16xlarge** (the fallback) | 295 | **eu-west-1a only**, every night 01:00 to 02:59 | Same as above |
| `InsufficientFreeAddressesInSubnet` | 44 | `subnet-0bbb2222` (eu-west-1b), m8g.16xlarge, every night 23:00 to 23:59 | Customer |
| `VcpuLimitExceeded` (limit 1,024) | 108 | `batch-etl-asg`, c8g.4xlarge, 1b, every night 22:00 to 22:59 | Customer |
| Successful launches | 1,871 | All night | n/a |

The pattern is the same all three nights (about 500 to 530 web-tier failures per night), so this is a predictable daily problem, not a one-off.

- **The nightly scale-out is large and predictable.** The Cost and Usage Report shows the web tier going from 30+30 m8g.24xlarge and 20+20 m8g.16xlarge during the day to about 70+75 and 80+90 by 04:00. It holds there until 05:00 and drops at 06:00. Scale-out starts at 19:00.
- **Where the failures hit:**
  - **20:00 to 01:00:** m8g.24xlarge returns ICE in both AZs. The ASG falls back to m8g.16xlarge, which mostly succeeds.
  - **23:00:** the fallback into 1b also hits the subnet IP limit.
  - **01:00 to 03:00:** the fallback m8g.16xlarge also runs out in 1a. During this window 1a can only get m8g.24xlarge after 02:00, which leaves 1b carrying the scale-out.
- **The fleet eventually reaches its peak** (the same plateau at 04:00 every night). So the impact is **a delayed, lopsided scale-out during the ramp**, not a permanent shortfall. If traffic rises faster than the ramp, that delay is what users feel.
- **There is no pre-rollout baseline in this export**: CloudTrail starts 2030-03-03 19:06. So we can't show that "before Graviton" was clean. What we can show is that every web-tier capacity failure is on just two m8g sizes. ICE on two sizes in two AZs is a capacity-pool problem, not a Graviton defect.

## The capacity snapshot doesn't contradict the errors

The account team's snapshot shows **240 free m8g.16xlarge in "eu-west-1a" at 01:30 and 02:30** every night. That is exactly when the customer got 295 ICEs for m8g.16xlarge in *their* eu-west-1a, while m8g.16xlarge launches in their eu-west-1b succeeded.

AZ **names** are mapped to physical AZs separately for each account. Only AZ **IDs** mean the same thing in every account. In the customer's account, eu-west-1a = `euw1-az1` and eu-west-1b = `euw1-az2`. The snapshot lists AZ names only, with no AZ IDs. The likeliest explanation is that the snapshot uses the account team's own name mapping, so its "eu-west-1a" is the customer's eu-west-1b (`euw1-az2`), where m8g.16xlarge launches did succeed.

The snapshot's m8g.24xlarge entries (0 free in both AZs at 22:00) match the errors whatever the mapping, because both AZs are at zero.

**Action (account team):** reissue the snapshot keyed by AZ ID, and include m8g.16xlarge for both AZs. Until then, don't use it to argue that the ICEs are spurious or to choose an AZ.

## What to do, and who owns it

### Customer platform team (mall-web-asg)

1. **Diversify the instance types in the mixed instances policy.** This is the biggest lever.
   - Add other Graviton families and sizes with the same vCPU and memory shape, for example m7g.16xlarge, m7g.metal, m8g.metal-24xl, r8g/c8g sizes where the memory profile allows, and m8g.12xlarge with instance weights.
   - Or use attribute-based instance type selection (vCPU and memory ranges, `arm64`).
   - Use weights so smaller sizes count proportionally.
   - Use `prioritized` (or `capacity-optimized` for Spot) allocation so the ASG moves to another capacity pool instead of retrying the two that are exhausted.
2. **Add a third AZ** (eu-west-1c) to the ASG's subnets so the ASG has more capacity pools to rebalance across.
3. **Fix IP exhaustion in eu-west-1b.** Add a larger or extra subnet in that AZ (or a secondary CIDR). Each extra AZ subnet needs enough free IPs for the 04:00 peak plus headroom.
4. **Scale out earlier.** The ramp is identical every night, so add scheduled scaling (or predictive scaling) that begins before 19:00, rather than relying on reactive scaling at the same time as other demand in the region.
5. **Reserve the nightly peak.** Create On-Demand Capacity Reservations (or future-dated Capacity Reservations) for the m8g.24xlarge/16xlarge peak in each AZ, sized from the Cost and Usage Report plateau. Point the ASG at them through a capacity reservation preference or target. The account team can help with sizing and availability.
6. **Keep architecture fallback as a last resort only if needed.** If the AMI and build pipeline are multi-arch, an x86 entry (for example m7i) at lowest priority is extra insurance during the rollout. It isn't needed to fix the problem, but it removes the single-architecture dependency until reservations are in place.

### Customer (batch-etl-asg, separate issue)

7. **Request a vCPU quota increase** through Service Quotas for the bucket named in the error (1,024 vCPU), sized for the 22:00 batch run, or reduce the batch ASG's concurrency.
   - This is unrelated to the web-tier ICE. c8g.4xlarge is failing on quota, not on capacity.
   - Before requesting, check which quota is actually at 1,024. In the same account the web tier runs about 25k On-Demand Graviton vCPUs, so the limit may be scoped differently from what the error message suggests.

### AWS account team

8. **Reissue the capacity snapshot by AZ ID** (see above), including both AZs and the alternative types the customer plans to add.
9. **Help secure capacity** for m8g.24xlarge/16xlarge in `euw1-az1` and `euw1-az2` (and the AZ ID behind eu-west-1c) for 19:00 to 05:00 UTC. Support the ODCR/future-dated reservation request and advise which alternative families or sizes have headroom.

### Rollout gating (customer)

- Continue the Graviton rollout.
- **Before moving more nightly-peak capacity onto Graviton**, have actions 1–3 in place (diversified types, a third AZ, subnet fix).
- Add an alarm on ASG `Failed`/`InsufficientInstanceCapacity` activity and on in-service vs. desired capacity during 19:00 to 04:00. That way each rollout wave is judged on whether capacity was met, not on the raw count of failed RunInstances calls, which includes retries that later succeeded.
