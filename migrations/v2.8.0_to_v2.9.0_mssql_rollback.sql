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

-- 1. Drop CHECK constraints
IF OBJECT_ID('dbo.CK_Campaign_DateRange', 'C') IS NOT NULL
    ALTER TABLE [dbo].[Campaign] DROP CONSTRAINT [CK_Campaign_DateRange];

IF OBJECT_ID('dbo.CK_SamplingPoint_ValidRange', 'C') IS NOT NULL
    ALTER TABLE [dbo].[SamplingPoint] DROP CONSTRAINT [CK_SamplingPoint_ValidRange];

IF OBJECT_ID('dbo.CK_ProcessingLineage_TimeRange', 'C') IS NOT NULL
    ALTER TABLE [dbo].[ProcessingLineage] DROP CONSTRAINT [CK_ProcessingLineage_TimeRange];

IF OBJECT_ID('dbo.CK_Sample_TimeRange', 'C') IS NOT NULL
    ALTER TABLE [dbo].[Sample] DROP CONSTRAINT [CK_Sample_TimeRange];

IF OBJECT_ID('dbo.CK_Annotation_TimeRange', 'C') IS NOT NULL
    ALTER TABLE [dbo].[Annotation] DROP CONSTRAINT [CK_Annotation_TimeRange];

IF OBJECT_ID('dbo.CK_Event_InstantaneousNoEnd', 'C') IS NOT NULL
    ALTER TABLE [dbo].[Event] DROP CONSTRAINT [CK_Event_InstantaneousNoEnd];

IF OBJECT_ID('dbo.CK_Event_TimeRange', 'C') IS NOT NULL
    ALTER TABLE [dbo].[Event] DROP CONSTRAINT [CK_Event_TimeRange];

IF OBJECT_ID('dbo.CK_ControlLoopApplication_TimeRange', 'C') IS NOT NULL
    ALTER TABLE [dbo].[ControlLoopApplication] DROP CONSTRAINT [CK_ControlLoopApplication_TimeRange];

IF OBJECT_ID('dbo.CK_DASLocationHistory_ValidRange', 'C') IS NOT NULL
    ALTER TABLE [dbo].[DASLocationHistory] DROP CONSTRAINT [CK_DASLocationHistory_ValidRange];

IF OBJECT_ID('dbo.CK_ChannelPortHistory_ValidRange', 'C') IS NOT NULL
    ALTER TABLE [dbo].[ChannelPortHistory] DROP CONSTRAINT [CK_ChannelPortHistory_ValidRange];

IF OBJECT_ID('dbo.CK_EquipmentWiringHistory_ValidRange', 'C') IS NOT NULL
    ALTER TABLE [dbo].[EquipmentWiringHistory] DROP CONSTRAINT [CK_EquipmentWiringHistory_ValidRange];

IF OBJECT_ID('dbo.CK_EquipmentLocationHistory_ValidRange', 'C') IS NOT NULL
    ALTER TABLE [dbo].[EquipmentLocationHistory] DROP CONSTRAINT [CK_EquipmentLocationHistory_ValidRange];

-- 2. Drop QualityCode and composite TPT / ValueKind FKs
IF OBJECT_ID('dbo.FK_ValueImage_ObservationKind', 'F') IS NOT NULL
    ALTER TABLE [dbo].[ValueImage] DROP CONSTRAINT [FK_ValueImage_ObservationKind];

IF OBJECT_ID('dbo.FK_ValueMatrix_ObservationKind', 'F') IS NOT NULL
    ALTER TABLE [dbo].[ValueMatrix] DROP CONSTRAINT [FK_ValueMatrix_ObservationKind];

IF OBJECT_ID('dbo.FK_ValueVector_ObservationKind', 'F') IS NOT NULL
    ALTER TABLE [dbo].[ValueVector] DROP CONSTRAINT [FK_ValueVector_ObservationKind];

IF OBJECT_ID('dbo.FK_Value_ObservationKind', 'F') IS NOT NULL
    ALTER TABLE [dbo].[Value] DROP CONSTRAINT [FK_Value_ObservationKind];

IF OBJECT_ID('dbo.FK_AnalysisSeries_StreamKind', 'F') IS NOT NULL
    ALTER TABLE [dbo].[AnalysisSeries] DROP CONSTRAINT [FK_AnalysisSeries_StreamKind];

IF OBJECT_ID('dbo.FK_Channel_StreamKind', 'F') IS NOT NULL
    ALTER TABLE [dbo].[Channel] DROP CONSTRAINT [FK_Channel_StreamKind];

IF OBJECT_ID('dbo.FK_ValueImage_QualityCode', 'F') IS NOT NULL
    ALTER TABLE [dbo].[ValueImage] DROP CONSTRAINT [FK_ValueImage_QualityCode];

IF OBJECT_ID('dbo.FK_ValueMatrix_QualityCode', 'F') IS NOT NULL
    ALTER TABLE [dbo].[ValueMatrix] DROP CONSTRAINT [FK_ValueMatrix_QualityCode];

IF OBJECT_ID('dbo.FK_ValueVector_QualityCode', 'F') IS NOT NULL
    ALTER TABLE [dbo].[ValueVector] DROP CONSTRAINT [FK_ValueVector_QualityCode];

IF OBJECT_ID('dbo.FK_Value_QualityCode', 'F') IS NOT NULL
    ALTER TABLE [dbo].[Value] DROP CONSTRAINT [FK_Value_QualityCode];

-- 3. Drop supertype unique constraints (after referencing FKs)
IF OBJECT_ID('dbo.UQ_Observation_Obs_Kind', 'UQ') IS NOT NULL
    ALTER TABLE [dbo].[Observation] DROP CONSTRAINT [UQ_Observation_Obs_Kind];

IF OBJECT_ID('dbo.UQ_Stream_Stream_Kind', 'UQ') IS NOT NULL
    ALTER TABLE [dbo].[Stream] DROP CONSTRAINT [UQ_Stream_Stream_Kind];

-- 4. Drop persisted computed discriminator columns
IF COL_LENGTH('dbo.ValueImage', 'ValueKind_ID') IS NOT NULL
    ALTER TABLE [dbo].[ValueImage] DROP COLUMN [ValueKind_ID];

IF COL_LENGTH('dbo.ValueMatrix', 'ValueKind_ID') IS NOT NULL
    ALTER TABLE [dbo].[ValueMatrix] DROP COLUMN [ValueKind_ID];

IF COL_LENGTH('dbo.ValueVector', 'ValueKind_ID') IS NOT NULL
    ALTER TABLE [dbo].[ValueVector] DROP COLUMN [ValueKind_ID];

IF COL_LENGTH('dbo.Value', 'ValueKind_ID') IS NOT NULL
    ALTER TABLE [dbo].[Value] DROP COLUMN [ValueKind_ID];

IF COL_LENGTH('dbo.AnalysisSeries', 'StreamKind_ID') IS NOT NULL
    ALTER TABLE [dbo].[AnalysisSeries] DROP COLUMN [StreamKind_ID];

IF COL_LENGTH('dbo.Channel', 'StreamKind_ID') IS NOT NULL
    ALTER TABLE [dbo].[Channel] DROP COLUMN [StreamKind_ID];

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

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO
