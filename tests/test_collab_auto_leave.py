"""Regression tests for collaborative session auto-leave on host disconnect."""
import json
import os
import shutil
import socket
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_ORIG_APPDATA = os.environ.get("APPDATA")
_ORIG_LOCALAPPDATA = os.environ.get("LOCALAPPDATA")
_TEST_PROFILE = tempfile.mkdtemp(prefix="flowbench-collab-tests-")
os.environ["APPDATA"] = os.path.join(_TEST_PROFILE, "APPDATA")
os.environ["LOCALAPPDATA"] = os.path.join(_TEST_PROFILE, "LOCALAPPDATA")
os.makedirs(os.environ["APPDATA"], exist_ok=True)
os.makedirs(os.environ["LOCALAPPDATA"], exist_ok=True)

from app.qt_lifetime import register_qt_cleanup

register_qt_cleanup()

from PySide6.QtWidgets import QApplication

import app.services.collab as collab_mod
from app.services.collab import CollabClient, CollabServer


def tearDownModule():
    if _ORIG_APPDATA is None:
        os.environ.pop("APPDATA", None)
    else:
        os.environ["APPDATA"] = _ORIG_APPDATA
    if _ORIG_LOCALAPPDATA is None:
        os.environ.pop("LOCALAPPDATA", None)
    else:
        os.environ["LOCALAPPDATA"] = _ORIG_LOCALAPPDATA
    shutil.rmtree(_TEST_PROFILE, ignore_errors=True)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_until(app, predicate, timeout=3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    app.processEvents()
    return bool(predicate())


class _FakeMQTTMessage:
    def __init__(self, topic: str, payload: dict):
        self.topic = topic
        self.payload = json.dumps(payload).encode("utf-8")


class _FakeMQTTClient:
    """In-memory stand-in for paho.mqtt.client.Client."""

    instances = []

    def __init__(self, callback_api_version=None, client_id="", transport="tcp"):
        self.client_id = client_id
        self.transport = transport
        self.on_connect = None
        self.on_message = None
        self.on_disconnect = None
        self.will = None
        self.published = []
        self.subscribed = []
        self.connected_args = None
        self.disconnected = False
        self.loop_started = False
        self.loop_stopped = False
        _FakeMQTTClient.instances.append(self)

    def will_set(self, topic, payload=None, qos=0, retain=False):
        self.will = (topic, payload, qos, retain)

    def connect(self, host, port, keepalive=60):
        self.connected_args = (host, port, keepalive)

    def loop_start(self):
        self.loop_started = True
        if callable(self.on_connect):
            self.on_connect(self, None, None, 0, None)

    def subscribe(self, topic, qos=0):
        self.subscribed.append((topic, qos))

    def publish(self, topic, payload, qos=0):
        self.published.append((topic, payload, qos))

    def disconnect(self):
        self.disconnected = True
        if callable(self.on_disconnect):
            self.on_disconnect(self, None, None, 0, None)

    def loop_stop(self):
        self.loop_stopped = True

    def deliver(self, topic: str, payload: dict):
        if callable(self.on_message):
            self.on_message(self, None, _FakeMQTTMessage(topic, payload))


class CollabAutoLeaveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_direct_host_shutdown_disconnects_active_client_immediately(self):
        port = _free_port()
        server = CollabServer()
        client = CollabClient()
        reasons = []
        client.disconnected.connect(reasons.append)
        try:
            with patch.object(collab_mod, "PORT", port):
                code = server.generate_invite(4, use_relay=False)
                self.assertTrue(code)
                ok, _ = client.join(f"127.0.0.1:{port}", code, "node-1", use_relay=False)
                self.assertTrue(ok)
                self.assertTrue(client.connected)
                self.assertTrue(
                    _wait_until(self.app, lambda: len(server.get_nodes()) == 1)
                )

                # Sending periodic stats must not keep the server socket alive
                # once the host shuts down.
                client.send_stats({"total": 5, "success": 5, "fail": 0, "qps": 1.0, "tx": 64, "state": "running"})
                time.sleep(0.05)

                server.shutdown()

                self.assertTrue(
                    _wait_until(self.app, lambda: (not client.connected) and len(reasons) == 1),
                    f"client stayed connected; reasons={reasons}",
                )
                self.assertEqual(len(reasons), 1)
                self.assertEqual(server.get_nodes(), [])
                self.assertIsNone(client._sock)
        finally:
            client.leave()
            server.shutdown()

    def test_direct_host_regenerate_invite_disconnects_previous_node(self):
        port = _free_port()
        server = CollabServer()
        client = CollabClient()
        reasons = []
        client.disconnected.connect(reasons.append)
        try:
            with patch.object(collab_mod, "PORT", port):
                code1 = server.generate_invite(4, use_relay=False)
                ok, _ = client.join(f"127.0.0.1:{port}", code1, "node-old", use_relay=False)
                self.assertTrue(ok)
                self.assertTrue(_wait_until(self.app, lambda: len(server.get_nodes()) == 1))

                code2 = server.generate_invite(4, use_relay=False)
                self.assertTrue(code2)
                self.assertTrue(
                    _wait_until(self.app, lambda: (not client.connected) and len(reasons) == 1)
                )
                self.assertEqual(len(reasons), 1)
        finally:
            client.leave()
            server.shutdown()

    def test_direct_abrupt_host_close_emits_disconnected(self):
        accepted = []

        def _serve(listen_sock):
            try:
                conn, _ = listen_sock.accept()
                accepted.append(conn)
                f = conn.makefile("r", encoding="utf-8")
                f.readline()
                conn.sendall(b'{"type":"joined"}\n')
                time.sleep(0.08)
                f.close()
                conn.close()
            except OSError:
                pass

        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = int(srv.getsockname()[1])
        t = threading.Thread(target=_serve, args=(srv,), daemon=True)
        t.start()

        client = CollabClient()
        reasons = []
        client.disconnected.connect(reasons.append)
        try:
            ok, _ = client.join(f"127.0.0.1:{port}", "ABC123", "node-drop", use_relay=False)
            self.assertTrue(ok)
            self.assertTrue(
                _wait_until(self.app, lambda: (not client.connected) and len(reasons) == 1)
            )
            self.assertEqual(len(reasons), 1)
        finally:
            client.leave()
            srv.close()
            t.join(timeout=1.0)

    def test_manual_leave_does_not_emit_disconnected_or_clobber_rejoin(self):
        port = _free_port()
        server = CollabServer()
        client = CollabClient()
        reasons = []
        client.disconnected.connect(reasons.append)
        try:
            with patch.object(collab_mod, "PORT", port):
                code = server.generate_invite(4, use_relay=False)
                ok, _ = client.join(f"127.0.0.1:{port}", code, "node-a", use_relay=False)
                self.assertTrue(ok)
                self.assertTrue(_wait_until(self.app, lambda: len(server.get_nodes()) == 1))

                client.leave()
                self.assertTrue(_wait_until(self.app, lambda: len(server.get_nodes()) == 0))
                self.assertEqual(reasons, [])

                # Immediate rejoin must stay connected without the previous reader thread clobbering it.
                ok2, _ = client.join(f"127.0.0.1:{port}", code, "node-b", use_relay=False)
                self.assertTrue(ok2)
                self.assertTrue(_wait_until(self.app, lambda: len(server.get_nodes()) == 1))
                time.sleep(0.1)
                self.app.processEvents()
                self.assertTrue(client.connected)
                self.assertEqual(reasons, [])
        finally:
            client.leave()
            server.shutdown()

    def test_collab_view_auto_exits_when_direct_host_disconnects(self):
        from app.ui.collab_view import CollabView

        port = _free_port()
        server = CollabServer()
        client = CollabClient()
        with patch("app.ui.collab_view.collab_client", client), \
             patch("app.ui.collab_view.collab_server", server), \
             patch.object(collab_mod, "PORT", port):
            view = CollabView()
            try:
                view.connCombo.setCurrentIndex(1)  # Direct mode
                code = server.generate_invite(4, use_relay=False)
                self.assertTrue(code)
                view.hostEdit.setText(f"127.0.0.1:{port}")
                view.codeEdit.setText(code)
                view.nameEdit.setText("node-ui")

                ok, msg = client.join(f"127.0.0.1:{port}", code, "node-ui", use_relay=False)
                self.assertTrue(ok, msg)
                view.joinBtn.setEnabled(False)
                view._on_join_result(ok, msg, code)

                self.assertFalse(view.joinBtn.isEnabled())
                self.assertTrue(view.leaveBtn.isEnabled())
                self.assertFalse(view.connCombo.isEnabled())
                self.assertTrue(view._joined)

                # Pending remote start must also be cancelled when host disconnects.
                view._remote_start_config = {"target": "example.test"}

                server.shutdown()

                self.assertTrue(
                    _wait_until(
                        self.app,
                        lambda: view.joinBtn.isEnabled() and (not view.leaveBtn.isEnabled()),
                    ),
                    "CollabView did not auto-exit after host shutdown",
                )
                self.assertTrue(view.connCombo.isEnabled())
                self.assertFalse(view._joined)
                self.assertIsNone(view._remote_start_config)
            finally:
                client.leave()
                server.shutdown()
                view.deleteLater()
                self.app.processEvents()

    def test_relay_room_closed_and_unexpected_disconnect_auto_exit_view(self):
        from app.ui.collab_view import CollabView

        fake_mqtt = types.SimpleNamespace(
            Client=_FakeMQTTClient,
            CallbackAPIVersion=types.SimpleNamespace(VERSION2=2),
        )
        fake_paho = types.ModuleType("paho")
        fake_paho_mqtt = types.ModuleType("paho.mqtt")
        fake_paho_mqtt.client = fake_mqtt
        fake_paho.mqtt = fake_paho_mqtt

        with patch.dict(
            "sys.modules",
            {"paho": fake_paho, "paho.mqtt": fake_paho_mqtt, "paho.mqtt.client": fake_mqtt},
        ):
            # 1) Host registers LWT with room_closed
            _FakeMQTTClient.instances.clear()
            server = CollabServer()
            code = server.generate_invite(4, use_relay=True)
            self.assertTrue(code)
            self.assertTrue(_wait_until(self.app, lambda: len(_FakeMQTTClient.instances) >= 1))
            host_mqtt = _FakeMQTTClient.instances[-1]
            self.assertIsNotNone(host_mqtt.will)
            self.assertEqual(host_mqtt.will[0], collab_mod._topic_node(code))
            self.assertEqual(json.loads(host_mqtt.will[1])["type"], "room_closed")
            server.shutdown(wait=True)

            # 2) Client joins via relay, receives room_closed -> auto-exits UI once
            client = CollabClient()
            reasons = []
            client.disconnected.connect(reasons.append)
            with patch("app.ui.collab_view.collab_client", client), \
                 patch("app.ui.collab_view.collab_server", server):
                view = CollabView()
                try:
                    _FakeMQTTClient.instances.clear()
                    join_out = {}

                    def _do_join():
                        join_out["res"] = client.join("", "RELAY123", "relay-node", use_relay=True)

                    t = threading.Thread(target=_do_join, daemon=True)
                    t.start()
                    self.assertTrue(_wait_until(self.app, lambda: len(_FakeMQTTClient.instances) >= 1))
                    node_mqtt = _FakeMQTTClient.instances[-1]
                    self.assertIsNotNone(node_mqtt.will)
                    self.assertEqual(node_mqtt.will[0], collab_mod._topic_host("RELAY123"))
                    self.assertEqual(json.loads(node_mqtt.will[1])["type"], "leave")

                    # Deliver host's joined ack
                    self.assertTrue(_wait_until(self.app, lambda: len(node_mqtt.published) >= 1))
                    join_req = json.loads(node_mqtt.published[0][1])
                    node_mqtt.deliver(
                        collab_mod._topic_node("RELAY123"),
                        {"type": "joined", "to": join_req["node_id"], "node_id": join_req["node_id"]},
                    )
                    t.join(timeout=2.0)
                    ok, msg = join_out["res"]
                    self.assertTrue(ok, msg)

                    view.joinBtn.setEnabled(False)
                    view._on_join_result(ok, msg, "RELAY123")
                    self.assertTrue(view.leaveBtn.isEnabled())
                    self.assertFalse(view.joinBtn.isEnabled())

                    # Host closes the room
                    node_mqtt.deliver(collab_mod._topic_node("RELAY123"), {"type": "room_closed"})

                    self.assertTrue(
                        _wait_until(
                            self.app,
                            lambda: view.joinBtn.isEnabled() and (not view.leaveBtn.isEnabled()),
                        )
                    )
                    self.assertFalse(client.connected)
                    self.assertEqual(len(reasons), 1)
                    self.assertTrue(view.connCombo.isEnabled())

                    # 3) Join again, then simulate unexpected broker disconnect
                    _FakeMQTTClient.instances.clear()
                    reasons.clear()
                    join_out.clear()
                    t2 = threading.Thread(target=_do_join, daemon=True)
                    t2.start()
                    self.assertTrue(_wait_until(self.app, lambda: len(_FakeMQTTClient.instances) >= 1))
                    node_mqtt2 = _FakeMQTTClient.instances[-1]
                    self.assertTrue(_wait_until(self.app, lambda: len(node_mqtt2.published) >= 1))
                    join_req2 = json.loads(node_mqtt2.published[0][1])
                    node_mqtt2.deliver(
                        collab_mod._topic_node("RELAY123"),
                        {"type": "joined", "to": join_req2["node_id"], "node_id": join_req2["node_id"]},
                    )
                    t2.join(timeout=2.0)
                    ok2, msg2 = join_out["res"]
                    self.assertTrue(ok2, msg2)
                    view.joinBtn.setEnabled(False)
                    view._on_join_result(ok2, msg2, "RELAY123")
                    self.assertTrue(view.leaveBtn.isEnabled())

                    node_mqtt2.on_disconnect(node_mqtt2, None, None, 1, None)
                    self.assertTrue(
                        _wait_until(
                            self.app,
                            lambda: view.joinBtn.isEnabled() and (not view.leaveBtn.isEnabled()),
                        )
                    )
                    self.assertFalse(client.connected)
                    self.assertEqual(len(reasons), 1)
                    self.assertIsNone(client._mqtt_client)
                finally:
                    client.leave(wait=True)
                    view.deleteLater()
                    self.app.processEvents()

    def test_on_join_result_and_tick_stats_guard_against_disconnected_state(self):
        from app.ui.collab_view import CollabView

        client = CollabClient()
        server = CollabServer()
        with patch("app.ui.collab_view.collab_client", client), \
             patch("app.ui.collab_view.collab_server", server):
            view = CollabView()
            try:
                # Race: join returned ok=True, but connection already dropped before callback ran
                view.joinBtn.setEnabled(False)
                client.connected = False
                view._on_join_result(True, "Joined", "RACE01")
                self.assertTrue(view.joinBtn.isEnabled())
                self.assertFalse(view.leaveBtn.isEnabled())
                self.assertTrue(view.connCombo.isEnabled())
                self.assertFalse(view._joined)

                # Safety net: _tick_stats resets UI if _joined is True while client is disconnected
                view._joined = True
                view.joinBtn.setEnabled(False)
                view.leaveBtn.setEnabled(True)
                view.connCombo.setEnabled(False)
                view._tick_stats()
                self.assertTrue(view.joinBtn.isEnabled())
                self.assertFalse(view.leaveBtn.isEnabled())
                self.assertTrue(view.connCombo.isEnabled())
                self.assertFalse(view._joined)
            finally:
                view.deleteLater()
                self.app.processEvents()

    def test_headless_host_shutdown_disconnects_gui_client(self):
        from app.mcp.collab_runtime import HeadlessCollabHost

        host = HeadlessCollabHost()
        client = CollabClient()
        reasons = []
        client.disconnected.connect(reasons.append)
        try:
            st = host.start(max_nodes=4, use_relay=False, port=0)
            ok, msg = client.join(
                f"127.0.0.1:{st['listen_port']}", st["code"], "gui-node", use_relay=False
            )
            self.assertTrue(ok, msg)
            self.assertTrue(_wait_until(self.app, lambda: host.status()["node_count"] == 1))

            host.shutdown()

            self.assertTrue(
                _wait_until(self.app, lambda: (not client.connected) and len(reasons) == 1)
            )
            self.assertEqual(len(reasons), 1)
        finally:
            client.leave()
            host.shutdown()

    def test_main_window_stop_collab_closes_active_sessions(self):
        from app.ui.main_window import MainWindow

        fake_client = MagicMock(connected=True, _sock=None, _mqtt_client=None)
        fake_server = MagicMock(active=True, _code="ABC123", _listen_sock=None, _mqtt_client=None)
        dummy = MagicMock()
        with patch.object(collab_mod, "collab_client", fake_client), \
             patch.object(collab_mod, "collab_server", fake_server):
            MainWindow._stop_collab(dummy)
        fake_client.leave.assert_called_once_with(wait=True)
        fake_server.shutdown.assert_called_once_with(wait=True)


if __name__ == "__main__":
    unittest.main()
