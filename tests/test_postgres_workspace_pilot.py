
"""Sprint 14B static/route checks; live RLS validation remains separate."""

from pathlib import Path
import os
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def test_pilot_schema_retains_existing_rls():
    sql = (ROOT / "postgres/003_workspace_pilot.sql").read_text()
    assert "ALTER TABLE tenant_app.cases" in sql
    assert "DISABLE ROW LEVEL SECURITY" not in sql
    assert "BYPASSRLS" in sql


def test_pilot_requires_explicit_opt_in():
    env = dict(os.environ)
    env.pop("IMMIGRATION_PG_PILOT_ENABLED", None)

    output = subprocess.check_output(
        [
            sys.executable,
            "-c",
            'from app.main import app; print(any(p.startswith("/v1/postgres-pilot") for p in app.openapi()["paths"]))',
        ],
        cwd=ROOT,
        env=env,
        text=True,
    )

    assert output.strip() == "False"


def test_pilot_registers_when_enabled():
    env = dict(os.environ, IMMIGRATION_PG_PILOT_ENABLED="1")

    output = subprocess.check_output(
        [
            sys.executable,
            "-c",
            'from app.main import app; print(sorted(p for p in app.openapi()["paths"] if p.startswith("/v1/postgres-pilot")))',
        ],
        cwd=ROOT,
        env=env,
        text=True,
    )

    assert "/v1/postgres-pilot/cases" in output
    assert "/v1/postgres-pilot/cases/{case_id}/assessments" in output


def test_pilot_uses_authenticated_tenant_and_rls_adapter():
    src = (ROOT / "app/postgres_workspace.py").read_text()
    assert "identity['tenant_id']" in src
    assert "tenant_transaction(_tenant(identity))" in src
    assert "SET ROLE" not in src
