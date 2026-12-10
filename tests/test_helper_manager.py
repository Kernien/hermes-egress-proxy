from __future__ import annotations

import json
from pathlib import Path
import socket
from threading import Event, Thread
import time
import unittest
from unittest.mock import patch

from dashboard.helper_manager import HelperConfig, HelperLaunchError, HelperManager


class HelperManagerTests(unittest.TestCase):
    def test_control_listener_failure_leaves_manager_in_error(self) -> None:
        manager = HelperManager(launcher=lambda *_args: 4346)
        with patch("dashboard.helper_manager.socket.socket", side_effect=OSError("address busy")):
            with self.assertRaises(HelperLaunchError):
                manager.start(
                    Path(__file__),
                    HelperConfig(proxy_type="socks5", address="127.0.0.1:11743", targets=({"pid": 1},)),
                )
        self.assertEqual(manager.snapshot().status, "error")

    def test_failed_handshake_closes_control_connection(self) -> None:
        closed = Event()

        def fake_launcher(_executable: Path, endpoint: str, _token: str) -> int:
            def fake_helper() -> None:
                host, port = endpoint.split(":")
                with socket.create_connection((host, int(port)), timeout=2) as conn:
                    conn.sendall(b'{"token":"wrong"}\n')
                    if not conn.recv(1):
                        closed.set()

            Thread(target=fake_helper, daemon=True).start()
            return 4345

        manager = HelperManager(launcher=fake_launcher)
        with self.assertRaises(HelperLaunchError):
            manager.start(
                Path(__file__),
                HelperConfig(proxy_type="socks5", address="127.0.0.1:11743", targets=({"pid": 1},)),
            )
        self.assertTrue(closed.wait(1))
        self.assertEqual(manager.snapshot().status, "error")

    def test_helper_error_closes_control_connection(self) -> None:
        connected = Event()
        closed = Event()

        def fake_launcher(_executable: Path, endpoint: str, token: str) -> int:
            def fake_helper() -> None:
                host, port = endpoint.split(":")
                with socket.create_connection((host, int(port)), timeout=2) as conn:
                    conn.sendall((json.dumps({"token": token}) + "\n").encode())
                    with conn.makefile("rb") as stream:
                        stream.readline()
                    conn.sendall(b'{"kind":"active","message":"ready"}\n')
                    connected.set()
                    conn.sendall(b'{"kind":"error","message":"password=super-secret"}\n')
                    if not conn.recv(1):
                        closed.set()

            Thread(target=fake_helper, daemon=True).start()
            return 4344

        manager = HelperManager(launcher=fake_launcher)
        snapshot = manager.start(
            Path(__file__),
            HelperConfig(proxy_type="socks5", address="127.0.0.1:11743", targets=({"pid": 1},)),
        )
        self.assertEqual(snapshot.status, "active")
        self.assertTrue(connected.wait(1))
        self.assertTrue(closed.wait(1))
        snapshot = manager.snapshot()
        self.assertEqual(snapshot.status, "error")
        self.assertNotIn("super-secret", snapshot.message)
        manager.stop()

    def test_connection_loss_marks_active_helper_degraded(self) -> None:
        connected = Event()
        close_connection = Event()

        def fake_launcher(_executable: Path, endpoint: str, token: str) -> int:
            def fake_helper() -> None:
                host, port = endpoint.split(":")
                with socket.create_connection((host, int(port)), timeout=2) as conn:
                    conn.sendall((json.dumps({"token": token}) + "\n").encode())
                    with conn.makefile("rb") as stream:
                        stream.readline()
                    conn.sendall(b'{"kind":"active","message":"ready"}\n')
                    connected.set()
                    close_connection.wait(2)

            Thread(target=fake_helper, daemon=True).start()
            return 4343

        manager = HelperManager(launcher=fake_launcher)
        snapshot = manager.start(
            Path(__file__),
            HelperConfig(proxy_type="socks5", address="127.0.0.1:11743", targets=({"pid": 1},)),
        )
        self.assertEqual(snapshot.status, "active")
        self.assertTrue(connected.wait(1))
        close_connection.set()

        deadline = time.monotonic() + 1
        while time.monotonic() < deadline and manager.snapshot().status != "degraded":
            time.sleep(0.01)
        self.assertEqual(manager.snapshot().status, "degraded")
        manager.stop()

    def test_loopback_broker_keeps_credentials_off_launch_arguments(self) -> None:
        received: dict[str, object] = {}
        connected = Event()
        release = Event()

        def fake_launcher(_executable: Path, endpoint: str, token: str) -> int:
            def fake_helper() -> None:
                host, port = endpoint.split(":")
                with socket.create_connection((host, int(port)), timeout=2) as conn:
                    conn.sendall((json.dumps({"token": token}) + "\n").encode())
                    with conn.makefile("rb") as stream:
                        data = stream.readline()
                    received.update(json.loads(data))
                    conn.sendall(b'{"kind":"active","message":"ready"}\n')
                    connected.set()
                    release.wait(2)

            Thread(target=fake_helper, daemon=True).start()
            return 4242

        manager = HelperManager(launcher=fake_launcher)
        config = HelperConfig(
            proxy_type="socks5",
            address="127.0.0.1:11743",
            username="secret-user",
            password="secret-password",
            targets=( {"name": "Hermes.exe"}, ),
        )
        snapshot = manager.start(Path(__file__), config)
        self.assertTrue(connected.wait(1))
        self.assertEqual(snapshot.status, "active")
        self.assertEqual(received["user"], "secret-user")
        self.assertEqual(received["password"], "secret-password")
        self.assertNotIn("secret-password", repr(config))
        release.set()
        manager.stop()


if __name__ == "__main__":
    unittest.main()
