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

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_ProcessingStep_Run' AND [object_id] = OBJECT_ID(N'dbo.ProcessingStep'))
    DROP INDEX [UQ_ProcessingStep_Run] ON [dbo].[ProcessingStep];
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_LabExperiment_Session' AND [object_id] = OBJECT_ID(N'dbo.LabExperiment'))
    DROP INDEX [UQ_LabExperiment_Session] ON [dbo].[LabExperiment];
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Laboratory_Name' AND [object_id] = OBJECT_ID(N'dbo.Laboratory'))
    DROP INDEX [UQ_Laboratory_Name] ON [dbo].[Laboratory];
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Campaign_Name' AND [object_id] = OBJECT_ID(N'dbo.Campaign'))
    DROP INDEX [UQ_Campaign_Name] ON [dbo].[Campaign];
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_LabPanel_Name' AND [object_id] = OBJECT_ID(N'dbo.LabPanel'))
    DROP INDEX [UQ_LabPanel_Name] ON [dbo].[LabPanel];
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_ValueBinningAxis_Name' AND [object_id] = OBJECT_ID(N'dbo.ValueBinningAxis'))
    DROP INDEX [UQ_ValueBinningAxis_Name] ON [dbo].[ValueBinningAxis];
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_DataAcquisitionSystem_Name' AND [object_id] = OBJECT_ID(N'dbo.DataAcquisitionSystem'))
    DROP INDEX [UQ_DataAcquisitionSystem_Name] ON [dbo].[DataAcquisitionSystem];
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_SamplingPoint_Name' AND [object_id] = OBJECT_ID(N'dbo.SamplingPoint'))
    DROP INDEX [UQ_SamplingPoint_Name] ON [dbo].[SamplingPoint];
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Annotation_Identity' AND [object_id] = OBJECT_ID(N'dbo.Annotation'))
    DROP INDEX [UQ_Annotation_Identity] ON [dbo].[Annotation];
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_EquipmentWiringHistory_Start' AND [object_id] = OBJECT_ID(N'dbo.EquipmentWiringHistory'))
    DROP INDEX [UQ_EquipmentWiringHistory_Start] ON [dbo].[EquipmentWiringHistory];
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_EquipmentLocationHistory_Start' AND [object_id] = OBJECT_ID(N'dbo.EquipmentLocationHistory'))
    DROP INDEX [UQ_EquipmentLocationHistory_Start] ON [dbo].[EquipmentLocationHistory];
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_DASLocationHistory_Start' AND [object_id] = OBJECT_ID(N'dbo.DASLocationHistory'))
    DROP INDEX [UQ_DASLocationHistory_Start] ON [dbo].[DASLocationHistory];
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_ChannelPortHistory_Start' AND [object_id] = OBJECT_ID(N'dbo.ChannelPortHistory'))
    DROP INDEX [UQ_ChannelPortHistory_Start] ON [dbo].[ChannelPortHistory];
GO

ALTER TABLE [dbo].[ProcessingStep] ALTER COLUMN [ExecutedDateTime] DATETIME2(7) NULL;
GO

IF EXISTS (
    SELECT 1 FROM sys.computed_columns
    WHERE [object_id] = OBJECT_ID(N'dbo.ProcessingStep') AND [name] = N'MethodParametersHash'
      AND [definition] LIKE N'%UTF8%'
)
BEGIN
    IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_ProcessingStep_Reconstruction' AND [object_id] = OBJECT_ID(N'dbo.ProcessingStep'))
        DROP INDEX [UQ_ProcessingStep_Reconstruction] ON [dbo].[ProcessingStep];
    ALTER TABLE [dbo].[ProcessingStep] DROP COLUMN [MethodParametersHash];
END
GO

IF COL_LENGTH(N'dbo.ProcessingStep', N'MethodParametersHash') IS NULL
    ALTER TABLE [dbo].[ProcessingStep] ADD [MethodParametersHash] AS (CAST(HASHBYTES('SHA2_256', [MethodParameters]) AS VARBINARY(32))) PERSISTED;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_ProcessingStep_Reconstruction' AND [object_id] = OBJECT_ID(N'dbo.ProcessingStep'))
    CREATE UNIQUE INDEX [UQ_ProcessingStep_Reconstruction] ON [dbo].[ProcessingStep] ([OrgId], [MethodName], [MethodParametersHash]) WHERE [OperationKind_ID] = 8;
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UQ_ValueImage_LabImage' AND object_id = OBJECT_ID(N'dbo.ValueImage'))
    DROP INDEX [UQ_ValueImage_LabImage] ON [dbo].[ValueImage];
GO

IF OBJECT_ID(N'dbo.FK_ValueImage_LabAnalysis', N'F') IS NOT NULL
    ALTER TABLE [dbo].[ValueImage] DROP CONSTRAINT [FK_ValueImage_LabAnalysis];
GO

IF OBJECT_ID(N'dbo.FK_ValueImage_ObservationSource', N'F') IS NOT NULL
    ALTER TABLE [dbo].[ValueImage] DROP CONSTRAINT [FK_ValueImage_ObservationSource];
GO

IF OBJECT_ID(N'dbo.CK_ValueImage_Sha256Length', N'C') IS NOT NULL
    ALTER TABLE [dbo].[ValueImage] DROP CONSTRAINT [CK_ValueImage_Sha256Length];
GO

IF OBJECT_ID(N'dbo.CK_ValueImage_LabIdentity', N'C') IS NOT NULL
    ALTER TABLE [dbo].[ValueImage] DROP CONSTRAINT [CK_ValueImage_LabIdentity];
GO

IF COL_LENGTH(N'dbo.ValueImage', N'LabAnalysisKey') IS NOT NULL
    ALTER TABLE [dbo].[ValueImage] DROP COLUMN [LabAnalysisKey];
GO

IF COL_LENGTH(N'dbo.ValueImage', N'ImageSha256') IS NOT NULL
    ALTER TABLE [dbo].[ValueImage] DROP COLUMN [ImageSha256], [LabAnalysis_ID], [AnalysisSeries_ID], [Sample_ID];
GO

IF OBJECT_ID(N'dbo.UQ_LabAnalysis_SeriesSample', N'UQ') IS NOT NULL
    ALTER TABLE [dbo].[LabAnalysis] DROP CONSTRAINT [UQ_LabAnalysis_SeriesSample];
GO

IF OBJECT_ID(N'dbo.UQ_Observation_LabAnalysisKey', N'UQ') IS NOT NULL
    ALTER TABLE [dbo].[Observation] DROP CONSTRAINT [UQ_Observation_LabAnalysisKey];
GO

IF COL_LENGTH(N'dbo.Observation', N'LabAnalysisKey') IS NOT NULL
    ALTER TABLE [dbo].[Observation] DROP COLUMN [LabAnalysisKey];
GO

IF OBJECT_ID(N'dbo.CK_UserAccount_TokenVersion', N'C') IS NOT NULL
    ALTER TABLE [dbo].[UserAccount] DROP CONSTRAINT [CK_UserAccount_TokenVersion];
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.UserAccount') AND c.name = 'TokenVersion';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[UserAccount] DROP CONSTRAINT [' + @df + ']');
GO

IF COL_LENGTH(N'dbo.UserAccount', N'TokenVersion') IS NOT NULL
    ALTER TABLE [dbo].[UserAccount] DROP COLUMN [TokenVersion];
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
