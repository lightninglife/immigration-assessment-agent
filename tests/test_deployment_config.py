from pathlib import Path
import os
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]

def test_docker_runs_as_nonroot_and_has_healthcheck():
    docker = (ROOT / 'Dockerfile').read_text()
    assert 'USER appuser' in docker
    assert 'HEALTHCHECK' in docker
    assert '--no-access-log' in docker

def test_compose_exposes_only_loopback_and_has_security_guards():
    compose = (ROOT / 'compose.yaml').read_text()
    assert '127.0.0.1:8002:8000' in compose
    assert 'no-new-privileges:true' in compose
    assert 'read_only: true' in compose
    assert 'cap_drop:' in compose
    assert 'IMMIGRATION_ENV: development' in compose

def test_dockerignore_excludes_sensitive_local_data():
    ignore = (ROOT / '.dockerignore').read_text().splitlines()
    for pattern in ('data/', '.env', '*.sqlite*', 'backups/', '.git'):
        assert pattern in ignore

def test_production_environment_is_rejected():
    env = dict(os.environ, IMMIGRATION_ENV='production')
    result = subprocess.run([sys.executable, '-c', 'import app.main'], cwd=ROOT, env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert 'Production deployment is intentionally blocked' in result.stderr

def test_local_healthcheck_script_refuses_nonloopback_url():
    env = dict(os.environ, IMMIGRATION_HEALTH_URL='http://example.com/health')
    result = subprocess.run([sys.executable, 'scripts/verify_local_deployment.py'], cwd=ROOT, env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert 'Only loopback' in (result.stdout + result.stderr)
