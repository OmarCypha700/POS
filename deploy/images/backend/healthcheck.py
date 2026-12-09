"""Container health check (step 8.1): GET /readyz on the local gunicorn, using the first
allowed host name so Django accepts the request. Exit 0 when ready, 1 otherwise."""

import http.client
import os
import sys


def main():
    host = (os.environ.get("ALLOWED_HOSTS", "localhost").split(",")[0] or "localhost").strip()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", 8000, timeout=4)
        conn.request("GET", "/readyz", headers={"Host": host})
        ok = conn.getresponse().status == 200
    except OSError:
        ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
