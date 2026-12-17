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

DELETE FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.9.0';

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

-- Restore original timestamp column DEFAULT constraints
DECLARE @df_ann NVARCHAR(200);
SELECT @df_ann = dc.name
FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID(N'dbo.Annotation') AND c.name = N'CreatedDateTime';
IF @df_ann IS NOT NULL EXEC(N'ALTER TABLE [dbo].[Annotation] DROP CONSTRAINT [' + @df_ann + N']');
ALTER TABLE [dbo].[Annotation] ADD DEFAULT (CURRENT_TIMESTAMP) FOR [CreatedDateTime];

DECLARE @df_ds NVARCHAR(200);
SELECT @df_ds = dc.name
FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID(N'dbo.Dataset') AND c.name = N'CreatedOn';
IF @df_ds IS NOT NULL EXEC(N'ALTER TABLE [dbo].[Dataset] DROP CONSTRAINT [' + @df_ds + N']');
ALTER TABLE [dbo].[Dataset] ADD DEFAULT (CURRENT_TIMESTAMP) FOR [CreatedOn];

DECLARE @df_sv NVARCHAR(200);
SELECT @df_sv = dc.name
FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID(N'dbo.SchemaVersion') AND c.name = N'AppliedDateTime';
IF @df_sv IS NOT NULL EXEC(N'ALTER TABLE [dbo].[SchemaVersion] DROP CONSTRAINT [' + @df_sv + N']');
ALTER TABLE [dbo].[SchemaVersion] ADD DEFAULT (CURRENT_TIMESTAMP) FOR [AppliedDateTime];

DECLARE @df_lp NVARCHAR(200);
SELECT @df_lp = dc.name
FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID(N'dbo.LabPanel') AND c.name = N'CreatedAt';
IF @df_lp IS NOT NULL EXEC(N'ALTER TABLE [dbo].[LabPanel] DROP CONSTRAINT [' + @df_lp + N']');
ALTER TABLE [dbo].[LabPanel] ADD DEFAULT (GETUTCDATE()) FOR [CreatedAt];
GO

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO
