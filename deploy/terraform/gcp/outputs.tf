output "cluster_name" {
  value = google_container_cluster.autopilot.name
}

output "cluster_location" {
  value = google_container_cluster.autopilot.location
}

output "image_repository" {
  description = "Push images here: <repository>/sit:<tag>, <repository>/sit-model:<tag>."
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.images.repository_id}"
}

output "backup_bucket" {
  value = google_storage_bucket.backups.name
}

output "backup_service_account" {
  description = "Annotate the sit/monitor Kubernetes service account with iam.gke.io/gcp-service-account = this."
  value       = google_service_account.backup.email
}

output "github_workload_identity_provider" {
  description = "For google-github-actions/auth: workload_identity_provider."
  value       = google_iam_workload_identity_pool_provider.github.name
}

output "ci_service_account" {
  value = google_service_account.ci.email
}

output "deploy_service_account" {
  description = "Set as the GitHub environment variable GCP_DEPLOY_SA."
  value       = google_service_account.deploy.email
}
