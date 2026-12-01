terraform {
  required_version = ">= 1.7.0"

  required_providers {
    yandex = {
      source  = "yandex-cloud/yandex"
      version = "~> 0.100"
    }
  }

  # Remote state is mandatory for shared use. Configure it manually and never
  # commit state or credentials. Example backend (uncomment after review):
  #
  # backend "s3" {
  #   endpoint = "https://storage.yandexcloud.net"
  #   bucket   = "REPLACE_WITH_PRIVATE_STATE_BUCKET"
  #   key      = "leadguard/terraform.tfstate"
  #   region   = "ru-central1"
  #   skip_region_validation      = true
  #   skip_credentials_validation = true
  #   skip_requesting_account_id  = true
  # }
}

provider "yandex" {
  cloud_id  = var.cloud_id
  folder_id = var.folder_id
  zone      = var.zone
}
