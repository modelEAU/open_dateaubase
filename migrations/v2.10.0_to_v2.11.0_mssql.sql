-- Migration: v2.10.0 -> v2.11.0
-- Platform: mssql
-- Rollback: v2.10.0_to_v2.11.0_mssql_rollback.sql
--
-- Add metEAUdata-aligned FunctionInfo metadata columns to
-- dbo.ProcessingStep:
--   - MethodAuthor (NVARCHAR(200) NULL)
--   - MethodReference (NVARCHAR(500) NULL)
--   - RequiresCalibration (BIT NULL)
--   - OutputSuffix (NVARCHAR(50) NULL)
--
-- Add dbo.UserAccount.TokenVersion (INT NOT NULL DEFAULT 0, >= 0), the
-- counter every bearer token carries; bumping it invalidates older tokens.

IF EXISTS (SELECT 1 FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.11.0')
BEGIN
    PRINT 'Already at v2.11.0; nothing to do.';
    SET NOEXEC ON;
END
GO

SET XACT_ABORT ON;
BEGIN TRANSACTION;
GO

IF COL_LENGTH(N'dbo.ProcessingStep', N'MethodAuthor') IS NULL
    ALTER TABLE [dbo].[ProcessingStep] ADD [MethodAuthor] NVARCHAR(200) NULL;
GO

IF COL_LENGTH(N'dbo.ProcessingStep', N'MethodReference') IS NULL
    ALTER TABLE [dbo].[ProcessingStep] ADD [MethodReference] NVARCHAR(500) NULL;
GO

IF COL_LENGTH(N'dbo.ProcessingStep', N'RequiresCalibration') IS NULL
    ALTER TABLE [dbo].[ProcessingStep] ADD [RequiresCalibration] BIT NULL;
GO

IF COL_LENGTH(N'dbo.ProcessingStep', N'OutputSuffix') IS NULL
    ALTER TABLE [dbo].[ProcessingStep] ADD [OutputSuffix] NVARCHAR(50) NULL;
GO

IF COL_LENGTH(N'dbo.UserAccount', N'TokenVersion') IS NULL
    ALTER TABLE [dbo].[UserAccount] ADD [TokenVersion] INT NOT NULL DEFAULT 0
        CONSTRAINT [CK_UserAccount_TokenVersion] CHECK ([TokenVersion] >= 0);
GO

INSERT INTO [dbo].[SchemaVersion] ([Version], [Description])
VALUES (
    N'2.11.0',
    N'Add metEAUdata-aligned FunctionInfo provenance columns (MethodAuthor, MethodReference, RequiresCalibration, OutputSuffix) to ProcessingStep; add UserAccount.TokenVersion for bearer-token revocation.'
);
GO

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO
