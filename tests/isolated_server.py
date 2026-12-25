import sys
import tempfile
from pathlib import Path
from team_memory.library import Library
from team_memory.evidence import Originals
from tests.test_evidence import make_project
from server import Server
with tempfile.TemporaryDirectory() as d:
    lib=Library(Path(d)/'test.sqlite3')
    lib.seed()
    files=Originals(make_project(d), sys.argv[1] if len(sys.argv)>1 else 'member')
    with Server(lib,0,files) as app:
        print(app.url,flush=True)
        while not app.stopping: app.handle_request()
