"""Run the server:  python -m app"""
import uvicorn

from . import config

if __name__ == "__main__":
    print(f"Sakubun Desk: http://{'localhost' if config.HOST in ('127.0.0.1', '0.0.0.0') else config.HOST}:{config.PORT}")
    server = uvicorn.Server(uvicorn.Config("app.main:app", host=config.HOST, port=config.PORT))
    from . import main
    main.SERVER = server          # lets the launcher on this computer ask for a restart after an update
    server.run()
