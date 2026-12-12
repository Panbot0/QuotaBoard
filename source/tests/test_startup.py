import socket
import unittest
from unittest.mock import patch

from app import runtime


class StartupTests(unittest.TestCase):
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
