-- Rollback: v2.12.0 -> v2.11.0
-- Platform: mssql

SET QUOTED_IDENTIFIER ON;
SET ANSI_NULLS ON;
GO

IF NOT EXISTS (SELECT 1 FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.12.0')
BEGIN
    PRINT 'Not at v2.12.0; nothing to roll back.';
    SET NOEXEC ON;
END
GO

SET XACT_ABORT ON;
BEGIN TRANSACTION;
GO

-- An error rolls everything back, but some clients go on to the next batch: the
-- check after each one stops the rest from running outside the transaction.

ALTER TABLE [dbo].[SamplingPoint] DROP CONSTRAINT [FK_SamplingPoint_ProcessUnitSite];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO
ALTER TABLE [dbo].[ProcessUnit] DROP CONSTRAINT [FK_ProcessUnit_ParentSite];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO
ALTER TABLE [dbo].[ProcessUnit] DROP CONSTRAINT [UQ_ProcessUnit_Site];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DELETE FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.12.0';
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO
