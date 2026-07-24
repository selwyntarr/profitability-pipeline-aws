variable "region" {
  default = "eu-west-2"
}

variable "raw_bucket" {
  default = "raw-supplier-data"
}

variable "supplier_api_key" {
  default = "demo-supplier-key"
}

# Reachable from Lambda containers via the shared docker network (profit-net)
variable "supplier_api_url" {
  default = "http://profit-supplier-api:8000"
}

variable "keepa_url" {
  default = "http://profit-mock-keepa:8000"
}

variable "spapi_url" {
  default = "http://profit-mock-spapi:8000"
}
