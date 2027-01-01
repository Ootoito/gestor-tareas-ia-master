import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

# Pure logic tests also run on Windows. The OS adapter is Linux-only.
import sys
import types
for name in ("fcntl", "grp", "pwd"):
    if os.name == "nt" and name not in sys.modules:
        sys.modules[name] = types.ModuleType(name)
import manager as m


def row(uid, slot=1, desired=True, token=None):
    return {"user_id":uid,"slot":slot,"service":f"cota-cero@{uid}.service",
            "os_user":f"ccu{uid}", "save_dir":f"/var/lib/cota_cero/users/{uid}/saves",
            "socket":f"/run/cota-cero-{uid}/uvicorn.sock",
            "desired_running":desired,"restart_token":token}


def plan(*rows):
    return {"schema_version":1,"max_players":5,"instances":list(rows)}


class Fake:
    def __init__(self, desired, active=(), routes=(), fail=(), latest=None):
        self.desired=desired; self.a=set(active); self.r=set(routes)
        self.fail=set(fail); self.latest=desired if latest is None else latest
        self.events=[]
    def routes(self): return set(self.r)
    def active(self): return set(self.a)
    def disarm(self): self.events.append(("disarm",))
    def publish(self, ids):
        self.r=set(ids); self.events.append(("publish",set(ids)))
    def stop(self, uid):
        self.events.append(("stop",uid))
        if "stop"+uid in self.fail: raise RuntimeError()
        self.a.discard(uid)
    def prepare(self, uid):
        self.events.append(("prepare",uid))
        if uid in self.fail: raise RuntimeError()
        return "a"*64
    def ensure(self, uid, token, secret):
        self.events.append(("ensure",uid,token)); self.a.add(uid)
        return {}
    def observe(self, uid, state): return {"state":state}
    def restart_info(self, uid, token): return {}
    def current_plan(self): return self.latest


class PlanTests(unittest.TestCase):
    def test_two_valid(self):
        d=m.plan_instances(plan(row("4"),row("22",2)))
        self.assertEqual(set(d),{"4","22"})
    def test_rejects_bad_ids_slots_bools_paths(self):
        for r in (row("../4"),row("04"),row("4",True),row("4",6),row("4",desired=1),
                  {**row("4"),"service":"nginx.service"},
                  {**row("4"),"save_dir":"/etc"},
                  {**row("4"),"socket":"/run/gestor_tareas/gestor_tareas.sock"},
                  {**row("4"),"restart_token":"not-a-uuid"}):
            with self.subTest(r=r), self.assertRaises((RuntimeError, ValueError)):
                m.plan_instances(plan(r))
    def test_duplicate_slot_and_uid(self):
        for rows in [(row("4"),row("22")),(row("4"),row("4",2))]:
            with self.assertRaises(RuntimeError): m.plan_instances(plan(*rows))
    def test_six_denied(self):
        with self.assertRaises(RuntimeError): m.plan_instances(plan(*(row(str(i),i) for i in range(1,7))))
    def test_stopped_with_token_denied(self):
        with self.assertRaises(RuntimeError):
            m.plan_instances(plan(row("4",desired=False,token="00000000-0000-0000-0000-000000000001")))


class ReconcileTests(unittest.TestCase):
    def test_first_existing_plus_new(self):
        d=m.plan_instances(plan(row("4"),row("22",2)))
        ops=Fake(d,active=["4"],routes=["4"])
        result=m.reconcile(d,ops)
        self.assertEqual(ops.a,{"4","22"}); self.assertEqual(ops.r,ops.a)
        self.assertNotIn(("stop","4"),ops.events)
        self.assertEqual(result["22"]["state"],"running")
    def test_revocation_removes_route_before_stop_and_start(self):
        d=m.plan_instances(plan(row("22",2)))
        ops=Fake(d,active=["4"],routes=["4"])
        m.reconcile(d,ops)
        self.assertLess(ops.events.index(("publish",set())),ops.events.index(("stop","4")))
        self.assertLess(ops.events.index(("stop","4")),ops.events.index(("prepare","22")))
        self.assertEqual(ops.r,{"22"})
    def test_stop_keeps_slot_but_no_route(self):
        d=m.plan_instances(plan(row("4",desired=False)))
        ops=Fake(d,active=["4"],routes=["4"])
        self.assertEqual(m.reconcile(d,ops)["4"]["state"],"stopped")
        self.assertFalse(ops.a); self.assertFalse(ops.r)
    def test_failure_isolated(self):
        d=m.plan_instances(plan(row("4"),row("22",2)))
        ops=Fake(d,active=["4"],routes=["4"],fail=["22"])
        result=m.reconcile(d,ops)
        self.assertEqual(result["22"]["state"],"failed")
        self.assertEqual(ops.r,{"4"})
    def test_stale_stop_failure_blocks_new_start(self):
        d=m.plan_instances(plan(row("22",2)))
        ops=Fake(d,active=["4"],routes=["4"],fail=["stop4"])
        with self.assertRaises(RuntimeError): m.reconcile(d,ops)
        self.assertNotIn(("prepare","22"),ops.events)
        self.assertFalse(ops.r)
    def test_plan_changes_in_flight_no_new_route(self):
        d=m.plan_instances(plan(row("4"),row("22",2)))
        latest=m.plan_instances(plan(row("4")))
        ops=Fake(d,active=["4"],routes=["4"],latest=latest)
        with self.assertRaises(RuntimeError): m.reconcile(d,ops)
        self.assertEqual(ops.r,{"4"}); self.assertEqual(ops.a,{"4"})
    def test_all_five(self):
        d=m.plan_instances(plan(*(row(str(i),i) for i in range(1,6))))
        ops=Fake(d)
        m.reconcile(d,ops)
        self.assertEqual(len(ops.a),5); self.assertEqual(ops.a,ops.r)


class RestartTests(unittest.TestCase):
    @unittest.skipIf(os.name!="posix","Permisos POSIX")
    def test_restart_once_and_reserved_does_not_repeat(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(m,"STATE",Path(tmp)),patch.object(m,"root_file",side_effect=lambda path:path.lstat()),patch.object(m,"run") as run,patch.object(m,"probe",side_effect=lambda uid,secret=None,identity=None:"403" if identity in (None,"0") else "200"):
                ops=m.SystemOps()
                ops.active=Mock(return_value={"4"})
                t="00000000-0000-0000-0000-000000000001"
                a=ops.ensure("4",t,"a"*64)
                self.assertEqual(a["restart_result"],"done")
                ops2=m.SystemOps(); ops2.active=Mock(return_value={"4"})
                ops2.ensure("4",t,"a"*64)
                self.assertEqual(run.call_count,1)
                t2="00000000-0000-0000-0000-000000000002"
                ops2._save_restart("4",t2,"reserved")
                ops3=m.SystemOps(); ops3.active=Mock(return_value={"4"})
                self.assertEqual(ops3.ensure("4",t2,"a"*64)["restart_result"],"indeterminate")
                self.assertEqual(run.call_count,1)

    @unittest.skipIf(os.name!="posix","Permisos POSIX")
    def test_failed_restart_recorded_and_not_repeated(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(m,"STATE",Path(tmp)),patch.object(m,"run",side_effect=RuntimeError()),patch.object(m,"probe",side_effect=lambda uid,secret=None,identity=None:"403" if identity in (None,"0") else "200"):
                ops=m.SystemOps(); ops.active=Mock(return_value={"4"})
                token="00000000-0000-0000-0000-000000000003"
                with self.assertRaises(RuntimeError): ops.ensure("4",token,"a"*64)
                self.assertEqual(ops.restart_info("4",token)["restart_result"],"failed")
                self.assertEqual(ops.ensure("4",token,"a"*64)["restart_result"],"failed")


@unittest.skipIf(os.name!="posix","Permisos POSIX")
class RoutingTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root=Path(self.temp.name)
        self.b=root/"b.map"; self.k=root/"k.map"
        self.orig_b=b"4 http://unix:/run/cota-cero-4/uvicorn.sock;\n"
        self.orig_k=('4 "'+'a'*64+'";\n').encode()
        m.atomic_write(self.b,self.orig_b); m.atomic_write(self.k,self.orig_k)
        self.patches=[patch.object(m,"STATE",root),patch.object(m,"BACKENDS",self.b),
                      patch.object(m,"KEYS",self.k),patch.object(m,"root_file",side_effect=lambda path:path.lstat()),
                      patch.object(m,"credential",side_effect=lambda uid:"a"*64 if uid=="4" else "b"*64)]
        for p in self.patches:
            p.start(); self.addCleanup(p.stop)

    def test_publish_and_noop(self):
        with patch.object(m,"run") as run:
            ops=m.SystemOps()
            ops.publish({"4","22"})
            self.assertEqual(ops.routes(),{"4","22"})
            self.assertFalse(ops.pending_path.exists())
            ops.publish({"4","22"})
            self.assertEqual(run.call_count,2)

    def test_failed_validation_rolls_back(self):
        with patch.object(m,"run",side_effect=[RuntimeError(),None,None]):
            ops=m.SystemOps()
            with self.assertRaises(RuntimeError): ops.publish({"4","22"})
            self.assertEqual(self.b.read_bytes(), self.orig_b)
            self.assertEqual(self.k.read_bytes(), self.orig_k)
            self.assertFalse(ops.pending_path.exists())

    def test_crash_recovery_restores_both_maps(self):
        import base64, json
        with patch.object(m,"run"):
            ops=m.SystemOps()
            m.atomic_write(ops.pending_path,json.dumps({
                "backends":base64.b64encode(self.orig_b).decode(),
                "keys":base64.b64encode(self.orig_k).decode()}).encode())
            m.atomic_write(self.b,b"")
            ops.recover_routes()
            self.assertEqual(ops.routes(),{"4"})
            self.assertFalse(ops.pending_path.exists())




class BulletinBridgeTests(unittest.TestCase):
    def row(self):
        import uuid
        return {"id": str(uuid.uuid4()), "priority": "NORMAL",
                "subject": "Boletin", "body": "Juego ficticio"}

    def test_only_running_and_ack(self):
        import json
        one, two = self.row(), self.row()
        plan = {"4": [one], "22": [two]}
        with patch.object(m, "run", return_value=Mock(stdout=json.dumps(plan))) as run, \
             patch.object(m, "bulletin_exchange", return_value=[{"id": one["id"], "state": "READ"}]) as exchange:
            m.deliver_bulletins({"4": {"state": "running"}, "22": {"state": "stopped"}})
        exchange.assert_called_once_with("4", [one])
        self.assertEqual(run.call_count, 2)
        self.assertEqual(json.loads(run.call_args.kwargs["data"])["user_id"], 4)

    def test_failure_does_not_block_other_instance(self):
        import json
        one, two = self.row(), self.row()
        with patch.object(m, "run", return_value=Mock(stdout=json.dumps({"4": [one], "22": [two]}))) as run, \
             patch.object(m, "bulletin_exchange", side_effect=[RuntimeError(), [{"id": two["id"], "state": "RECEIVED"}]]) as exchange:
            m.deliver_bulletins({"4": {"state": "running"}, "22": {"state": "running"}})
        self.assertEqual(exchange.call_count, 2)
        self.assertEqual(json.loads(run.call_args.kwargs["data"])["user_id"], 22)

    def test_rejects_malformed_before_contact(self):
        import json
        with patch.object(m, "run", return_value=Mock(stdout=json.dumps({"../4": [self.row()]}))), \
             patch.object(m, "bulletin_exchange") as exchange:
            with self.assertRaises(RuntimeError):
                m.deliver_bulletins({})
        exchange.assert_not_called()


    def test_private_socket_request_and_receipt_validation(self):
        import json
        import hashlib
        import hmac
        row = self.row()
        connection = Mock()
        response = connection.getresponse.return_value
        response.status = 200
        response.read.return_value = json.dumps({"receipts": [{"id": row["id"], "state": "READ"}]}).encode()
        with patch.object(m, "credential", return_value="b"*64), \
             patch.object(m, "UnixHTTPConnection", return_value=connection) as factory:
            self.assertEqual(m.bulletin_exchange("4", [row])[0]["state"], "READ")
            factory.assert_called_once_with("/run/cota-cero-4/uvicorn.sock")
            request = connection.request.call_args
            self.assertEqual(request.args, ("POST", "/api/_mando/intercambio"))
            self.assertEqual(json.loads(request.kwargs["body"]), {"messages": [row]})
            proof = hmac.new(("b"*64).encode(), b"COTA-CERO:MANDO:V1", hashlib.sha256).hexdigest()
            self.assertEqual(request.kwargs["headers"]["X-Cota-Mando-Proof"], proof)
            response.read.return_value = json.dumps({"receipts": [{"id": "wrong", "state": "READ"}]}).encode()
            with self.assertRaises(RuntimeError):
                m.bulletin_exchange("4", [row])
        self.assertEqual(connection.close.call_count, 2)


class MissionBridgeTests(unittest.TestCase):
    def row(self):
        import uuid, hashlib
        document = '{"title":"Juego ficticio"}'
        return {"id": str(uuid.uuid4()), "digest": hashlib.sha256(document.encode()).hexdigest(),
                "document": document, "operation": "validate"}

    @staticmethod
    def receipt(row,state,session=None):
        return {k: row[k] for k in ("id", "digest", "operation")} | {"state":state,"session_id":session}

    def test_running_only_and_receipt(self):
        import json
        one,two=self.row(),self.row()
        with patch.object(m,"run",return_value=Mock(stdout=json.dumps({"4":[one],"22":[two]}))) as run, \
             patch.object(m,"mission_exchange",return_value=self.receipt(one,"VALID")) as exchange:
            m.deliver_missions({"4":{"state":"running"},"22":{"state":"stopped"}})
        exchange.assert_called_once_with("4",one)
        self.assertEqual(run.call_count,2)
        self.assertEqual(json.loads(run.call_args.kwargs["data"])["receipt"]["state"],"VALID")

    def test_bad_digest_rejected_before_connection(self):
        import json
        row=self.row()
        row["digest"]="0"*64
        with patch.object(m,"run",return_value=Mock(stdout=json.dumps({"4":[row]}))), \
             patch.object(m,"mission_exchange") as exchange:
            with self.assertRaises(RuntimeError):
                m.deliver_missions({"4":{"state":"running"}})
            exchange.assert_not_called()

    def test_private_socket_and_identity(self):
        import json
        row=self.row()
        connection=Mock()
        response=connection.getresponse.return_value
        response.status=200
        response.read.return_value=json.dumps(self.receipt(row,"VALID")).encode()
        with patch.object(m,"credential",return_value="b"*64), \
             patch.object(m,"UnixHTTPConnection",return_value=connection) as factory:
            self.assertEqual(m.mission_exchange("4",row)["state"],"VALID")
            factory.assert_called_once_with("/run/cota-cero-4/uvicorn.sock")
            request=connection.request.call_args
            self.assertEqual(request.args,("POST","/api/_mando/misiones"))
            self.assertEqual(json.loads(request.kwargs["body"]),row)
            response.read.return_value=json.dumps({**self.receipt(row,"VALID"),"id":"wrong"}).encode()
            with self.assertRaises(RuntimeError):
                m.mission_exchange("4",row)

    def test_retry_after_failure_and_no_ack_for_offer(self):
        import json
        one,two=self.row(),self.row()
        two["operation"]="offer"
        with patch.object(m,"run",return_value=Mock(stdout=json.dumps({"4":[one],"22":[two]}))) as run, \
             patch.object(m,"mission_exchange",side_effect=[RuntimeError(),self.receipt(two,"OFFERED")]) as exchange:
            m.deliver_missions({"4":{"state":"running"},"22":{"state":"running"}})
        self.assertEqual(exchange.call_count,2)
        self.assertEqual(run.call_count,1)


class TrackingBridgeTests(unittest.TestCase):
    def test_ack_only_after_portal_commit(self):
        import json
        session = "a"*32
        payload = {"current": None, "terminal": [{"session_id": session}]}
        with patch.object(m,"tracking_exchange",side_effect=[payload, {"acknowledged":True}]) as exchange, \
             patch.object(m,"run",return_value=Mock(stdout=json.dumps({"ack":[session]}))) as run:
            m.deliver_tracking({"4":{"state":"running"},"22":{"state":"stopped"}})
            self.assertEqual(exchange.call_count,2)
            self.assertEqual(exchange.call_args.args,("4",[session]))
            self.assertEqual(json.loads(run.call_args.kwargs["data"])["tracking"],payload)
        with patch.object(m,"tracking_exchange",return_value=payload) as exchange, \
             patch.object(m,"run",side_effect=RuntimeError()):
            m.deliver_tracking({"4":{"state":"running"}})
            exchange.assert_called_once_with("4",[])

    def test_bad_ack_not_forwarded(self):
        import json
        with patch.object(m,"tracking_exchange",return_value={"current":None,"terminal":[]}) as exchange, \
             patch.object(m,"run",return_value=Mock(stdout=json.dumps({"ack":["a"*32]}))):
            m.deliver_tracking({"4":{"state":"running"}})
            exchange.assert_called_once_with("4",[])


class DecisionsBridgeTests(unittest.TestCase):
    def test_running_only_and_commit(self):
        import json
        from uuid import uuid4
        identifier = str(uuid4())
        batch = [{"id": identifier, "state": "PENDING"}]
        reply = {"id": identifier, "decision": "ACCEPT", "body": "Acepto", "request_id": str(uuid4())}
        with patch.object(m, "run", side_effect=[Mock(stdout=json.dumps({"4":batch,"22":batch})),
                  Mock(stdout=json.dumps({"ack":[identifier]}))]) as runner, \
             patch.object(m, "decision_exchange", return_value=[reply]) as exchange:
            m.deliver_decisions({"4":{"state":"running"},"22":{"state":"stopped"}})
            exchange.assert_called_once_with("4",batch)
            self.assertEqual(json.loads(runner.call_args.kwargs["data"]), {"user_id":4,"decisions":[reply]})


class CorrespondenceBridgeTests(unittest.TestCase):
    def test_ack_only_after_commit(self):
        import json
        from uuid import uuid4
        key = str(uuid4())
        rows = [{"id":key,"kind":"MESSAGE","subject":"Prueba","body":"Texto","sent_at":"2026-12-31T12:00:00+00:00"}]
        with patch.object(m,"correspondence_exchange",side_effect=[rows,[]]) as exchange, \
             patch.object(m,"run",return_value=Mock(stdout=json.dumps({"ack":[key]}))) as run:
            m.deliver_correspondence({"4":{"state":"running"},"22":{"state":"stopped"}})
            self.assertEqual(exchange.call_count,2)
            self.assertEqual(exchange.call_args.args,("4",[key]))
            self.assertEqual(json.loads(run.call_args.kwargs["data"]),{"user_id":4,"messages":rows})
        with patch.object(m,"correspondence_exchange",return_value=rows) as exchange, \
             patch.object(m,"run",side_effect=RuntimeError()):
            m.deliver_correspondence({"4":{"state":"running"}})
            exchange.assert_called_once_with("4",[])


class CataloguePublishTests(unittest.TestCase):
    def test_publishes_and_removes_on_failed_export(self):
        from types import SimpleNamespace
        import json
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            payload={"schema_version":1,"models":[]}
            with patch.object(m,"USERS",root), patch.object(m,"safe_dir",return_value=SimpleNamespace(
                    st_uid=0,st_gid=0,st_mode=0o755)), patch.object(m,"root_file",return_value=SimpleNamespace(
                    st_mode=0o644)), patch.object(m,"run",return_value=Mock(stdout=json.dumps(payload))), \
                    patch.object(m,"sync_directory"), patch.object(m,"atomic_write",
                        side_effect=lambda path, data, mode: path.write_bytes(data)) as write:
                m.publish_catalogue()
                path=root/m.CATALOGUE_NAME
                self.assertEqual(json.loads(path.read_text()),payload)
                self.assertEqual(write.call_args.args[2],0o644)
                with patch.object(m,"run",side_effect=RuntimeError("export failed")):
                    with self.assertRaises(RuntimeError):m.publish_catalogue()
                self.assertFalse(path.exists())

    def test_rejects_unprotected_directory(self):
        from types import SimpleNamespace
        with patch.object(m,"safe_dir",return_value=SimpleNamespace(st_uid=0,st_gid=0,st_mode=0o777)), \
                patch.object(m,"run") as run:
            with self.assertRaises(RuntimeError):m.publish_catalogue()
            run.assert_not_called()


if __name__=="__main__":
    unittest.main()
