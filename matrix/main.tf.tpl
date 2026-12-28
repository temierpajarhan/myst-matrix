# OpenTofu / Terraform template for Oracle Always Free ARM64 (VM.Standard.A1.Flex).
# Render variables before apply. Secrets via TF_VAR_* or a .tfvars file (never commit).

terraform {
  required_providers {
    oci = {
      source  = "oracle/oci"
      version = ">= 5.0"
    }
  }
}

variable "region" {
  default = "us-ashburn-1"
}
variable "compartment_id" {
  type = string
}
variable "image_url" {
  default = "${IMAGE_URL}"
}
variable "beneficiary" {
  default = "0xDA2264cb02D72Bc1b40DC761f5EAd72BA6F095D5"
}
variable "state_key" {
  type      = string
  sensitive = true
}
variable "state_url" {
  default = ""
}
variable "state_push_url" {
  default = ""
}
variable "rpc_proxy" {
  default = ""
}
variable "rpc_proxy_ca_cert" {
  default = ""
}
variable "mmn_api_key" {
  type      = string
  sensitive = true
  default   = ""
}
variable "allow_free_reg_fallback" {
  default = "1"
}
variable "webdav_user" {
  default = ""
}
variable "webdav_pass" {
  type      = string
  sensitive = true
  default   = ""
}
variable "mesh_name" {
  default = "myst-node"
}
variable "backup_interval" {
  default = "300"
}
variable "tmpfs_size" {
  default = "64m"
}
# Layer-0 multi-stream (0 published ports, outbound only).
variable "ur_image" {
  default = "bringyour/community-provider:2026.12.26-1135523790"
}
variable "ur_jwt_b64" {
  type      = string
  sensitive = true
  default   = ""
}
variable "ur_auth_code" {
  type      = string
  sensitive = true
  default   = ""
}
variable "bitping_image" {
  default = "bitping/bitpingd:26.10.9-1"
}
variable "bitping_email" {
  default = ""
}
variable "bitping_password" {
  type      = string
  sensitive = true
  default   = ""
}
variable "ocean_image" {
  default = "oceanprotocol/ocean-node:6.2.0"
}
variable "ocean_private_key" {
  type      = string
  sensitive = true
  default   = ""
}
variable "allowed_admins" {
  default = "[\"0xDA2264cb02D72Bc1b40DC761f5EAd72BA6F095D5\"]"
}
variable "rpcs" {
  default = "{}"
}
variable "capsule_bus" {
  default = "iroh-gossip,nostr://,arweave://,skale://CommitAnchor"
}
variable "p2p_announce_addresses" {
  default = "[]"
}
variable "admin_cidr" {
  description = "Source CIDR allowed to reach SSH (encrypted management only). Restrict to your IP."
  default     = "0.0.0.0/0"
}
variable "ssh_public_key" {
  default = ""
}
variable "node_count" {
  default = 1
}

# Oracle Free Tier ARM shape (Always Free eligible).
resource "oci_core_instance" "myst_node" {
  count               = var.node_count
  availability_domain = data.oci_identity_availability_domains.ads.availability_domains[0].name
  compartment_id      = var.compartment_id
  display_name        = format("myst-mutator-node-%02d", count.index + 1)
  shape               = "VM.Standard.A1.Flex"
  shape_config {
    ocpus         = 1
    memory_in_gbs = 6
  }

  create_vnic_details {
    subnet_id        = oci_core_subnet.myst_subnet.id
    assign_public_ip = true
  }

  source_details {
    source_type = "image"
    source_id   = data.oci_core_images.ubuntu.images[0].id
  }

  metadata = {
    ssh_authorized_keys = var.ssh_public_key
    user_data = base64encode(templatefile("${path.module}/cloud-init.yaml.tpl", {
      image_url         = var.image_url
      beneficiary       = var.beneficiary
      state_key         = var.state_key
      state_url         = var.state_url
      state_push_url    = var.state_push_url
      node_id           = format("node-%02d", count.index + 1)
      rpc_proxy         = var.rpc_proxy
      rpc_proxy_ca_cert = var.rpc_proxy_ca_cert
      mmn_api_key       = var.mmn_api_key
      allow_free_reg_fallback = var.allow_free_reg_fallback
      webdav_user       = var.webdav_user
      webdav_pass       = var.webdav_pass
      mesh_name         = var.mesh_name
      backup_interval   = var.backup_interval
      tmpfs_size        = var.tmpfs_size
      ur_image          = var.ur_image
      ur_jwt_b64        = var.ur_jwt_b64
      ur_auth_code      = var.ur_auth_code
      bitping_image     = var.bitping_image
      bitping_email     = var.bitping_email
      bitping_password  = var.bitping_password
      ocean_image       = var.ocean_image
      ocean_private_key = var.ocean_private_key
      allowed_admins    = var.allowed_admins
      rpcs              = var.rpcs
      capsule_bus       = var.capsule_bus
      p2p_announce_addresses = var.p2p_announce_addresses
    }))
  }
}

resource "oci_core_vcn" "myst_vcn" {
  compartment_id = var.compartment_id
  cidr_blocks    = ["10.0.0.0/16"]
  display_name   = "myst-vcn"
}

# Node UDP 23000-23029 in/out + encrypted management (SSH) only. TequilAPI stays on 127.0.0.1.
resource "oci_core_security_list" "myst_sl" {
  compartment_id = var.compartment_id
  vcn_id         = oci_core_vcn.myst_vcn.id
  display_name   = "myst-sl"

  ingress_security_rules {
    description = "Mysterium node UDP range"
    protocol    = "17" # UDP
    source      = "0.0.0.0/0"
    udp_options {
      min = 23000
      max = 23029
    }
  }
  ingress_security_rules {
    description = "Encrypted management (SSH)"
    protocol    = "6" # TCP
    source      = var.admin_cidr
    tcp_options {
      min = 22
      max = 22
    }
  }
  ingress_security_rules {
    description = "ocean-node P2P TCP 9000-9001"
    protocol    = "6" # TCP
    source      = "0.0.0.0/0"
    tcp_options {
      min = 9000
      max = 9001
    }
  }
  ingress_security_rules {
    description = "ocean-node HTTP API 8000"
    protocol    = "6" # TCP
    source      = "0.0.0.0/0"
    tcp_options {
      min = 8000
      max = 8000
    }
  }
  egress_security_rules {
    description = "Mysterium node UDP range out"
    protocol    = "17" # UDP
    destination = "0.0.0.0/0"
    udp_options {
      min = 23000
      max = 23029
    }
  }
  egress_security_rules {
    description = "Outbound for broker, discovery and RPC"
    protocol    = "all"
    destination = "0.0.0.0/0"
  }
}

resource "oci_core_subnet" "myst_subnet" {
  compartment_id    = var.compartment_id
  vcn_id            = oci_core_vcn.myst_vcn.id
  cidr_block        = "10.0.1.0/24"
  display_name      = "myst-subnet"
  security_list_ids = [oci_core_security_list.myst_sl.id]
}

data "oci_identity_availability_domains" "ads" {
  compartment_id = var.compartment_id
}

data "oci_core_images" "ubuntu" {
  compartment_id           = var.compartment_id
  operating_system         = "Canonical Ubuntu"
  operating_system_version = "22.04"
  shape                    = "VM.Standard.A1.Flex"
  sort_by                  = "TIMECREATED"
  sort_order               = "DESC"
}

output "instance_ids" {
  value = [for i in oci_core_instance.myst_node : i.id]
}

output "instance_public_ips" {
  value = [for i in oci_core_instance.myst_node : i.public_ip]
}

output "node_ids" {
  value = [for n in range(var.node_count) : format("node-%02d", n + 1)]
}
