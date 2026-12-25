-- Summaries of scalar sensor readings at fixed widths, and the ranges whose
-- summaries are out of date. Runs after the generated create, seed and security scripts.

CREATE TABLE [dbo].[ScalarRollupChannel] (
    [Channel_ID] INT NOT NULL,
    [BaseWidthMs] INT NOT NULL,
    [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int),
    CONSTRAINT [PK_ScalarRollupChannel] PRIMARY KEY ([Channel_ID]),
    CONSTRAINT [CK_ScalarRollupChannel_Width] CHECK ([BaseWidthMs] > 0),
    CONSTRAINT [FK_ScalarRollupChannel_Channel] FOREIGN KEY ([OrgId], [Channel_ID]) REFERENCES [dbo].[Channel] ([OrgId], [Stream_ID])
);
GO
CREATE TABLE [dbo].[ScalarRollup] (
    [Channel_ID] INT NOT NULL,
    [WidthMs] INT NOT NULL,
    [BucketStart] DATETIME2(7) NOT NULL,
    [QualityKey] INT NOT NULL,
    [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int),
    [ReadingCount] INT NOT NULL,
    [MissingCount] INT NOT NULL,
    [ValueSum] FLOAT,
    [MinValue] FLOAT, [MinTime] DATETIME2(7),
    [MaxValue] FLOAT, [MaxTime] DATETIME2(7),
    [FirstValue] FLOAT, [FirstTime] DATETIME2(7),
    [LastValue] FLOAT, [LastTime] DATETIME2(7),
    CONSTRAINT [PK_ScalarRollup] PRIMARY KEY CLUSTERED ([Channel_ID], [WidthMs], [BucketStart], [QualityKey]) WITH (DATA_COMPRESSION = PAGE),
    CONSTRAINT [CK_ScalarRollup_NotEmpty] CHECK ([ReadingCount] + [MissingCount] > 0),
    CONSTRAINT [FK_ScalarRollup_Channel] FOREIGN KEY ([Channel_ID]) REFERENCES [dbo].[ScalarRollupChannel] ([Channel_ID]) ON DELETE CASCADE
);
GO
CREATE TABLE [dbo].[ScalarRollupStale] (
    [Stale_ID] BIGINT IDENTITY(1,1) NOT NULL,
    [Channel_ID] INT NOT NULL,
    [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int),
    [FromTime] DATETIME2(7) NOT NULL,
    [ToTime] DATETIME2(7) NOT NULL,
    CONSTRAINT [PK_ScalarRollupStale] PRIMARY KEY ([Stale_ID]),
    CONSTRAINT [FK_ScalarRollupStale_Channel] FOREIGN KEY ([OrgId], [Channel_ID]) REFERENCES [dbo].[Channel] ([OrgId], [Stream_ID])
);
CREATE INDEX [IX_ScalarRollupStale_Channel] ON [dbo].[ScalarRollupStale] ([Channel_ID]);
GO
-- Owner only: a summary can reach past the edge of a shared dataset, so another
-- organization reads the shared readings themselves.
CREATE SECURITY POLICY rls.ScalarRollupPolicy
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[ScalarRollupChannel],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ScalarRollupChannel],
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[ScalarRollup],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ScalarRollup],
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[ScalarRollupStale],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ScalarRollupStale]
    WITH (STATE = ON);
GO
-- Every statement that changes a scalar reading records the range it touched, whoever runs it.
CREATE TRIGGER [dbo].[TR_Value_Rollup] ON [dbo].[Value] AFTER INSERT, UPDATE, DELETE AS
BEGIN
    SET NOCOUNT ON;
    INSERT INTO [dbo].[ScalarRollupStale] ([Channel_ID], [OrgId], [FromTime], [ToTime])
    SELECT o.[Channel_ID], o.[OrgId], MIN(o.[Timestamp]), MAX(o.[Timestamp])
    FROM (SELECT [Observation_ID] FROM inserted UNION SELECT [Observation_ID] FROM deleted) c
    JOIN [dbo].[Observation] o ON o.[Observation_ID] = c.[Observation_ID]
    WHERE o.[Channel_ID] IS NOT NULL
    GROUP BY o.[Channel_ID], o.[OrgId];
END;
GO
CREATE TRIGGER [dbo].[TR_Observation_Rollup] ON [dbo].[Observation] AFTER UPDATE AS
BEGIN
    SET NOCOUNT ON;
    INSERT INTO [dbo].[ScalarRollupStale] ([Channel_ID], [OrgId], [FromTime], [ToTime])
    SELECT c.[Channel_ID], c.[OrgId], MIN(c.[Timestamp]), MAX(c.[Timestamp])
    FROM (SELECT [Channel_ID], [OrgId], [Timestamp], [ValueKind_ID] FROM inserted
          UNION ALL SELECT [Channel_ID], [OrgId], [Timestamp], [ValueKind_ID] FROM deleted) c
    WHERE c.[Channel_ID] IS NOT NULL AND c.[ValueKind_ID] = 1
    GROUP BY c.[Channel_ID], c.[OrgId];
END;
GO
