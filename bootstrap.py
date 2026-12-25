"""Resolve dependencies from the pinned upstream sources without editing them."""
from pathlib import Path
import subprocess
import tomllib

root = Path(__file__).resolve().parent
req = []
for repo in ('dlt-quickbooks', 'xerotrust'):
    project = root/'upstream'/repo/'pyproject.toml'
    req.extend(tomllib.loads(project.read_text())['project']['dependencies'])
lock = root/'connectors.lock'
if not lock.exists():
    subprocess.run(['uv','pip','compile','--python-version','3.13','-','-o',str(lock)],
                   input='\n'.join(req+['dlt==1.28.1','requests-mock']), text=True,check=True)
subprocess.run(['uv','venv','--python','3.13','--allow-existing','.venv'],cwd=root,check=True)
subprocess.run(['uv','pip','install','-r',str(lock)],cwd=root,check=True)
