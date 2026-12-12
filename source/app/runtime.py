"""Shared process state available before the HTTP and WebView libraries load."""
import secrets
import socket
import threading

API_SESSION = secrets.token_urlsafe(32)
QUIT = threading.Event()
ON_LANGUAGE_CHANGE = [None]
ON_WIDGET_CHANGE = [None]


def listen(preferred: int = 0) -> socket.socket:
    """Keep ownership of the loopback port from the first navigation to shutdown."""
    if not 0 <= preferred <= 65535:
        raise ValueError("Invalid local port")
    for port in ([preferred] if preferred else range(8765, 8825)):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind(("127.0.0.1", port))
            sock.listen(64)
            return sock
        except OSError:
            sock.close()
            if preferred:
                raise
    raise OSError("No available loopback port in 8765-8824")


def serve(sock: socket.socket) -> None:
    # The OS queues the WebView's initial request while FastAPI is importing.
    with sock:
        import uvicorn
        from .server import app

        cfg = uvicorn.Config(app, host="127.0.0.1", port=sock.getsockname()[1],
                             log_level="warning", access_log=False)
        uvicorn.Server(cfg).run(sockets=[sock])
