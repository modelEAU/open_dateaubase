-- Rollback: v2.8.0 -> v2.7.0
-- Platform: mssql
-- Forward: v2.7.0_to_v2.8.0_mssql.sql
--
-- Refuses to run while any sample or analysis series has no sampling point
-- (standards and in situ measurements): v2.7.0 requires one, and nothing is
-- deleted to make room; the same goes for steps and channels that use the
-- AdjustmentReversal operation kind, samples collected In situ, analyses run
-- under the Manufacturer certificate procedure, other procedures filed under
-- the Reference value certification kind, experiments linked to an event, and
-- samples that differ only by their identifier. Dropped with the v2.8.0
-- objects: calibration readings, curves and coefficients, lab analysis
-- equipment links, sample identifiers and the recipe hash of processing steps.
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
BEGIN
    ROLLBACK TRANSACTION;
    RAISERROR('Reconstructed series exist (steps or channel traits using the AdjustmentReversal operation kind); v2.7.0 has none. Delete the derived series, then roll back again. Nothing was changed.', 16, 1);
    SET NOEXEC ON;
END
GO

IF EXISTS (SELECT 1 FROM [dbo].[Sample] WHERE [SampleCollectionKind_ID] = 6)
BEGIN
    ROLLBACK TRANSACTION;
    RAISERROR('Samples collected In situ exist (collection kind 6); v2.7.0 has no such kind. Delete them, then roll back again. Nothing was changed.', 16, 1);
    SET NOEXEC ON;
END
GO

IF EXISTS (SELECT 1 FROM [dbo].[LabAnalysis] WHERE [Procedure_ID] = 4)
   OR EXISTS (SELECT 1 FROM [dbo].[Procedures] WHERE [ProcedureKind_ID] = 6 AND [Procedure_ID] <> 4)
BEGIN
    ROLLBACK TRANSACTION;
    RAISERROR('Analyses use the Manufacturer certificate procedure (procedure 4), or other procedures are filed under the Reference value certification kind (6); v2.7.0 has neither. Delete or refile them, then roll back again. Nothing was changed.', 16, 1);
    SET NOEXEC ON;
END
GO

IF EXISTS (SELECT 1 FROM [dbo].[LabExperiment] WHERE [Event_ID] IS NOT NULL)
BEGIN
    ROLLBACK TRANSACTION;
    RAISERROR('Lab experiments linked to an event exist (reference measurements of calibration events); v2.7.0 cannot keep the link. Delete those experiments, then roll back again. Nothing was changed.', 16, 1);
    SET NOEXEC ON;
END
GO

IF EXISTS (
    SELECT 1 FROM [dbo].[Sample]
    GROUP BY [SamplingPoint_ID], [SampleDateTimeStart], [SampleKind_ID], [Replicate], [ParentSample_ID]
    HAVING COUNT(*) > 1
)
BEGIN
    ROLLBACK TRANSACTION;
    RAISERROR('Samples that differ only by their Identifier exist; v2.7.0 has no identifier and would see them as duplicates. Delete or merge them, then roll back again. Nothing was changed.', 16, 1);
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
UPDATE [dbo].[EventKind] SET [Description] = N'Formal check confirming that sensor outputs meet defined acceptance criteria' WHERE [EventKind_ID] = 7;
UPDATE [dbo].[EventKind] SET [Description] = N'Comparison of sensor reading against a reference under controlled conditions (in-situ or bench)' WHERE [EventKind_ID] = 8;
DELETE FROM [dbo].[OperationKind] WHERE [OperationKind_ID] = 8;
DELETE FROM [dbo].[Procedures] WHERE [Procedure_ID] = 4;
DELETE FROM [dbo].[ProcedureKind] WHERE [ProcedureKind_ID] = 6;
DELETE FROM [dbo].[SampleCollectionKind] WHERE [SampleCollectionKind_ID] = 6;

DROP INDEX [UQ_Event_Identity] ON [dbo].[Event];

DROP INDEX [UQ_ProcessingStep_Reconstruction] ON [dbo].[ProcessingStep];
ALTER TABLE [dbo].[ProcessingStep] DROP CONSTRAINT [CK_ProcessingStep_ReconstructionRecipe];
ALTER TABLE [dbo].[ProcessingStep] DROP COLUMN [MethodParametersHash];

DROP INDEX [UQ_LabExperiment_Event] ON [dbo].[LabExperiment];
ALTER TABLE [dbo].[LabExperiment] DROP CONSTRAINT [FK_LabExperiment_Event_ID];
ALTER TABLE [dbo].[LabExperiment] DROP COLUMN [Event_ID];

DROP TABLE [dbo].[CalibrationReading];
DROP TABLE [dbo].[CalibrationCurveCoefficient];
DROP TABLE [dbo].[CalibrationCurve];

ALTER TABLE [dbo].[LabAnalysis] DROP CONSTRAINT [FK_LabAnalysis_Equipment_ID];
ALTER TABLE [dbo].[LabAnalysis] DROP COLUMN [Equipment_ID];

ALTER TABLE [dbo].[Sample] DROP CONSTRAINT [FK_Sample_SampleKindSamplingPoint];
DROP TABLE [dbo].[SampleKindSamplingPoint];
DROP INDEX [UQ_Sample_MasterStandardLot] ON [dbo].[Sample];
ALTER TABLE [dbo].[Sample] DROP COLUMN [HasSamplingPoint];
ALTER TABLE [dbo].[Sample] DROP CONSTRAINT [CK_Sample_KindOrSamplingPoint];
ALTER TABLE [dbo].[Sample] DROP CONSTRAINT [UQ_Sample_Identity];
ALTER TABLE [dbo].[Sample] DROP COLUMN [Identifier];
ALTER TABLE [dbo].[Sample] ALTER COLUMN [SamplingPoint_ID] INT NOT NULL;
ALTER TABLE [dbo].[AnalysisSeries] DROP CONSTRAINT [UQ_AnalysisSeries_Identity];
ALTER TABLE [dbo].[AnalysisSeries] ALTER COLUMN [SamplingPoint_ID] INT NOT NULL;
ALTER TABLE [dbo].[AnalysisSeries] ADD CONSTRAINT [UQ_AnalysisSeries_Identity] UNIQUE ([Parameter_ID], [SamplingPoint_ID], [ValueKind_ID], [Laboratory_ID]);
ALTER TABLE [dbo].[Sample] ADD CONSTRAINT [UQ_Sample_Identity] UNIQUE ([SamplingPoint_ID], [SampleDateTimeStart], [SampleKind_ID], [Replicate], [ParentSample_ID]);
GO

-- ============================================================================
-- Logins are no longer linked to their person. Self-contained: touches only
-- UserAccount, Person and Membership. The people stay; so does every name.
-- ============================================================================
IF EXISTS (SELECT 1 FROM [dbo].[Person] WHERE LEN([Email]) > 100)
BEGIN
    ROLLBACK TRANSACTION;
    RAISERROR('People with an e-mail address longer than 100 characters exist; v2.7.0 cannot hold them. Shorten the addresses, then roll back again. Nothing was changed.', 16, 1);
    SET NOEXEC ON;
END
GO

ALTER TABLE [dbo].[Membership] DROP CONSTRAINT [FK_Membership_Person_Org];

ALTER TABLE [dbo].[Membership] DROP CONSTRAINT [UQ_Membership_Person];

ALTER TABLE [dbo].[Membership] DROP COLUMN [Person_ID];

DROP INDEX [UQ_Person_Org_Email] ON [dbo].[Person];

ALTER TABLE [dbo].[Person] DROP CONSTRAINT [UQ_Person_Person_Org];

ALTER TABLE [dbo].[Person] ALTER COLUMN [Email] NVARCHAR(100) NULL;

ALTER TABLE [dbo].[UserAccount] ADD [FullName] NVARCHAR(255) NULL;
GO

UPDATE [dbo].[UserAccount] SET [FullName] = LEFT([FirstName] + N' ' + [LastName], 255);
GO

ALTER TABLE [dbo].[UserAccount] ALTER COLUMN [FullName] NVARCHAR(255) NOT NULL;

ALTER TABLE [dbo].[UserAccount] DROP COLUMN [FirstName];

ALTER TABLE [dbo].[UserAccount] DROP COLUMN [LastName];
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON);
GO

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO
