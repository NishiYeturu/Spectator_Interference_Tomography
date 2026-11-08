variable "project_id" {
  description = "GCP project to deploy into. Nothing is created until an owner runs `terraform apply` with credentials for it."
  type        = string
}

variable "region" {
  description = "Region of the Autopilot cluster, the registry and the bucket."
  type        = string
  default     = "us-central1"
}

variable "environment" {
  description = "Environment label (dev, staging, prod)."
  type        = string
  default     = "dev"
  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be dev, staging or prod."
  }
}

variable "owner" {
  description = "Owner label (a team or a person's handle; no email addresses)."
  type        = string
  default     = "sit-oncall"
}

variable "cluster_name" {
  description = "Name of the GKE Autopilot cluster."
  type        = string
  default     = "sit"
}

variable "release_channel" {
  description = "GKE release channel."
  type        = string
  default     = "REGULAR"
}

variable "master_authorized_cidrs" {
  description = "CIDR blocks allowed to reach the cluster's control plane (empty: only the cluster's own network)."
  type        = list(object({ cidr = string, name = string }))
  default     = []
}

variable "billing_account" {
  description = "Billing account ID for the budget alert (e.g. 012345-6789AB-CDEF01). Empty skips the budget."
  type        = string
  default     = ""
}

variable "monthly_budget_usd" {
  description = "Monthly budget; alerts at 50%, 90% and 100% of it (and of the forecast)."
  type        = number
  default     = 150
  validation {
    condition     = var.monthly_budget_usd > 0
    error_message = "monthly_budget_usd must be positive."
  }
}

variable "github_repository" {
  description = "owner/name of the only GitHub repository whose workflows may push images."
  type        = string
  default     = "ayaan-kk/SIT-2"
}

variable "github_ref" {
  description = "Git ref allowed to push images (pull requests never can)."
  type        = string
  default     = "refs/heads/main"
}

variable "deletion_protection" {
  description = "Protect the cluster from `terraform destroy` (set false to tear a dev cluster down)."
  type        = bool
  default     = true
}

variable "github_owner_id" {
  description = "Numeric GitHub id of the repository owner (immutable; ayaan-kk is 164173557)."
  type        = string
  default     = "164173557"
  validation {
    condition     = can(regex("^[0-9]+$", var.github_owner_id))
    error_message = "github_owner_id must be the numeric account id."
  }
}

variable "enable_nat" {
  description = "Cloud NAT for the private nodes, which pull public images (false only after mirroring them all)."
  type        = bool
  default     = true
}

variable "network" {
  description = "VPC network of the cluster (Autopilot uses the default network unless told otherwise)."
  type        = string
  default     = "default"
}
