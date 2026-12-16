"""Start the web app with the Waitress production server.

    python3 src/server.py

Open http://<hostname>.local:5000 on a computer, or
http://<hostname>.local:5000/control on the phone.
"""

import socket

from waitress import serve

import config
from app import create_app


def main():
    app = create_app()
    host = socket.gethostname()
    print(f"RF Coverage web app on http://{host}.local:{config.PORT}  (phone: /control)")
    if not config.control_token():
        print("WARNING: RF_CONTROL_TOKEN is not set - recording cannot be started from the app.")
    serve(app, host=config.HOST, port=config.PORT, threads=8)


if __name__ == "__main__":
    main()
