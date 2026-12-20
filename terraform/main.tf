# =============================================================================
# Terraform configuration para Azure SQL Database (pruebas E2E Release 1.0)
# =============================================================================

terraform {
  required_version = ">= 1.5.0"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 3.0"
    }
  }
}

provider "azurerm" {
  features {}
  subscription_id = var.subscription_id
  tenant_id       = var.tenant_id
}

# =============================================================================
# Resource Group
# =============================================================================
resource "azurerm_resource_group" "e2e" {
  name     = var.resource_group_name
  location = var.location
  tags     = local.tags
}

# =============================================================================
# Azure SQL Server
# =============================================================================
resource "azurerm_mssql_server" "e2e" {
  name                          = var.sql_server_name
  resource_group_name           = azurerm_resource_group.e2e.name
  location                      = var.location
  administrator_login           = var.sql_administrator_login
  administrator_login_password  = var.sql_administrator_password
  version                       = "12.0" # SQL Server 2019 (Azure SQL Database)
  minimum_tls_version           = "1.2"
  public_network_access_enabled = false

  identity {
    type = "SystemAssigned"
  }

  tags = local.tags
}

# =============================================================================
# Azure SQL Database (serverless GP_S_Gen5_1)
# =============================================================================
resource "azurerm_mssql_database" "e2e" {
  name        = var.sql_database_name
  server_id   = azurerm_mssql_server.e2e.id
  sku_name    = var.sku_name
  max_size_gb = 32
  collation   = "SQL_Latin1_General_CP1_CI_AS"

  tags = local.tags
}

# =============================================================================
# Outputs
# =============================================================================
output "sql_server_name" {
  value       = azurerm_mssql_server.e2e.name
  description = "Nombre del servidor Azure SQL"
}

output "sql_server_fully_qualified_domain_name" {
  value       = azurerm_mssql_server.e2e.fully_qualified_domain_name
  description = "FQDN del servidor Azure SQL"
}

output "sql_database_name" {
  value       = azurerm_mssql_database.e2e.name
  description = "Nombre de la base de datos"
}

output "sql_resource_id" {
  value       = azurerm_mssql_database.e2e.id
  description = "Resource ID completo de la base de datos"
}

output "resource_group_name" {
  value = azurerm_resource_group.e2e.name
}

output "location" {
  value = azurerm_resource_group.e2e.location
}
