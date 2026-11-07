# Costs

## What has been spent

**Nothing.** Everything in this repository ran on the owner's machine and a cloud development
sandbox: the Compose stack, the local kind cluster, the drills, the experiments. No cloud
resources were created, and no paid service was used. Resource use of the local runs is
measured instead of priced (below).

## What a GKE deployment would cost

Prices from the GKE pricing page for Iowa (us-central1), on-demand, Autopilot general-purpose
Pod-based billing, as listed on 2026-11-07: **$0.0445 per vCPU-hour**, **$0.0049225 per
GiB-hour** of memory, ephemeral storage $0.0001389 per GiB-hour; Spot Pods $0.0133 per
vCPU-hour and $0.0014767 per GiB-hour; a cluster management fee of $0.10 per cluster-hour, with
a free-tier credit of $74.40 per billing account per month that covers one Autopilot cluster
([source](https://cloud.google.com/kubernetes-engine/pricing)). Prices change; check the page
before relying on these.

The gke overlay requests 2.51 vCPU and 5.06 GiB in total (two model servers at 1 vCPU / 2 GiB
each, everything else 20-100 millicores). Autopilot bills requests, and may raise small requests
to its per-Pod minimums, so the estimate gives both ends:

| Item | Requests as declared | If every small Pod is raised to 250m / 512 MiB |
|---|---|---|
| vCPU (730 h) | 2.51 x $0.0445 x 730 = **$81.5** | 4.0 x $0.0445 x 730 = $129.9 |
| memory (730 h) | 5.06 GiB x $0.0049225 x 730 = **$18.2** | 8 GiB x $0.0049225 x 730 = $28.7 |
| cluster management | $73.0, covered by the free-tier credit if it is the account's only cluster | same |
| **per month** | **about $100** | about $159 |
| per day | about $3.3 | about $5.2 |
| per month on Spot Pods | about $30 | about $47 |

Cloud NAT (the private nodes pull six public images through it; `enable_nat` in the
Terraform): $0.0014 per hour per VM using the gateway, $0.005 per hour per external IP, and
$0.045 per GiB processed, as listed on 2026-11-07
([source](https://cloud.google.com/nat/pricing)). With a few Autopilot nodes, one address and
the images pulled once (a few GiB), that is about $5 to $8 a month: under 10% of the estimate
above. Mirroring every image into Artifact Registry would remove it.

Not priced here (small at this size, but not looked up): persistent disks (6 GiB: monitor 1,
Prometheus 4, backups 1), Artifact Registry storage (about 1 GB of images), the backup bucket,
Cloud Logging, and network egress (none expected: no external traffic).

**Recommended authorization for a first deployment:** a one-day validation run (create, deploy
by the deploy workflow, run the drills, destroy) with a **$20 budget**, on-demand Pods. The
Terraform sets a billing budget with alerts at 50%, 90% and 100% of actual and forecast spend
(`monthly_budget_usd`, default 150; set it to the authorized amount).

## Teardown

```bash
terraform -chdir=deploy/terraform/gcp destroy      # cluster, registry, bucket, identities
```

The backup bucket has `force_destroy = false` so a destroy cannot silently delete backups;
empty it first if that is intended. The teardown has not been run because nothing was created;
this is a documented procedure, not a tested one.

## Resource use of the local runs

What the platform actually used on the local cluster (two vCPUs shared by everything), from
cAdvisor through Prometheus, is in [OWNERSHIP_REPORT.md](OWNERSHIP_REPORT.md); the monitor's
own overhead per event and per stream is in [../platform/BENCHMARKS.md](../platform/BENCHMARKS.md).
