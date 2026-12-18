"""Check local deployment without credentials or applicant data."""
import json
import os
import urllib.error
import urllib.request

url = os.environ.get('IMMIGRATION_HEALTH_URL', 'http://127.0.0.1:8001/health')
if not url.startswith('http://127.0.0.1:'):
    raise SystemExit('Only loopback HTTP health checks are supported by this local verification script')
try:
    with urllib.request.urlopen(url, timeout=5) as response:
        body = json.load(response)
        if response.status != 200 or body.get('status') != 'ok':
            raise SystemExit(f'Unexpected health response: {body}')
        print('PASS: local health endpoint returned HTTP 200 and status ok')
except (urllib.error.URLError, TimeoutError) as exc:
    raise SystemExit(f'FAIL: cannot reach {url}: {exc}') from exc
