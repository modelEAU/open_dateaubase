-- Summaries of scalar sensor readings at fixed widths, and the ranges whose
-- summaries are out of date. Runs after the generated create, seed and security scripts.

CREATE TABLE "dbo"."ScalarRollupChannel" (
    "Channel_ID" INTEGER NOT NULL,
    "BaseWidthMs" INTEGER NOT NULL,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_ScalarRollupChannel" PRIMARY KEY ("Channel_ID"),
    CONSTRAINT "CK_ScalarRollupChannel_Width" CHECK ("BaseWidthMs" > 0),
    CONSTRAINT "FK_ScalarRollupChannel_Channel" FOREIGN KEY ("OrgId", "Channel_ID") REFERENCES "dbo"."Channel" ("OrgId", "Stream_ID")
);

CREATE TABLE "dbo"."ScalarRollup" (
    "Channel_ID" INTEGER NOT NULL,
    "WidthMs" INTEGER NOT NULL,
    "BucketStart" TIMESTAMP(6) NOT NULL,
    "QualityKey" INTEGER NOT NULL,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    "ReadingCount" INTEGER NOT NULL,
    "MissingCount" INTEGER NOT NULL,
    "ValueSum" DOUBLE PRECISION,
    "MinValue" DOUBLE PRECISION, "MinTime" TIMESTAMP(6),
    "MaxValue" DOUBLE PRECISION, "MaxTime" TIMESTAMP(6),
    "FirstValue" DOUBLE PRECISION, "FirstTime" TIMESTAMP(6),
    "LastValue" DOUBLE PRECISION, "LastTime" TIMESTAMP(6),
    CONSTRAINT "PK_ScalarRollup" PRIMARY KEY ("Channel_ID", "WidthMs", "BucketStart", "QualityKey"),
    CONSTRAINT "CK_ScalarRollup_NotEmpty" CHECK ("ReadingCount" + "MissingCount" > 0),
    CONSTRAINT "FK_ScalarRollup_Channel" FOREIGN KEY ("Channel_ID") REFERENCES "dbo"."ScalarRollupChannel" ("Channel_ID") ON DELETE CASCADE
);

CREATE TABLE "dbo"."ScalarRollupStale" (
    "Stale_ID" BIGINT GENERATED ALWAYS AS IDENTITY,
    "Channel_ID" INTEGER NOT NULL,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    "FromTime" TIMESTAMP(6) NOT NULL,
    "ToTime" TIMESTAMP(6) NOT NULL,
    CONSTRAINT "PK_ScalarRollupStale" PRIMARY KEY ("Stale_ID"),
    CONSTRAINT "FK_ScalarRollupStale_Channel" FOREIGN KEY ("OrgId", "Channel_ID") REFERENCES "dbo"."Channel" ("OrgId", "Stream_ID")
);
CREATE INDEX "IX_ScalarRollupStale_Channel" ON "dbo"."ScalarRollupStale" ("Channel_ID");

-- Owner only: a summary can reach past the edge of a shared dataset, so another
-- organization reads the shared readings themselves.
DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['ScalarRollupChannel', 'ScalarRollup', 'ScalarRollupStale'] LOOP
        EXECUTE format('ALTER TABLE "dbo".%I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE "dbo".%I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format($p$CREATE POLICY org_isolation ON "dbo".%I FOR ALL
            USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer)
            WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer)$p$, t);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON "dbo".%I TO dateaubase_app', t);
    END LOOP;
END $$;

-- Every statement that changes a scalar reading records the range it touched, whoever runs it.
CREATE FUNCTION "dbo"."fn_ScalarRollup_ValueChanged"() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO "dbo"."ScalarRollupStale" ("Channel_ID", "OrgId", "FromTime", "ToTime")
    SELECT o."Channel_ID", o."OrgId", MIN(o."Timestamp"), MAX(o."Timestamp")
    FROM changed c JOIN "dbo"."Observation" o ON o."Observation_ID" = c."Observation_ID"
    WHERE o."Channel_ID" IS NOT NULL
    GROUP BY o."Channel_ID", o."OrgId";
    RETURN NULL;
END $$;
CREATE TRIGGER "TR_Value_RollupInsert" AFTER INSERT ON "dbo"."Value" REFERENCING NEW TABLE AS changed
    FOR EACH STATEMENT EXECUTE FUNCTION "dbo"."fn_ScalarRollup_ValueChanged"();
CREATE TRIGGER "TR_Value_RollupUpdate" AFTER UPDATE ON "dbo"."Value" REFERENCING NEW TABLE AS changed
    FOR EACH STATEMENT EXECUTE FUNCTION "dbo"."fn_ScalarRollup_ValueChanged"();
CREATE TRIGGER "TR_Value_RollupDelete" AFTER DELETE ON "dbo"."Value" REFERENCING OLD TABLE AS changed
    FOR EACH STATEMENT EXECUTE FUNCTION "dbo"."fn_ScalarRollup_ValueChanged"();

CREATE FUNCTION "dbo"."fn_ScalarRollup_ObservationMoved"() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO "dbo"."ScalarRollupStale" ("Channel_ID", "OrgId", "FromTime", "ToTime")
    SELECT "Channel_ID", "OrgId", MIN("Timestamp"), MAX("Timestamp")
    FROM (SELECT * FROM before UNION ALL SELECT * FROM after) c
    WHERE "Channel_ID" IS NOT NULL AND "ValueKind_ID" = 1
    GROUP BY "Channel_ID", "OrgId";
    RETURN NULL;
END $$;
CREATE TRIGGER "TR_Observation_RollupUpdate" AFTER UPDATE ON "dbo"."Observation"
    REFERENCING OLD TABLE AS before NEW TABLE AS after
    FOR EACH STATEMENT EXECUTE FUNCTION "dbo"."fn_ScalarRollup_ObservationMoved"();
