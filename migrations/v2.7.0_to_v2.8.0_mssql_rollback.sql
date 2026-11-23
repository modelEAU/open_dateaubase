-- Rollback: v2.8.0 -> v2.7.0
-- Platform: mssql
-- Forward: v2.7.0_to_v2.8.0_mssql.sql
--
-- Refuses to run while any sample or analysis series has no sampling point
-- (standards and in situ measurements): v2.7.0 requires one, and nothing is
-- deleted to make room; the same goes for steps and channels that use the
-- AdjustmentReversal operation kind or name a source they reconstruct. Dropped with the v2.8.0 objects: calibration readings,
-- curves and coefficients, lab analysis equipment links and sample identifiers.
-- Every other row stays.
--
-- One transaction. Row-level security is switched off for the check, which
-- would otherwise only see the current organization's rows, and back on at the end.

IF NOT EXISTS (SELECT 1 FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.8.0')
BEGIN
    PRINT 'Not at v2.8.0; nothing to roll back.';
    SET NOEXEC ON;
END
GO

SET XACT_ABORT ON;
BEGIN TRANSACTION;
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF);
GO

IF EXISTS (SELECT 1 FROM [dbo].[Sample] WHERE [SamplingPoint_ID] IS NULL)
   OR EXISTS (SELECT 1 FROM [dbo].[AnalysisSeries] WHERE [SamplingPoint_ID] IS NULL)
BEGIN
    ROLLBACK TRANSACTION;
    RAISERROR('Samples or analysis series without a sampling point exist (standards, in situ measurements); v2.7.0 requires one. Delete or reassign them, then roll back again. Nothing was changed.', 16, 1);
    SET NOEXEC ON;
END
GO

IF EXISTS (SELECT 1 FROM [dbo].[ProcessingStep] WHERE [OperationKind_ID] = 8)
   OR EXISTS (SELECT 1 FROM [dbo].[ChannelTrait] WHERE [OperationKind_ID] = 8)
   OR EXISTS (SELECT 1 FROM [dbo].[Channel] WHERE [ReconstructedFrom_ID] IS NOT NULL)
BEGIN
    ROLLBACK TRANSACTION;
    RAISERROR('Reconstructed series exist (channels with a ReconstructedFrom link, or steps and channels using the AdjustmentReversal operation kind); v2.7.0 has neither. Delete the derived series, then roll back again. Nothing was changed.', 16, 1);
    SET NOEXEC ON;
END
GO

EXEC(N'ALTER SECURITY POLICY rls.OrgPolicy
    DROP FILTER PREDICATE ON dbo.[CalibrationCurve],
    DROP BLOCK PREDICATE ON dbo.[CalibrationCurve] AFTER INSERT,
    DROP BLOCK PREDICATE ON dbo.[CalibrationCurve] AFTER UPDATE,
    DROP FILTER PREDICATE ON dbo.[CalibrationCurveCoefficient],
    DROP BLOCK PREDICATE ON dbo.[CalibrationCurveCoefficient] AFTER INSERT,
    DROP BLOCK PREDICATE ON dbo.[CalibrationCurveCoefficient] AFTER UPDATE,
    DROP FILTER PREDICATE ON dbo.[CalibrationReading],
    DROP BLOCK PREDICATE ON dbo.[CalibrationReading] AFTER INSERT,
    DROP BLOCK PREDICATE ON dbo.[CalibrationReading] AFTER UPDATE');
GO

DELETE FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.8.0';
DELETE FROM [dbo].[OperationKind] WHERE [OperationKind_ID] = 8;
DELETE FROM [dbo].[Procedures] WHERE [Procedure_ID] = 4;
DELETE FROM [dbo].[SampleCollectionKind] WHERE [SampleCollectionKind_ID] = 6;

DROP INDEX [UQ_Channel_ReconstructedFrom] ON [dbo].[Channel];
ALTER TABLE [dbo].[Channel] DROP CONSTRAINT [FK_Channel_ReconstructedFrom_ID];
ALTER TABLE [dbo].[Channel] DROP COLUMN [ReconstructedFrom_ID];

DROP TABLE [dbo].[CalibrationReading];
DROP TABLE [dbo].[CalibrationCurveCoefficient];
DROP TABLE [dbo].[CalibrationCurve];

ALTER TABLE [dbo].[LabAnalysis] DROP CONSTRAINT [FK_LabAnalysis_Equipment_ID];
ALTER TABLE [dbo].[LabAnalysis] DROP COLUMN [Equipment_ID];

ALTER TABLE [dbo].[Sample] DROP CONSTRAINT [CK_Sample_SamplingPoint];
ALTER TABLE [dbo].[Sample] DROP CONSTRAINT [UQ_Sample_Identity];
ALTER TABLE [dbo].[Sample] DROP COLUMN [Identifier];
ALTER TABLE [dbo].[Sample] ALTER COLUMN [SamplingPoint_ID] INT NOT NULL;
ALTER TABLE [dbo].[AnalysisSeries] DROP CONSTRAINT [UQ_AnalysisSeries_Identity];
ALTER TABLE [dbo].[AnalysisSeries] ALTER COLUMN [SamplingPoint_ID] INT NOT NULL;
ALTER TABLE [dbo].[AnalysisSeries] ADD CONSTRAINT [UQ_AnalysisSeries_Identity] UNIQUE ([Parameter_ID], [SamplingPoint_ID], [ValueKind_ID], [Laboratory_ID]);
ALTER TABLE [dbo].[Sample] ADD CONSTRAINT [UQ_Sample_Identity] UNIQUE ([SamplingPoint_ID], [SampleDateTimeStart], [SampleKind_ID], [Replicate], [ParentSample_ID]);
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON);
GO

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO
