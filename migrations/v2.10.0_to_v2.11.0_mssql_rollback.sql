-- Rollback: v2.11.0 -> v2.10.0
-- Platform: mssql
-- Reverses: v2.10.0_to_v2.11.0_mssql.sql

IF NOT EXISTS (SELECT 1 FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.11.0')
BEGIN
    PRINT 'Not at v2.11.0; nothing to roll back.';
    SET NOEXEC ON;
END
GO

SET XACT_ABORT ON;
BEGIN TRANSACTION;
GO

DELETE FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.11.0';
GO

IF COL_LENGTH(N'dbo.ProcessingStep', N'OutputSuffix') IS NOT NULL
    ALTER TABLE [dbo].[ProcessingStep] DROP COLUMN [OutputSuffix];
GO

IF COL_LENGTH(N'dbo.ProcessingStep', N'RequiresCalibration') IS NOT NULL
    ALTER TABLE [dbo].[ProcessingStep] DROP COLUMN [RequiresCalibration];
GO

IF COL_LENGTH(N'dbo.ProcessingStep', N'MethodReference') IS NOT NULL
    ALTER TABLE [dbo].[ProcessingStep] DROP COLUMN [MethodReference];
GO

IF COL_LENGTH(N'dbo.ProcessingStep', N'MethodAuthor') IS NOT NULL
    ALTER TABLE [dbo].[ProcessingStep] DROP COLUMN [MethodAuthor];
GO

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO
