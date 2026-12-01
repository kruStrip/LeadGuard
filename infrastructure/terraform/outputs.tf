output "app_public_ip" {
  description = "Use only for the SSH/AutoSSH tunnel; the site itself listens on loopback."
  value       = yandex_compute_instance.app.network_interface[0].nat_ip_address
}

output "app_private_ip" {
  value = yandex_compute_instance.app.network_interface[0].ip_address
}

output "app_subnet_id" {
  value = yandex_vpc_subnet.app.id
}

output "postgres_cluster_id" {
  description = "Present only when enable_managed_postgres is true."
  value       = var.enable_managed_postgres ? yandex_mdb_postgresql_cluster.main[0].id : null
}

output "documents_bucket" {
  description = "Present only when enable_object_storage is true."
  value       = var.enable_object_storage ? yandex_storage_bucket.documents[0].bucket : null
}

output "documents_service_account_id" {
  description = "Present only when enable_object_storage is true."
  value       = var.enable_object_storage ? yandex_iam_service_account.documents[0].id : null
}

output "documents_lockbox_secret_id" {
  description = "Present only when enable_object_storage is true."
  value       = var.enable_object_storage ? yandex_lockbox_secret.documents_s3[0].id : null
}
