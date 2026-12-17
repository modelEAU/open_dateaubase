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

-- Revert Parameter seeded ontology IRIs and rename Ontology_IRI -> ENVO_IRI (SCI-01).
IF COL_LENGTH('dbo.Parameter', 'Ontology_IRI') IS NOT NULL
BEGIN
    EXEC sp_executesql N'
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = N''http://purl.obolibrary.org/obo/ENVO_01001502''
    WHERE [Parameter_ID] = 1 AND [Ontology_IRI] IS NULL;
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = N''http://purl.obolibrary.org/obo/ENVO_01000632''
    WHERE [Parameter_ID] = 2 AND [Ontology_IRI] IS NULL;
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = N''http://purl.obolibrary.org/obo/ENVO_09200019''
    WHERE [Parameter_ID] = 3 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/PATO_0001842'';
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = N''http://purl.obolibrary.org/obo/ENVO_01001501''
    WHERE [Parameter_ID] = 4 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/ENVO_09200014'';
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = N''http://purl.obolibrary.org/obo/ENVO_09200010''
    WHERE [Parameter_ID] = 5 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/PATO_0001757'';
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = N''http://purl.obolibrary.org/obo/ENVO_01001111''
    WHERE [Parameter_ID] = 8 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/CHEBI_15379'';
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = N''http://purl.obolibrary.org/obo/ENVO_01001573''
    WHERE [Parameter_ID] = 9 AND [Ontology_IRI] IS NULL;
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = N''http://purl.obolibrary.org/obo/CHEBI_49786''
    WHERE [Parameter_ID] = 11 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/CHEBI_28938'';
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = N''http://purl.obolibrary.org/obo/ENVO_01001020''
    WHERE [Parameter_ID] = 14 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/PATO_0001574'';
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = NULL
    WHERE [Parameter_ID] = 15 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/PATO_0001595'';
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = NULL
    WHERE [Parameter_ID] = 17 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/CHEBI_29103'';
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = NULL
    WHERE [Parameter_ID] = 19 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/CHEBI_16301'';
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = NULL
    WHERE [Parameter_ID] = 21 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/PATO_0001574'';
';
END
GO

IF COL_LENGTH('dbo.Parameter', 'Ontology_IRI') IS NOT NULL
   AND COL_LENGTH('dbo.Parameter', 'ENVO_IRI') IS NULL
BEGIN
    EXEC sp_rename N'dbo.Parameter.Ontology_IRI', N'ENVO_IRI', N'COLUMN';
END
GO

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO
