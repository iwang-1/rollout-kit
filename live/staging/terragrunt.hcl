include "root" {
  path = find_in_parent_folders("root.hcl")
}

terraform {
  source = "${get_repo_root()}/modules/queue_worker"
}

inputs = {
  name              = "orders-staging"
  max_receive_count = 5
  tags              = { env = "staging", managed-by = "terragrunt" }
}
