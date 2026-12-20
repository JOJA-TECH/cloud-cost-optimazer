variable "subscription_id" { type = string }
variable "tenant_id" { type = string }
variable "resource_group_name" { type = string }
variable "location" { type = string }
variable "sql_server_name" { type = string }
variable "sql_database_name" { type = string }
variable "sql_administrator_login" { type = string }
variable "sql_administrator_password" {
  type      = string
  sensitive = true
}
variable "sku_name" { type = string }
variable "environment" { type = string }
variable "project" { type = string }
variable "managed_by" { type = string }

locals {
  tags = {
    environment = var.environment
    project     = var.project
    managed_by  = var.managed_by
  }
}
