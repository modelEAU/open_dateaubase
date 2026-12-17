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

-- Restore v2.8.0 unique constraints and indexes (without leading [OrgId]).
IF EXISTS (SELECT 1 FROM sys.key_constraints WHERE [name] = N'UQ_AnalysisSeries_Identity' AND [parent_object_id] = OBJECT_ID(N'dbo.AnalysisSeries'))
    ALTER TABLE [dbo].[AnalysisSeries] DROP CONSTRAINT [UQ_AnalysisSeries_Identity];
ALTER TABLE [dbo].[AnalysisSeries] ADD CONSTRAINT [UQ_AnalysisSeries_Identity] UNIQUE ([Parameter_ID], [SamplingPoint_ID], [ValueKind_ID], [Laboratory_ID]);

IF EXISTS (SELECT 1 FROM sys.key_constraints WHERE [name] = N'UQ_Sample_Identity' AND [parent_object_id] = OBJECT_ID(N'dbo.Sample'))
    ALTER TABLE [dbo].[Sample] DROP CONSTRAINT [UQ_Sample_Identity];
ALTER TABLE [dbo].[Sample] ADD CONSTRAINT [UQ_Sample_Identity] UNIQUE ([SamplingPoint_ID], [SampleDateTimeStart], [SampleKind_ID], [Replicate], [ParentSample_ID], [Identifier]);

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Sample_MasterStandardLot' AND [object_id] = OBJECT_ID(N'dbo.Sample'))
    DROP INDEX [UQ_Sample_MasterStandardLot] ON [dbo].[Sample];
CREATE UNIQUE INDEX [UQ_Sample_MasterStandardLot] ON [dbo].[Sample] ([Identifier], [SampleKind_ID]) WHERE [SampleKind_ID] = 3 AND [Identifier] IS NOT NULL;

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_ProcessingStep_Reconstruction' AND [object_id] = OBJECT_ID(N'dbo.ProcessingStep'))
    DROP INDEX [UQ_ProcessingStep_Reconstruction] ON [dbo].[ProcessingStep];
CREATE UNIQUE INDEX [UQ_ProcessingStep_Reconstruction] ON [dbo].[ProcessingStep] ([MethodName], [MethodParametersHash]) WHERE [OperationKind_ID] = 8;

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Event_Identity' AND [object_id] = OBJECT_ID(N'dbo.Event'))
    DROP INDEX [UQ_Event_Identity] ON [dbo].[Event];
CREATE UNIQUE INDEX [UQ_Event_Identity] ON [dbo].[Event] ([EventKind_ID], [Channel_ID], [Equipment_ID], [SignalInterface_ID], [DataAcquisitionSystem_ID], [SamplingPoint_ID], [ProcessUnit_ID], [Site_ID], [Campaign_ID], [EventDateTimeStart]);

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Channel_SignalStream' AND [object_id] = OBJECT_ID(N'dbo.Channel'))
    DROP INDEX [UQ_Channel_SignalStream] ON [dbo].[Channel];
CREATE UNIQUE INDEX [UQ_Channel_SignalStream] ON [dbo].[Channel] ([SignalInterface_ID], [TagName], [Parameter_ID], [DataProvenanceKind_ID]) WHERE [ProducedByStep_ID] IS NULL;
GO

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO
