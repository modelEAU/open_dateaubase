-- Migration: v2.9.0 -> v2.8.0 (ROLLBACK)
-- Platform: mssql
-- Forward: v2.8.0_to_v2.9.0_mssql.sql

IF NOT EXISTS (SELECT 1 FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.9.0')
BEGIN
    PRINT 'Not at v2.9.0; nothing to roll back.';
    SET NOEXEC ON;
END
GO

SET XACT_ABORT ON;
BEGIN TRANSACTION;
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF);
GO

DELETE FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.9.0';

ALTER TABLE [dbo].[Person] ADD [Role] NVARCHAR(255) NULL;
GO

UPDATE p
SET p.[Role] = pr.[Name]
FROM [dbo].[Person] AS p
JOIN [dbo].[PersonRole] AS pr
  ON pr.[PersonRole_ID] = p.[PersonRole_ID];
GO

ALTER TABLE [dbo].[Person] DROP CONSTRAINT [FK_Person_PersonRole_ID];
ALTER TABLE [dbo].[Person] DROP COLUMN [PersonRole_ID];
DROP TABLE [dbo].[PersonRole];
GO

ALTER TABLE [dbo].[AnalysisSeries] DROP CONSTRAINT [FK_AnalysisSeries_ParameterHasUnit];

ALTER TABLE [dbo].[Channel] DROP CONSTRAINT [FK_Channel_ParameterHasUnit];

GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.AnalysisSeries') AND c.name = 'UnitParameter_ID';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[AnalysisSeries] DROP CONSTRAINT [' + @df + ']');

GO

ALTER TABLE [dbo].[AnalysisSeries] DROP COLUMN [UnitParameter_ID];

GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.Channel') AND c.name = 'UnitParameter_ID';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[Channel] DROP CONSTRAINT [' + @df + ']');

GO

ALTER TABLE [dbo].[Channel] DROP COLUMN [UnitParameter_ID];
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON);
GO

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO
