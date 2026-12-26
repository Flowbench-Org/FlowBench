"""Headless collaborative testing host & node manager (TCP direct + MQTT relay).

Provides the exact wire protocol of ``app/services/collab.py`` without a Qt
dependency so AI agents can host or join collaborative sessions headlessly
via MCP (and interoperate seamlessly with FlowBench desktop GUI peers).
"""
from __future__ import annotations

import json
import math
import secrets
import socket
import string
import threading
import time
import uuid
from collections import deque
from typing import Any, Callable, Dict, List, Optional, Tuple

PORT = 50505
MQTT_BROKER = "broker.hivemq.com"
MQTT_PORT = 8000
MQTT_TRANSPORT = "websockets"
MQTT_TOPIC_PREFIX = "flowbench/v1/"


def _safe_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool) or value is None:
        return default
    try:
        num = float(value)
        if not math.isfinite(num):
            return default
        return int(num)
    except (TypeError, ValueError, OverflowError):
        return default


def _safe_float(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool) or value is None:
        return default
    try:
        num = float(value)
        return num if math.isfinite(num) else default
    except (TypeError, ValueError, OverflowError):
        return default


def _gen_code(length: int = 8) -> str:
    alphabet = (string.ascii_uppercase.replace("O", "").replace("I", "")
                + string.digits.replace("0", "").replace("1", ""))
    return "".join(secrets.choice(alphabet) for _ in range(length))


def _topic_host(code: str) -> str:
    return f"{MQTT_TOPIC_PREFIX}{code}/host"


def _topic_node(code: str) -> str:
    return f"{MQTT_TOPIC_PREFIX}{code}/node"


def _parse_host_port(host_str: str, default_port: int = PORT) -> Tuple[str, int]:
    host_str = (host_str or "").strip()
    if not host_str:
        raise ValueError("host is required")
    if host_str.startswith("[") and "]" in host_str:
        inside, _, rest = host_str.partition("]")
        host = inside.strip("[")
        if not host or (rest and not rest.startswith(":")):
            raise ValueError("invalid bracketed host")
        p = rest.lstrip(":")
        if not p:
            if rest:
                raise ValueError("port must be between 1 and 65535")
            return host, default_port
        if not p.isdigit() or not 0 < int(p) < 65536:
            raise ValueError("port must be between 1 and 65535")
        return host, int(p)
    if host_str.count(":") == 1:
        host, _, port_text = host_str.rpartition(":")
        if not host or not port_text.isdigit() or not 0 < int(port_text) < 65536:
            raise ValueError("port must be between 1 and 65535")
        return host, int(port_text)
    return host_str, default_port


def _connect_tcp(host: str, port: int, timeout: float = 8.0) -> socket.socket:
    infos = socket.getaddrinfo(host, port, socket.AF_UNSPEC, socket.SOCK_STREAM)
    last_err: Optional[OSError] = None
    for family, socktype, proto, _canon, sockaddr in infos:
        s = socket.socket(family, socktype, proto)
        s.settimeout(timeout)
        try:
            s.connect(sockaddr)
            return s
        except OSError as exc:
            last_err = exc
            try:
                s.close()
            except OSError:
                pass
    raise last_err if last_err else OSError(f"Cannot connect to {host}:{port}")


class HeadlessCollabHost:
    """Collaborative session host (TCP LAN direct or public MQTT relay)."""

    def __init__(self):
        self._lock = threading.RLock()
        self._sessions: Dict[str, Dict[str, Any]] = {}
        self._relay_nodes: Dict[str, Dict[str, Any]] = {}
        self._code: Optional[str] = None
        self._expiry: float = 0.0
        self._max_nodes: int = 0
        self._listen_sock: Optional[socket.socket] = None
        self._listen_port: int = PORT
        self.active: bool = False
        self._relay_mode: bool = False
        self._relay_connected: bool = False
        self._mqtt_client: Any = None
        self._gen: int = 0
        self._logs: deque = deque(maxlen=200)

    def _log(self, msg: str) -> None:
        self._logs.append(f"[{time.strftime('%H:%M:%S')}] {msg}")

    @property
    def invite_valid(self) -> bool:
        return bool(self._code and time.time() < self._expiry)

    def invite_remaining_seconds(self) -> int:
        if not self._code:
            return -1
        return max(0, int(self._expiry - time.time()))

    def start(self, max_nodes: int = 8, use_relay: bool = False, port: int = PORT,
              wait_relay_timeout: float = 8.0) -> Dict[str, Any]:
        if isinstance(max_nodes, bool):
            raise ValueError("max_nodes must be an integer")
        if isinstance(port, bool) or not (0 <= int(port) <= 65535):
            raise ValueError("port must be between 0 and 65535")
        self.shutdown()
        max_nodes = max(1, min(64, int(max_nodes)))
        self._gen += 1
        gen = self._gen
        self._max_nodes = max_nodes
        self._code = _gen_code(8 if use_relay else 6)
        self._expiry = time.time() + 300
        self._relay_mode = bool(use_relay)
        self._listen_port = int(port)

        if use_relay:
            ready = threading.Event()
            err_holder: List[str] = []
            self._start_relay(gen, ready, err_holder)
            if not ready.wait(timeout=max(1.0, float(wait_relay_timeout))):
                self.shutdown()
                raise RuntimeError("Timed out connecting to public MQTT relay")
            if err_holder:
                self.shutdown()
                raise RuntimeError(err_holder[0])
        else:
            if not self._start_listen(self._listen_port, gen):
                self._code = None
                self._expiry = 0.0
                self._relay_mode = False
                raise RuntimeError(f"Failed to listen on TCP port {self._listen_port}")

        return self.status()

    def _start_listen(self, port: int, gen: int) -> bool:
        for family, bind_addr in ((socket.AF_INET6, "::"), (socket.AF_INET, "0.0.0.0")):
            s = None
            try:
                s = socket.socket(family, socket.SOCK_STREAM)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                if family == socket.AF_INET6:
                    try:
                        s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
                    except OSError:
                        pass
                s.bind((bind_addr, port))
                s.listen(16)
                s.settimeout(0.5)
                self._listen_port = int(s.getsockname()[1])
                self._listen_sock = s
                self.active = True
                self._log(f"Listening on TCP port {self._listen_port}, invite={self._code}")
                threading.Thread(
                    target=self._accept_loop,
                    args=(gen, s),
                    daemon=True,
                    name="flowbench-collab-accept",
                ).start()
                return True
            except OSError as exc:
                self._log(f"Listen error on {bind_addr}:{port}: {exc}")
                if s:
                    try:
                        s.close()
                    except OSError:
                        pass
        return False

    def _accept_loop(self, gen: int, sock: socket.socket) -> None:
        while self.active and not self._relay_mode and self._gen == gen and self._listen_sock is sock:
            try:
                conn, addr = sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._client_loop, args=(conn, addr), daemon=True,
                             name="flowbench-collab-peer").start()

    def _client_loop(self, conn: socket.socket, addr: Any) -> None:
        conn.settimeout(600)
        sid = f"{addr[0]}:{addr[1]}"
        f = conn.makefile("r", encoding="utf-8")
        try:
            for line in f:
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(msg, dict):
                    continue
                mtype = msg.get("type")
                if mtype == "join":
                    with self._lock:
                        ok = (msg.get("code") == self._code and self.invite_valid
                              and len(self._sessions) < self._max_nodes)
                        if ok:
                            name = str(msg.get("name") or sid)[:32]
                            self._sessions[sid] = {"sock": conn, "name": name, "stats": None}
                    if ok:
                        try:
                            conn.sendall(b'{"type":"joined"}\n')
                        except OSError:
                            break
                        self._log(f"Node joined: {msg.get('name') or sid}")
                    else:
                        try:
                            conn.sendall(b'{"type":"error","msg":"invalid_code_or_full"}\n')
                        except OSError:
                            pass
                        break
                elif mtype == "stats":
                    with self._lock:
                        if sid in self._sessions:
                            self._sessions[sid]["stats"] = msg.get("stats")
                elif mtype == "leave":
                    break
        except OSError:
            pass
        finally:
            with self._lock:
                node = self._sessions.pop(sid, None)
            if node:
                self._log(f"Node disconnected: {node['name']}")
            try:
                f.close()
            except Exception:
                pass
            try:
                conn.close()
            except OSError:
                pass

    def _start_relay(self, gen: int, ready: threading.Event, err_holder: List[str]) -> None:
        try:
            import paho.mqtt.client as mqtt
        except ImportError:
            err_holder.append("paho-mqtt is required for relay mode (pip install paho-mqtt)")
            ready.set()
            return

        client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"flowbench_host_{uuid.uuid4().hex[:12]}",
            transport=MQTT_TRANSPORT,
        )
        code = self._code
        if code:
            try:
                client.will_set(_topic_node(code), json.dumps({"type": "room_closed"}), qos=1)
            except Exception:
                pass

        def on_connect(active, userdata, flags, reason_code, properties):
            if gen != self._gen:
                return
            if reason_code == 0:
                self._relay_connected = True
                self.active = True
                active.subscribe(_topic_host(self._code), qos=1)
                self._log(f"MQTT relay ready, invite={self._code}")
                ready.set()
            else:
                err_holder.append(f"Relay connection failed: {reason_code}")
                ready.set()

        def on_message(active, userdata, msg):
            if gen != self._gen:
                return
            try:
                data = json.loads(msg.payload.decode("utf-8"))
            except Exception:
                return
            if not isinstance(data, dict):
                return
            mtype = data.get("type")
            with self._lock:
                cur_code = self._code
            if not cur_code:
                return
            if mtype == "join":
                node_id = str(data.get("node_id") or uuid.uuid4().hex[:8])
                name = str(data.get("name") or node_id)[:32]
                with self._lock:
                    cur_code = self._code
                    if not cur_code:
                        return
                    if not self.invite_valid:
                        active.publish(_topic_node(cur_code), json.dumps({
                            "type": "error", "to": node_id, "code": "code_expired"
                        }), qos=1)
                        return
                    if len(self._relay_nodes) >= self._max_nodes:
                        active.publish(_topic_node(cur_code), json.dumps({
                            "type": "error", "to": node_id, "code": "room_full"
                        }), qos=1)
                        return
                    self._relay_nodes[node_id] = {"name": name, "stats": None}
                active.publish(_topic_node(cur_code), json.dumps({
                    "type": "joined", "to": node_id, "node_id": node_id
                }), qos=1)
                self._log(f"Relay node joined: {name}")
            elif mtype == "stats":
                node_id = data.get("node_id")
                with self._lock:
                    if node_id in self._relay_nodes:
                        self._relay_nodes[node_id]["stats"] = data.get("stats")
            elif mtype == "leave":
                node_id = data.get("node_id")
                with self._lock:
                    node = self._relay_nodes.pop(node_id, None)
                if node:
                    self._log(f"Relay node left: {node['name']}")

        def on_disconnect(active, userdata, disconnect_flags, reason_code, properties):
            if gen != self._gen:
                return
            self._relay_connected = False

        client.on_connect = on_connect
        client.on_message = on_message
        client.on_disconnect = on_disconnect
        try:
            client.connect(MQTT_BROKER, MQTT_PORT, 20)
            client.loop_start()
            self._mqtt_client = client
        except Exception as exc:
            err_holder.append(f"Relay connection failed: {exc}")
            ready.set()

    def broadcast(self, obj: Dict[str, Any]) -> int:
        if not self.active:
            raise RuntimeError("Collaborative host session is not active")
        if self._relay_mode:
            if self._mqtt_client and self._relay_connected and self._code:
                self._mqtt_client.publish(_topic_node(self._code), json.dumps(obj), qos=1)
                with self._lock:
                    return len(self._relay_nodes)
            raise RuntimeError("Relay host is not connected")
        with self._lock:
            socks = [v["sock"] for v in self._sessions.values()]
        msg = (json.dumps(obj) + "\n").encode("utf-8")
        sent = 0
        for s in socks:
            try:
                s.sendall(msg)
                sent += 1
            except OSError:
                pass
        return sent

    def status(self) -> Dict[str, Any]:
        with self._lock:
            source = self._relay_nodes if self._relay_mode else self._sessions
            nodes = []
            tot_req = tot_ok = tot_fail = tot_tx = 0
            tot_qps = 0.0
            for key, item in source.items():
                stats = dict(item["stats"]) if isinstance(item.get("stats"), dict) else None
                nodes.append({"id": key, "name": item["name"], "stats": stats})
                if stats:
                    tot_req += _safe_int(stats.get("total"))
                    tot_ok += _safe_int(stats.get("success"))
                    tot_fail += _safe_int(stats.get("fail"))
                    tot_qps += _safe_float(stats.get("qps"))
                    tot_tx += _safe_int(stats.get("tx", stats.get("bytes_tx")))
            return {
                "active": self.active,
                "mode": "relay" if self._relay_mode else ("direct" if self.active else "inactive"),
                "code": self._code,
                "invite_valid": self.invite_valid,
                "invite_remaining_seconds": self.invite_remaining_seconds(),
                "max_nodes": self._max_nodes,
                "listen_port": self._listen_port if (self.active and not self._relay_mode) else None,
                "relay_broker": f"{MQTT_BROKER}:{MQTT_PORT}" if self._relay_mode else None,
                "relay_connected": self._relay_connected if self._relay_mode else None,
                "node_count": len(nodes),
                "nodes": nodes,
                "aggregate": {
                    "total": tot_req,
                    "success": tot_ok,
                    "fail": tot_fail,
                    "qps": tot_qps,
                    "tx": tot_tx,
                },
                "logs": list(self._logs)[-50:],
            }

    def shutdown(self) -> None:
        with self._lock:
            self._gen += 1
            self.active = False
            self._relay_mode = False
            self._relay_connected = False
            old_client = self._mqtt_client
            old_code = self._code
            self._mqtt_client = None
            self._code = None
            listen_sock = self._listen_sock
            self._listen_sock = None
            sessions = list(self._sessions.values())
            self._sessions.clear()
            self._relay_nodes.clear()
        if old_client is not None:
            try:
                if old_code:
                    old_client.publish(_topic_node(old_code), json.dumps({"type": "room_closed"}), qos=1)
                    time.sleep(0.1)
            except Exception:
                pass
            try:
                old_client.disconnect()
            except Exception:
                pass
            try:
                old_client.loop_stop()
            except Exception:
                pass
        if listen_sock:
            try:
                listen_sock.close()
            except OSError:
                pass
        for v in sessions:
            try:
                v["sock"].sendall(b'{"type":"close"}\n')
            except OSError:
                pass
            try:
                v["sock"].shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                v["sock"].close()
            except OSError:
                pass


class HeadlessCollabNode:
    """Collaborative session worker node (TCP direct or MQTT relay)."""

    def __init__(self, on_start: Optional[Callable[[Dict[str, Any]], None]] = None,
                 on_stop: Optional[Callable[[], None]] = None):
        self._on_start = on_start
        self._on_stop = on_stop
        self._lock = threading.RLock()
        self.connected = False
        self._relay_mode = False
        self._host = ""
        self._code = ""
        self._name = ""
        self._auto_execute = True
        self._sock: Optional[socket.socket] = None
        self._mqtt_client: Any = None
        self._relay_node_id: Optional[str] = None
        self._last_command: Optional[Dict[str, Any]] = None
        self._logs: deque = deque(maxlen=200)

    def _log(self, msg: str) -> None:
        self._logs.append(f"[{time.strftime('%H:%M:%S')}] {msg}")

    def join(self, code: str, name: str = "", use_relay: bool = False, host: str = "",
             auto_execute: bool = True) -> Dict[str, Any]:
        self.leave()
        code = str(code or "").strip().upper()
        if not code:
            raise ValueError("Invite code is required")
        name = str(name or socket.gethostname() or "flowbench-node").strip()[:32]
        self._auto_execute = bool(auto_execute)
        self._code = code
        self._name = name
        self._host = str(host or "").strip()
        if use_relay:
            self._join_relay(code, name)
        else:
            if not self._host:
                raise ValueError("host is required for direct TCP mode")
            self._join_direct(self._host, code, name)
        return self.status()

    def _join_direct(self, host: str, code: str, name: str) -> None:
        host_clean, port = _parse_host_port(host, PORT)
        s = _connect_tcp(host_clean, port, timeout=8.0)
        f = None
        try:
            s.sendall((json.dumps({"type": "join", "code": code, "name": name}) + "\n").encode("utf-8"))
            s.settimeout(10.0)
            f = s.makefile("r", encoding="utf-8")
            line = f.readline()
            resp = json.loads(line) if line else {}
            if not isinstance(resp, dict) or resp.get("type") != "joined":
                raise RuntimeError((resp.get("msg") if isinstance(resp, dict) else None) or "Invalid code or room full")
            s.settimeout(600.0)
            with self._lock:
                self._sock = s
                self.connected = True
                self._relay_mode = False
        except Exception:
            if f is not None:
                try:
                    f.close()
                except Exception:
                    pass
            try:
                s.close()
            except OSError:
                pass
            raise
        self._log(f"Joined host {host_clean}:{port} as {name}")
        threading.Thread(target=self._read_tcp, args=(s, f), daemon=True, name="flowbench-collab-node").start()

    def _read_tcp(self, sock: socket.socket, f: Any) -> None:
        try:
            for line in f:
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(msg, dict):
                    continue
                mtype = msg.get("type")
                if mtype == "start":
                    cfg = msg.get("config") or {}
                    self._last_command = {"type": "start", "ts": time.time(), "config": cfg}
                    self._log("Received start command from host")
                    if self._auto_execute and callable(self._on_start):
                        self._on_start(cfg)
                elif mtype == "stop":
                    self._last_command = {"type": "stop", "ts": time.time()}
                    self._log("Received stop command from host")
                    if self._auto_execute and callable(self._on_stop):
                        self._on_stop()
                elif mtype == "close":
                    break
        except OSError:
            pass
        finally:
            with self._lock:
                if self._sock is sock:
                    self.connected = False
                    self._sock = None
            self._log("Disconnected from host")
            try:
                f.close()
            except Exception:
                pass
            try:
                sock.close()
            except OSError:
                pass

    def _join_relay(self, code: str, name: str) -> None:
        try:
            import paho.mqtt.client as mqtt
        except ImportError as exc:
            raise RuntimeError("paho-mqtt is required for relay mode (pip install paho-mqtt)") from exc

        node_id = uuid.uuid4().hex[:12]
        self._relay_node_id = node_id
        self._relay_mode = True
        done = threading.Event()
        result: List[Tuple[bool, str]] = []

        client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"flowbench_node_{uuid.uuid4().hex[:12]}",
            transport=MQTT_TRANSPORT,
        )
        try:
            client.will_set(
                _topic_host(code),
                json.dumps({"type": "leave", "node_id": node_id}),
                qos=1,
            )
        except Exception:
            pass

        def on_connect(active, userdata, flags, reason_code, properties):
            if reason_code == 0:
                active.subscribe(_topic_node(code), qos=1)
                active.publish(_topic_host(code), json.dumps({
                    "type": "join", "code": code, "name": name, "node_id": node_id
                }), qos=1)
            else:
                result.append((False, f"Relay connect failed: {reason_code}"))
                done.set()

        def on_message(active, userdata, msg):
            try:
                data = json.loads(msg.payload.decode("utf-8"))
            except Exception:
                return
            if not isinstance(data, dict):
                return
            to = data.get("to")
            if to is not None and to != node_id:
                return
            mtype = data.get("type")
            if mtype == "joined":
                self.connected = True
                result.append((True, "Joined (relay mode)"))
                done.set()
                self._log(f"Joined relay room {code} as {name}")
            elif mtype == "error":
                result.append((False, str(data.get("code") or "join_failed")))
                done.set()
            elif mtype == "start" and self.connected:
                cfg = data.get("config") or {}
                self._last_command = {"type": "start", "ts": time.time(), "config": cfg}
                if self._auto_execute and callable(self._on_start):
                    self._on_start(cfg)
            elif mtype == "stop" and self.connected:
                self._last_command = {"type": "stop", "ts": time.time()}
                if self._auto_execute and callable(self._on_stop):
                    self._on_stop()
            elif mtype == "room_closed" and self.connected:
                self._log("Host closed the room")
                self.connected = False
                threading.Thread(target=self.leave, kwargs={"notify": False}, daemon=True).start()

        def on_disconnect(active, userdata, disconnect_flags, reason_code, properties):
            if self._mqtt_client is active:
                self.connected = False
                self._log(f"Relay disconnected ({reason_code})")

        client.on_connect = on_connect
        client.on_message = on_message
        client.on_disconnect = on_disconnect
        try:
            client.connect(MQTT_BROKER, MQTT_PORT, 20)
            client.loop_start()
            self._mqtt_client = client
        except Exception as exc:
            self.leave()
            raise RuntimeError(f"Relay connect failed: {exc}") from exc

        if not done.wait(timeout=10.0) or not result or not result[0][0]:
            err = result[0][1] if result else "Connection timeout"
            self.leave()
            raise RuntimeError(err)

    def send_stats(self, stats: Dict[str, Any]) -> None:
        if not self.connected:
            return
        payload = json.dumps({"type": "stats", "stats": stats, "node_id": self._relay_node_id})
        if self._relay_mode and self._mqtt_client and self._code:
            try:
                self._mqtt_client.publish(_topic_host(self._code), payload, qos=1)
            except Exception:
                pass
        else:
            with self._lock:
                sock = self._sock
                if sock is not None:
                    try:
                        sock.sendall((payload + "\n").encode("utf-8"))
                    except OSError:
                        try:
                            sock.shutdown(socket.SHUT_RDWR)
                        except OSError:
                            pass

    def leave(self, notify: bool = True) -> None:
        with self._lock:
            self.connected = False
            was_relay = self._relay_mode
            client = self._mqtt_client
            self._mqtt_client = None
            code = self._code
            node_id = self._relay_node_id
            sock = self._sock
            self._sock = None
            self._relay_mode = False
            self._relay_node_id = None
        if was_relay and client is not None:
            try:
                if notify and code and node_id:
                    client.publish(_topic_host(code), json.dumps({
                        "type": "leave", "node_id": node_id
                    }), qos=1)
                    time.sleep(0.1)
            except Exception:
                pass
            try:
                client.disconnect()
            except Exception:
                pass
            try:
                client.loop_stop()
            except Exception:
                pass
        if sock is not None:
            try:
                if notify:
                    sock.sendall(b'{"type":"leave"}\n')
            except OSError:
                pass
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass

    def status(self) -> Dict[str, Any]:
        return {
            "connected": self.connected,
            "mode": "relay" if (self.connected and self._relay_mode) else ("direct" if self.connected else "disconnected"),
            "host": self._host if (self.connected and not self._relay_mode) else "",
            "code": self._code if self.connected else "",
            "name": self._name if self.connected else "",
            "auto_execute": self._auto_execute,
            "last_command": self._last_command,
            "logs": list(self._logs)[-50:],
        }
