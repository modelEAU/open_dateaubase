-- Migration: v2.12.0 -> v2.13.0
-- Platform: mssql
-- Rollback: v2.12.0_to_v2.13.0_mssql_rollback.sql
--
-- Add CampaignWorkbook, ImportRecipe, and ImportRecipeShare tables with
-- row-level security for campaign workbooks and portable cross-org import recipes.
-- Campaigns link to streams: CampaignStream replaces CampaignChannel and
-- AnalysisSeries.Campaign_ID, each of whose values becomes a link.

SET QUOTED_IDENTIFIER ON;
SET ANSI_NULLS ON;
GO

IF EXISTS (SELECT 1 FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.13.0')
BEGIN
    PRINT 'Already at v2.13.0; nothing to do.';
    SET NOEXEC ON;
END
GO

SET XACT_ABORT ON;
BEGIN TRANSACTION;
GO

-- An error rolls everything back, but some clients go on to the next batch: the
-- check after each one stops the rest from running outside the transaction.

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE TABLE [dbo].[ImportRecipe] (
    [ImportRecipe_ID] INT IDENTITY(1,1) NOT NULL,
    [Name] NVARCHAR(200) NOT NULL,
    [Description] NVARCHAR(2000),
    [TargetKind] NVARCHAR(30) NOT NULL,
    [Visibility] NVARCHAR(30) NOT NULL DEFAULT 'org',
    [SchemaVersion] NVARCHAR(20) NOT NULL DEFAULT '1.0',
    [RecipeJson] NVARCHAR(MAX) NOT NULL,
    [CreatedAt] DATETIME2(7) NOT NULL DEFAULT SYSUTCDATETIME(),
    [UpdatedAt] DATETIME2(7) NOT NULL DEFAULT SYSUTCDATETIME(),
    [OwnerAccount_ID] INT DEFAULT CAST(SESSION_CONTEXT(N'UserId') AS int),
    [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int),
    CONSTRAINT [PK_ImportRecipe] PRIMARY KEY ([ImportRecipe_ID]),
    CONSTRAINT [UQ_ImportRecipe_Org] UNIQUE ([OrgId], [ImportRecipe_ID]),
    CONSTRAINT [CK_ImportRecipe_TargetKind] CHECK ([TargetKind] IN ('lab', 'sensor', 'event', 'calibration')),
    CONSTRAINT [CK_ImportRecipe_Visibility] CHECK ([Visibility] IN ('private', 'org', 'shared_orgs', 'public_template'))
);

CREATE TABLE [dbo].[ImportRecipeShare] (
    [ImportRecipeShare_ID] INT IDENTITY(1,1) NOT NULL,
    [ImportRecipe_ID] INT NOT NULL,
    [Organization_ID] INT NOT NULL,
    [CreatedAt] DATETIME2(7) NOT NULL DEFAULT SYSUTCDATETIME(),
    [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int),
    CONSTRAINT [PK_ImportRecipeShare] PRIMARY KEY ([ImportRecipeShare_ID]),
    CONSTRAINT [UQ_ImportRecipeShare_Recipe_Org] UNIQUE ([ImportRecipe_ID], [Organization_ID])
);

CREATE TABLE [dbo].[CampaignWorkbook] (
    [CampaignWorkbook_ID] INT IDENTITY(1,1) NOT NULL,
    [Campaign_ID] INT NOT NULL,
    [ImportRecipe_ID] INT,
    [Name] NVARCHAR(200) NOT NULL,
    [Description] NVARCHAR(2000),
    [TargetKind] NVARCHAR(30) NOT NULL,
    [RecipeJson] NVARCHAR(MAX) NOT NULL,
    [ConfigJson] NVARCHAR(MAX) NOT NULL,
    [CommittedHashesJson] NVARCHAR(MAX) NOT NULL DEFAULT '[]',
    [CreatedAt] DATETIME2(7) NOT NULL DEFAULT SYSUTCDATETIME(),
    [UpdatedAt] DATETIME2(7) NOT NULL DEFAULT SYSUTCDATETIME(),
    [OwnerAccount_ID] INT DEFAULT CAST(SESSION_CONTEXT(N'UserId') AS int),
    [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int),
    CONSTRAINT [PK_CampaignWorkbook] PRIMARY KEY ([CampaignWorkbook_ID]),
    CONSTRAINT [CK_CampaignWorkbook_TargetKind] CHECK ([TargetKind] IN ('lab', 'sensor', 'event', 'calibration'))
);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE UNIQUE INDEX [UQ_ImportRecipe_Name] ON [dbo].[ImportRecipe] ([OrgId], [Name]);
CREATE INDEX [IX_ImportRecipe_OrgId] ON [dbo].[ImportRecipe] ([OrgId]);
CREATE INDEX [IX_ImportRecipe_Visibility] ON [dbo].[ImportRecipe] ([Visibility]);

CREATE INDEX [IX_ImportRecipeShare_Organization_Recipe] ON [dbo].[ImportRecipeShare] ([Organization_ID], [ImportRecipe_ID]);
CREATE INDEX [IX_ImportRecipeShare_OrgId] ON [dbo].[ImportRecipeShare] ([OrgId]);

CREATE UNIQUE INDEX [UQ_CampaignWorkbook_Campaign_Name] ON [dbo].[CampaignWorkbook] ([Campaign_ID], [Name]);
CREATE INDEX [IX_CampaignWorkbook_OrgId] ON [dbo].[CampaignWorkbook] ([OrgId]);
CREATE INDEX [IX_CampaignWorkbook_Campaign_ID] ON [dbo].[CampaignWorkbook] ([Campaign_ID]);
CREATE INDEX [IX_CampaignWorkbook_ImportRecipe_ID] ON [dbo].[CampaignWorkbook] ([ImportRecipe_ID]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[ImportRecipe] ADD CONSTRAINT [FK_ImportRecipe_OwnerAccount_ID] FOREIGN KEY ([OwnerAccount_ID]) REFERENCES [dbo].[UserAccount] ([UserAccount_ID]);
ALTER TABLE [dbo].[ImportRecipe] ADD CONSTRAINT [FK_ImportRecipe_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);
ALTER TABLE [dbo].[ImportRecipeShare] ADD CONSTRAINT [FK_ImportRecipeShare_Organization_ID] FOREIGN KEY ([Organization_ID]) REFERENCES [dbo].[Organization] ([Organization_ID]);
ALTER TABLE [dbo].[ImportRecipeShare] ADD CONSTRAINT [FK_ImportRecipeShare_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);
ALTER TABLE [dbo].[ImportRecipeShare] ADD CONSTRAINT [FK_ImportRecipeShare_ImportRecipe_ID] FOREIGN KEY ([OrgId], [ImportRecipe_ID]) REFERENCES [dbo].[ImportRecipe] ([OrgId], [ImportRecipe_ID]);
ALTER TABLE [dbo].[CampaignWorkbook] ADD CONSTRAINT [FK_CampaignWorkbook_OwnerAccount_ID] FOREIGN KEY ([OwnerAccount_ID]) REFERENCES [dbo].[UserAccount] ([UserAccount_ID]);
ALTER TABLE [dbo].[CampaignWorkbook] ADD CONSTRAINT [FK_CampaignWorkbook_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);
ALTER TABLE [dbo].[CampaignWorkbook] ADD CONSTRAINT [FK_CampaignWorkbook_Campaign_ID] FOREIGN KEY ([OrgId], [Campaign_ID]) REFERENCES [dbo].[Campaign] ([OrgId], [Campaign_ID]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE FUNCTION rls.fn_read_ImportRecipe(@OrgId int, @ImportRecipe_ID INT, @Visibility NVARCHAR(30))
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    WHERE @OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS int)
       OR EXISTS (SELECT 1 WHERE @Visibility = N'public_template' AND CAST(SESSION_CONTEXT(N'OrgId') AS int) IS NOT NULL UNION ALL SELECT 1 FROM dbo.[ImportRecipeShare] AS s WHERE @Visibility = N'shared_orgs' AND s.[ImportRecipe_ID] = @ImportRecipe_ID AND s.[OrgId] = @OrgId AND s.[Organization_ID] = CAST(SESSION_CONTEXT(N'OrgId') AS int));
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE FUNCTION rls.fn_read_ImportRecipeShare(@OrgId int, @Organization_ID INT)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    WHERE @OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS int)
       OR EXISTS (SELECT 1 WHERE @Organization_ID = CAST(SESSION_CONTEXT(N'OrgId') AS int));
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- EXEC: NOEXEC still compiles a predicate change, which fails once it has been made.
EXEC(N'ALTER SECURITY POLICY rls.OrgPolicy
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignWorkbook],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignWorkbook] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignWorkbook] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_read_ImportRecipe([OrgId], [ImportRecipe_ID], [Visibility]) ON dbo.[ImportRecipe],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ImportRecipe] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ImportRecipe] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ImportRecipe] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ImportRecipe] BEFORE DELETE,
    ADD FILTER PREDICATE rls.fn_read_ImportRecipeShare([OrgId], [Organization_ID]) ON dbo.[ImportRecipeShare],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ImportRecipeShare] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ImportRecipeShare] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ImportRecipeShare] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ImportRecipeShare] BEFORE DELETE');
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE TABLE [dbo].[CampaignStream] (
    [CampaignStream_ID] INT IDENTITY(1,1) NOT NULL,
    [Campaign_ID] INT NOT NULL,
    [Stream_ID] INT NOT NULL,
    [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int),
    CONSTRAINT [PK_CampaignStream] PRIMARY KEY ([CampaignStream_ID]),
    CONSTRAINT [UQ_CampaignStream_Campaign_Stream] UNIQUE ([Campaign_ID], [Stream_ID])
);
CREATE INDEX [IX_CampaignStream_OrgId] ON [dbo].[CampaignStream] ([OrgId]);
ALTER TABLE [dbo].[CampaignStream] ADD CONSTRAINT [FK_CampaignStream_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);
ALTER TABLE [dbo].[CampaignStream] ADD CONSTRAINT [FK_CampaignStream_Campaign_ID] FOREIGN KEY ([OrgId], [Campaign_ID]) REFERENCES [dbo].[Campaign] ([OrgId], [Campaign_ID]);
ALTER TABLE [dbo].[CampaignStream] ADD CONSTRAINT [FK_CampaignStream_Stream_ID] FOREIGN KEY ([OrgId], [Stream_ID]) REFERENCES [dbo].[Stream] ([OrgId], [Stream_ID]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- The policy is off, so every organization's rows are copied.
-- EXEC: NOEXEC still compiles these, and their sources are gone once it has run.
EXEC(N'INSERT INTO [dbo].[CampaignStream] ([Campaign_ID], [Stream_ID], [OrgId])
    SELECT [Campaign_ID], [Channel_ID], [OrgId] FROM [dbo].[CampaignChannel]
    UNION ALL
    SELECT [Campaign_ID], [Stream_ID], [OrgId] FROM [dbo].[AnalysisSeries] WHERE [Campaign_ID] IS NOT NULL');
EXEC(N'ALTER SECURITY POLICY rls.OrgPolicy
    DROP FILTER PREDICATE ON dbo.[CampaignChannel],
    DROP BLOCK PREDICATE ON dbo.[CampaignChannel] AFTER INSERT,
    DROP BLOCK PREDICATE ON dbo.[CampaignChannel] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignStream],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignStream] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignStream] AFTER UPDATE');
EXEC(N'DROP TABLE [dbo].[CampaignChannel]');
EXEC(N'ALTER TABLE [dbo].[AnalysisSeries] DROP CONSTRAINT [FK_AnalysisSeries_Campaign_ID]');
EXEC(N'ALTER TABLE [dbo].[AnalysisSeries] DROP COLUMN [Campaign_ID]');
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

INSERT INTO [dbo].[SchemaVersion] ([Version], [Description])
VALUES (N'2.13.0', N'Add CampaignWorkbook, ImportRecipe, and ImportRecipeShare tables with row-level security for campaign workbooks and portable cross-org import recipes. Campaigns link to streams (CampaignStream) in place of channels only; lab series belong to no campaign.');
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO
