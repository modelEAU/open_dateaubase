-- Row-level security: each session sees and writes only the rows of the
-- organization stamped in SESSION_CONTEXT(N'OrgId'). Unstamped sessions see
-- nothing. Created after seeding, so the seed writes are not filtered.

CREATE SCHEMA rls;
GO

CREATE FUNCTION rls.fn_org(@OrgId int)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    WHERE @OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS int);
GO

CREATE SECURITY POLICY rls.OrgPolicy
    ADD FILTER PREDICATE rls.fn_org(OrgId) ON dbo.Site,
    ADD BLOCK PREDICATE rls.fn_org(OrgId) ON dbo.Site AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org(OrgId) ON dbo.Site AFTER UPDATE
    WITH (STATE = ON);
GO
