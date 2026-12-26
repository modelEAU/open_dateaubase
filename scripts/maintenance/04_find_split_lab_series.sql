-- =============================================================================
-- 04_find_split_lab_series.sql
-- Lists lab series that were split by the laboratory: two series of one
-- organization with the same parameter, sampling point and value kind, where
-- one records no laboratory and the other records one. Read-only: it repairs
-- nothing, so the pairs can be reviewed before anything is merged.
--
-- Row-level security applies to every role, so the query sees one
-- organization at a time. Set it first, on the same connection:
--   SQL Server:  EXEC sp_set_session_context N'OrgId', <organization id>;
--   PostgreSQL:  SELECT set_config('app.org_id', '<organization id>', false);
-- =============================================================================

SELECT
    u."Stream_ID"           AS unlabelled_series_id,
    u."Name"                AS unlabelled_name,
    l."Stream_ID"           AS labelled_series_id,
    l."Name"                AS labelled_name,
    lab."Name"              AS laboratory,
    COALESCE(ua.analyses, 0) AS unlabelled_analyses,
    ua.first_analysis       AS unlabelled_first_analysis,
    ua.last_analysis        AS unlabelled_last_analysis,
    COALESCE(la.analyses, 0) AS labelled_analyses,
    la.first_analysis       AS labelled_first_analysis,
    la.last_analysis        AS labelled_last_analysis
FROM "dbo"."AnalysisSeries" u
JOIN "dbo"."AnalysisSeries" l
  ON  l."OrgId" = u."OrgId"
  AND l."Parameter_ID" = u."Parameter_ID"
  AND l."ValueKind_ID" = u."ValueKind_ID"
  AND (l."SamplingPoint_ID" = u."SamplingPoint_ID"
       OR (l."SamplingPoint_ID" IS NULL AND u."SamplingPoint_ID" IS NULL))
JOIN "dbo"."Laboratory" lab ON lab."Laboratory_ID" = l."Laboratory_ID"
LEFT JOIN (
    SELECT "AnalysisSeries_ID" AS series_id,
           COUNT(*) AS analyses,
           MIN("AnalysisDateTime") AS first_analysis,
           MAX("AnalysisDateTime") AS last_analysis
    FROM "dbo"."LabAnalysis"
    GROUP BY "AnalysisSeries_ID"
) ua ON ua.series_id = u."Stream_ID"
LEFT JOIN (
    SELECT "AnalysisSeries_ID" AS series_id,
           COUNT(*) AS analyses,
           MIN("AnalysisDateTime") AS first_analysis,
           MAX("AnalysisDateTime") AS last_analysis
    FROM "dbo"."LabAnalysis"
    GROUP BY "AnalysisSeries_ID"
) la ON la.series_id = l."Stream_ID"
WHERE u."Laboratory_ID" IS NULL
  AND l."Laboratory_ID" IS NOT NULL
ORDER BY u."Stream_ID", l."Stream_ID";
