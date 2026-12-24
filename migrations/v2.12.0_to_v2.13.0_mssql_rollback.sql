-- Rollback: v2.13.0 -> v2.12.0
-- Platform: mssql

SET QUOTED_IDENTIFIER ON;
SET ANSI_NULLS ON;
GO

IF NOT EXISTS (SELECT 1 FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.13.0')
BEGIN
    PRINT 'Not at v2.13.0; nothing to roll back.';
    SET NOEXEC ON;
END
GO

SET XACT_ABORT ON;
BEGIN TRANSACTION;
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF);
GO

-- EXEC: NOEXEC still compiles a predicate change, which fails once it has been made.
EXEC(N'ALTER SECURITY POLICY rls.OrgPolicy
    DROP FILTER PREDICATE ON dbo.[CampaignWorkbook],
    DROP BLOCK PREDICATE ON dbo.[CampaignWorkbook] AFTER INSERT,
    DROP BLOCK PREDICATE ON dbo.[CampaignWorkbook] AFTER UPDATE,
    DROP FILTER PREDICATE ON dbo.[ImportRecipe],
    DROP BLOCK PREDICATE ON dbo.[ImportRecipe] AFTER INSERT,
    DROP BLOCK PREDICATE ON dbo.[ImportRecipe] AFTER UPDATE,
    DROP BLOCK PREDICATE ON dbo.[ImportRecipe] BEFORE UPDATE,
    DROP BLOCK PREDICATE ON dbo.[ImportRecipe] BEFORE DELETE,
    DROP FILTER PREDICATE ON dbo.[ImportRecipeShare],
    DROP BLOCK PREDICATE ON dbo.[ImportRecipeShare] AFTER INSERT,
    DROP BLOCK PREDICATE ON dbo.[ImportRecipeShare] AFTER UPDATE,
    DROP BLOCK PREDICATE ON dbo.[ImportRecipeShare] BEFORE UPDATE,
    DROP BLOCK PREDICATE ON dbo.[ImportRecipeShare] BEFORE DELETE');
GO

DROP FUNCTION IF EXISTS rls.fn_read_ImportRecipe;
DROP FUNCTION IF EXISTS rls.fn_read_ImportRecipeShare;
GO

DROP TABLE IF EXISTS [dbo].[ImportRecipeShare];
DROP TABLE IF EXISTS [dbo].[CampaignWorkbook];
DROP TABLE IF EXISTS [dbo].[ImportRecipe];
GO

CREATE TABLE [dbo].[CampaignChannel] (
    [CampaignChannel_ID] INT IDENTITY(1,1) NOT NULL,
    [Campaign_ID] INT NOT NULL,
    [Channel_ID] INT NOT NULL,
    [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int),
    CONSTRAINT [PK_CampaignChannel] PRIMARY KEY ([CampaignChannel_ID]),
    CONSTRAINT [UQ_CampaignChannel_Campaign_Channel] UNIQUE ([Campaign_ID], [Channel_ID])
);
CREATE INDEX [IX_CampaignChannel_OrgId] ON [dbo].[CampaignChannel] ([OrgId]);
ALTER TABLE [dbo].[CampaignChannel] ADD CONSTRAINT [FK_CampaignChannel_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);
ALTER TABLE [dbo].[CampaignChannel] ADD CONSTRAINT [FK_CampaignChannel_Campaign_ID] FOREIGN KEY ([OrgId], [Campaign_ID]) REFERENCES [dbo].[Campaign] ([OrgId], [Campaign_ID]);
ALTER TABLE [dbo].[CampaignChannel] ADD CONSTRAINT [FK_CampaignChannel_Channel_ID] FOREIGN KEY ([OrgId], [Channel_ID]) REFERENCES [dbo].[Channel] ([OrgId], [Stream_ID]);
EXEC(N'ALTER TABLE [dbo].[AnalysisSeries] ADD [Campaign_ID] INT');
GO

-- 2.12 gives a lab series one campaign: the earliest of its links.
-- EXEC: NOEXEC still compiles these, and CampaignStream is gone once it has run.
EXEC(N'INSERT INTO [dbo].[CampaignChannel] ([Campaign_ID], [Channel_ID], [OrgId])
    SELECT l.[Campaign_ID], l.[Stream_ID], l.[OrgId] FROM [dbo].[CampaignStream] l
    JOIN [dbo].[Channel] c ON c.[Stream_ID] = l.[Stream_ID]');
EXEC(N'UPDATE a SET [Campaign_ID] = l.[Campaign_ID]
    FROM [dbo].[AnalysisSeries] a
    JOIN (SELECT [Stream_ID], MIN([Campaign_ID]) AS [Campaign_ID] FROM [dbo].[CampaignStream] GROUP BY [Stream_ID]) l
      ON l.[Stream_ID] = a.[Stream_ID]');
EXEC(N'ALTER TABLE [dbo].[AnalysisSeries] ADD CONSTRAINT [FK_AnalysisSeries_Campaign_ID] FOREIGN KEY ([OrgId], [Campaign_ID]) REFERENCES [dbo].[Campaign] ([OrgId], [Campaign_ID])');
EXEC(N'ALTER SECURITY POLICY rls.OrgPolicy
    DROP FILTER PREDICATE ON dbo.[CampaignStream],
    DROP BLOCK PREDICATE ON dbo.[CampaignStream] AFTER INSERT,
    DROP BLOCK PREDICATE ON dbo.[CampaignStream] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignChannel],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignChannel] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignChannel] AFTER UPDATE');
EXEC(N'DROP TABLE [dbo].[CampaignStream]');
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON);
GO

DELETE FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.13.0';
GO

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO
