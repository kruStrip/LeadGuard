data "yandex_compute_image" "ubuntu" {
  family = var.vm_image_family
}

resource "yandex_vpc_network" "main" {
  name   = "${var.project_name}-vpc"
  labels = var.labels
}

resource "yandex_vpc_subnet" "app" {
  name           = "${var.project_name}-app-a"
  zone           = var.zone
  network_id     = yandex_vpc_network.main.id
  v4_cidr_blocks = [var.app_subnet_cidr]
  labels         = var.labels
}

resource "yandex_vpc_subnet" "db" {
  name           = "${var.project_name}-db-a"
  zone           = var.zone
  network_id     = yandex_vpc_network.main.id
  v4_cidr_blocks = [var.db_subnet_cidr]
  labels         = var.labels
}

resource "yandex_vpc_security_group" "app" {
  name       = "${var.project_name}-app"
  network_id = yandex_vpc_network.main.id
  labels     = var.labels

  ingress {
    description    = "SSH from trusted administrator networks only"
    protocol       = "TCP"
    port           = 22
    v4_cidr_blocks = var.allowed_ssh_cidrs
  }

  ingress {
    description    = "Public HTTP for ACME challenge and HTTPS redirect (documented N01 deviation)"
    protocol       = "TCP"
    port           = 80
    v4_cidr_blocks = var.public_web_cidrs
  }

  ingress {
    description    = "Public HTTPS for the web UI (documented N01 deviation)"
    protocol       = "TCP"
    port           = 443
    v4_cidr_blocks = var.public_web_cidrs
  }

  ingress {
    description    = "PostgreSQL TLS from the application VM"
    protocol       = "TCP"
    port           = 6432
    v4_cidr_blocks = [var.app_subnet_cidr]
  }

  egress {
    description    = "Outbound HTTPS to Yandex Cloud APIs and approved CRMs"
    protocol       = "TCP"
    port           = 443
    v4_cidr_blocks = ["0.0.0.0/0"]
  }

  egress {
    description    = "Outbound OAuth to GigaChat (ngw.devices.sberbank.ru:9443)"
    protocol       = "TCP"
    port           = 9443
    v4_cidr_blocks = [var.gigachat_oauth_cidr]
  }

  egress {
    description    = "Outbound DNS"
    protocol       = "UDP"
    port           = 53
    v4_cidr_blocks = ["0.0.0.0/0"]
  }

  egress {
    description    = "Outbound NTP"
    protocol       = "UDP"
    port           = 123
    v4_cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "yandex_compute_instance" "app" {
  name               = "${var.project_name}-app-a"
  zone               = var.zone
  platform_id        = "standard-v3"
  labels             = var.labels
  service_account_id = var.vm_service_account_id != "" ? var.vm_service_account_id : null

  resources {
    cores  = var.vm_cores
    memory = var.vm_memory_gb
  }

  boot_disk {
    initialize_params {
      image_id = data.yandex_compute_image.ubuntu.image_id
      size     = var.vm_disk_gb
      type     = var.vm_disk_type
    }
  }

  network_interface {
    subnet_id          = yandex_vpc_subnet.app.id
    nat                = true
    security_group_ids = [yandex_vpc_security_group.app.id]
  }

  metadata = {
    ssh-keys = "${var.vm_ssh_user}:${var.ssh_public_key}"
  }

  scheduling_policy {
    preemptible = false
  }
}

resource "yandex_mdb_postgresql_cluster" "main" {
  count       = var.enable_managed_postgres ? 1 : 0
  name        = "${var.project_name}-pg"
  environment = "PRIVATE"
  network_id  = yandex_vpc_network.main.id
  labels      = var.labels

  config {
    version = var.postgres_version

    resources {
      resource_preset_id = var.postgres_preset
      disk_size          = var.postgres_disk_gb
      disk_type_id       = "network-ssd"
    }
  }

  host {
    zone      = var.zone
    subnet_id = yandex_vpc_subnet.db.id
  }

  security_group_ids  = [yandex_vpc_security_group.app.id]
  deletion_protection = true
}

resource "yandex_storage_bucket" "documents" {
  count     = var.enable_object_storage ? 1 : 0
  bucket    = var.documents_bucket
  folder_id = var.folder_id
  max_size  = 1073741824
  tags      = var.labels

  versioning {
    enabled = true
  }

  anonymous_access_flags {
    read        = false
    list        = false
    config_read = false
  }

  lifecycle_rule {
    enabled                                = true
    abort_incomplete_multipart_upload_days = 3
  }
}

# Dedicated service account for document storage. Its only permission is a
# bucket-scoped object role; it has no folder-wide storage access.
resource "yandex_iam_service_account" "documents" {
  count       = var.enable_object_storage ? 1 : 0
  name        = "${var.project_name}-documents"
  description = "LeadGuard document object storage (bucket-scoped only)"
  labels      = var.labels
}

resource "yandex_storage_bucket_iam_binding" "documents_app" {
  count  = var.enable_object_storage ? 1 : 0
  bucket = yandex_storage_bucket.documents[0].bucket
  role   = "storage.editor"
  members = [
    "serviceAccount:${yandex_iam_service_account.documents[0].id}",
  ]
}

resource "yandex_iam_service_account_static_access_key" "documents" {
  count              = var.enable_object_storage ? 1 : 0
  service_account_id = yandex_iam_service_account.documents[0].id
  description        = "LeadGuard document storage static key; stored only in Lockbox"
}

resource "yandex_lockbox_secret" "documents_s3" {
  count       = var.enable_object_storage ? 1 : 0
  name        = "${var.project_name}-documents-s3"
  description = "Static key for the private LeadGuard documents bucket"
  labels      = var.labels
}

resource "yandex_lockbox_secret_version" "documents_s3" {
  count     = var.enable_object_storage ? 1 : 0
  secret_id = yandex_lockbox_secret.documents_s3[0].id

  entries {
    key        = "access_key_id"
    text_value = yandex_iam_service_account_static_access_key.documents[0].access_key
  }

  entries {
    key        = "secret_key"
    text_value = yandex_iam_service_account_static_access_key.documents[0].secret_key
  }
}
