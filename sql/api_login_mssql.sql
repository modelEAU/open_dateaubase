-- The API's login: a member of dateaubase_app, so it reads and writes rows under
-- row-level security and owns nothing. db-init runs it after init.sql with the
-- API_LOGIN and API_PASSWORD environment variables, which sqlcmd substitutes.
IF SUSER_ID(N'$(API_LOGIN)') IS NULL
    CREATE LOGIN [$(API_LOGIN)] WITH PASSWORD = N'$(API_PASSWORD)', DEFAULT_DATABASE = [open_dateaubase];
GO
USE open_dateaubase;
GO
IF DATABASE_PRINCIPAL_ID(N'$(API_LOGIN)') IS NULL
    CREATE USER [$(API_LOGIN)] FOR LOGIN [$(API_LOGIN)];
ALTER ROLE [dateaubase_app] ADD MEMBER [$(API_LOGIN)];
GO
