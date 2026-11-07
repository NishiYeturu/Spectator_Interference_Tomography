# Google Cloud infrastructure (Terraform)

**Status: validated, never applied.** `terraform validate`, `tflint` and the static checks pass
(`docs/CI_LOCAL_RUN.md`); nothing has been created in any Google Cloud project, because applying
needs the owner's credentials, an authorized budget and an explicit decision to spend
([../../../docs/operations/COSTS.md](../../../docs/operations/COSTS.md)). A successful
`terraform validate` says nothing about whether a deployment would work.

## What it creates

| File | Resources |
|---|---|
| `main.tf` | a GKE **Autopilot** cluster (regional, private nodes, Dataplane V2 so NetworkPolicies are enforced, Workload Identity, a release channel, optional control-plane CIDR allow-list); **Cloud NAT** for the private nodes to pull public images (`enable_nat`); an **Artifact Registry** repository for the images; a versioned **GCS bucket** for monitor backups (`force_destroy = false`); service accounts for the monitor's backup job (bucket object admin on that bucket only), for CI pushes and for deploys, bound through **Workload Identity Federation** to this repository only (`github_repository`, `github_owner_id`), push only from `github_ref`; a **billing budget** with alerts at 50%, 90% and 100% of actual and forecast spend |
| `variables.tf` | the inputs below |
| `outputs.tf` | cluster name and location, image repository, backup bucket, the service accounts, the workload identity provider (`scripts/cloud/deploy-gke.sh` reads them) |
| `versions.tf` | Terraform and provider versions, pinned |

## Inputs

Copy `terraform.tfvars.example` to `terraform.tfvars` (git-ignored) and fill it in.

| Variable | Default | Notes |
|---|---|---|
| `project_id` | (required) | the project to create everything in |
| `region` | `us-central1` | cluster, registry and bucket |
| `environment`, `owner` | `dev`, `sit-oncall` | labels; no email addresses |
| `cluster_name`, `release_channel` | `sit`, `REGULAR` | |
| `master_authorized_cidrs` | `[]` (only the cluster's own network) | add the operator's address to use `kubectl` from outside |
| `billing_account`, `monthly_budget_usd` | `""` (no budget), `150` | set the budget to the authorized amount; at the autoscalers' maximums plus NAT a month costs slightly more than 150 USD (COSTS.md); a budget alerts, it does not cap spending |
| `github_repository`, `github_ref`, `github_owner_id` | `ayaan-kk/SIT-2`, `refs/heads/main`, `164173557` | who may push images and deploy |
| `deletion_protection` | `true` | set `false` to let `terraform destroy` remove a dev cluster |
| `enable_nat`, `network` | `true`, `default` | NAT off only after every image is mirrored into Artifact Registry |

## Use (by the owner, with authorization)

```bash
cd deploy/terraform/gcp
terraform init
terraform plan -out plan.tfplan        # read it: it lists every billable resource
terraform apply plan.tfplan
BOOTSTRAP=1 MODEL_DIR=/path/to/models ../../../scripts/cloud/deploy-gke.sh build   # once, admin identity
terraform destroy                      # teardown; empty the backup bucket first if intended
```

Afterwards, deploys go through the `Deploy` workflow (`.github/workflows/deploy.yml`, by hand,
with GitHub environment protection) using the deploy service account; it never runs on pull
requests.

## Known gaps

* Zone loss: the monitor's state and backup volumes are zonal persistent disks; a regional
  persistent-disk StorageClass is not configured (DISASTER_RECOVERY.md).
* The job that copies backups to the bucket is designed, not implemented.
* Never applied: quotas, organization policies, API enablement and Autopilot's admission of the
  manifests are untested.
