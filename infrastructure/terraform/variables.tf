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

variable "vm_disk_gb" {
  description = "Boot disk size in GB."
  type        = number
  default     = 30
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
