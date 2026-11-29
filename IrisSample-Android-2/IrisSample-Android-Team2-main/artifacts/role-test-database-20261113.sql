-- IrisSample PostgreSQL role test database - 2026-11-13
-- Restore into a NEW EMPTY PostgreSQL 15+ database with pgvector available.
-- This file includes schema, selected QA fixtures, seed accounts and Alembic revision.
-- It is a PostgreSQL server database, not an Android SQLite database.
--
-- Test logins:
-- admin@hkdn.edu.vn              / admin123     / SUPER_ADMIN (seed)
-- lecturer@hkdn.edu.vn           / lecturer123  / ADMIN (seed)
-- qa6d610dcasa@example.invalid   / QaRoleTest99! / SUPER_ADMIN
-- qa6d610dcaad@example.invalid   / QaRoleTest99! / ADMIN, assigned QA6D610DCAOWN
-- qa6d610dcaot@example.invalid   / QaRoleTest99! / ADMIN, assigned QA6D610DCAOTHER
-- qa6d610dcaesc@example.invalid  / QaRoleTest99! / SUPER_ADMIN created by ADMIN in authorization test
--
-- The ESC account records an observed authorization gap; this dataset does not
-- imply that server role checks are secure. These are local test credentials.
--
-- Docker / Bash example (create the destination database first):
-- docker exec hkdn_postgres createdb -U postgres attendance_role_test
-- docker exec -i hkdn_postgres psql -U postgres -d attendance_role_test -v ON_ERROR_STOP=1 < role-test-database-20261113.sql
--
--
-- PostgreSQL database dump
--

\restrict tCq9Q90FDiz8sgTLrEhCc6Sc84bkv9MZVVHT8LLID3X9FonTOoqQagGNAxdySkE

-- Dumped from database version 15.20 (Debian 15.20-1.pgdg13+1)
-- Dumped by pg_dump version 15.20 (Debian 15.20-1.pgdg13+1)

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: vector; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;


--
-- Name: EXTENSION vector; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION vector IS 'vector data type and ivfflat and hnsw access methods';


--
-- Name: bump_sync_metadata(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.bump_sync_metadata() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
    BEGIN
        IF TG_OP = 'INSERT' THEN
            IF NEW.seq IS NULL THEN
                NEW.seq := nextval('global_sync_seq');
            ELSE
                PERFORM setval('global_sync_seq', GREATEST(NEW.seq, COALESCE((SELECT last_value FROM global_sync_seq WHERE is_called), 0)), true);
            END IF;
            IF NEW.updated_at IS NULL THEN
                NEW.updated_at := CURRENT_TIMESTAMP;
            END IF;
        ELSIF TG_OP = 'UPDATE' THEN
            NEW.seq := nextval('global_sync_seq');
            IF NEW.seq <= OLD.seq THEN
                NEW.seq := OLD.seq + 1;
                PERFORM setval('global_sync_seq', NEW.seq, true);
            END IF;
            IF NEW.updated_at IS NULL OR NEW.updated_at = OLD.updated_at THEN
                NEW.updated_at := CURRENT_TIMESTAMP;
            END IF;
        END IF;
        RETURN NEW;
    END;
    $$;


--
-- Name: global_sync_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.global_sync_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: admin; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.admin (
    admin_id character varying(255) NOT NULL,
    email character varying(255) NOT NULL,
    password character varying(255) NOT NULL,
    full_name character varying(255) NOT NULL,
    date_of_birth character varying(50),
    phone character varying(50),
    gender character varying(50),
    photo_path text,
    description text,
    role character varying(50) DEFAULT 'ADMIN'::character varying NOT NULL,
    admin_code character varying(100),
    reset_token character varying(255),
    expire_at bigint,
    is_first_login integer DEFAULT 1,
    has_iris integer DEFAULT 0,
    face_embedding public.vector(192),
    uuid character varying(255) NOT NULL,
    updated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    deleted_at timestamp without time zone,
    seq bigint DEFAULT nextval('public.global_sync_seq'::regclass) NOT NULL
);


--
-- Name: alembic_version; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.alembic_version (
    version_num character varying(32) NOT NULL
);


--
-- Name: checkin_history; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.checkin_history (
    checkin_id integer NOT NULL,
    student_id character varying(255),
    subject_id character varying(255),
    checkin_time character varying(50),
    checkin_date character varying(50),
    uuid character varying(255) NOT NULL,
    updated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    deleted_at timestamp without time zone,
    seq bigint DEFAULT nextval('public.global_sync_seq'::regclass) NOT NULL
);


--
-- Name: checkin_history_checkin_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.checkin_history_checkin_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: checkin_history_checkin_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.checkin_history_checkin_id_seq OWNED BY public.checkin_history.checkin_id;


--
-- Name: email_recipients; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.email_recipients (
    email_id integer NOT NULL,
    subject_id character varying(255) NOT NULL,
    email_address character varying(255) NOT NULL,
    recipient_name character varying(255),
    added_date character varying(50),
    is_selected boolean DEFAULT true,
    uuid character varying(255) NOT NULL,
    updated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    deleted_at timestamp without time zone,
    seq bigint DEFAULT nextval('public.global_sync_seq'::regclass) NOT NULL
);


--
-- Name: email_recipients_email_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.email_recipients_email_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: email_recipients_email_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.email_recipients_email_id_seq OWNED BY public.email_recipients.email_id;


--
-- Name: enrollments; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.enrollments (
    student_id character varying(255) NOT NULL,
    subject_id character varying(255) NOT NULL,
    enrollment_status character varying(50),
    uuid character varying(255) NOT NULL,
    updated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    deleted_at timestamp without time zone,
    seq bigint DEFAULT nextval('public.global_sync_seq'::regclass) NOT NULL
);


--
-- Name: students; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.students (
    student_id character varying(255) NOT NULL,
    full_name character varying(255),
    email character varying(255),
    phone character varying(50),
    photo_path text,
    checkin_password character varying(255),
    face_embedding public.vector(192),
    uuid character varying(255) NOT NULL,
    updated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    deleted_at timestamp without time zone,
    seq bigint DEFAULT nextval('public.global_sync_seq'::regclass) NOT NULL
);


--
-- Name: subjects; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.subjects (
    subject_id character varying(255) NOT NULL,
    subject_name character varying(255) NOT NULL,
    time_slot character varying(255),
    created_by character varying(255),
    instructor_id character varying(255),
    subject_status character varying(50) DEFAULT 'UNASSIGNED'::character varying NOT NULL,
    created_at character varying(50),
    semester_start_date character varying(50),
    semester_end_date character varying(50),
    uuid character varying(255) NOT NULL,
    updated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    deleted_at timestamp without time zone,
    seq bigint DEFAULT nextval('public.global_sync_seq'::regclass) NOT NULL
);


--
-- Name: checkin_history checkin_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.checkin_history ALTER COLUMN checkin_id SET DEFAULT nextval('public.checkin_history_checkin_id_seq'::regclass);


--
-- Name: email_recipients email_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_recipients ALTER COLUMN email_id SET DEFAULT nextval('public.email_recipients_email_id_seq'::regclass);


--
-- Name: admin admin_email_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.admin
    ADD CONSTRAINT admin_email_key UNIQUE (email);


--
-- Name: admin admin_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.admin
    ADD CONSTRAINT admin_pkey PRIMARY KEY (admin_id);


--
-- Name: admin admin_seq_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.admin
    ADD CONSTRAINT admin_seq_key UNIQUE (seq);


--
-- Name: admin admin_uuid_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.admin
    ADD CONSTRAINT admin_uuid_key UNIQUE (uuid);


--
-- Name: alembic_version alembic_version_pkc; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.alembic_version
    ADD CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num);


--
-- Name: checkin_history checkin_history_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.checkin_history
    ADD CONSTRAINT checkin_history_pkey PRIMARY KEY (checkin_id);


--
-- Name: checkin_history checkin_history_seq_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.checkin_history
    ADD CONSTRAINT checkin_history_seq_key UNIQUE (seq);


--
-- Name: checkin_history checkin_history_uuid_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.checkin_history
    ADD CONSTRAINT checkin_history_uuid_key UNIQUE (uuid);


--
-- Name: email_recipients email_recipients_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_recipients
    ADD CONSTRAINT email_recipients_pkey PRIMARY KEY (email_id);


--
-- Name: email_recipients email_recipients_seq_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_recipients
    ADD CONSTRAINT email_recipients_seq_key UNIQUE (seq);


--
-- Name: email_recipients email_recipients_uuid_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_recipients
    ADD CONSTRAINT email_recipients_uuid_key UNIQUE (uuid);


--
-- Name: enrollments enrollments_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.enrollments
    ADD CONSTRAINT enrollments_pkey PRIMARY KEY (student_id, subject_id);


--
-- Name: enrollments enrollments_seq_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.enrollments
    ADD CONSTRAINT enrollments_seq_key UNIQUE (seq);


--
-- Name: enrollments enrollments_uuid_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.enrollments
    ADD CONSTRAINT enrollments_uuid_key UNIQUE (uuid);


--
-- Name: students students_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.students
    ADD CONSTRAINT students_pkey PRIMARY KEY (student_id);


--
-- Name: students students_seq_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.students
    ADD CONSTRAINT students_seq_key UNIQUE (seq);


--
-- Name: students students_uuid_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.students
    ADD CONSTRAINT students_uuid_key UNIQUE (uuid);


--
-- Name: subjects subjects_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.subjects
    ADD CONSTRAINT subjects_pkey PRIMARY KEY (subject_id);


--
-- Name: subjects subjects_seq_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.subjects
    ADD CONSTRAINT subjects_seq_key UNIQUE (seq);


--
-- Name: subjects subjects_uuid_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.subjects
    ADD CONSTRAINT subjects_uuid_key UNIQUE (uuid);


--
-- Name: email_recipients unique_subject_email; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_recipients
    ADD CONSTRAINT unique_subject_email UNIQUE (subject_id, email_address);


--
-- Name: ix_admin_seq; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_admin_seq ON public.admin USING btree (seq);


--
-- Name: ix_checkin_history_seq; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_checkin_history_seq ON public.checkin_history USING btree (seq);


--
-- Name: ix_email_recipients_seq; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_email_recipients_seq ON public.email_recipients USING btree (seq);


--
-- Name: ix_enrollments_seq; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_enrollments_seq ON public.enrollments USING btree (seq);


--
-- Name: ix_students_seq; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_students_seq ON public.students USING btree (seq);


--
-- Name: ix_subjects_seq; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_subjects_seq ON public.subjects USING btree (seq);


--
-- Name: admin trg_admin_sync_metadata; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_admin_sync_metadata BEFORE INSERT OR UPDATE ON public.admin FOR EACH ROW EXECUTE FUNCTION public.bump_sync_metadata();


--
-- Name: checkin_history trg_checkin_history_sync_metadata; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_checkin_history_sync_metadata BEFORE INSERT OR UPDATE ON public.checkin_history FOR EACH ROW EXECUTE FUNCTION public.bump_sync_metadata();


--
-- Name: email_recipients trg_email_recipients_sync_metadata; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_email_recipients_sync_metadata BEFORE INSERT OR UPDATE ON public.email_recipients FOR EACH ROW EXECUTE FUNCTION public.bump_sync_metadata();


--
-- Name: enrollments trg_enrollments_sync_metadata; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_enrollments_sync_metadata BEFORE INSERT OR UPDATE ON public.enrollments FOR EACH ROW EXECUTE FUNCTION public.bump_sync_metadata();


--
-- Name: students trg_students_sync_metadata; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_students_sync_metadata BEFORE INSERT OR UPDATE ON public.students FOR EACH ROW EXECUTE FUNCTION public.bump_sync_metadata();


--
-- Name: subjects trg_subjects_sync_metadata; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_subjects_sync_metadata BEFORE INSERT OR UPDATE ON public.subjects FOR EACH ROW EXECUTE FUNCTION public.bump_sync_metadata();


--
-- Name: checkin_history checkin_history_student_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.checkin_history
    ADD CONSTRAINT checkin_history_student_id_fkey FOREIGN KEY (student_id) REFERENCES public.students(student_id) ON DELETE CASCADE;


--
-- Name: checkin_history checkin_history_subject_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.checkin_history
    ADD CONSTRAINT checkin_history_subject_id_fkey FOREIGN KEY (subject_id) REFERENCES public.subjects(subject_id) ON DELETE CASCADE;


--
-- Name: email_recipients email_recipients_subject_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_recipients
    ADD CONSTRAINT email_recipients_subject_id_fkey FOREIGN KEY (subject_id) REFERENCES public.subjects(subject_id) ON DELETE CASCADE;


--
-- Name: enrollments enrollments_student_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.enrollments
    ADD CONSTRAINT enrollments_student_id_fkey FOREIGN KEY (student_id) REFERENCES public.students(student_id) ON DELETE CASCADE;


--
-- Name: enrollments enrollments_subject_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.enrollments
    ADD CONSTRAINT enrollments_subject_id_fkey FOREIGN KEY (subject_id) REFERENCES public.subjects(subject_id) ON DELETE CASCADE;


--
-- Name: subjects subjects_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.subjects
    ADD CONSTRAINT subjects_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.admin(admin_id) ON DELETE SET NULL;


--
-- Name: subjects subjects_instructor_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.subjects
    ADD CONSTRAINT subjects_instructor_id_fkey FOREIGN KEY (instructor_id) REFERENCES public.admin(admin_id) ON DELETE SET NULL;


--
-- PostgreSQL database dump complete
--

\unrestrict tCq9Q90FDiz8sgTLrEhCc6Sc84bkv9MZVVHT8LLID3X9FonTOoqQagGNAxdySkE

BEGIN;
SET session_replication_role = replica;
COPY public.admin (admin_id, email, password, full_name, date_of_birth, phone, gender, photo_path, description, role, admin_code, reset_token, expire_at, is_first_login, has_iris, face_embedding, uuid, updated_at, deleted_at, seq) FROM stdin;
ADM_001	lecturer@hkdn.edu.vn	a4c3fcb625ccf255765afd5e3548839e8a2de6c587d7125dfba735dda69dbe22	Giảng Viên Mẫu	\N	0909876543	Nam	\N	\N	ADMIN	GV001	\N	\N	0	0	\N	00000000-0000-4000-8000-000000000002	2026-11-13 16:12:37.589164	\N	66
QA6D610DCAAD	qa6d610dcaad@example.invalid	9eed53624275f1a86b35fbd325cc50fdb4f3645dacd6be9ca218f10209669985	QA Teacher	\N	\N	\N	\N	\N	ADMIN	\N	\N	\N	0	0	\N	1a5cea4e-69c1-4abc-a075-c0e4711e36c8	2026-11-13 16:24:18.068	\N	68
QA6D610DCAESC	qa6d610dcaesc@example.invalid	9eed53624275f1a86b35fbd325cc50fdb4f3645dacd6be9ca218f10209669985	QA role boundary test	\N	\N	\N	\N	\N	SUPER_ADMIN	\N	\N	\N	0	0	\N	2c320ea8-31ee-46fd-b6f1-db96d6e8e294	2026-11-13 16:24:22.866	\N	81
QA6D610DCAOT	qa6d610dcaot@example.invalid	9eed53624275f1a86b35fbd325cc50fdb4f3645dacd6be9ca218f10209669985	QA Other Teacher	\N	\N	\N	\N	\N	ADMIN	\N	\N	\N	0	0	\N	200cd2ee-4e60-4579-84dc-51bd611a734a	2026-11-13 16:24:18.242	\N	69
QA6D610DCASA	qa6d610dcasa@example.invalid	9eed53624275f1a86b35fbd325cc50fdb4f3645dacd6be9ca218f10209669985	QA Super Admin	\N	\N	\N	\N	\N	SUPER_ADMIN	\N	\N	\N	0	0	\N	5b635601-4eb8-4024-a1ec-a447473eee51	2026-11-13 16:22:56.731	\N	67
SADM_001	admin@hkdn.edu.vn	240be518fabd2724ddb6f04eeb1da5967448d7e831c08c8fa822809f74c720a9	Quản Trị Viên Hệ Thống (Super Admin)	\N	0901234567	Nam	\N	\N	SUPER_ADMIN	SADM001	\N	\N	0	0	\N	00000000-0000-4000-8000-000000000001	2026-11-13 16:12:37.589164	\N	65
\.
COPY public.subjects (subject_id, subject_name, time_slot, created_by, instructor_id, subject_status, created_at, semester_start_date, semester_end_date, uuid, updated_at, deleted_at, seq) FROM stdin;
QA6D610DCAOTHER	QA6D610DCA Other Teacher EDITED by ADMIN	\N	QA6D610DCASA	QA6D610DCAOT	ASSIGNED	\N	\N	\N	9b848aef-81bc-4f1f-be42-93f736dfa404	2026-11-13 16:24:18.646	\N	76
QA6D610DCAOWN	QA6D610DCA Teacher Own	\N	QA6D610DCASA	QA6D610DCAAD	ASSIGNED	\N	\N	\N	626bda90-ecf2-48f1-acda-061cb54a76f7	2026-11-13 16:24:18.535	\N	70
\.
COPY public.students (student_id, full_name, email, phone, photo_path, checkin_password, face_embedding, uuid, updated_at, deleted_at, seq) FROM stdin;
QA6D610DCAIAD	QA6D610DCA Imported ADMIN	\N	\N	\N	\N	\N	27db2870-a3a5-400f-bb4c-def9b7980746	2026-11-13 16:24:22.784382	\N	79
QA6D610DCAISA	QA6D610DCA Imported SUPER_ADMIN	\N	\N	\N	\N	\N	0a77b3ee-9056-4d48-8be4-c12e0ea3bc69	2026-11-13 16:24:21.495458	\N	77
QA6D610DCAS	QA6D610DCA Student	qa6d610dcas@example.invalid	\N	\N	\N	\N	5fcb06fd-e231-457a-af45-2566a5219c23	2026-11-13 16:24:18.571	\N	72
\.
COPY public.enrollments (student_id, subject_id, enrollment_status, uuid, updated_at, deleted_at, seq) FROM stdin;
QA6D610DCAIAD	QA6D610DCAOWN	Not Enrolled	885cda96-3742-4231-8780-51c4ebf45030	2026-11-13 16:24:22.784382	\N	80
QA6D610DCAISA	QA6D610DCAOWN	Not Enrolled	62965c7a-7063-400e-a9d8-2401cabceb0b	2026-11-13 16:24:21.495458	\N	78
QA6D610DCAS	QA6D610DCAOWN	ENROLLED	40ed27b6-3cea-4499-9946-24484dca14be	2026-11-13 16:24:18.585	\N	73
\.
COPY public.checkin_history (checkin_id, student_id, subject_id, checkin_time, checkin_date, uuid, updated_at, deleted_at, seq) FROM stdin;
1	QA6D610DCAS	QA6D610DCAOWN	08:00:00	13/11/2026	f4ac79d0-bd43-4a54-a64d-efc5e68570b9	2026-11-13 16:24:18.601	\N	74
\.
COPY public.email_recipients (email_id, subject_id, email_address, recipient_name, added_date, is_selected, uuid, updated_at, deleted_at, seq) FROM stdin;
1	QA6D610DCAOWN	qa6d610dcar@example.invalid	QA recipient	\N	f	73de6a75-2cb9-41ea-89c3-bb63bede9190	2026-11-13 16:24:18.617	\N	75
\.
COPY public.alembic_version (version_num) FROM stdin;
041651200e8e
\.
SET session_replication_role = origin;
SELECT pg_catalog.setval('public.global_sync_seq', GREATEST(1,(SELECT MAX(seq) FROM (SELECT seq FROM public.admin UNION ALL SELECT seq FROM public.subjects UNION ALL SELECT seq FROM public.students UNION ALL SELECT seq FROM public.enrollments UNION ALL SELECT seq FROM public.checkin_history UNION ALL SELECT seq FROM public.email_recipients) AS all_seq)), true);
SELECT pg_catalog.setval(pg_get_serial_sequence('public.checkin_history','checkin_id'), COALESCE((SELECT MAX(checkin_id) FROM public.checkin_history),1), EXISTS(SELECT 1 FROM public.checkin_history));
SELECT pg_catalog.setval(pg_get_serial_sequence('public.email_recipients','email_id'), COALESCE((SELECT MAX(email_id) FROM public.email_recipients),1), EXISTS(SELECT 1 FROM public.email_recipients));
COMMIT;
