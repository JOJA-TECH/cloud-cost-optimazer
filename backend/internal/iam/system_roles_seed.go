package iam

import (
	"github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/platform/database"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

// SeedSystemRoles bootstraps missing roles before the module seeds grant
// permissions. Never assigns users or replaces existing role definitions.
func SeedSystemRoles(db *gorm.DB) error {
	return db.Transaction(func(tx *gorm.DB) error {
		for code, grants := range rolePermissions {
			role := database.RoleModel{RoleCode: code, IsSystemRole: true}
			result := tx.Table(database.TableName(tx, "iam", "roles")).
				Clauses(clause.OnConflict{DoNothing: true}).Create(&role)
			if result.Error != nil {
				return result.Error
			}
			if result.RowsAffected == 0 {
				continue
			}
			for _, grant := range grants {
				permission := database.PermissionModel{PermissionCode: grant}
				table := database.TableName(tx, "iam", "permissions")
				if err := tx.Table(table).Clauses(clause.OnConflict{DoNothing: true}).Create(&permission).Error; err != nil {
					return err
				}
				if err := tx.Table(table).Where("permission_code = ?", grant).Take(&permission).Error; err != nil {
					return err
				}
				link := database.RolePermissionModel{RoleID: role.RoleID, PermissionID: permission.PermissionID}
				if err := tx.Table(database.TableName(tx, "iam", "role_permissions")).Create(&link).Error; err != nil {
					return err
				}
			}
		}
		return nil
	})
}
