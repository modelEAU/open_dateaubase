-- Migration: v2.8.0 -> v2.9.0
-- Platform: mssql
-- Rollback: v2.8.0_to_v2.9.0_mssql_rollback.sql
--
-- Channel and AnalysisSeries unit integrity: adds computed persisted column
-- UnitParameter_ID and composite foreign keys (UnitParameter_ID, Unit_ID) ->
-- ParameterHasUnit on Channel (exempting ValueKind_ID = 4 Image and
-- ChannelKind_ID IN (2, 3) Status/Alarm) and AnalysisSeries (exempting
-- ValueKind_ID = 4 Image). Refuses to run if any non-exempt row holds a
-- (Parameter_ID, Unit_ID) pair missing from ParameterHasUnit.

IF EXISTS (SELECT 1 FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.9.0')
BEGIN
    PRINT 'Already at v2.9.0; nothing to do.';
    SET NOEXEC ON;
END
GO

SET XACT_ABORT ON;
BEGIN TRANSACTION;
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF);
GO

IF EXISTS (
    SELECT 1
    FROM [dbo].[Channel] c
    WHERE c.[ValueKind_ID] <> 4
      AND c.[ChannelKind_ID] NOT IN (2, 3)
      AND c.[Parameter_ID] IS NOT NULL
      AND c.[Unit_ID] IS NOT NULL
      AND NOT EXISTS (
          SELECT 1 FROM [dbo].[ParameterHasUnit] phu
          WHERE phu.[Parameter_ID] = c.[Parameter_ID]
            AND phu.[Unit_ID] = c.[Unit_ID]
      )
)
BEGIN
    ROLLBACK TRANSACTION;
    RAISERROR('Channel rows exist whose (Parameter_ID, Unit_ID) pair is not in ParameterHasUnit; v2.9.0 enforces FK_Channel_ParameterHasUnit for non-image measurement channels. Run scripts/maintenance/audit_channel_units.py to inspect and remediate invalid pairs, then migrate again. Nothing was changed.', 16, 1);
    SET NOEXEC ON;
END
GO

IF EXISTS (
    SELECT 1
    FROM [dbo].[AnalysisSeries] a
    WHERE a.[ValueKind_ID] <> 4
      AND NOT EXISTS (
          SELECT 1 FROM [dbo].[ParameterHasUnit] phu
          WHERE phu.[Parameter_ID] = a.[Parameter_ID]
            AND phu.[Unit_ID] = a.[Unit_ID]
      )
)
BEGIN
    ROLLBACK TRANSACTION;
    RAISERROR('AnalysisSeries rows exist whose (Parameter_ID, Unit_ID) pair is not in ParameterHasUnit; v2.9.0 enforces FK_AnalysisSeries_ParameterHasUnit for non-image lab series. Run scripts/maintenance/audit_channel_units.py to inspect and remediate invalid pairs, then migrate again. Nothing was changed.', 16, 1);
    SET NOEXEC ON;
END
GO

ALTER TABLE [dbo].[AnalysisSeries] ADD [UnitParameter_ID] AS (CAST(CASE WHEN [ValueKind_ID] = 4 THEN NULL ELSE [Parameter_ID] END AS INT)) PERSISTED;

ALTER TABLE [dbo].[Channel] ADD [UnitParameter_ID] AS (CAST(CASE WHEN [ValueKind_ID] = 4 OR [ChannelKind_ID] IN (2, 3) THEN NULL ELSE [Parameter_ID] END AS INT)) PERSISTED;

GO

ALTER TABLE [dbo].[AnalysisSeries] ADD CONSTRAINT [FK_AnalysisSeries_ParameterHasUnit] FOREIGN KEY ([UnitParameter_ID], [Unit_ID]) REFERENCES [dbo].[ParameterHasUnit] ([Parameter_ID], [Unit_ID]);

ALTER TABLE [dbo].[Channel] ADD CONSTRAINT [FK_Channel_ParameterHasUnit] FOREIGN KEY ([UnitParameter_ID], [Unit_ID]) REFERENCES [dbo].[ParameterHasUnit] ([Parameter_ID], [Unit_ID]);

-- ── DAT-09: Relational constraints (QualityCode FKs, interval CHECKs, TPT/ValueKind disjointness) ─

-- 1. Supertype unique keys for composite subtype FKs
IF OBJECT_ID('dbo.UQ_Stream_Stream_Kind', 'UQ') IS NULL
    ALTER TABLE [dbo].[Stream] ADD CONSTRAINT [UQ_Stream_Stream_Kind] UNIQUE ([Stream_ID], [StreamKind_ID]);

IF OBJECT_ID('dbo.UQ_Observation_Obs_Kind', 'UQ') IS NULL
    ALTER TABLE [dbo].[Observation] ADD CONSTRAINT [UQ_Observation_Obs_Kind] UNIQUE ([Observation_ID], [ValueKind_ID]);

-- 2. Persisted computed discriminator columns on subtypes
IF COL_LENGTH('dbo.Channel', 'StreamKind_ID') IS NULL
    ALTER TABLE [dbo].[Channel] ADD [StreamKind_ID] AS (CAST(1 AS INT)) PERSISTED NOT NULL;

IF COL_LENGTH('dbo.AnalysisSeries', 'StreamKind_ID') IS NULL
    ALTER TABLE [dbo].[AnalysisSeries] ADD [StreamKind_ID] AS (CAST(2 AS INT)) PERSISTED NOT NULL;

IF COL_LENGTH('dbo.Value', 'ValueKind_ID') IS NULL
    ALTER TABLE [dbo].[Value] ADD [ValueKind_ID] AS (CAST(1 AS INT)) PERSISTED NOT NULL;

IF COL_LENGTH('dbo.ValueVector', 'ValueKind_ID') IS NULL
    ALTER TABLE [dbo].[ValueVector] ADD [ValueKind_ID] AS (CAST(2 AS INT)) PERSISTED NOT NULL;

IF COL_LENGTH('dbo.ValueMatrix', 'ValueKind_ID') IS NULL
    ALTER TABLE [dbo].[ValueMatrix] ADD [ValueKind_ID] AS (CAST(3 AS INT)) PERSISTED NOT NULL;

IF COL_LENGTH('dbo.ValueImage', 'ValueKind_ID') IS NULL
    ALTER TABLE [dbo].[ValueImage] ADD [ValueKind_ID] AS (CAST(4 AS INT)) PERSISTED NOT NULL;

GO

-- 3. QualityCode foreign keys on Value* payload tables
IF OBJECT_ID('dbo.FK_Value_QualityCode', 'F') IS NULL
    ALTER TABLE [dbo].[Value] ADD CONSTRAINT [FK_Value_QualityCode] FOREIGN KEY ([QualityCode]) REFERENCES [dbo].[QualityCode] ([QualityCode_ID]);

IF OBJECT_ID('dbo.FK_ValueVector_QualityCode', 'F') IS NULL
    ALTER TABLE [dbo].[ValueVector] ADD CONSTRAINT [FK_ValueVector_QualityCode] FOREIGN KEY ([QualityCode]) REFERENCES [dbo].[QualityCode] ([QualityCode_ID]);

IF OBJECT_ID('dbo.FK_ValueMatrix_QualityCode', 'F') IS NULL
    ALTER TABLE [dbo].[ValueMatrix] ADD CONSTRAINT [FK_ValueMatrix_QualityCode] FOREIGN KEY ([QualityCode]) REFERENCES [dbo].[QualityCode] ([QualityCode_ID]);

IF OBJECT_ID('dbo.FK_ValueImage_QualityCode', 'F') IS NULL
    ALTER TABLE [dbo].[ValueImage] ADD CONSTRAINT [FK_ValueImage_QualityCode] FOREIGN KEY ([QualityCode]) REFERENCES [dbo].[QualityCode] ([QualityCode_ID]);

-- 4. Composite TPT / ValueKind disjointness foreign keys
IF OBJECT_ID('dbo.FK_Channel_StreamKind', 'F') IS NULL
    ALTER TABLE [dbo].[Channel] ADD CONSTRAINT [FK_Channel_StreamKind] FOREIGN KEY ([Stream_ID], [StreamKind_ID]) REFERENCES [dbo].[Stream] ([Stream_ID], [StreamKind_ID]);

IF OBJECT_ID('dbo.FK_AnalysisSeries_StreamKind', 'F') IS NULL
    ALTER TABLE [dbo].[AnalysisSeries] ADD CONSTRAINT [FK_AnalysisSeries_StreamKind] FOREIGN KEY ([Stream_ID], [StreamKind_ID]) REFERENCES [dbo].[Stream] ([Stream_ID], [StreamKind_ID]);

IF OBJECT_ID('dbo.FK_Value_ObservationKind', 'F') IS NULL
    ALTER TABLE [dbo].[Value] ADD CONSTRAINT [FK_Value_ObservationKind] FOREIGN KEY ([Observation_ID], [ValueKind_ID]) REFERENCES [dbo].[Observation] ([Observation_ID], [ValueKind_ID]);

IF OBJECT_ID('dbo.FK_ValueVector_ObservationKind', 'F') IS NULL
    ALTER TABLE [dbo].[ValueVector] ADD CONSTRAINT [FK_ValueVector_ObservationKind] FOREIGN KEY ([Observation_ID], [ValueKind_ID]) REFERENCES [dbo].[Observation] ([Observation_ID], [ValueKind_ID]);

IF OBJECT_ID('dbo.FK_ValueMatrix_ObservationKind', 'F') IS NULL
    ALTER TABLE [dbo].[ValueMatrix] ADD CONSTRAINT [FK_ValueMatrix_ObservationKind] FOREIGN KEY ([Observation_ID], [ValueKind_ID]) REFERENCES [dbo].[Observation] ([Observation_ID], [ValueKind_ID]);

IF OBJECT_ID('dbo.FK_ValueImage_ObservationKind', 'F') IS NULL
    ALTER TABLE [dbo].[ValueImage] ADD CONSTRAINT [FK_ValueImage_ObservationKind] FOREIGN KEY ([Observation_ID], [ValueKind_ID]) REFERENCES [dbo].[Observation] ([Observation_ID], [ValueKind_ID]);

-- 5. Temporal interval & instantaneous-event CHECK constraints
IF OBJECT_ID('dbo.CK_EquipmentLocationHistory_ValidRange', 'C') IS NULL
    ALTER TABLE [dbo].[EquipmentLocationHistory] ADD CONSTRAINT [CK_EquipmentLocationHistory_ValidRange] CHECK ([ValidTo] IS NULL OR [ValidTo] > [ValidFrom]);

IF OBJECT_ID('dbo.CK_EquipmentWiringHistory_ValidRange', 'C') IS NULL
    ALTER TABLE [dbo].[EquipmentWiringHistory] ADD CONSTRAINT [CK_EquipmentWiringHistory_ValidRange] CHECK ([ValidTo] IS NULL OR [ValidTo] > [ValidFrom]);

IF OBJECT_ID('dbo.CK_ChannelPortHistory_ValidRange', 'C') IS NULL
    ALTER TABLE [dbo].[ChannelPortHistory] ADD CONSTRAINT [CK_ChannelPortHistory_ValidRange] CHECK ([ValidTo] IS NULL OR [ValidTo] > [ValidFrom]);

IF OBJECT_ID('dbo.CK_DASLocationHistory_ValidRange', 'C') IS NULL
    ALTER TABLE [dbo].[DASLocationHistory] ADD CONSTRAINT [CK_DASLocationHistory_ValidRange] CHECK ([ValidTo] IS NULL OR [ValidTo] > [ValidFrom]);

IF OBJECT_ID('dbo.CK_ControlLoopApplication_TimeRange', 'C') IS NULL
    ALTER TABLE [dbo].[ControlLoopApplication] ADD CONSTRAINT [CK_ControlLoopApplication_TimeRange] CHECK ([EndTime] IS NULL OR [EndTime] > [StartTime]);

IF OBJECT_ID('dbo.CK_Event_TimeRange', 'C') IS NULL
    ALTER TABLE [dbo].[Event] ADD CONSTRAINT [CK_Event_TimeRange] CHECK ([EventDateTimeEnd] IS NULL OR [EventDateTimeEnd] >= [EventDateTimeStart]);

IF OBJECT_ID('dbo.CK_Event_InstantaneousNoEnd', 'C') IS NULL
    ALTER TABLE [dbo].[Event] ADD CONSTRAINT [CK_Event_InstantaneousNoEnd] CHECK ([IsInstantaneous] = 0 OR [EventDateTimeEnd] IS NULL);

IF OBJECT_ID('dbo.CK_Annotation_TimeRange', 'C') IS NULL
    ALTER TABLE [dbo].[Annotation] ADD CONSTRAINT [CK_Annotation_TimeRange] CHECK ([EndTime] IS NULL OR [EndTime] >= [StartTime]);

IF OBJECT_ID('dbo.CK_Sample_TimeRange', 'C') IS NULL
    ALTER TABLE [dbo].[Sample] ADD CONSTRAINT [CK_Sample_TimeRange] CHECK ([SampleDateTimeEnd] IS NULL OR [SampleDateTimeEnd] >= [SampleDateTimeStart]);

IF OBJECT_ID('dbo.CK_ProcessingLineage_TimeRange', 'C') IS NULL
    ALTER TABLE [dbo].[ProcessingLineage] ADD CONSTRAINT [CK_ProcessingLineage_TimeRange] CHECK ([StartTime] IS NULL OR [EndTime] IS NULL OR [EndTime] >= [StartTime]);

IF OBJECT_ID('dbo.CK_SamplingPoint_ValidRange', 'C') IS NULL
    ALTER TABLE [dbo].[SamplingPoint] ADD CONSTRAINT [CK_SamplingPoint_ValidRange] CHECK ([ValidFrom] IS NULL OR [ValidTo] IS NULL OR [ValidTo] >= [ValidFrom]);

IF OBJECT_ID('dbo.CK_Campaign_DateRange', 'C') IS NULL
    ALTER TABLE [dbo].[Campaign] ADD CONSTRAINT [CK_Campaign_DateRange] CHECK ([CampaignStartDateTime] IS NULL OR [CampaignEndDateTime] IS NULL OR [CampaignEndDateTime] >= [CampaignStartDateTime]);

INSERT INTO [dbo].[SchemaVersion] ([Version], [Description]) VALUES (N'2.9.0', N'Channel and AnalysisSeries unit integrity: composite foreign keys (UnitParameter_ID, Unit_ID) -> ParameterHasUnit enforce permitted parameter-unit pairs for non-image measurement streams while exempting Image streams (ValueKind_ID = 4) and Status/Alarm channels (ChannelKind_ID IN (2, 3)).');
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON);
GO

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO
