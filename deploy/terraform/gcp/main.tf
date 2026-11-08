# The SIT platform on Google Cloud: a GKE Autopilot cluster (Workload Identity and Dataplane V2,
# so NetworkPolicies are enforced), an Artifact Registry repository for the images, a bucket for
# monitor state backups, least-privilege identities (the monitor's backup job; GitHub Actions
# through Workload Identity Federation, push-only), and a budget alert.
# Status: validated with `terraform validate` and static checks; NOT applied (no authorized
# account or budget). See docs/operations/COSTS.md and README.md here.

locals {
  labels = {
    project     = "sit"
    environment = var.environment
    owner       = var.owner
    managed-by  = "terraform"
  }
  services = [
    "container.googleapis.com",
    "artifactregistry.googleapis.com",
    "iam.googleapis.com",
    "iamcredentials.googleapis.com",
    "sts.googleapis.com",
    "logging.googleapis.com",
    "monitoring.googleapis.com",
    "storage.googleapis.com",
    "billingbudgets.googleapis.com",
    "cloudresourcemanager.googleapis.com",
    "compute.googleapis.com",
  ]
}

data "google_project" "this" {
  project_id = var.project_id
}

resource "google_project_service" "apis" {
  for_each           = toset(local.services)
  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}

# --------------------------------------------------------------------------- container images

resource "google_artifact_registry_repository" "images" {
  project       = var.project_id
  location      = var.region
  repository_id = "sit"
  format        = "DOCKER"
  description   = "SIT platform images (monitor, gateway, model)"

  docker_config {
    immutable_tags = true
  }

  cleanup_policies {
    id     = "keep-recent"
    action = "KEEP"
    most_recent_versions {
      keep_count = 20
    }
  }
  cleanup_policies {
    id     = "delete-untagged"
    action = "DELETE"
    condition {
      tag_state  = "UNTAGGED"
      older_than = "604800s"
    }
  }

  depends_on = [google_project_service.apis]
}

# ----------------------------------------------------------------------------------- the cluster

resource "google_container_cluster" "autopilot" {
  project             = var.project_id
  name                = var.cluster_name
  location            = var.region
  enable_autopilot    = true
  deletion_protection = var.deletion_protection

  release_channel {
    channel = var.release_channel
  }

  # private nodes; the control plane is public but restricted to the listed CIDRs
  private_cluster_config {
    enable_private_nodes    = true
    enable_private_endpoint = false
  }

  master_authorized_networks_config {
    dynamic "cidr_blocks" {
      for_each = var.master_authorized_cidrs
      content {
        cidr_block   = cidr_blocks.value.cidr
        display_name = cidr_blocks.value.name
      }
    }
  }

  ip_allocation_policy {}

  # no legacy client certificates: access is through IAM only (Checkov CKV_GCP_13)
  master_auth {
    client_certificate_config {
      issue_client_certificate = false
    }
  }

  secret_manager_config {
    enabled = false
  }

  resource_labels = local.labels

  depends_on = [google_project_service.apis]
}

# Private nodes have no external addresses, and six of the platform's images (the model server,
# Prometheus, Alertmanager, Grafana, the Collector, kube-state-metrics) come from public
# registries: Cloud NAT gives the nodes outbound access (review 09, R4). It is billed per hour and
# per GB (docs/operations/COSTS.md); set enable_nat = false after mirroring every image into the
# Artifact Registry repository above.
resource "google_compute_router" "nat" {
  count   = var.enable_nat ? 1 : 0
  project = var.project_id
  name    = "${var.cluster_name}-nat"
  region  = var.region
  network = var.network

  depends_on = [google_project_service.apis]
}

resource "google_compute_router_nat" "nat" {
  count                              = var.enable_nat ? 1 : 0
  project                            = var.project_id
  name                               = "${var.cluster_name}-nat"
  router                             = google_compute_router.nat[0].name
  region                             = var.region
  nat_ip_allocate_option             = "AUTO_ONLY"
  source_subnetwork_ip_ranges_to_nat = "ALL_SUBNETWORKS_ALL_IP_RANGES"

  log_config {
    enable = true
    filter = "ERRORS_ONLY"
  }
}

# ------------------------------------------------------------------------------- state backups

resource "google_storage_bucket" "backups" {
  project                     = var.project_id
  name                        = "${var.project_id}-sit-backups"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = false

  versioning {
    enabled = true
  }

  lifecycle_rule {
    condition {
      age = 30
    }
    action {
      type = "Delete"
    }
  }

  depends_on = [google_project_service.apis]
}

# The monitor's Kubernetes service account (sit/monitor) may write backups, nothing else.
resource "google_service_account" "backup" {
  project      = var.project_id
  account_id   = "sit-backup"
  display_name = "SIT monitor state backups"
}

resource "google_storage_bucket_iam_member" "backup_writer" {
  bucket = google_storage_bucket.backups.name
  role   = "roles/storage.objectCreator"
  member = "serviceAccount:${google_service_account.backup.email}"
}

resource "google_service_account_iam_member" "backup_workload_identity" {
  service_account_id = google_service_account.backup.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "serviceAccount:${var.project_id}.svc.id.goog[sit/monitor]"
  depends_on         = [google_container_cluster.autopilot]
}

# ------------------------------------------------- GitHub Actions: keyless, push-only, one ref

resource "google_iam_workload_identity_pool" "github" {
  project                   = var.project_id
  workload_identity_pool_id = "github"
  display_name              = "GitHub Actions"
  depends_on                = [google_project_service.apis]
}

resource "google_iam_workload_identity_pool_provider" "github" {
  project                            = var.project_id
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "github-oidc"
  display_name                       = "GitHub OIDC"
  attribute_mapping = {
    "google.subject"       = "assertion.sub"
    "attribute.repository" = "assertion.repository"
    "attribute.ref"        = "assertion.ref"
    "attribute.owner_id"   = "assertion.repository_owner_id"
  }
  # only this repository's default-branch workflows, never pull requests from forks
  # Only jobs of this repository's protected GitHub environments, on the protected ref: the
  # repository by name and its owner by immutable numeric id (a renamed or re-registered account
  # cannot inherit the trust), the ref, and the subject naming the environment (a job without
  # an environment, such as a pull request's, gets no credentials).
  attribute_condition = "(assertion.sub == \"repo:${var.github_repository}:environment:staging\" || assertion.sub == \"repo:${var.github_repository}:environment:production\") && assertion.repository == \"${var.github_repository}\" && assertion.repository_owner_id == \"${var.github_owner_id}\" && assertion.ref == \"${var.github_ref}\""
  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }
}

resource "google_service_account" "ci" {
  project      = var.project_id
  account_id   = "sit-ci"
  display_name = "SIT CI image pushes"
}

resource "google_artifact_registry_repository_iam_member" "ci_push" {
  project    = var.project_id
  location   = google_artifact_registry_repository.images.location
  repository = google_artifact_registry_repository.images.name
  role       = "roles/artifactregistry.writer"
  member     = "serviceAccount:${google_service_account.ci.email}"
}

resource "google_service_account_iam_member" "ci_workload_identity" {
  service_account_id = google_service_account.ci.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.github.name}/attribute.repository/${var.github_repository}"
}

# The deploy workflow's identity (GCP_DEPLOY_SA, review 09 R4): copies a released image into the
# repository and applies the namespaced manifests. roles/container.developer cannot create
# cluster-scoped RBAC, so the Namespace, ClusterRoles, ClusterRoleBindings and PriorityClass are
# applied once by the owner (`scripts/cloud/deploy-gke.sh bootstrap`), and a deploy refuses to
# run if they differ from the cluster's.
resource "google_service_account" "deploy" {
  project      = var.project_id
  account_id   = "sit-deploy"
  display_name = "SIT deploy workflow"
}

resource "google_project_iam_member" "deploy_gke" {
  project = var.project_id
  role    = "roles/container.developer"
  member  = "serviceAccount:${google_service_account.deploy.email}"
}

resource "google_artifact_registry_repository_iam_member" "deploy_push" {
  project    = var.project_id
  location   = google_artifact_registry_repository.images.location
  repository = google_artifact_registry_repository.images.name
  role       = "roles/artifactregistry.writer"
  member     = "serviceAccount:${google_service_account.deploy.email}"
}

# only the deploy job of a protected environment may act as it (the provider's condition already
# requires an environment subject; this binds each environment explicitly)
resource "google_service_account_iam_member" "deploy_workload_identity" {
  for_each           = toset(["staging", "production"])
  service_account_id = google_service_account.deploy.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principal://iam.googleapis.com/${google_iam_workload_identity_pool.github.name}/subject/repo:${var.github_repository}:environment:${each.value}"
}

# ------------------------------------------------------------------------------------- budget

resource "google_billing_budget" "monthly" {
  count           = var.billing_account == "" ? 0 : 1
  billing_account = var.billing_account
  display_name    = "sit-${var.environment}-monthly"

  budget_filter {
    projects = ["projects/${data.google_project.this.number}"]
  }

  amount {
    specified_amount {
      currency_code = "USD"
      units         = tostring(var.monthly_budget_usd)
    }
  }

  threshold_rules {
    threshold_percent = 0.5
  }
  threshold_rules {
    threshold_percent = 0.9
  }
  threshold_rules {
    threshold_percent = 1.0
  }
  threshold_rules {
    threshold_percent = 1.0
    spend_basis       = "FORECASTED_SPEND"
  }
}
