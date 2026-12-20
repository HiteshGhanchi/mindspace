"""The Lambda entry points must import using only the packaged dependencies. Blocks every package the Lambda zip does not
ship (redis, uvicorn, cv2, imagehash, anthropic, scipy, matplotlib, tiktoken) and imports all three handlers."""
import subprocess
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_handlers_import_without_unpackaged_dependencies():
    code = textwrap.dedent("""
        import sys
        BLOCK = {"redis", "uvicorn", "cv2", "imagehash", "anthropic", "scipy", "matplotlib", "tiktoken", "pywt"}
        class Blocker:
            def find_spec(self, name, path=None, target=None):
                if name.split(".")[0] in BLOCK:
                    raise ModuleNotFoundError(f"blocked (not in the Lambda package): {name}")
        sys.meta_path.insert(0, Blocker())
        import handlers.api, handlers.event_writer, handlers.photo_intake, handlers.stage
        print("imports ok")
    """)
    env = {"ENV": "cloud", "DATABASE_URL": "postgresql://u:p@ep-x-pooler.ap-southeast-1.aws.neon.tech/neondb?sslmode=require",
           "ANTHROPIC_API_KEY": "test-not-a-key", "PATH": "/usr/bin:/bin", "HOME": "/tmp", "PYTHONPATH": str(ROOT)}
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd="/tmp", env={**env, "VIRTUAL_ENV": ""})
    assert r.returncode == 0 and "imports ok" in r.stdout, r.stderr[-800:]
