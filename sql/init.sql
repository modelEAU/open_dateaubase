IF DB_ID(N'open_dateaubase') IS NULL
BEGIN
    CREATE DATABASE open_dateaubase;
END
GO

USE open_dateaubase;
GO

-- Full schema — generated from schema_dictionary/tables/*.yaml via `uv run mkdocs build`
:r /sql_generation_scripts/v2.10.0_create_mssql.sql
GO

-- Vocabulary seed (auto-generated from YAML seed_data fields):
-- ValueKind, ChannelKind, DataProvenanceKind, OperationKind, StreamKind,
-- SignalInterfaceKind, SignalInterfacePortKind, QualityCode, AnnotationKind,
-- BinKind, CampaignKind, EventKind, ControlLoopPortKind, ReviewStatus,
-- ProcessUnitKind, TreatmentStage, SampleKind, SampleMaterialKind,
-- SampleCollectionKind, EquipmentKind, Unit,
-- Parameter, ParameterHasUnit.
:r /sql_generation_scripts/v2.10.0_seed_mssql.sql
GO

-- Demo seed: TEST_ site, process units, sampling points, persons, campaigns, analysis
-- series, and a pre-built LabPanel, then two ammonium sensors with a year of calibration upkeep.
-- Skipped with SEED_DEMO=0: the install then has no organization and opens on setup.
IF N'$(SEED_DEMO)' = N'0' SET NOEXEC ON;
GO
:r /sql/seed_demo.sql
GO
:r /sql/seed_presentation.sql
GO
:r /sql/seed_calibration_demo.sql
GO
SET NOEXEC OFF;
GO

-- Row-level security last, once the seed has landed (generated with the schema).
:r /sql_generation_scripts/v2.10.0_security_mssql.sql
GO

PRINT 'Database initialized with sample data (schema + generated vocabulary seed + fixtures + demo).';
SELECT [Version], [AppliedDateTime], [Description] FROM dbo.SchemaVersion ORDER BY [AppliedDateTime];
SELECT 'channel'     AS t, COUNT(*) AS n FROM dbo.Channel;
SELECT 'value'       AS t, COUNT(*) AS n FROM dbo.[Value];
SELECT 'valuevector' AS t, COUNT(*) AS n FROM dbo.ValueVector;
SELECT 'valuematrix' AS t, COUNT(*) AS n FROM dbo.ValueMatrix;
SELECT 'valueimage'  AS t, COUNT(*) AS n FROM dbo.ValueImage;
GO
