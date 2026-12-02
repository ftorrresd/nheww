-- Runs once, when the local Postgres volume is first created.
-- A separate database for the test suite, so tests never touch your local chat data.
CREATE DATABASE nheww_test OWNER nheww;
