"""Launch the load test with an isolated PostgreSQL server using Python 3.12."""
from pathlib import Path
import subprocess
import sys
from tempfile import mkdtemp
import pgserver

if __name__ == "__main__":
    server = pgserver.get_server(Path(mkdtemp()), cleanup_mode="delete")
    app_python = Path(sys.argv[1]).resolve(strict=True)
    args = [str(app_python), "-B", str(Path(__file__).with_name("run_load.py")),
            "--pg-child", *sys.argv[2:]]
    result = subprocess.run(args, input=server.get_uri(), text=True)
    raise SystemExit(result.returncode)
