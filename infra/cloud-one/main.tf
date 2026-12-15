data "aws_partition" "current" {}

data "aws_caller_identity" "current" {
  lifecycle {
    postcondition {
      condition     = self.account_id == var.expected_account_id
      error_message = "AWS credentials do not resolve to the target account."
    }
  }
}

locals {
  name_prefix           = "data-chord-${var.environment}"
  image_repository_name = coalesce(var.image_repository_name, local.name_prefix)
  deployment_prefix     = "datachord/${var.deployment_target}/${var.environment}"
  internal_https_active = var.runtime_enabled && var.internal_https_enabled
  common_tags = {
    Project     = "data-chord"
    Environment = var.environment
    ManagedBy   = "opentofu"
  }
}

check "internal_https_scope" {
  assert {
    condition = !var.internal_https_enabled || (
      contains(["dev", "qa", "staging"], var.environment) &&
      var.runtime_enabled &&
      length(var.ingress_cidr_blocks) > 0 &&
      var.hostname != null &&
      var.certificate_arn != null
    )
    error_message = "internal_https_enabled requires a non-production runtime, hostname, certificate ARN, and at least one internal ingress CIDR."
  }
}

check "runtime_inputs" {
  assert {
    condition = !var.runtime_enabled || (
      var.image_digest != null &&
      var.vpc_id != null &&
      length(var.private_subnet_ids) >= 2
    )
    error_message = "runtime_enabled requires an immutable image_digest, vpc_id, and at least two private_subnet_ids."
  }
}
