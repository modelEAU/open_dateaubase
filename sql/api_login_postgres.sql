-- The API's login: a member of dateaubase_app, so it is held to row-level
-- security and owns nothing. db-init runs it after init_postgres.sql with the
-- psql variables login and password.
CREATE ROLE :"login" LOGIN PASSWORD :'password' IN ROLE dateaubase_app;
