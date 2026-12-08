#!/usr/bin/env bash
# Run from repository root. No external services or production credentials.
set -euo pipefail
unset GOOGLE_CREDENTIALS EIA_API_KEY FRED_API_KEY
export PYTHONDONTWRITEBYTECODE=1
python -VV
uname -a
python -m pip check
python -m unittest discover -s tests
if command -v node >/dev/null; then
  for source in .streamlit/*.js; do
    case "$source" in
      */exchange-viewport.js)
        { printf '(() => {\n'; cat "$source"; printf '\n})();\n'; } | node --check ;;
      *) node --input-type=module --check < "$source" ;;
    esac
  done
fi
python - <<'PY'
import json
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

address = "http://127.0.0.1:18765"
command = [
    sys.executable, "-m", "streamlit", "run", "Dashboard.py",
    "--server.headless=true", "--server.address=127.0.0.1",
    "--server.port=18765", "--server.enableAgentApi=true",
    "--browser.gatherUsageStats=false", "--server.fileWatcherType=none",
]
with tempfile.TemporaryFile(mode="w+") as log:
    server = subprocess.Popen(command, stdout=log, stderr=log)
    try:
        for _ in range(100):
            if server.poll() is not None:
                raise RuntimeError("Streamlit exited during startup.")
            try:
                with urlopen(address + "/_stcore/health", timeout=1) as health:
                    if health.read() == b"ok":
                        break
            except URLError:
                time.sleep(.1)
        else:
            raise RuntimeError("Streamlit health check timed out.")
        request = Request(address + "/_stcore/agent/interact", data=b"{}",
                          headers={"Content-Type": "application/json"})
        with urlopen(request, timeout=30) as response:
            result = json.load(response)
        assert result["status"] == "ready", result["status"]
        assert any(action.get("key") == "correlation_method" for action in result["actions"])
        assert any(action.get("key") == "run_forecast" for action in result["actions"])
        print("Streamlit health and agent snapshot passed.")
    except Exception:
        log.seek(0)
        sys.stderr.write(log.read())
        raise
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()
PY
