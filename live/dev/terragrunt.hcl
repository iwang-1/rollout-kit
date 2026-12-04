include "root" {
  path = find_in_parent_folders("root.hcl")
}

terraform {
  source = "${get_repo_root()}/modules/queue_worker"
}

inputs = {
  name              = "orders-dev"
  max_receive_count = 3
  tags              = { env = "dev", managed-by = "terragrunt" }
}
