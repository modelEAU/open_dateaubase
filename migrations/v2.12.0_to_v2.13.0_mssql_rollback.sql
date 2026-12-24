-- Rollback: v2.13.0 -> v2.12.0
-- Platform: mssql

SET QUOTED_IDENTIFIER ON;
SET ANSI_NULLS ON;
GO

IF NOT EXISTS (SELECT 1 FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.13.0')
BEGIN
    PRINT 'Not at v2.13.0; nothing to roll back.';
    SET NOEXEC ON;
END
GO

SET XACT_ABORT ON;
BEGIN TRANSACTION;
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF);
GO

-- EXEC: NOEXEC still compiles a predicate change, which fails once it has been made.
EXEC(N'ALTER SECURITY POLICY rls.OrgPolicy
    DROP FILTER PREDICATE ON dbo.[CampaignWorkbook],
    DROP BLOCK PREDICATE ON dbo.[CampaignWorkbook] AFTER INSERT,
    DROP BLOCK PREDICATE ON dbo.[CampaignWorkbook] AFTER UPDATE,
    DROP FILTER PREDICATE ON dbo.[ImportRecipe],
    DROP BLOCK PREDICATE ON dbo.[ImportRecipe] AFTER INSERT,
    DROP BLOCK PREDICATE ON dbo.[ImportRecipe] AFTER UPDATE,
    DROP BLOCK PREDICATE ON dbo.[ImportRecipe] BEFORE UPDATE,
    DROP BLOCK PREDICATE ON dbo.[ImportRecipe] BEFORE DELETE,
    DROP FILTER PREDICATE ON dbo.[ImportRecipeShare],
    DROP BLOCK PREDICATE ON dbo.[ImportRecipeShare] AFTER INSERT,
    DROP BLOCK PREDICATE ON dbo.[ImportRecipeShare] AFTER UPDATE,
    DROP BLOCK PREDICATE ON dbo.[ImportRecipeShare] BEFORE UPDATE,
    DROP BLOCK PREDICATE ON dbo.[ImportRecipeShare] BEFORE DELETE');
GO

DROP FUNCTION IF EXISTS rls.fn_read_ImportRecipe;
DROP FUNCTION IF EXISTS rls.fn_read_ImportRecipeShare;
GO

DROP TABLE IF EXISTS [dbo].[ImportRecipeShare];
DROP TABLE IF EXISTS [dbo].[CampaignWorkbook];
DROP TABLE IF EXISTS [dbo].[ImportRecipe];
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON);
GO

DELETE FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.13.0';
GO

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO
