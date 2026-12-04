# Shared Terragrunt config: provider + local state per environment. Endpoints point at LocalStack.
locals {
  env = basename(get_terragrunt_dir())
}

remote_state {
  backend = "local"
  generate = { path = "backend.tf", if_exists = "overwrite" }
  config  = { path = "${get_parent_terragrunt_dir()}/.state/${local.env}.tfstate" }
}

generate "provider" {
  path      = "provider.tf"
  if_exists = "overwrite"
  contents  = <<EOT
terraform {
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 5.70" }
  }
}
provider "aws" {
  region                      = "us-east-1"
  access_key                  = "test"
  secret_key                  = "test"
  skip_credentials_validation = true
  skip_metadata_api_check     = true
  skip_requesting_account_id  = true
  s3_use_path_style           = true
  endpoints {
    sqs      = "http://host.docker.internal:4566"
    dynamodb = "http://host.docker.internal:4566"
    s3       = "http://host.docker.internal:4566"
    iam      = "http://host.docker.internal:4566"
    sts      = "http://host.docker.internal:4566"
  }
}
EOT
}
