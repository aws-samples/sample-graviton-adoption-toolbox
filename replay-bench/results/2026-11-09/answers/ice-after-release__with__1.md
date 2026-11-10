# Why the night-time launch failures came back (mall-web-asg, eu-west-1)

## Verdict

The failures came back because the two m8g.24xlarge capacity reservations were cancelled. That happened on **2030-04-03 at 10:00–10:01 UTC**, and the failures started that same evening. The rollout itself did not break anything, and Graviton is not the problem. Keep rolling out. Restore reserved capacity for the night peak, and rely on the m8g.16xlarge fallback until it is in place.

- **While the reservations were active (nights of 04-01 and 04-02):** 0 capacity errors.
- **After the cancellation (every night from 04-03 to 04-06):** capacity errors every night, in both AZs, for m8g.24xlarge only.

## Evidence (from `classify.py`, after deduplication)

- **Volume:** 5,219 raw records were reduced to 1,584 unique requests, after removing 464 duplicate records and collapsing 3,171 repeated rows. All launches came from Auto Scaling for `mall-web-asg`.
- **Outcomes:** 1,260 instances launched and 320 failed. Every failure was `Server.InsufficientInstanceCapacity`. There were no quota or configuration errors.
- **Reservation events** (all made by `platform-admin/ops`):

| Time (UTC) | Event | Reservation | Type / AZ | Count |
|---|---|---|---|---|
| 2030-03-31 09:00 | CreateCapacityReservation | cr-0a1a1a1a1a1a1a1a1 | m8g.24xlarge / eu-west-1a (euw1-az1) | 100 |
| 2030-03-31 09:02 | CreateCapacityReservation | cr-0b2b2b2b2b2b2b2b2 | m8g.24xlarge / eu-west-1b (euw1-az2) | 100 |
| **2030-04-03 10:00** | **CancelCapacityReservation** | cr-0a1a1a1a1a1a1a1a1 | m8g.24xlarge / eu-west-1a | 100 |
| **2030-04-03 10:01** | **CancelCapacityReservation** | cr-0b2b2b2b2b2b2b2b2 | m8g.24xlarge / eu-west-1b | 100 |

- **Per night, per AZ:**

| Night | 24xl launched (a / b) | 24xl ICE (a / b) | 16xl fallback launched (a / b) |
|---|---|---|---|
| 04-01, 04-02 (reserved) | 110 / 110 | 0 / 0 | 5 / 5 |
| 04-03 to 04-06, each night (released) | 60 / 60 | 45 / 35 | 40 / 40 |

- **When the failures happen:** 20:00–01:59 UTC, which is 21:00–02:59 Irish local time (UTC+1). That is the nightly peak. Without the reservation, the shared on-demand pool gives this account about 60 × m8g.24xlarge per AZ at peak.
- **The fallback works but does not fully cover the loss.** Per AZ per night, launched vCPU fell from about 10,880 (110×96 + 5×64) to about 8,320 (60×96 + 40×64), roughly 24% less. Reading this as a real shortfall assumes nightly demand stayed the same; see the limits below.

## Causes, actions, owners

| # | Cause | Type / AZ | Hours (UTC) | Instances failed | What it means | Action | Owner |
|---|---|---|---|---|---|---|---|
| 1 | Capacity reservations cancelled on 04-03 10:00Z. The night peak now draws on the shared pool, which other customers are also using. | m8g.24xlarge, eu-west-1a (euw1-az1) | 20–01 | 180 (45 per night × 4) | Pool for this size is short at peak once nothing is reserved | Re-create the reservation, or keep part of it, sized to the gap (about 50 per AZ, from 110 needed minus about 60 obtained). Book it in batches if needed. | Customer platform team (owns `platform-admin`), with the AWS account team for availability |
| 1 | Same | m8g.24xlarge, eu-west-1b (euw1-az2) | 20–01 | 140 (35 per night × 4) | Same | Same | Same |
| 2 | The fallback only partly covers the gap | m8g.16xlarge, both AZs | same | 0 failures (40 per AZ per night launched) | The fallback works, but each instance is smaller (64 vs 96 vCPU) | Make sure the ASG's mixed-instances policy / target capacity is vCPU-weighted, so that 16xl launches make up the full capacity. Consider adding another same-generation Graviton size (for example m8g.12xlarge or m8g.metal-24xl) to spread across more pools. | Customer platform team |

What not to do:
- **Don't request a quota increase.** These are capacity errors, not quota errors.
- **Don't pause the rollout.** Pausing (falling back to x86) only makes sense if the reservation can't be restored and the fallback still can't cover the peak.

## What to do now (next 24 hours)

1. **Platform team, before 20:00 UTC tonight:** create On-Demand Capacity Reservations for m8g.24xlarge in eu-west-1a and eu-west-1b. Size them to the gap (about 50 each), or to the full 110 if they want the earlier guarantee back. Set them to `open` matching so the ASG uses them automatically. The new reservation may not be fully fillable straight away; book what is available and add the rest in batches.
2. **Platform team:** check that the ASG fallback (m8g.16xlarge) is weighted by vCPU and that the maximum size allows the extra instances.
3. **Account team / TAM:** confirm m8g.24xlarge availability in euw1-az1 and euw1-az2 for the 20:00–02:00 UTC window. Provide a capacity snapshot so we can check that the failures match pool depth. That check is NOT RUN because there is no snapshot.
4. **Platform team:** find out why the reservations were released on 04-03, and who approved it. It looks like they were treated as needed only for the first nights of the rollout.

## What to do differently next time

- **Agree a rollback condition before releasing a reservation** (customer platform team + account team). Only release after N clean nights at peak with the reservation unused, for example by checking that `InstanceUsage` vs `AvailableInstanceCount` shows headroom. If ICE comes back, re-reserve immediately. Here the reservations were released after only two nights, and nobody checked whether the peak still depended on them.
- **Release in steps, not all at once** (customer). For example, release 25% per AZ per week and watch the nightly ICE count after each step.
- **Run the pre-rollout check (`precheck.py`) with the release plan included** (customer + account team): reservations vs peak per AZ, free capacity at peak, lead time, and an agreed rollback. NOT RUN for this rollout, because no spec was provided.
- **Diversify instance types** (customer). Use several same-generation Graviton sizes in the ASG, so that one tight pool doesn't take out the night peak.
- **Alert on ICE** (customer). Set up a CloudWatch/EventBridge alarm on `InsufficientInstanceCapacity` for `mall-web-asg`, so a repeat is caught on the first night.

## What the data cannot show

- **Actual running capacity and demand.** No CUR or ASG desired-capacity data was provided. Launch counts are not running counts, so the 24% vCPU shortfall is an estimate that assumes flat demand.
- **Whether the cancelled reservations were fully used,** and how much they cost while idle. That needs `describe-capacity-reservations` history or CUR.
- **Free capacity in the pool at the failure times.** No account-team snapshot was provided, so the `capacity_vs_snapshot_flags` check is effectively NOT RUN. Ask the TAM for a snapshot of m8g.24xlarge and m8g.16xlarge in euw1-az1 and euw1-az2 for 04-03 to 04-06, 20:00–02:00 UTC.
- **Why the reservations were cancelled.** CloudTrail only shows that `platform-admin/ops` cancelled them.
- **Pre-rollout check** (`precheck.py`): NOT RUN, because no spec or offerings were provided.
