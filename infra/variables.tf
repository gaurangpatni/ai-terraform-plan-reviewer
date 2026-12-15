variable "location" {
  description = "Azure region for every resource."
  type        = string
  default     = "germanywestcentral"
}

variable "location_short" {
  description = "Short region code used in names."
  type        = string
  default     = "gwc"
}

variable "environment" {
  description = "Environment name used in names and tags."
  type        = string
  default     = "prod"

  validation {
    condition     = contains(["dev", "test", "prod"], var.environment)
    error_message = "environment must be dev, test or prod."
  }
}

variable "owner" {
  description = "Team that owns the workload (tag)."
  type        = string
  default     = "fleet-ops-platform"
}

variable "cost_center" {
  description = "Cost center for charge-back (tag)."
  type        = string
  default     = "cc-4711"
}

variable "app_worker_count" {
  description = "Number of App Service plan instances. Two or more for zone balancing."
  type        = number
  default     = 2

  validation {
    condition     = var.app_worker_count >= 2
    error_message = "app_worker_count must be at least 2 (zone balancing)."
  }
}

variable "operator_ip_ranges" {
  description = "Public egress ranges of the operations office VPN, allowed through the storage and Key Vault firewalls and to the portal. Documentation range by default."
  type        = list(string)
  default     = ["203.0.113.0/24"]
}

variable "recordings_retention_days" {
  description = "Days a deleted recording or container can be restored."
  type        = number
  default     = 30
}

variable "signing_key" {
  description = "Key the portal uses to sign short-lived recording links. Stored in Key Vault, never in app settings."
  type        = string
  sensitive   = true
}

variable "signing_key_expiry" {
  description = "Expiry of the signing key secret (RFC 3339). Rotate before this date."
  type        = string
  default     = "2027-06-30T00:00:00Z"
}
