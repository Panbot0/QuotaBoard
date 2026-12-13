import socket
import sys
import unittest
from unittest.mock import MagicMock, Mock, patch

from app import runtime


class StartupTests(unittest.TestCase):
    def test_background_waits_for_tray_before_creating_dashboard(self):
        from app import main

        webview = MagicMock()
        services = []

        def start_thread(*, target, **kwargs):
            def start():
                services.append(target.__name__)
                if target is tray:
                    webview.create_window.assert_not_called()
                    main._window_actions["show"]()
                    main._window_actions["show"]()
            return Mock(start=start)

        def tray():
            pass

        with (
            patch.object(sys, "argv", ["QuotaBoard", "--background"]),
            patch.dict(sys.modules, webview=webview),
            patch.object(main, "_init_dpi_awareness"),
            patch.object(main, "already_running", return_value=False),
            patch.object(main.config, "secure_storage"),
            patch.object(main.config, "load", return_value={"widget": {"enabled": True}}),
            patch.object(runtime, "listen", return_value=Mock(getsockname=lambda: ("127.0.0.1", 4567))),
            patch.object(runtime, "ON_WIDGET_CHANGE", [None]),
            patch.object(runtime, "ON_LANGUAGE_CHANGE", [None]),
            patch.object(main, "_window_actions", {}),
            patch.object(main, "_window", [None]),
            patch.object(main, "run_tray", tray),
            patch.object(main, "icon_file", return_value="test.ico"),
            patch.object(main.threading, "Thread", side_effect=start_thread),
        ):
            main.main()
        self.assertIn("watch_quit", services)
        self.assertIn("_start_widget", services)
        self.assertEqual(services.count("tray"), 1)
        webview.create_window.assert_called_once()
        self.assertTrue(callable(webview.start.call_args.kwargs["func"]))

    def test_first_navigation_can_queue_before_server_loads(self):
        with runtime.listen() as listener:
            address = listener.getsockname()
            self.assertEqual(address[0], "127.0.0.1")
            with socket.create_connection(address, timeout=2) as client:
                client.sendall(b"GET / HTTP/1.0\r\n\r\n")
                listener.settimeout(2)
                connection, _ = listener.accept()
                with connection:
                    self.assertEqual(connection.recv(4), b"GET ")

    def test_occupied_port_is_not_shared(self):
        with runtime.listen() as first:
            port = first.getsockname()[1]
            with self.assertRaises(OSError):
                runtime.listen(port)
            with runtime.listen() as second:
                self.assertNotEqual(port, second.getsockname()[1])

    def test_server_uses_reserved_socket_and_closes_it_on_failure(self):
        with patch("uvicorn.Server.run", side_effect=RuntimeError("startup")) as run:
            listener = runtime.listen()
            with self.assertRaisesRegex(RuntimeError, "startup"):
                runtime.serve(listener)
            run.assert_called_once_with(sockets=[listener])
            self.assertEqual(listener.fileno(), -1)
