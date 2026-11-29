"""Start the bundled gateway with an internal token shared only with FastAPI."""

import os
import secrets
import sys
import tempfile
from pathlib import Path


if __name__ == "__main__":
    path = Path("/run/nagrik-gateway/token")
    token = "sk-" + secrets.token_hex(32)
    # Atomic replacement lets the backend read the complete token after a gateway restart.
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as temp:
        temp.write(token)
    os.replace(temp.name, path)
    os.environ["LITELLM_MASTER_KEY"] = token
    entrypoint = "/app/docker-entrypoint.sh"
    os.execv(entrypoint, [entrypoint, *sys.argv[1:]])
