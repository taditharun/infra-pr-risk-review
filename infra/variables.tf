variable "aws_region" {
  description = "AWS region. Mumbai is the planning assumption until the deployment region is confirmed."
  type        = string
  default     = "ap-south-1"
}

variable "project_name" {
  description = "Short name used in resource names."
  type        = string
  default     = "infraguard"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{2,20}$", var.project_name))
    error_message = "project_name must be 3-21 lowercase letters, numbers, or hyphens and start with a letter."
  }
}

variable "environment" {
  description = "Deployment environment name."
  type        = string
  default     = "demo"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,12}$", var.environment))
    error_message = "environment must be 2-13 lowercase letters, numbers, or hyphens and start with a letter."
  }
}

variable "lambda_image_uri" {
  description = "Immutable ECR image URI ending in @sha256:<64 lowercase hex characters>. Empty only for the ECR bootstrap apply."
  type        = string
  default     = ""

  validation {
    condition     = var.lambda_image_uri == "" || can(regex("^.+@sha256:[0-9a-f]{64}$", var.lambda_image_uri))
    error_message = "lambda_image_uri must be empty for the ECR bootstrap or an immutable image URI ending in @sha256:<64 lowercase hex characters>."
  }
}

variable "budget_alert_email" {
  description = "Email subscriber for actual monthly InfraGuard Budget notifications at $2, $4, and $5."
  type        = string
  default     = null
  nullable    = true

  validation {
    condition     = var.budget_alert_email == null || can(regex("^[^@[:space:]]+@[^@[:space:]]+\\.[^@[:space:]]+$", var.budget_alert_email))
    error_message = "budget_alert_email must be a valid email address or null."
  }
}

variable "frontend_bucket_prefix" {
  description = "Optional globally unique S3 bucket prefix. Leave empty to derive one from project and environment."
  type        = string
  default     = ""
}

variable "cors_origins" {
  description = "Exact HTTPS website origins allowed by the credential-free API."
  type        = list(string)
  default     = ["https://taditharun.github.io"]

  validation {
    condition     = length(var.cors_origins) > 0 && alltrue([for origin in var.cors_origins : can(regex("^https://[A-Za-z0-9.-]+$", origin))])
    error_message = "cors_origins must contain one or more exact HTTPS origins without paths, ports, or wildcards."
  }
}

variable "api_throttling_rate_limit" {
  description = "API Gateway steady-state requests per second across the default stage."
  type        = number
  default     = 10
}

variable "api_throttling_burst_limit" {
  description = "API Gateway burst requests across the default stage."
  type        = number
  default     = 5
}

variable "lambda_reserved_concurrency" {
  description = "Maximum concurrent Lambda executions for the public demo."
  type        = number
  default     = 5
}

variable "log_retention_days" {
  description = "Retention for Lambda and API Gateway access logs."
  type        = number
  default     = 7
}

variable "hosted_ai_enabled" {
  description = "Kill switch for hosted Gemini enrichment. Keep false until the distributed quota adapter is verified."
  type        = bool
  default     = false
}

variable "distributed_quotas_verified" {
  description = "Set true only after live concurrent quota tests pass against the deployed DynamoDB table."
  type        = bool
  default     = false
}

variable "gemini_parameter_name" {
  description = "Name of an externally-created SSM Standard SecureString. The value is never managed by Terraform."
  type        = string
  default     = null
  nullable    = true

  validation {
    condition     = var.gemini_parameter_name == null || can(regex("^/infraguard/[A-Za-z0-9/_-]{1,200}$", var.gemini_parameter_name))
    error_message = "gemini_parameter_name must be null or a parameter path under /infraguard/."
  }
}

variable "tags" {
  description = "Additional tags applied to managed resources."
  type        = map(string)
  default     = {}
}
