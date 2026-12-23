IF DB_ID(N'open_dateaubase') IS NULL
BEGIN
    CREATE DATABASE open_dateaubase;
END
GO

USE open_dateaubase;
GO

-- Full schema — generated from schema_dictionary/tables/*.yaml via `uv run mkdocs build`
:r /sql_generation_scripts/v2.13.0_create_mssql.sql
GO

-- Vocabulary seed (auto-generated from YAML seed_data fields):
-- ValueKind, ChannelKind, DataProvenanceKind, OperationKind, StreamKind,
-- SignalInterfaceKind, SignalInterfacePortKind, QualityCode, AnnotationKind,
-- BinKind, CampaignKind, EventKind, ControlLoopPortKind, ReviewStatus,
-- ProcessUnitKind, TreatmentStage, SampleKind, SampleMaterialKind,
-- SampleCollectionKind, EquipmentKind, Unit,
-- Parameter, ParameterHasUnit.
:r /sql_generation_scripts/v2.13.0_seed_mssql.sql
GO

-- Row-level security last, once the vocabulary has landed (generated with the schema).
:r /sql_generation_scripts/v2.13.0_security_mssql.sql
GO

PRINT 'Database initialized (schema + generated vocabulary seed + row-level security).';
SELECT [Version], [AppliedDateTime], [Description] FROM dbo.SchemaVersion ORDER BY [AppliedDateTime];
GO
