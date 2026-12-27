import argparse
import os

import uvicorn

p = argparse.ArgumentParser(prog="app", description="Run the 3D home web app.")
p.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8765)))
p.add_argument("--host", default=os.environ.get("HOST", "0.0.0.0"), help="0.0.0.0 lets phones on the same Wi-Fi open it")
a = p.parse_args()
uvicorn.run("app.server:app", host=a.host, port=a.port, log_level="info")
