-- Migration: v2.7.0 -> v2.8.0
-- Platform: mssql
-- Rollback: v2.7.0_to_v2.8.0_mssql_rollback.sql
--
-- Calibration and validation. Adds calibration readings and curves on events and
-- an equipment link on lab analyses. Standards and in situ measurements can be
-- recorded without a sampling point: Sample and AnalysisSeries sampling points
-- become optional (a check keeps ordinary samples tied to one), and a sample
-- identifier joins the sample identity. Seeds the In situ collection kind and
-- the Manufacturer certificate procedure and the AdjustmentReversal operation
-- kind. A Channel can name the source it reconstructs, at most one per source.
-- Existing rows are unchanged.
--
-- One transaction. The new tables are empty, so they join the row-level
-- security policy as they are created.

IF EXISTS (SELECT 1 FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.8.0')
BEGIN
    PRINT 'Already at v2.8.0; nothing to do.';
    SET NOEXEC ON;
END
GO

IF EXISTS (SELECT 1 FROM [dbo].[SampleCollectionKind] WHERE [SampleCollectionKind_ID] = 6)
   OR EXISTS (SELECT 1 FROM [dbo].[Procedures] WHERE [Procedure_ID] = 4)
   OR EXISTS (SELECT 1 FROM [dbo].[OperationKind] WHERE [OperationKind_ID] = 8)
BEGIN
    RAISERROR('SampleCollectionKind 6, Procedures 4 or OperationKind 8 is already in use; free those ids before migrating to v2.8.0.', 16, 1);
    SET NOEXEC ON;
END
GO

SET XACT_ABORT ON;
BEGIN TRANSACTION;
GO

ALTER TABLE [dbo].[Channel] ADD [ReconstructedFrom_ID] INT;
GO

CREATE TABLE [dbo].[CalibrationCurve] (
    [CalibrationCurve_ID] INT IDENTITY(1,1) NOT NULL,
    [Event_ID] INT NOT NULL,
    [Channel_ID] INT NOT NULL,
    [InputUnit_ID] INT NOT NULL,
    [InputMin] FLOAT,
    [InputMax] FLOAT,
    [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int),
    CONSTRAINT [PK_CalibrationCurve] PRIMARY KEY ([CalibrationCurve_ID]),
    CONSTRAINT [UQ_CalibrationCurve_EventChannel] UNIQUE ([Event_ID], [Channel_ID])
);

CREATE TABLE [dbo].[CalibrationCurveCoefficient] (
    [CalibrationCurve_ID] INT NOT NULL,
    [Power] INT NOT NULL,
    [Value] FLOAT NOT NULL,
    [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int),
    CONSTRAINT [PK_CalibrationCurveCoefficient] PRIMARY KEY ([CalibrationCurve_ID], [Power]),
    CONSTRAINT [CK_CalibrationCurveCoefficient_Power] CHECK ([Power] >= 0)
);

CREATE TABLE [dbo].[CalibrationReading] (
    [CalibrationReading_ID] INT IDENTITY(1,1) NOT NULL,
    [Event_ID] INT NOT NULL,
    [Channel_ID] INT NOT NULL,
    [ReferenceObservation_ID] INT,
    [AsFoundValue] FLOAT NOT NULL,
    [AsLeftValue] FLOAT,
    [RawSignal] FLOAT,
    [RawSignalUnit_ID] INT,
    [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int),
    CONSTRAINT [PK_CalibrationReading] PRIMARY KEY ([CalibrationReading_ID]),
    CONSTRAINT [CK_CalibrationReading_RawSignal] CHECK (([RawSignal] IS NULL AND [RawSignalUnit_ID] IS NULL) OR ([RawSignal] IS NOT NULL AND [RawSignalUnit_ID] IS NOT NULL))
);

ALTER TABLE [dbo].[LabAnalysis] ADD [Equipment_ID] INT;

ALTER TABLE [dbo].[Sample] ADD [Identifier] NVARCHAR(100);

ALTER TABLE [dbo].[Sample] DROP CONSTRAINT [UQ_Sample_Identity];

ALTER TABLE [dbo].[Sample] ALTER COLUMN [SamplingPoint_ID] INT NULL;

ALTER TABLE [dbo].[AnalysisSeries] ALTER COLUMN [SamplingPoint_ID] INT NULL;

CREATE INDEX [IX_CalibrationCurve_Channel] ON [dbo].[CalibrationCurve] ([Channel_ID], [Event_ID]);

CREATE INDEX [IX_CalibrationCurve_OrgId] ON [dbo].[CalibrationCurve] ([OrgId]);

CREATE INDEX [IX_CalibrationCurveCoefficient_OrgId] ON [dbo].[CalibrationCurveCoefficient] ([OrgId]);

CREATE INDEX [IX_CalibrationReading_Event] ON [dbo].[CalibrationReading] ([Event_ID]);

CREATE INDEX [IX_CalibrationReading_Channel] ON [dbo].[CalibrationReading] ([Channel_ID], [Event_ID]);

CREATE INDEX [IX_CalibrationReading_OrgId] ON [dbo].[CalibrationReading] ([OrgId]);

ALTER TABLE [dbo].[Sample] ADD CONSTRAINT [UQ_Sample_Identity] UNIQUE ([SamplingPoint_ID], [SampleDateTimeStart], [SampleKind_ID], [Replicate], [ParentSample_ID], [Identifier]);
GO

ALTER TABLE [dbo].[Sample] ADD CONSTRAINT [CK_Sample_SamplingPoint] CHECK ([SamplingPoint_ID] IS NOT NULL OR ([SampleKind_ID] IS NOT NULL AND [SampleKind_ID] IN (2, 3, 4, 5)));
GO

ALTER TABLE [dbo].[LabAnalysis] ADD CONSTRAINT [FK_LabAnalysis_Equipment_ID] FOREIGN KEY ([Equipment_ID]) REFERENCES [dbo].[Equipment] ([Equipment_ID]);

ALTER TABLE [dbo].[CalibrationCurve] ADD CONSTRAINT [FK_CalibrationCurve_Event_ID] FOREIGN KEY ([Event_ID]) REFERENCES [dbo].[Event] ([Event_ID]);

ALTER TABLE [dbo].[CalibrationCurve] ADD CONSTRAINT [FK_CalibrationCurve_Channel_ID] FOREIGN KEY ([Channel_ID]) REFERENCES [dbo].[Channel] ([Stream_ID]);

ALTER TABLE [dbo].[CalibrationCurve] ADD CONSTRAINT [FK_CalibrationCurve_InputUnit_ID] FOREIGN KEY ([InputUnit_ID]) REFERENCES [dbo].[Unit] ([Unit_ID]);

ALTER TABLE [dbo].[CalibrationCurve] ADD CONSTRAINT [FK_CalibrationCurve_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[CalibrationCurveCoefficient] ADD CONSTRAINT [FK_CalibrationCurveCoefficient_CalibrationCurve_ID] FOREIGN KEY ([CalibrationCurve_ID]) REFERENCES [dbo].[CalibrationCurve] ([CalibrationCurve_ID]);

ALTER TABLE [dbo].[CalibrationCurveCoefficient] ADD CONSTRAINT [FK_CalibrationCurveCoefficient_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[CalibrationReading] ADD CONSTRAINT [FK_CalibrationReading_Event_ID] FOREIGN KEY ([Event_ID]) REFERENCES [dbo].[Event] ([Event_ID]);

ALTER TABLE [dbo].[CalibrationReading] ADD CONSTRAINT [FK_CalibrationReading_Channel_ID] FOREIGN KEY ([Channel_ID]) REFERENCES [dbo].[Channel] ([Stream_ID]);

ALTER TABLE [dbo].[CalibrationReading] ADD CONSTRAINT [FK_CalibrationReading_ReferenceObservation_ID] FOREIGN KEY ([ReferenceObservation_ID]) REFERENCES [dbo].[Observation] ([Observation_ID]);

ALTER TABLE [dbo].[CalibrationReading] ADD CONSTRAINT [FK_CalibrationReading_RawSignalUnit_ID] FOREIGN KEY ([RawSignalUnit_ID]) REFERENCES [dbo].[Unit] ([Unit_ID]);

ALTER TABLE [dbo].[CalibrationReading] ADD CONSTRAINT [FK_CalibrationReading_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

SET IDENTITY_INSERT [dbo].[SampleCollectionKind] ON;
INSERT INTO [dbo].[SampleCollectionKind] ([SampleCollectionKind_ID], [Name], [Description]) VALUES (6, N'In situ', N'Measured in place by a portable or reference instrument; no physical sample taken');
SET IDENTITY_INSERT [dbo].[SampleCollectionKind] OFF;

SET IDENTITY_INSERT [dbo].[Procedures] ON;
INSERT INTO [dbo].[Procedures] ([Procedure_ID], [ProcedureName], [ProcedureKind_ID], [Description]) VALUES (4, N'Manufacturer certificate', 4, N'Value certified by the manufacturer of a reference standard, as printed on its certificate of analysis');
SET IDENTITY_INSERT [dbo].[Procedures] OFF;

ALTER TABLE [dbo].[Channel] ADD CONSTRAINT [FK_Channel_ReconstructedFrom_ID] FOREIGN KEY ([ReconstructedFrom_ID]) REFERENCES [dbo].[Channel] ([Stream_ID]);

CREATE UNIQUE INDEX [UQ_Channel_ReconstructedFrom] ON [dbo].[Channel] ([ReconstructedFrom_ID]) WHERE [ReconstructedFrom_ID] IS NOT NULL;

INSERT INTO [dbo].[OperationKind] ([OperationKind_ID], [Name], [Description]) VALUES (8, N'AdjustmentReversal', N'Adjustments made at calibration undone, restoring the signal as it would have read without them');
GO

EXEC(N'ALTER SECURITY POLICY rls.OrgPolicy
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[CalibrationCurve],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CalibrationCurve] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CalibrationCurve] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[CalibrationCurveCoefficient],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CalibrationCurveCoefficient] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CalibrationCurveCoefficient] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[CalibrationReading],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CalibrationReading] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CalibrationReading] AFTER UPDATE');
GO

INSERT INTO [dbo].[SchemaVersion] ([Version], [Description]) VALUES (N'2.8.0', N'Calibration and validation: calibration readings and curves on events, standards and in situ measurements recorded without a sampling point, and an equipment link on lab analyses.');
GO

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO
