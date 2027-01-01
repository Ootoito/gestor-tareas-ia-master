#!/usr/bin/python3
"""Gestor de instancias COTA CERO: reconciliacion periodica, solo root."""
import argparse
import base64
import fcntl
import grp
import hashlib
import hmac
import http.client
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import socket
import stat
import subprocess
import tempfile
import time
import uuid
from datetime import datetime, timezone

USERS = Path("/var/lib/cota_cero/users")
CODE = Path("/var/www/cota_cero")
CREDS = Path("/etc/cota-cero/instances")
NGINX = Path("/etc/nginx/cota-cero")
BACKENDS = NGINX / "players-backends.map"
KEYS = NGINX / "players-secrets.map"
ID = r"[1-9][0-9]{0,18}"
HEX = r"[0-9a-f]{64}"
INV = [
    "systemd-run", "--quiet", "--wait", "--pipe", "--collect",
    "--property=User=gestortareas", "--property=Group=www-data",
    "--property=WorkingDirectory=/var/www/gestor_tareas_master",
    "--property=EnvironmentFile=/etc/cota-cero/gateway.env",
    "--property=EnvironmentFile=/etc/gestor_tareas.env",
    "/var/www/gestor_tareas_master/venv/bin/python",
    "/var/www/gestor_tareas_master/manage.py", "cota_cero_estado_deseado",
]


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def run(*args, capture=False, data=None, check=True):
    return subprocess.run(args, text=True, input=data, capture_output=capture, check=check, timeout=60)


def valid_id(value):
    return isinstance(value, str) and re.fullmatch(ID, value) and int(value) <= 2**63 - 1


def safe_dir(path):
    require(path.is_dir() and path.resolve(strict=True) == path,
            f"Directorio ausente o no canonico: {path}")
    return path.stat()


def root_file(path):
    s = path.lstat()
    require(stat.S_ISREG(s.st_mode) and s.st_uid == s.st_gid == 0,
            f"Archivo no regular o propietario incorrecto: {path}")
    return s


def credential(uid, create=False):
    path = CREDS / (uid + ".env")
    if not path.exists() and not path.is_symlink() and create:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write("COTA_CERO_INSTANCE_SECRET=" + secrets.token_hex(32) + "\n")
    s = root_file(path)
    require(stat.S_IMODE(s.st_mode) == 0o600, f"Permisos incorrectos: {path}")
    m = re.fullmatch("COTA_CERO_INSTANCE_SECRET=(" + HEX + ")\n?", path.read_text())
    require(m is not None, f"Formato de credencial incorrecto: {path}")
    return m.group(1)


def parse_maps(backend_text, secret_text):
    routes, keys = {}, {}
    for line in backend_text.splitlines():
        if not line.strip():
            continue
        m = re.fullmatch(r"\s*(" + ID + r")\s+http://unix:/run/cota-cero-(" + ID + r")/uvicorn\.sock;\s*", line)
        require(m and valid_id(m.group(1)) and m.group(1) == m.group(2)
                and m.group(1) not in routes, "Tabla de sockets no valida.")
        routes[m.group(1)] = m.group(1)
    for line in secret_text.splitlines():
        if not line.strip():
            continue
        m = re.fullmatch(r'\s*(' + ID + r')\s+"(' + HEX + r')";\s*', line)
        require(m and valid_id(m.group(1)) and m.group(1) not in keys,
                "Tabla de credenciales no valida.")
        keys[m.group(1)] = m.group(2)
    require(set(routes) == set(keys) and len(keys) <= 5, "Tablas incompatibles.")
    return keys


def active_ids():
    result = run("systemctl", "list-units", "--type=service", "--all", "--plain",
                 "--no-legend", "--state=active,activating,reloading,deactivating",
                 "cota-cero@*.service", capture=True)
    ids = set()
    for line in result.stdout.splitlines():
        if not line.strip():
            continue
        m = re.fullmatch(r"cota-cero@(" + ID + r")\.service", line.split()[0])
        require(m and valid_id(m.group(1)), "Servicio COTA CERO no reconocido.")
        ids.add(m.group(1))
    return ids


def account(uid, create=False):
    name = "ccu" + uid
    try:
        p = pwd.getpwnam(name)
    except KeyError:
        if not create:
            return None
        try:
            grp.getgrnam(name)
        except KeyError:
            pass
        else:
            raise RuntimeError(f"Grupo preexistente sin cuenta: {name}")
        run("useradd", "--system", "--user-group", "--no-create-home",
            "--home-dir", "/nonexistent", "--shell", "/usr/sbin/nologin", name)
        p = pwd.getpwnam(name)
    g = grp.getgrnam(name)
    require(p.pw_uid != 0 and p.pw_gid == g.gr_gid and
            p.pw_dir == "/nonexistent" and p.pw_shell == "/usr/sbin/nologin"
            and set(os.getgrouplist(name, p.pw_gid)) == {p.pw_gid},
            f"Cuenta de servicio incompatible: {name}")
    require(run("passwd", "-S", name, capture=True).stdout.split()[1] == "L",
            f"Cuenta de servicio no bloqueada: {name}")
    return p


def check_player(uid, p, create=False):
    player = USERS / uid
    save = player / "saves"
    if not player.exists() and not player.is_symlink():
        if not create:
            return
        player.mkdir(mode=0o700)
    st = safe_dir(player)
    require(st.st_uid == st.st_gid == 0 and not (st.st_mode & 0o027),
            f"Directorio de jugador incompatible: {player}")
    if not save.exists() and not save.is_symlink():
        if not create:
            return
        save.mkdir(mode=0o700)
        os.chown(save, p.pw_uid, p.pw_gid)
    st = safe_dir(save)
    require(p is not None and (st.st_uid, st.st_gid) == (p.pw_uid, p.pw_gid)
            and stat.S_IMODE(st.st_mode) == 0o700,
            f"Directorio de guardados incompatible: {save}")
    if create:
        name = p.pw_name
        for path in (USERS.parent, USERS, player):
            run("setfacl", "-m", f"u:{name}:--x", str(path))
        run("setfacl", "-m", f"u:{name}:r-x", str(CODE))
        run("runuser", "-u", name, "--", "test", "-w", str(save))
        run("runuser", "-u", name, "--", "test", "!", "-w", str(CODE / "main.py"))
        run("runuser", "-u", name, "--", "test", "!", "-x", str(USERS.parent / "saves"))


def probe(uid, secret=None, identity=None):
    cmd = ["runuser", "-u", "www-data", "--", "curl", "--max-time", "3",
           "--unix-socket", f"/run/cota-cero-{uid}/uvicorn.sock",
           "-sS", "-o", "/dev/null", "-w", "%{http_code}", "http://localhost/"]
    config = None
    if secret is not None:
        cmd += ["--config", "-"]
        config = f'header = "X-Cota-User-Id: {identity}"\nheader = "X-Cota-Instance-Secret: {secret}"\n'
    result = run(*cmd, capture=True, data=config, check=False)
    return result.stdout.strip() if result.returncode == 0 else "000"


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_write(path, data, mode=0o600):
    fd, tmp = tempfile.mkstemp(prefix=".alta-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            os.fchmod(f.fileno(), mode)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        sync_directory(path.parent)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


STATE = Path("/var/lib/cota-cero-manager")
RUNTIME = Path("/run/cota-cero-manager")


def plan_instances(data):
    require(type(data.get("schema_version")) is int and data["schema_version"] == 1
            and type(data.get("max_players")) is int and data["max_players"] == 5,
            "Contrato de plan incompatible.")
    rows = data.get("instances")
    require(isinstance(rows, list) and len(rows) <= 5, "Maximo de cinco instancias.")
    result, slots = {}, set()
    for row in rows:
        require(isinstance(row, dict), "Fila de plan invalida.")
        uid, slot = row.get("user_id"), row.get("slot")
        require(valid_id(uid) and uid not in result and type(slot) is int
                and 1 <= slot <= 5 and slot not in slots, "Identidad/plaza invalida.")
        require(row.get("service") == f"cota-cero@{uid}.service"
                and row.get("os_user") == f"ccu{uid}"
                and row.get("save_dir") == f"/var/lib/cota_cero/users/{uid}/saves"
                and row.get("socket") == f"/run/cota-cero-{uid}/uvicorn.sock",
                "Rutas de plan incompatibles.")
        desired, token = row.get("desired_running"), row.get("restart_token")
        require(type(desired) is bool, "Estado deseado invalido.")
        if token is not None:
            require(desired and isinstance(token, str) and str(uuid.UUID(token)) == token,
                    "Token de reinicio invalido.")
        result[uid] = {"desired": desired, "token": token}
        slots.add(slot)
    return result


def error_code(exc):
    # No imprimir stdout, stderr, cabeceras, credenciales ni JSON de terceros.
    if isinstance(exc, subprocess.CalledProcessError):
        return f"comando {Path(exc.cmd[0]).name}: {exc.returncode}"
    if isinstance(exc, subprocess.TimeoutExpired):
        return f"tiempo agotado: {Path(exc.cmd[0]).name}"
    return type(exc).__name__


def reconcile(desired, ops):
    """Ordering: remove stale routes, stop stale motors, start/verify, publish."""
    wanted = {uid for uid, state in desired.items() if state["desired"]}
    old_routes = ops.routes()
    active = ops.active()
    # Existing enabled instances are disarmed: only the reconciler starts at boot.
    ops.disarm()
    kept = old_routes & wanted
    try:
        if kept != old_routes:
            ops.publish(kept)
    finally:
        # Even if the proxy update fails, denied players must stop.
        # No additional starts if a stale motor cannot be stopped.
        for uid in sorted(active - wanted, key=int):
            ops.stop(uid)
    active = ops.active()
    require(active <= wanted and len(active | wanted) <= 5,
            "No se pudo confirmar la retirada de instancias no deseadas.")
    observed, ready = {}, set()
    for uid, request in sorted(desired.items(), key=lambda item: int(item[0])):
        if not request["desired"]:
            observed[uid] = ops.observe(uid, "stopped")
            continue
        try:
            secret = ops.prepare(uid)
            restart = ops.ensure(uid, request["token"], secret)
            observed[uid] = ops.observe(uid, "running")
            if restart:
                observed[uid].update(restart)
            ready.add(uid)
        except Exception as exc:
            print(f"Jugador {uid}: error de reconciliacion ({error_code(exc)})", flush=True)
            observed[uid] = ops.observe(uid, "failed")
            outcome = ops.restart_info(uid, request["token"])
            if outcome:
                observed[uid].update(outcome)
    # Recheck plan just before publishing newly prepared endpoints. If the
    # administrator changed it during this cycle, defer publication to next cycle.
    latest = ops.current_plan()
    if latest != desired:
        still_wanted = {uid for uid, item in latest.items() if item["desired"]}
        try:
            # Preserve healthy existing routes; never publish new stale ones.
            ops.publish(kept & ready & still_wanted)
        finally:
            for uid in sorted(ops.active() - still_wanted, key=int):
                ops.stop(uid)
        raise RuntimeError("Plan cambiado durante la reconciliacion.")
    # Also repairs a credential map that differs from the private instance file.
    ops.publish(ready)
    return observed


class SystemOps:
    def __init__(self):
        self.journal_path = STATE / "restart-journal.json"
        self.pending_path = STATE / "routes-pending.json"
        if self.journal_path.exists() or self.journal_path.is_symlink():
            require(stat.S_IMODE(root_file(self.journal_path).st_mode) == 0o600,
                    "Diario de reinicio no privado.")
            self.journal = json.loads(self.journal_path.read_text())
            require(isinstance(self.journal, dict), "Diario de reinicio invalido.")
            for uid, entry in self.journal.items():
                require(valid_id(uid) and isinstance(entry, dict)
                        and entry.get("outcome") in ("reserved", "done", "failed")
                        and str(uuid.UUID(entry["token"])) == entry["token"],
                        "Entrada de diario invalida.")
        else:
            self.journal = {}

    def recover_routes(self):
        if not self.pending_path.exists() and not self.pending_path.is_symlink():
            return
        require(stat.S_IMODE(root_file(self.pending_path).st_mode) == 0o600,
                "Diario de rutas no privado.")
        pending = json.loads(self.pending_path.read_text())
        b = base64.b64decode(pending["backends"], validate=True)
        k = base64.b64decode(pending["keys"], validate=True)
        parse_maps(b.decode(), k.decode())
        atomic_write(BACKENDS, b)
        atomic_write(KEYS, k)
        run("nginx", "-t")
        run("systemctl", "reload", "nginx")
        self.pending_path.unlink()
        sync_directory(self.pending_path.parent)

    def current_plan(self):
        return plan_instances(json.loads(run(*INV, capture=True).stdout))

    def _maps(self):
        root_file(BACKENDS)
        require(stat.S_IMODE(root_file(KEYS).st_mode) == 0o600, "Tabla de claves no privada.")
        b, k = BACKENDS.read_bytes(), KEYS.read_bytes()
        keys = parse_maps(b.decode(), k.decode())
        # A map may have stale revoked ids; validate format but do not require
        # their credentials, since they must be removable even after an incident.
        return b, k, keys

    def routes(self):
        return set(self._maps()[2])

    def active(self):
        return active_ids()

    def disarm(self):
        out = run("systemctl", "list-unit-files", "--no-legend", "--no-pager",
                  "cota-cero@*.service", capture=True).stdout
        for line in out.splitlines():
            parts = line.split()
            if len(parts) < 2 or parts[1] not in ("enabled", "enabled-runtime"):
                continue
            if parts[0] == "cota-cero@.service":
                raise RuntimeError("Plantilla habilitada inesperadamente.")
            m = re.fullmatch(r"cota-cero@(" + ID + r")\.service", parts[0])
            require(m and valid_id(m.group(1)), "Unidad habilitada invalida.")
            run("systemctl", "disable", parts[0])

    def publish(self, ids):
        require(len(ids) <= 5 and all(valid_id(i) for i in ids), "Rutas invalidas.")
        b, k, old = self._maps()
        values = {i: credential(i) for i in ids}
        if old == values:
            return
        ordered = sorted(ids, key=int)
        new_b = "".join(f"{i} http://unix:/run/cota-cero-{i}/uvicorn.sock;\n" for i in ordered)
        new_k = "".join(f'{i} "{values[i]}";\n' for i in ordered)
        backup = Path(tempfile.mkdtemp(prefix="routes-", dir=STATE))
        atomic_write(backup / BACKENDS.name, b)
        atomic_write(backup / KEYS.name, k)
        atomic_write(self.pending_path, json.dumps({
            "backends": base64.b64encode(b).decode(),
            "keys": base64.b64encode(k).decode(),
        }).encode())
        try:
            atomic_write(BACKENDS, new_b.encode())
            atomic_write(KEYS, new_k.encode())
            run("nginx", "-t")
            run("systemctl", "reload", "nginx")
        except BaseException:
            self.recover_routes()
            raise
        self.pending_path.unlink()
        sync_directory(self.pending_path.parent)

    def stop(self, uid):
        run("systemctl", "stop", f"cota-cero@{uid}.service")
        require(uid not in self.active(), "Motor no detenido.")

    def prepare(self, uid):
        p = account(uid, create=True)
        check_player(uid, p, create=True)
        for other in self.routes() - {uid}:
            run("runuser", "-u", p.pw_name, "--", "test", "!", "-x", str(USERS / other / "saves"))
        return credential(uid, create=True)

    def _save_restart(self, uid, token, outcome):
        self.journal[uid] = {"token": token, "outcome": outcome}
        atomic_write(self.journal_path, json.dumps(self.journal, sort_keys=True).encode())

    def restart_info(self, uid, token):
        if not token:
            return {}
        entry = self.journal.get(uid, {})
        if entry.get("token") != token:
            return {}
        outcome = entry["outcome"]
        return {"restart_token": token,
                "restart_result": "indeterminate" if outcome == "reserved" else outcome}

    def ensure(self, uid, token, secret):
        service = f"cota-cero@{uid}.service"
        # Reserve a token on disk BEFORE the external action: never repeat a
        # potentially completed restart after a crash. An administrator may
        # issue a fresh token if outcome is indeterminate.
        new_restart = token is not None and self.journal.get(uid, {}).get("token") != token
        if new_restart:
            self._save_restart(uid, token, "reserved")
        try:
            if new_restart and uid in self.active():
                run("systemctl", "restart", service)
            elif uid not in self.active():
                run("systemctl", "start", service)
            for _ in range(12):
                if probe(uid) == "403" and probe(uid, secret, uid) == "200":
                    break
                time.sleep(1)
            else:
                raise RuntimeError("Motor no disponible.")
            require(probe(uid, secret, "0") == "403", "Identidad incorrecta aceptada.")
            if new_restart:
                self._save_restart(uid, token, "done")
        except Exception:
            if new_restart:
                self._save_restart(uid, token, "failed")
            raise
        return self.restart_info(uid, token)

    def observe(self, uid, state):
        result = {"state": state}
        try:
            data = run("systemctl", "show", f"cota-cero@{uid}.service",
                       "-p", "MemoryCurrent", "-p", "CPUUsageNSec", "-p", "NRestarts",
                       capture=True, check=False).stdout
            values = dict(line.split("=", 1) for line in data.splitlines() if "=" in line)
            for source, target in (("MemoryCurrent", "memory_bytes"),
                                   ("CPUUsageNSec", "cpu_ns"), ("NRestarts", "restarts")):
                value = values.get(source, "")
                if value.isascii() and value.isdigit() and len(value) <= 20:
                    n = int(value)
                    if n < 2**64 - 1:
                        result[target] = n
        except Exception:
            pass
        if state == "stopped":
            try:
                pwd.getpwnam("ccu" + uid)
            except KeyError:
                result["state"] = "unprovisioned"
        return result



# Game-only bulletin bridge. Fixed socket paths and a distinct server proof.
MAX_BULLETINS = 100
BULLETIN_BATCH = 20
BULLETIN_COMMAND = INV[:-1] + ["cota_cero_comunicados"]


class UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__("localhost", timeout=3)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def bulletin_exchange(uid, batch):
    require(valid_id(uid), "Identidad de comunicado invalida.")
    secret = credential(uid)
    proof = hmac.new(secret.encode("ascii"), b"COTA-CERO:MANDO:V1",
                     hashlib.sha256).hexdigest()
    conn = UnixHTTPConnection(f"/run/cota-cero-{uid}/uvicorn.sock")
    try:
        conn.request("POST", "/api/_mando/intercambio",
                     body=json.dumps({"messages": batch}, ensure_ascii=False).encode("utf-8"),
                     headers={"Content-Type": "application/json",
                              "X-Cota-User-Id": uid,
                              "X-Cota-Instance-Secret": secret,
                              "X-Cota-Mando-Proof": proof})
        response = conn.getresponse()
        require(response.status == 200, "Intercambio no disponible.")
        raw = response.read(32769)
        require(len(raw) <= 32768, "Respuesta de comunicado excesiva.")
        payload = json.loads(raw)
        require(type(payload) is dict and set(payload) == {"receipts"},
                "Respuesta de comunicado invalida.")
        receipts = payload["receipts"]
        require(type(receipts) is list and len(receipts) == len(batch),
                "Acuses de comunicado invalidos.")
        for row, original in zip(receipts, batch):
            require(type(row) is dict and set(row) == {"id", "state"}
                    and row["id"] == original["id"]
                    and row["state"] in ("PENDING", "RECEIVED", "READ"),
                    "Acuse de comunicado invalido.")
        return receipts
    finally:
        conn.close()


def deliver_bulletins(observed):
    """No effect on reconciled services if the optional bridge fails."""
    result = run(*BULLETIN_COMMAND, capture=True)
    require(len(result.stdout) <= 30_000_000, "Cola de comunicados excesiva.")
    batches = json.loads(result.stdout)
    require(type(batches) is dict and len(batches) <= 5, "Cola invalida.")
    for uid, rows in batches.items():
        require(valid_id(uid) and type(rows) is list and len(rows) <= MAX_BULLETINS,
                "Cola de destinatario invalida.")
        seen = set()
        for row in rows:
            require(type(row) is dict and set(row) == {"id", "priority", "subject", "body"}
                    and type(row["id"]) is str and str(uuid.UUID(row["id"])) == row["id"]
                    and row["id"] not in seen and row["priority"] in ("NORMAL", "PRIORITY", "URGENT")
                    and type(row["subject"]) is str and 0 < len(row["subject"]) <= 120
                    and type(row["body"]) is str and 0 < len(row["body"]) <= 4000,
                    "Comunicado invalido.")
            seen.add(row["id"])
    for uid, rows in batches.items():
        if observed.get(uid, {}).get("state") != "running" or not rows:
            continue
        receipts = []
        try:
            for start in range(0, len(rows), BULLETIN_BATCH):
                receipts.extend(bulletin_exchange(uid, rows[start:start+BULLETIN_BATCH]))
        except Exception as exc:
            print(f"Jugador {uid}: intercambio de comunicados pendiente ({error_code(exc)})", flush=True)
        # Preserve positive acknowledgements from completed batches even if
        # a later request failed. Pending rows have no mutation in the portal.
        acknowledgements = [r for r in receipts if r["state"] != "PENDING"]
        if acknowledgements:
            try:
                run(*BULLETIN_COMMAND, "--acuse", capture=True,
                    data=json.dumps({"user_id": int(uid), "receipts": acknowledgements}))
            except Exception as exc:
                print(f"Jugador {uid}: acuses pendientes ({error_code(exc)})", flush=True)


MISSION_COMMAND = INV[:-1] + ["cota_cero_misiones_mando"]
MISSION_MAX_JOBS = 5
MISSION_MAX_DOCUMENT = 524288


def mission_exchange(uid, row):
    require(valid_id(uid), "Identidad de mision invalida.")
    secret = credential(uid)
    proof = hmac.new(secret.encode("ascii"), b"COTA-CERO:MANDO:V1",
                     hashlib.sha256).hexdigest()
    conn = UnixHTTPConnection(f"/run/cota-cero-{uid}/uvicorn.sock")
    try:
        conn.request("POST", "/api/_mando/misiones",
                     body=json.dumps(row, ensure_ascii=True).encode("ascii"),
                     headers={"Content-Type": "application/json",
                              "X-Cota-User-Id": uid,
                              "X-Cota-Instance-Secret": secret,
                              "X-Cota-Mando-Proof": proof})
        response = conn.getresponse()
        require(response.status == 200, "Intercambio de mision no disponible.")
        raw = response.read(4097)
        require(len(raw) <= 4096, "Acuse de mision excesivo.")
        result = json.loads(raw)
        require(type(result) is dict and set(result) == {"id", "digest", "operation", "state", "session_id"}
                and all(result[k] == row[k] for k in ("id", "digest", "operation")),
                "Acuse de mision invalido.")
        state, session = result["state"], result["session_id"]
        require((row["operation"] == "validate" and state in ("VALID", "INVALID") and session is None)
                or (row["operation"] == "offer" and
                    ((state in ("OFFERED", "INVALID") and session is None)
                     or (state == "STARTED" and type(session) is str and re.fullmatch(r"[0-9a-f]{32}", session)))),
                "Estado de mision invalido.")
        return result
    finally:
        conn.close()


def deliver_missions(observed):
    output = run(*MISSION_COMMAND, capture=True).stdout
    # In the worst case the JSON string escapes every character of a bounded
    # document. Never forward a path or process credential from the portal.
    require(len(output) <= 27_000_000, "Cola de misiones excesiva.")
    batches = json.loads(output)
    require(type(batches) is dict and len(batches) <= 5, "Cola de misiones invalida.")
    for uid, rows in batches.items():
        require(valid_id(uid) and type(rows) is list and len(rows) <= MISSION_MAX_JOBS,
                "Destinatario de mision invalido.")
        seen = set()
        for row in rows:
            require(type(row) is dict and set(row) == {"id", "digest", "document", "operation"}
                    and type(row["id"]) is str and str(uuid.UUID(row["id"])) == row["id"]
                    and row["id"] not in seen and row["operation"] in ("validate", "offer")
                    and type(row["digest"]) is str and re.fullmatch(HEX, row["digest"])
                    and type(row["document"]) is str and len(row["document"]) <= MISSION_MAX_DOCUMENT
                    and hashlib.sha256(row["document"].encode("ascii")).hexdigest() == row["digest"],
                    "Documento de mision invalido.")
            seen.add(row["id"])
    for uid, rows in batches.items():
        if observed.get(uid, {}).get("state") != "running":
            continue
        for row in rows:
            try:
                result = mission_exchange(uid, row)
                if result["state"] != "OFFERED":
                    run(*MISSION_COMMAND, "--acuse", capture=True,
                        data=json.dumps({"user_id": int(uid), "receipt": result}))
            except Exception as exc:
                print(f"Jugador {uid}: mision pendiente ({error_code(exc)})", flush=True)


def tracking_exchange(uid, ack):
    require(valid_id(uid), "Identidad de seguimiento invalida.")
    secret = credential(uid)
    proof = hmac.new(secret.encode("ascii"), b"COTA-CERO:MANDO:V1",
                     hashlib.sha256).hexdigest()
    conn = UnixHTTPConnection(f"/run/cota-cero-{uid}/uvicorn.sock")
    try:
        conn.request("POST", "/api/_mando/seguimiento",
                     body=json.dumps({"ack": ack}).encode("ascii"),
                     headers={"Content-Type": "application/json", "X-Cota-User-Id": uid,
                              "X-Cota-Instance-Secret": secret, "X-Cota-Mando-Proof": proof})
        response = conn.getresponse()
        require(response.status == 200, "Seguimiento no disponible.")
        raw = response.read(262145)
        require(len(raw) <= 262144, "Seguimiento excesivo.")
        result = json.loads(raw)
        if ack:
            require(result == {"acknowledged": True}, "Acuse invalido.")
        else:
            require(type(result) is dict and set(result) == {"current", "terminal"}
                    and type(result["terminal"]) is list and len(result["terminal"]) <= 5,
                    "Seguimiento invalido.")
        return result
    finally:
        conn.close()


def deliver_tracking(observed):
    for uid, state in observed.items():
        if state.get("state") != "running":
            continue
        try:
            payload = tracking_exchange(uid, [])
            result = run(*MISSION_COMMAND, "--seguimiento", capture=True,
                         data=json.dumps({"user_id": int(uid), "tracking": payload},
                                         ensure_ascii=False))
            ack = json.loads(result.stdout)["ack"]
            require(ack == [row["session_id"] for row in payload["terminal"]],
                    "Acuse de seguimiento invalido.")
            if ack:
                tracking_exchange(uid, ack)
        except Exception as exc:
            print(f"Jugador {uid}: seguimiento pendiente ({error_code(exc)})", flush=True)


def decision_exchange(uid, assignments):
    require(valid_id(uid), "Identidad de respuestas invalida.")
    secret = credential(uid)
    proof = hmac.new(secret.encode("ascii"), b"COTA-CERO:MANDO:V1",
                     hashlib.sha256).hexdigest()
    conn = UnixHTTPConnection(f"/run/cota-cero-{uid}/uvicorn.sock")
    try:
        conn.request("POST", "/api/_mando/decisiones",
                     body=json.dumps({"assignments": assignments}).encode("ascii"),
                     headers={"Content-Type": "application/json", "X-Cota-User-Id": uid,
                              "X-Cota-Instance-Secret": secret, "X-Cota-Mando-Proof": proof})
        response = conn.getresponse()
        require(response.status == 200, "Respuestas no disponibles.")
        raw = response.read(1500001)
        require(len(raw) <= 1500000, "Lote excesivo.")
        result = json.loads(raw)
        require(type(result) is dict and set(result) == {"decisions"}
                and type(result["decisions"]) is list and len(result["decisions"]) <= 100,
                "Respuestas invalidas.")
        return result["decisions"]
    finally:
        conn.close()


def deliver_decisions(observed):
    if not any(state.get("state") == "running" for state in observed.values()):
        return
    batches = json.loads(run(*MISSION_COMMAND, "--decisiones", capture=True).stdout)
    require(type(batches) is dict, "Plan de respuestas invalido.")
    for uid, state in observed.items():
        if state.get("state") != "running" or uid not in batches:
            continue
        try:
            rows = decision_exchange(uid, batches[uid])
            if rows:
                result = run(*MISSION_COMMAND, "--respuesta", capture=True,
                             data=json.dumps({"user_id": int(uid), "decisions": rows}, ensure_ascii=False))
                require(json.loads(result.stdout)["ack"] == [row["id"] for row in rows],
                        "Acuse de respuestas invalido.")
        except Exception as exc:
            print(f"Jugador {uid}: respuestas pendientes ({error_code(exc)})", flush=True)


CORRESPONDENCE_COMMAND = INV[:-1] + ["cota_cero_correspondencia"]


def correspondence_exchange(uid, ack):
    require(valid_id(uid), "Identidad de correspondencia invalida.")
    secret = credential(uid)
    proof = hmac.new(secret.encode("ascii"), b"COTA-CERO:MANDO:V1",
                     hashlib.sha256).hexdigest()
    conn = UnixHTTPConnection(f"/run/cota-cero-{uid}/uvicorn.sock")
    try:
        conn.request("POST", "/api/_mando/correspondencia",
                     body=json.dumps({"ack": ack}).encode("ascii"),
                     headers={"Content-Type": "application/json", "X-Cota-User-Id": uid,
                              "X-Cota-Instance-Secret": secret, "X-Cota-Mando-Proof": proof})
        response = conn.getresponse()
        require(response.status == 200, "Correspondencia no disponible.")
        raw = response.read(250001)
        require(len(raw) <= 250000, "Lote excesivo.")
        result = json.loads(raw)
        require(type(result) is dict and set(result) == {"messages"}
                and type(result["messages"]) is list and len(result["messages"]) <= 10,
                "Correspondencia invalida.")
        return result["messages"]
    finally:
        conn.close()


def deliver_correspondence(observed):
    for uid, state in observed.items():
        if state.get("state") != "running":
            continue
        try:
            rows = correspondence_exchange(uid, [])
            if not rows:
                continue
            result = run(*CORRESPONDENCE_COMMAND, capture=True,
                         data=json.dumps({"user_id": int(uid), "messages": rows}, ensure_ascii=False))
            ack = json.loads(result.stdout)["ack"]
            require(ack == [row["id"] for row in rows], "Acuse de correspondencia invalido.")
            correspondence_exchange(uid, ack)
        except Exception as exc:
            print(f"Jugador {uid}: correspondencia pendiente ({error_code(exc)})", flush=True)


CATALOGUE_COMMAND = INV[:-1] + ["cota_cero_catalogo_submarinos"]
CATALOGUE_NAME = "catalogo_submarinos.json"
CATALOGUE_MAX_BYTES = 2 * 1024 * 1024


def publish_catalogue():
    """Publish a read-only shared snapshot; never accept player input here."""
    root = safe_dir(USERS)
    require(root.st_uid == root.st_gid == 0 and not (root.st_mode & 0o022),
            "Directorio de catálogo no protegido.")
    path = USERS / CATALOGUE_NAME
    if path.exists() or path.is_symlink():
        previous = root_file(path)
        require(not (previous.st_mode & 0o022), "Catálogo anterior no protegido.")
    try:
        result = run(*CATALOGUE_COMMAND, capture=True)
        raw = result.stdout.encode("utf-8")
        require(len(raw) <= CATALOGUE_MAX_BYTES, "Catálogo excesivo.")
        payload = json.loads(raw)
        require(type(payload) is dict and set(payload) == {"schema_version", "models"}
                and type(payload["schema_version"]) is int and payload["schema_version"] == 1
                and type(payload["models"]) is list and len(payload["models"]) <= 128,
                "Catálogo inválido.")
    except Exception:
        # Never renew a stale publication on export failure.
        if path.exists():
            path.unlink()
            sync_directory(path.parent)
        raise
    atomic_write(path, raw, 0o644)


def private_dir(path, mode):
    st = safe_dir(path)
    require(st.st_uid == st.st_gid == 0 and stat.S_IMODE(st.st_mode) == mode,
            f"Permisos no validos: {path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Validar plan y configuracion, no aplicar cambios.")
    args = parser.parse_args()
    require(os.geteuid() == 0, "Se requiere root.")
    os.umask(0o077)
    for path in (STATE, CREDS, NGINX):
        private_dir(path, 0o700)
    private_dir(RUNTIME, 0o755)
    safe_dir(USERS)
    safe_dir(CODE)
    locations = (NGINX / "locations.conf").read_text()
    require("proxy_pass $cota_backend;" in locations and
            "proxy_set_header X-Cota-Instance-Secret $cota_instance_secret;" in locations,
            "Falta encaminamiento multiusuario.")
    fd = os.open(CREDS / ".alta.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        ops = SystemOps()
        desired = ops.current_plan()
        if args.check:
            require(not ops.pending_path.exists(), "Hay una recuperacion de rutas pendiente.")
            ops.routes()
            run("nginx", "-t")
            print("Plan valido. Instancias autorizadas:", len(desired))
            print("Motores solicitados:", sum(x["desired"] for x in desired.values()))
            print("Sin cambios aplicados.")
            return
        ops.recover_routes()
        observed = reconcile(desired, ops)
        try:
            publish_catalogue()
        except Exception as exc:
            print(f"Catálogo no disponible ({error_code(exc)})", flush=True)
        report = {"schema_version": 1, "generated_at": datetime.now(timezone.utc).isoformat(),
                  "instances": observed}
        atomic_write(RUNTIME / "status.json", json.dumps(report).encode(), 0o644)
        try:
            deliver_decisions(observed)
        except Exception as exc:
            print(f"Respuestas pendientes ({error_code(exc)})", flush=True)
        try:
            deliver_missions(observed)
        except Exception as exc:
            print(f"Misiones pendientes ({error_code(exc)})", flush=True)
        try:
            deliver_tracking(observed)
        except Exception as exc:
            print(f"Seguimiento pendiente ({error_code(exc)})", flush=True)
        try:
            deliver_correspondence(observed)
        except Exception as exc:
            print(f"Correspondencia pendiente ({error_code(exc)})", flush=True)
        try:
            deliver_bulletins(observed)
        except Exception as exc:
            print(f"Comunicados pendientes ({error_code(exc)})", flush=True)
        print(f"Reconciliacion completada: {len(desired)}/5 plazas autorizadas.", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Keep last report; it will become stale. No misleading fresh state.
        print("ERROR de gestor:", error_code(exc), flush=True)
        raise SystemExit(1)
