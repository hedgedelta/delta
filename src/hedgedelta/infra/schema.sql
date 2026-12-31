-- India Infrastructure Intelligence. Runs again after each change here: it only adds what is missing and makes the views anew.
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS unaccent;
CREATE TABLE IF NOT EXISTS infra_meta (key text PRIMARY KEY, value text NOT NULL);
CREATE OR REPLACE FUNCTION infra_words(text[]) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$ SELECT array_to_string($1, ' ') $$;

-- A. projects
CREATE TABLE IF NOT EXISTS infrastructure_projects (
  project_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  official_project_name text NOT NULL, alternative_names text[] NOT NULL DEFAULT '{}', description text,
  sector text, subsector text, project_size_category text,
  state text, district text, city text, location text, latitude double precision, longitude double precision,
  project_owner text, implementing_authority text,
  original_project_cost numeric(20,2), revised_project_cost numeric(20,2), total_investment numeric(20,2), expenditure numeric(20,2), currency text,
  funding_model text,
  announcement_date date, approval_date date, tender_date date, award_date date, appointed_date date, actual_start_date date,
  expected_completion_date date, revised_completion_date date, actual_completion_date date, commissioning_date date,
  project_status text NOT NULL DEFAULT 'Unknown' CHECK (project_status IN ('Announced','Approved','Tender','Awarded','Under construction','Completed','Commissioned','On hold','Cancelled','Unknown')),
  physical_progress numeric(6,2), financial_progress numeric(8,2),
  name_key text NOT NULL, data_as_of date,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(), last_verified_at timestamptz,
  search tsvector GENERATED ALWAYS AS (setweight(to_tsvector('english'::regconfig, official_project_name || ' ' || infra_words(alternative_names)), 'A')
    || setweight(to_tsvector('english'::regconfig, coalesce(sector,'') || ' ' || coalesce(subsector,'') || ' ' || coalesce(state,'') || ' ' || coalesce(project_owner,'') || ' ' || coalesce(implementing_authority,'')), 'B')
    || setweight(to_tsvector('english'::regconfig, left(coalesce(description,''), 4000)), 'C')) STORED
);
-- the number a portal gives a project: how it is known again
CREATE TABLE IF NOT EXISTS project_identifiers (
  source_system text NOT NULL, external_id text NOT NULL, project_id uuid NOT NULL REFERENCES infrastructure_projects ON DELETE RESTRICT,
  first_seen timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (source_system, external_id));

-- B. companies
CREATE TABLE IF NOT EXISTS companies (
  company_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  official_company_name text NOT NULL, brand_name text, alternative_names text[] NOT NULL DEFAULT '{}',
  parent_company_id uuid REFERENCES companies ON DELETE RESTRICT,
  cin text, lei text, website text, headquarters text, country text, business_sector text, company_type text, listed_status text,
  nse_symbol text, bse_symbol text, isin text, company_description text,
  name_key text NOT NULL UNIQUE,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  CHECK (parent_company_id <> company_id),
  search tsvector GENERATED ALWAYS AS (to_tsvector('simple'::regconfig, official_company_name || ' ' || coalesce(brand_name,'') || ' ' || infra_words(alternative_names) || ' ' || coalesce(nse_symbol,'') || ' ' || coalesce(bse_symbol,''))) STORED
);
-- every spelling, brand and ticker, each belonging to one company
CREATE TABLE IF NOT EXISTS company_aliases (
  alias_key text PRIMARY KEY, alias text NOT NULL, company_id uuid NOT NULL REFERENCES companies ON DELETE RESTRICT,
  kind text NOT NULL DEFAULT 'spelling' CHECK (kind IN ('official','brand','spelling','former','ticker')), created_at timestamptz NOT NULL DEFAULT now());
-- members of joint ventures: these have several parents
CREATE TABLE IF NOT EXISTS company_links (
  parent_id uuid NOT NULL REFERENCES companies ON DELETE RESTRICT, child_id uuid NOT NULL REFERENCES companies ON DELETE RESTRICT,
  kind text NOT NULL CHECK (kind IN ('joint venture member','subsidiary')), share numeric(6,3), created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (parent_id, child_id, kind), CHECK (parent_id <> child_id));

-- E. sources (before the tables that point to them)
CREATE TABLE IF NOT EXISTS project_sources (
  source_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  project_id uuid REFERENCES infrastructure_projects ON DELETE RESTRICT, company_id uuid REFERENCES companies ON DELETE RESTRICT,
  source_name text NOT NULL, source_url text, document_title text, publication_date date, extraction_date timestamptz NOT NULL DEFAULT now(),
  source_type text NOT NULL, evidence_excerpt text, source_confidence text NOT NULL CHECK (source_confidence IN ('High','Medium','Low')),
  verification_status text NOT NULL DEFAULT 'Unverified' CHECK (verification_status IN ('Official source','Read by program','Verified','Unverified','Disputed')),
  source_key text NOT NULL UNIQUE, last_seen_at timestamptz NOT NULL DEFAULT now());

-- H. tenders
CREATE TABLE IF NOT EXISTS tenders (
  tender_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tender_reference_number text, project_id uuid REFERENCES infrastructure_projects ON DELETE RESTRICT, issuing_authority text, tender_title text,
  tender_value numeric(20,2), tender_currency text, publication_date date, submission_deadline date,
  awarded_company_id uuid REFERENCES companies ON DELETE RESTRICT, award_date date, tender_status text, source_url text,
  tender_key text NOT NULL UNIQUE, created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now());

-- D. contracts. project_id is empty when a company only says that it won orders, without naming the work.
CREATE TABLE IF NOT EXISTS contracts (
  contract_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  project_id uuid REFERENCES infrastructure_projects ON DELETE RESTRICT, tender_id uuid REFERENCES tenders ON DELETE RESTRICT,
  contract_name text, package_number text, awarding_authority text, winning_company_id uuid REFERENCES companies ON DELETE RESTRICT, consortium_details text,
  contract_value numeric(20,2), contract_currency text, contract_type text,
  award_date date, commencement_date date, contractual_completion_date date, revised_completion_date date, actual_completion_date date,
  contract_status text NOT NULL DEFAULT 'Awarded' CHECK (contract_status IN ('Awarded','Lowest bidder','In progress','Completed','Terminated','Replaced','Unknown')),
  source_document_id uuid REFERENCES project_sources ON DELETE RESTRICT,
  contract_key text NOT NULL UNIQUE, created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now());

-- C. which company does what in which project
CREATE TABLE IF NOT EXISTS project_company_relationships (
  relationship_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  project_id uuid NOT NULL REFERENCES infrastructure_projects ON DELETE RESTRICT, company_id uuid NOT NULL REFERENCES companies ON DELETE RESTRICT,
  company_role text NOT NULL CHECK (company_role IN ('Project developer','Project owner','EPC contractor','Civil contractor','Electrical contractor','Mechanical contractor','Technology provider','Equipment supplier',
    'Operator','Concessionaire','Joint venture partner','Consortium member','Subcontractor','Financing institution','Consultant','Contractor')),
  contract_id uuid REFERENCES contracts ON DELETE RESTRICT, package_name text,
  contract_value numeric(20,2), contract_currency text, contract_award_date date, contract_start_date date, contract_completion_date date,
  relationship_status text NOT NULL DEFAULT 'Active' CHECK (relationship_status IN ('Active','Completed','Lowest bidder','Terminated','Replaced','Unknown')),
  consortium_percentage numeric(6,3), evidence_source_id uuid NOT NULL REFERENCES project_sources ON DELETE RESTRICT,
  confidence_level text NOT NULL CHECK (confidence_level IN ('High','Medium','Low')), verification_status text NOT NULL DEFAULT 'Unverified',
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now());
CREATE UNIQUE INDEX IF NOT EXISTS pcr_once ON project_company_relationships (project_id, company_id, company_role, coalesce(contract_id, '00000000-0000-0000-0000-000000000000'::uuid));

-- F, G. history: rows are only ever added
CREATE TABLE IF NOT EXISTS project_history (
  history_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, project_id uuid NOT NULL REFERENCES infrastructure_projects ON DELETE RESTRICT,
  field_name text NOT NULL, previous_value text, new_value text, effective_date date, source_id uuid REFERENCES project_sources ON DELETE RESTRICT, change_reason text,
  recorded_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS company_history (
  history_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, company_id uuid NOT NULL REFERENCES companies ON DELETE RESTRICT,
  change_type text NOT NULL CHECK (change_type IN ('Name change','Parent change','Subsidiary','Merger or acquisition','Project association','Other')),
  field_name text, previous_value text, new_value text, related_company_id uuid REFERENCES companies ON DELETE RESTRICT, project_id uuid REFERENCES infrastructure_projects ON DELETE RESTRICT,
  effective_date date, source_id uuid REFERENCES project_sources ON DELETE RESTRICT, change_reason text, recorded_at timestamptz NOT NULL DEFAULT now());
CREATE OR REPLACE FUNCTION infra_keep() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'History is only added to, never changed or deleted'; END $$;
CREATE OR REPLACE TRIGGER project_history_keep BEFORE UPDATE OR DELETE ON project_history FOR EACH ROW EXECUTE FUNCTION infra_keep();
CREATE OR REPLACE TRIGGER company_history_keep BEFORE UPDATE OR DELETE ON company_history FOR EACH ROW EXECUTE FUNCTION infra_keep();

-- each collection run, and each part of a source that was read completely
CREATE TABLE IF NOT EXISTS ingestion_runs (
  run_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, source_system text NOT NULL, started_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz,
  records_read int NOT NULL DEFAULT 0, projects_new int NOT NULL DEFAULT 0, companies_new int NOT NULL DEFAULT 0, contracts_new int NOT NULL DEFAULT 0, changes int NOT NULL DEFAULT 0,
  skipped int NOT NULL DEFAULT 0, status text NOT NULL DEFAULT 'running', message text);
CREATE TABLE IF NOT EXISTS ingestion_parts (source_system text NOT NULL, part text NOT NULL, records int, finished_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (source_system, part));

-- indexes: foreign keys, dates, status, text
CREATE INDEX IF NOT EXISTS ip_key ON infrastructure_projects (name_key);
CREATE INDEX IF NOT EXISTS ip_status ON infrastructure_projects (project_status);
CREATE INDEX IF NOT EXISTS ip_sector_state ON infrastructure_projects (sector, state);
CREATE INDEX IF NOT EXISTS ip_state ON infrastructure_projects (state);
CREATE INDEX IF NOT EXISTS ip_award ON infrastructure_projects (award_date DESC NULLS LAST);
CREATE INDEX IF NOT EXISTS ip_complete ON infrastructure_projects (expected_completion_date);
CREATE INDEX IF NOT EXISTS ip_search ON infrastructure_projects USING gin (search);
CREATE INDEX IF NOT EXISTS ip_trgm ON infrastructure_projects USING gin (lower(official_project_name) gin_trgm_ops);
CREATE INDEX IF NOT EXISTS pi_project ON project_identifiers (project_id);
CREATE INDEX IF NOT EXISTS co_parent ON companies (parent_company_id);
CREATE INDEX IF NOT EXISTS co_search ON companies USING gin (search);
CREATE INDEX IF NOT EXISTS co_trgm ON companies USING gin (lower(official_company_name) gin_trgm_ops);
CREATE INDEX IF NOT EXISTS co_nse ON companies (nse_symbol);
CREATE INDEX IF NOT EXISTS co_bse ON companies (bse_symbol);
CREATE INDEX IF NOT EXISTS ca_company ON company_aliases (company_id);
CREATE INDEX IF NOT EXISTS ca_prefix ON company_aliases (alias_key text_pattern_ops);
CREATE INDEX IF NOT EXISTS ca_trgm ON company_aliases USING gin (alias_key gin_trgm_ops);
CREATE INDEX IF NOT EXISTS cl_child ON company_links (child_id);
CREATE INDEX IF NOT EXISTS ps_project ON project_sources (project_id);
CREATE INDEX IF NOT EXISTS ps_company ON project_sources (company_id);
CREATE INDEX IF NOT EXISTS te_project ON tenders (project_id);
CREATE INDEX IF NOT EXISTS te_ref ON tenders (tender_reference_number);
CREATE INDEX IF NOT EXISTS te_awarded ON tenders (awarded_company_id);
CREATE INDEX IF NOT EXISTS te_deadline ON tenders (submission_deadline);
CREATE INDEX IF NOT EXISTS ct_project ON contracts (project_id);
CREATE INDEX IF NOT EXISTS ct_company ON contracts (winning_company_id, award_date DESC);
CREATE INDEX IF NOT EXISTS ct_tender ON contracts (tender_id);
CREATE INDEX IF NOT EXISTS ct_source ON contracts (source_document_id);
CREATE INDEX IF NOT EXISTS ct_award ON contracts (award_date);
CREATE INDEX IF NOT EXISTS pcr_company ON project_company_relationships (company_id, company_role);
CREATE INDEX IF NOT EXISTS pcr_contract ON project_company_relationships (contract_id);
CREATE INDEX IF NOT EXISTS pcr_source ON project_company_relationships (evidence_source_id);
CREATE INDEX IF NOT EXISTS pcr_award ON project_company_relationships (contract_award_date);
CREATE INDEX IF NOT EXISTS ph_project ON project_history (project_id, effective_date);
CREATE INDEX IF NOT EXISTS ph_source ON project_history (source_id);
CREATE INDEX IF NOT EXISTS ch_company ON company_history (company_id);
CREATE INDEX IF NOT EXISTS ch_related ON company_history (related_company_id);
CREATE INDEX IF NOT EXISTS ch_project ON company_history (project_id);

-- views. Made anew each time, so that they can change.
DROP MATERIALIZED VIEW IF EXISTS company_summary;
DROP VIEW IF EXISTS company_all_projects, company_ongoing_projects, company_completed_projects, company_upcoming_projects, company_contract_awards, company_sector_exposure, company_geographic_exposure,
  project_all_companies, project_all_contracts, unidentified_project_contractors, project_state CASCADE;

-- what a project's status and dates mean today. An order of years ago, of which nothing was heard since, is not called ongoing.
CREATE VIEW project_state AS
SELECT p.project_id,
  CASE WHEN project_status IN ('Completed','Commissioned') THEN 'Completed'
       WHEN project_status = 'Under construction' THEN 'Ongoing'
       WHEN project_status = 'Awarded' AND coalesce(revised_completion_date, expected_completion_date, award_date + 1095) >= current_date THEN 'Ongoing'
       WHEN project_status IN ('Announced','Approved','Tender') THEN 'Upcoming'
       WHEN project_status IN ('On hold','Cancelled') THEN project_status
       ELSE 'Not known now' END AS phase,
  project_status NOT IN ('Completed','Commissioned','Cancelled','Unknown','Awarded')
    AND (revised_completion_date > expected_completion_date OR coalesce(revised_completion_date, expected_completion_date) < current_date) IS TRUE AS delayed,
  CASE state WHEN 'Assam' THEN 'Northeast' WHEN 'Arunachal Pradesh' THEN 'Northeast' WHEN 'Manipur' THEN 'Northeast' WHEN 'Meghalaya' THEN 'Northeast' WHEN 'Mizoram' THEN 'Northeast' WHEN 'Nagaland' THEN 'Northeast'
    WHEN 'Tripura' THEN 'Northeast' WHEN 'Sikkim' THEN 'Northeast' WHEN 'Northeast' THEN 'Northeast' END AS region
FROM infrastructure_projects p;

CREATE VIEW company_all_projects AS
SELECT r.relationship_id, r.company_id, c.official_company_name AS company, c.parent_company_id, r.project_id, p.official_project_name AS project, p.sector, p.subsector, p.state, p.district, s.region, r.company_role,
  coalesce(p.revised_project_cost, p.original_project_cost, p.total_investment) AS project_value, p.currency AS project_currency,
  r.contract_id, r.package_name, r.contract_value, r.contract_currency, r.contract_award_date AS award_date, p.actual_start_date, coalesce(p.revised_completion_date, p.expected_completion_date) AS expected_completion,
  p.project_status, s.phase, s.delayed, r.relationship_status, p.physical_progress, r.confidence_level, r.verification_status, r.evidence_source_id, x.source_name, x.source_url
FROM project_company_relationships r JOIN companies c USING (company_id) JOIN infrastructure_projects p USING (project_id) JOIN project_state s USING (project_id) JOIN project_sources x ON x.source_id = r.evidence_source_id;
CREATE VIEW company_ongoing_projects AS SELECT * FROM company_all_projects WHERE phase = 'Ongoing' AND relationship_status = 'Active';
CREATE VIEW company_completed_projects AS SELECT * FROM company_all_projects WHERE phase = 'Completed' OR relationship_status = 'Completed';
CREATE VIEW company_upcoming_projects AS SELECT * FROM company_all_projects WHERE phase = 'Upcoming' OR relationship_status = 'Lowest bidder';
CREATE VIEW company_contract_awards AS
SELECT k.winning_company_id AS company_id, c.official_company_name AS company, k.contract_id, k.contract_name, k.package_number, k.awarding_authority, k.consortium_details, k.contract_value, k.contract_currency, k.contract_type, k.award_date,
  extract(year FROM k.award_date)::int AS award_year, k.contractual_completion_date, k.contract_status, k.project_id, p.official_project_name AS project, p.sector, p.state, x.source_name, x.source_url
FROM contracts k JOIN companies c ON c.company_id = k.winning_company_id LEFT JOIN infrastructure_projects p USING (project_id) LEFT JOIN project_sources x ON x.source_id = k.source_document_id;
CREATE VIEW company_sector_exposure AS
SELECT company_id, company, coalesce(sector, 'Not known') AS sector, count(DISTINCT project_id) AS projects, count(DISTINCT contract_id) AS contracts,
  sum(contract_value) FILTER (WHERE contract_currency = 'INR') AS contract_value_inr, sum(contract_value) FILTER (WHERE contract_currency = 'USD') AS contract_value_usd
FROM company_all_projects GROUP BY 1, 2, 3;
CREATE VIEW company_geographic_exposure AS
SELECT company_id, company, coalesce(state, 'Not known') AS state, max(region) AS region, count(DISTINCT project_id) AS projects, count(DISTINCT contract_id) AS contracts,
  sum(contract_value) FILTER (WHERE contract_currency = 'INR') AS contract_value_inr, sum(contract_value) FILTER (WHERE contract_currency = 'USD') AS contract_value_usd
FROM company_all_projects GROUP BY 1, 2, 3;
CREATE VIEW project_all_companies AS
SELECT r.project_id, p.official_project_name AS project, r.company_id, c.official_company_name AS company, pa.official_company_name AS parent_company, r.company_role, r.package_name, r.contract_id, r.contract_value, r.contract_currency,
  r.contract_award_date, r.contract_completion_date, r.relationship_status, r.consortium_percentage, r.confidence_level, r.verification_status, r.evidence_source_id, x.source_name, x.source_url
FROM project_company_relationships r JOIN infrastructure_projects p USING (project_id) JOIN companies c USING (company_id) LEFT JOIN companies pa ON pa.company_id = c.parent_company_id JOIN project_sources x ON x.source_id = r.evidence_source_id;
CREATE VIEW project_all_contracts AS
SELECT k.project_id, p.official_project_name AS project, k.contract_id, k.contract_name, k.package_number, k.awarding_authority, c.official_company_name AS winning_company, k.consortium_details, k.contract_value, k.contract_currency, k.contract_type,
  k.award_date, k.commencement_date, k.contractual_completion_date, k.revised_completion_date, k.actual_completion_date, k.contract_status, t.tender_reference_number, x.source_name, x.source_url
FROM contracts k JOIN infrastructure_projects p USING (project_id) LEFT JOIN companies c ON c.company_id = k.winning_company_id LEFT JOIN tenders t ON t.tender_id = k.tender_id LEFT JOIN project_sources x ON x.source_id = k.source_document_id;
CREATE VIEW unidentified_project_contractors AS
SELECT p.project_id, p.official_project_name AS project, p.sector, p.subsector, p.state, p.project_owner, coalesce(p.revised_project_cost, p.original_project_cost, p.total_investment) AS project_value, p.currency, p.project_status, s.phase,
  p.physical_progress, coalesce(p.revised_completion_date, p.expected_completion_date) AS expected_completion, p.last_verified_at
FROM infrastructure_projects p JOIN project_state s USING (project_id)
WHERE NOT EXISTS (SELECT 1 FROM project_company_relationships r WHERE r.project_id = p.project_id AND r.relationship_status NOT IN ('Replaced','Terminated','Lowest bidder')
  AND r.company_role IN ('EPC contractor','Civil contractor','Electrical contractor','Mechanical contractor','Technology provider','Equipment supplier','Concessionaire','Operator','Joint venture partner','Consortium member','Subcontractor','Contractor'));

-- kept ready for the search box and the first lines of a profile; renewed after each collection
CREATE MATERIALIZED VIEW company_summary AS
SELECT c.company_id, count(DISTINCT v.project_id) AS projects, count(DISTINCT v.project_id) FILTER (WHERE v.phase = 'Ongoing') AS ongoing, count(DISTINCT v.project_id) FILTER (WHERE v.phase = 'Completed') AS completed,
  count(DISTINCT v.project_id) FILTER (WHERE v.phase = 'Upcoming') AS upcoming, count(DISTINCT v.project_id) FILTER (WHERE v.delayed) AS delayed,
  (SELECT count(*) FROM contracts k WHERE k.winning_company_id = c.company_id) AS contracts
FROM companies c LEFT JOIN company_all_projects v USING (company_id) GROUP BY 1;
CREATE UNIQUE INDEX company_summary_id ON company_summary (company_id);
