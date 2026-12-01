variable "cloud_id" {
  description = "Yandex Cloud ID. Never commit the real value."
  type        = string
}

variable "folder_id" {
  description = "Yandex Cloud folder for the learning contour."
  type        = string
}

variable "zone" {
  description = "Single availability zone used by the learning contour."
  type        = string
  default     = "ru-central1-a"
}

variable "project_name" {
  description = "Prefix for resource names."
  type        = string
  default     = "leadguard"
}

variable "vpc_cidr" {
  description = "VPC address range from the design document."
  type        = string
  default     = "10.42.0.0/16"
}

variable "app_subnet_cidr" {
  description = "Application subnet."
  type        = string
  default     = "10.42.10.0/24"
}

variable "db_subnet_cidr" {
  description = "Database subnet."
  type        = string
  default     = "10.42.20.0/24"
}

variable "public_web_cidrs" {
  description = "CIDRs allowed to reach the public web endpoints. The only documented deviation from the closed contour (N01); override to restrict access."
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "gigachat_oauth_cidr" {
  description = "Sberbank GigaChat OAuth host (ngw.devices.sberbank.ru) CIDR. Port 9443 is not covered by the HTTPS egress rule."
  type        = string
  default     = "185.157.96.243/32"
}

variable "allowed_ssh_cidrs" {
  description = "Trusted administrator CIDRs. Never 0.0.0.0/0."
  type        = list(string)
  validation {
    condition     = length(var.allowed_ssh_cidrs) > 0 && !contains(var.allowed_ssh_cidrs, "0.0.0.0/0")
    error_message = "Provide at least one trusted CIDR and do not open SSH to the whole internet."
  }
}

variable "ssh_public_key" {
  description = "Public SSH key for the leadguard OS user. The private key stays offline."
  type        = string
  sensitive   = true
}

variable "vm_cores" {
  description = "Application VM vCPU count after cost approval."
  type        = number
  default     = 2
}

variable "vm_memory_gb" {
  description = "Application VM RAM in GB after cost approval."
  type        = number
  default     = 4
}

variable "vm_image_family" {
  description = "Ubuntu image family. 24.04 LTS ships Python 3.12, which the application requires."
  type        = string
  default     = "ubuntu-2404-lts"
}

variable "vm_ssh_user" {
  description = "Linux account that cloud-init receives the SSH key for. Ubuntu images ship with 'ubuntu'."
  type        = string
  default     = "ubuntu"
}

variable "vm_disk_gb" {
  description = "Boot disk size in GB. Default account quotas allow 20 GB HDD or 10 GB SSD per zone."
  type        = number
  default     = 20
}

variable "vm_disk_type" {
  description = "Boot disk type: network-hdd (cheaper, default) or network-ssd."
  type        = string
  default     = "network-hdd"

  validation {
    condition     = contains(["network-hdd", "network-ssd"], var.vm_disk_type)
    error_message = "vm_disk_type must be either network-hdd or network-ssd."
  }
}

variable "enable_managed_postgres" {
  description = "Create a managed PostgreSQL cluster. Requires an explicit cost approval."
  type        = bool
  default     = false
}

variable "postgres_version" {
  description = "Managed PostgreSQL major version."
  type        = string
  default     = "17"
}

variable "postgres_preset" {
  description = "Managed PostgreSQL resource preset approved for the lesson."
  type        = string
  default     = "s2.micro"
}

variable "postgres_disk_gb" {
  description = "Managed PostgreSQL disk size in GB."
  type        = number
  default     = 20
}

variable "vm_service_account_id" {
  description = "Existing service account attached to the VM for Lockbox and Object Storage. Empty for a fresh contour."
  type        = string
  default     = ""
}

variable "enable_object_storage" {
  description = "Create a private Object Storage bucket for documents."
  type        = bool
  default     = false
}

variable "documents_bucket" {
  description = "Globally unique private bucket name for documents."
  type        = string
  default     = ""
}

variable "labels" {
  description = "FinOps labels applied to every resource."
  type        = map(string)
  default = {
    project = "leadguard"
    owner   = "education"
    env     = "education"
  }
}
