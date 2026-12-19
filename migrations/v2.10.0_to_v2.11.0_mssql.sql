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
--
-- Record image digests and lab image identity on dbo.ValueImage:
--   - ImageSha256 (VARBINARY(32) NULL). Existing rows stay NULL until
--     scripts/maintenance/backfill_image_sha256.py hashes the stored files.
--   - LabAnalysis_ID, AnalysisSeries_ID, Sample_ID, copied from the lab
--     analysis and backfilled here, held consistent by
--     FK_ValueImage_ObservationSource (through the derived
--     Observation.LabAnalysisKey) and FK_ValueImage_LabAnalysis.
--   - UQ_ValueImage_LabImage: one copy of an image per sample and series.
--
-- dbo.ProcessingStep.MethodParametersHash hashes the UTF-8 bytes of
-- MethodParameters, as PostgreSQL does, instead of its UTF-16 bytes. The
-- column is recomputed, so UQ_ProcessingStep_Reconstruction is rebuilt.
--
-- Natural keys: a ProcessingStep is one run, identified by its method,
-- parameters and ExecutedDateTime, which becomes NOT NULL. The migration stops
-- when a step has no ExecutedDateTime. Lab sessions, laboratories, campaigns,
-- lab panels, binning axes, acquisition systems and sampling points are unique
-- by name; a name used more than once is numbered "Name (2)", "Name (3)" in
-- creation order. Annotations and history rows are unique by subject and start;
-- duplicates of those stop the migration on the index that refuses them.

SET QUOTED_IDENTIFIER ON;
SET ANSI_NULLS ON;
GO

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

IF COL_LENGTH(N'dbo.Observation', N'LabAnalysisKey') IS NULL
    ALTER TABLE [dbo].[Observation]
        ADD [LabAnalysisKey] AS (CAST(ISNULL([LabAnalysis_ID], 0) AS INT)) PERSISTED NOT NULL;
GO

IF OBJECT_ID(N'dbo.UQ_Observation_LabAnalysisKey', N'UQ') IS NULL
    ALTER TABLE [dbo].[Observation]
        ADD CONSTRAINT [UQ_Observation_LabAnalysisKey] UNIQUE ([Observation_ID], [LabAnalysisKey]);
GO

IF OBJECT_ID(N'dbo.UQ_LabAnalysis_SeriesSample', N'UQ') IS NULL
    ALTER TABLE [dbo].[LabAnalysis]
        ADD CONSTRAINT [UQ_LabAnalysis_SeriesSample] UNIQUE ([LabAnalysis_ID], [AnalysisSeries_ID], [Sample_ID]);
GO

IF COL_LENGTH(N'dbo.ValueImage', N'ImageSha256') IS NULL
    ALTER TABLE [dbo].[ValueImage] ADD
        [ImageSha256] VARBINARY(32) NULL,
        [LabAnalysis_ID] INT NULL,
        [AnalysisSeries_ID] INT NULL,
        [Sample_ID] INT NULL;
GO

-- Row-level security filters every session, sysadmin included: switch the
-- policy off while copying the lab identity across organizations.
ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF);
GO

UPDATE vi
SET vi.[LabAnalysis_ID] = la.[LabAnalysis_ID],
    vi.[AnalysisSeries_ID] = la.[AnalysisSeries_ID],
    vi.[Sample_ID] = la.[Sample_ID]
FROM [dbo].[ValueImage] vi
JOIN [dbo].[Observation] o ON o.[Observation_ID] = vi.[Observation_ID]
JOIN [dbo].[LabAnalysis] la ON la.[LabAnalysis_ID] = o.[LabAnalysis_ID]
WHERE vi.[LabAnalysis_ID] IS NULL;
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON);
GO

IF COL_LENGTH(N'dbo.ValueImage', N'LabAnalysisKey') IS NULL
    ALTER TABLE [dbo].[ValueImage]
        ADD [LabAnalysisKey] AS (CAST(ISNULL([LabAnalysis_ID], 0) AS INT)) PERSISTED NOT NULL;
GO

IF OBJECT_ID(N'dbo.CK_ValueImage_LabIdentity', N'C') IS NULL
    ALTER TABLE [dbo].[ValueImage] ADD CONSTRAINT [CK_ValueImage_LabIdentity] CHECK (
        ([LabAnalysis_ID] IS NULL AND [AnalysisSeries_ID] IS NULL AND [Sample_ID] IS NULL)
        OR ([LabAnalysis_ID] IS NOT NULL AND [AnalysisSeries_ID] IS NOT NULL AND [Sample_ID] IS NOT NULL));
GO

IF OBJECT_ID(N'dbo.CK_ValueImage_Sha256Length', N'C') IS NULL
    ALTER TABLE [dbo].[ValueImage]
        ADD CONSTRAINT [CK_ValueImage_Sha256Length] CHECK (DATALENGTH([ImageSha256]) = 32);
GO

IF OBJECT_ID(N'dbo.FK_ValueImage_ObservationSource', N'F') IS NULL
    ALTER TABLE [dbo].[ValueImage] ADD CONSTRAINT [FK_ValueImage_ObservationSource]
        FOREIGN KEY ([Observation_ID], [LabAnalysisKey])
        REFERENCES [dbo].[Observation] ([Observation_ID], [LabAnalysisKey]);
GO

IF OBJECT_ID(N'dbo.FK_ValueImage_LabAnalysis', N'F') IS NULL
    ALTER TABLE [dbo].[ValueImage] ADD CONSTRAINT [FK_ValueImage_LabAnalysis]
        FOREIGN KEY ([LabAnalysis_ID], [AnalysisSeries_ID], [Sample_ID])
        REFERENCES [dbo].[LabAnalysis] ([LabAnalysis_ID], [AnalysisSeries_ID], [Sample_ID]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UQ_ValueImage_LabImage' AND object_id = OBJECT_ID(N'dbo.ValueImage'))
    CREATE UNIQUE INDEX [UQ_ValueImage_LabImage] ON [dbo].[ValueImage] ([AnalysisSeries_ID], [Sample_ID], [ImageSha256])
        WHERE [LabAnalysis_ID] IS NOT NULL AND [ImageSha256] IS NOT NULL;
GO

IF EXISTS (
    SELECT 1 FROM sys.computed_columns
    WHERE [object_id] = OBJECT_ID(N'dbo.ProcessingStep') AND [name] = N'MethodParametersHash'
      AND [definition] NOT LIKE N'%UTF8%'
)
BEGIN
    IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_ProcessingStep_Reconstruction' AND [object_id] = OBJECT_ID(N'dbo.ProcessingStep'))
        DROP INDEX [UQ_ProcessingStep_Reconstruction] ON [dbo].[ProcessingStep];
    ALTER TABLE [dbo].[ProcessingStep] DROP COLUMN [MethodParametersHash];
END
GO

IF COL_LENGTH(N'dbo.ProcessingStep', N'MethodParametersHash') IS NULL
    ALTER TABLE [dbo].[ProcessingStep] ADD [MethodParametersHash] AS (CAST(HASHBYTES('SHA2_256', CAST([MethodParameters] COLLATE Latin1_General_100_BIN2_UTF8 AS VARCHAR(MAX))) AS VARBINARY(32))) PERSISTED;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_ProcessingStep_Reconstruction' AND [object_id] = OBJECT_ID(N'dbo.ProcessingStep'))
    CREATE UNIQUE INDEX [UQ_ProcessingStep_Reconstruction] ON [dbo].[ProcessingStep] ([OrgId], [MethodName], [MethodParametersHash]) WHERE [OperationKind_ID] = 8;
GO

-- Natural keys. Row-level security filters every session, sysadmin included:
-- switch the policy off to check and number the rows of every organization.
ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF);
GO

DECLARE @untimed NVARCHAR(MAX) = (
    SELECT STRING_AGG(CAST([ProcessingStep_ID] AS NVARCHAR(MAX)), N', ') WITHIN GROUP (ORDER BY [ProcessingStep_ID])
    FROM [dbo].[ProcessingStep] WHERE [ExecutedDateTime] IS NULL
);
IF @untimed IS NOT NULL
BEGIN
    DECLARE @message NVARCHAR(2048) = LEFT(
        N'ProcessingStep rows without an ExecutedDateTime: ' + @untimed
        + N'. A step is one run: record when each one ran, then migrate again.', 2048);
    THROW 51000, @message, 1;
END
GO

ALTER TABLE [dbo].[ProcessingStep] ALTER COLUMN [ExecutedDateTime] DATETIME2(7) NOT NULL;
GO

WITH numbered AS (
    SELECT [Name], ROW_NUMBER() OVER (PARTITION BY [Name] ORDER BY [Laboratory_ID]) AS n FROM [dbo].[Laboratory]
)
UPDATE numbered SET [Name] = LEFT([Name], 200 - LEN(CONCAT(N' (', n, N')'))) + CONCAT(N' (', n, N')') WHERE n > 1;
GO

WITH numbered AS (
    SELECT [Name], ROW_NUMBER() OVER (PARTITION BY [Name] ORDER BY [ValueBinningAxis_ID]) AS n FROM [dbo].[ValueBinningAxis]
)
UPDATE numbered SET [Name] = LEFT([Name], 200 - LEN(CONCAT(N' (', n, N')'))) + CONCAT(N' (', n, N')') WHERE n > 1;
GO

WITH numbered AS (
    SELECT [Name], ROW_NUMBER() OVER (PARTITION BY [OrgId], [Name] ORDER BY [Campaign_ID]) AS n FROM [dbo].[Campaign]
)
UPDATE numbered SET [Name] = LEFT([Name], 200 - LEN(CONCAT(N' (', n, N')'))) + CONCAT(N' (', n, N')') WHERE n > 1;
GO

WITH numbered AS (
    SELECT [Name], ROW_NUMBER() OVER (PARTITION BY [OrgId], [Name] ORDER BY [LabPanel_ID]) AS n FROM [dbo].[LabPanel]
)
UPDATE numbered SET [Name] = LEFT([Name], 200 - LEN(CONCAT(N' (', n, N')'))) + CONCAT(N' (', n, N')') WHERE n > 1;
GO

WITH numbered AS (
    SELECT [Name], ROW_NUMBER() OVER (PARTITION BY [OrgId], [Name] ORDER BY [DataAcquisitionSystem_ID]) AS n FROM [dbo].[DataAcquisitionSystem]
)
UPDATE numbered SET [Name] = LEFT([Name], 200 - LEN(CONCAT(N' (', n, N')'))) + CONCAT(N' (', n, N')') WHERE n > 1;
GO

WITH numbered AS (
    SELECT [SamplingPoint], ROW_NUMBER() OVER (PARTITION BY [Site_ID], [SamplingPoint] ORDER BY [SamplingPoint_ID]) AS n FROM [dbo].[SamplingPoint]
)
UPDATE numbered SET [SamplingPoint] = LEFT([SamplingPoint], 100 - LEN(CONCAT(N' (', n, N')'))) + CONCAT(N' (', n, N')') WHERE n > 1;
GO

WITH numbered AS (
    SELECT [Name], ROW_NUMBER() OVER (PARTITION BY [OrgId], [Name], [ExperimentDateTime] ORDER BY [LabExperiment_ID]) AS n FROM [dbo].[LabExperiment]
)
UPDATE numbered SET [Name] = LEFT([Name], 200 - LEN(CONCAT(N' (', n, N')'))) + CONCAT(N' (', n, N')') WHERE n > 1;
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_ProcessingStep_Run' AND [object_id] = OBJECT_ID(N'dbo.ProcessingStep'))
    CREATE UNIQUE INDEX [UQ_ProcessingStep_Run] ON [dbo].[ProcessingStep] ([OrgId], [MethodName], [MethodParametersHash], [ExecutedDateTime]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_LabExperiment_Session' AND [object_id] = OBJECT_ID(N'dbo.LabExperiment'))
    CREATE UNIQUE INDEX [UQ_LabExperiment_Session] ON [dbo].[LabExperiment] ([OrgId], [Name], [ExperimentDateTime]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Laboratory_Name' AND [object_id] = OBJECT_ID(N'dbo.Laboratory'))
    CREATE UNIQUE INDEX [UQ_Laboratory_Name] ON [dbo].[Laboratory] ([Name]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Campaign_Name' AND [object_id] = OBJECT_ID(N'dbo.Campaign'))
    CREATE UNIQUE INDEX [UQ_Campaign_Name] ON [dbo].[Campaign] ([OrgId], [Name]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_LabPanel_Name' AND [object_id] = OBJECT_ID(N'dbo.LabPanel'))
    CREATE UNIQUE INDEX [UQ_LabPanel_Name] ON [dbo].[LabPanel] ([OrgId], [Name]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_ValueBinningAxis_Name' AND [object_id] = OBJECT_ID(N'dbo.ValueBinningAxis'))
    CREATE UNIQUE INDEX [UQ_ValueBinningAxis_Name] ON [dbo].[ValueBinningAxis] ([Name]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_DataAcquisitionSystem_Name' AND [object_id] = OBJECT_ID(N'dbo.DataAcquisitionSystem'))
    CREATE UNIQUE INDEX [UQ_DataAcquisitionSystem_Name] ON [dbo].[DataAcquisitionSystem] ([OrgId], [Name]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_SamplingPoint_Name' AND [object_id] = OBJECT_ID(N'dbo.SamplingPoint'))
    CREATE UNIQUE INDEX [UQ_SamplingPoint_Name] ON [dbo].[SamplingPoint] ([Site_ID], [SamplingPoint]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Annotation_Identity' AND [object_id] = OBJECT_ID(N'dbo.Annotation'))
    CREATE UNIQUE INDEX [UQ_Annotation_Identity] ON [dbo].[Annotation] ([Stream_ID], [AnnotationKind_ID], [StartTime]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_EquipmentWiringHistory_Start' AND [object_id] = OBJECT_ID(N'dbo.EquipmentWiringHistory'))
    CREATE UNIQUE INDEX [UQ_EquipmentWiringHistory_Start] ON [dbo].[EquipmentWiringHistory] ([Equipment_ID], [ValidFrom]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_EquipmentLocationHistory_Start' AND [object_id] = OBJECT_ID(N'dbo.EquipmentLocationHistory'))
    CREATE UNIQUE INDEX [UQ_EquipmentLocationHistory_Start] ON [dbo].[EquipmentLocationHistory] ([Equipment_ID], [ValidFrom]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_DASLocationHistory_Start' AND [object_id] = OBJECT_ID(N'dbo.DASLocationHistory'))
    CREATE UNIQUE INDEX [UQ_DASLocationHistory_Start] ON [dbo].[DASLocationHistory] ([DataAcquisitionSystem_ID], [ValidFrom]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_ChannelPortHistory_Start' AND [object_id] = OBJECT_ID(N'dbo.ChannelPortHistory'))
    CREATE UNIQUE INDEX [UQ_ChannelPortHistory_Start] ON [dbo].[ChannelPortHistory] ([Channel_ID], [ValidFrom]);
GO

INSERT INTO [dbo].[SchemaVersion] ([Version], [Description])
VALUES (
    N'2.11.0',
    N'Add metEAUdata-aligned FunctionInfo provenance columns (MethodAuthor, MethodReference, RequiresCalibration, OutputSuffix) to ProcessingStep; add UserAccount.TokenVersion for bearer-token revocation; record ValueImage.ImageSha256 and lab image identity so a lab image is stored once per sample and analysis series; hash ProcessingStep.MethodParameters as UTF-8 on every platform; add natural keys.'
);
GO

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO
