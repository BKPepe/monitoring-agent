#!/usr/bin/env python3
"""Unit tests for agent.py's security rules: the digits gate, the shared
service-name rule, the single-use nonce store, the version order, the
end-of-file sentinel, the --selfcheck contract, the self-update swap and the
probation rollback. And for what it says about waiting updates, on the made-up
servers it shares with agent.sh (linux/fixtures/updates). Every test imports a fresh copy of agent.py from a
temporary directory, so the markers it writes next to "itself" stay there.

    python3 -m unittest discover -s tests -p 'test_agent_py.py' -v

BK_AGENT_PY points at another agent.py (the container run uses it).
The end-to-end cases against a fake server are in linux/run-security-cases.sh.
"""
import hashlib
import hmac
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest
import unittest.mock
import uuid

UPDATES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "linux", "fixtures", "updates")
AGENT_SRC = os.environ.get("BK_AGENT_PY") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "vps-agent", "agent.py")


def load_agent(directory):
    """A copy of agent.py in `directory`, imported as its own module."""
    path = os.path.join(directory, "agent.py")
    shutil.copy(AGENT_SRC, path)
    spec = importlib.util.spec_from_file_location("bk_agent_" + uuid.uuid4().hex, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.VERBOSE = False
    return mod


class AgentTestCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="bk-agent-test.")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.agent = load_agent(self.dir)


class Rules(AgentTestCase):
    def test_service_name_rule(self):
        ok = ["nginx", "nginx.service", "openvpn@server", "MSSQL$SQLEXPRESS", "_x", "a-b.c", "9", "a" * 128]
        bad = ["", "../x", ".hidden", "-H", "a b", "a/b", "a\\b", "a:b", "a;id", "$(id)", "a" * 129, None, 5, "nginéx"]
        for name in ok:
            self.assertTrue(self.agent.valid_service_name(name), name)
        for name in bad:
            self.assertFalse(self.agent.valid_service_name(name), repr(name))

    def test_only_service_units_restart(self):
        # A target or a mount would turn restart_service into a system-wide
        # action; systemctl adds ".service" to a name without a unit suffix.
        for name in ["nginx", "nginx.service", "php8.2-fpm", "openvpn@server", "a-b.c"]:
            self.assertTrue(self.agent.service_unit_ok(name), name)
        for name in ["poweroff.target", "emergency.target", "getty@tty1.target", "home.mount", "x.automount",
                     "docker.socket", "dev-sda.device", "swapfile.swap", "x.path", "x.timer", "user.slice", "x.scope"]:
            self.assertFalse(self.agent.service_unit_ok(name), name)

    def test_digits_gate(self):
        d = self.agent._digits
        self.assertEqual(d(1790000000), 1790000000)
        self.assertEqual(d("1790000000"), 1790000000)
        self.assertEqual(d("0123"), 123)
        for value in (True, False, None, -1, 1.5, "12a", "", " 12", "1e9", "１２", 10 ** 18, "9" * 19, [1], {"a": 1}):
            self.assertIsNone(d(value), repr(value))

    def test_version_order(self):
        newer = [("0.1.4", "0.1.3"), ("0.1.10", "0.1.9"), ("1.0", "0.9.9"), ("0.2", "0.1.99"), ("1.0.1", "1.0")]
        not_newer = [("0.1.3", "0.1.3"), ("0.1.2", "0.1.3"), ("1.0", "1.0.0"), ("1.0.0", "1.0"), ("0.1.4-rc1", "0.1.3"),
                     ("0.1..4", "0.1.3"), (".1", "0.0"), ("abc", "0.1"), (None, "0.1"), ("", "0.1"), ("0.1.4", "x")]
        for a, b in newer:
            self.assertTrue(self.agent._version_newer(a, b), (a, b))
        for a, b in not_newer:
            self.assertFalse(self.agent._version_newer(a, b), (a, b))

    def test_sentinel(self):
        ok = self.agent._sentinel_ok
        self.assertTrue(ok(b"x = 1\n# bk-agent-end 0.1.4\n", "0.1.4"))
        self.assertTrue(ok(b"x = 1\n# bk-agent-end 0.1.4", "0.1.4"))
        self.assertFalse(ok(b"x = 1\n# bk-agent-end 0.1.4\n\n", "0.1.4"))
        self.assertFalse(ok(b"x = 1\n# bk-agent-end 0.1.3\n", "0.1.4"))
        self.assertFalse(ok(b"x = 1\n# bk-agent-end 0.1.4 extra\n", "0.1.4"))
        self.assertFalse(ok(b"x = 1\ny = 2\n", "0.1.4"))

    def test_shipped_file_ends_with_its_own_sentinel(self):
        with open(AGENT_SRC, "rb") as f:
            self.assertTrue(self.agent._sentinel_ok(f.read(), self.agent.AGENT_VERSION))

    def test_selfcheck_contract(self):
        ok = self.agent._selfcheck_ok
        line = json.dumps({"agent_type": "python", "agent_version": "0.1.4",
                           "payload": {"agent_type": "python", "version": "0.1.4"}}) + "\n"
        self.assertTrue(ok(line, "0.1.4"))
        self.assertTrue(ok('{"agent_type":"python","agent_version":"0.1.4"}\n', "0.1.4"))
        self.assertFalse(ok(line, "0.1.5"))
        self.assertFalse(ok(line.rstrip("\n"), "0.1.4"))
        self.assertFalse(ok(line + line, "0.1.4"))
        self.assertFalse(ok('{"agent_type":"bash","agent_version":"0.1.4"}\n', "0.1.4"))
        self.assertFalse(ok('{"agent_type":"python","agent_version":"0.1.4","payload":{"version":"0.1.3"}}\n', "0.1.4"))
        self.assertFalse(ok('{"agent_type":"python","agent_version":"0.1.4"\n', "0.1.4"))
        self.assertFalse(ok('["python","0.1.4"]\n', "0.1.4"))


class Processes(AgentTestCase):
    # An empty list counted as "none of the watched processes runs".
    def test_a_list_nobody_read_is_null(self):
        for listing in ({"return_value": ["self", "net"]}, {"side_effect": OSError("no /proc")}):
            with unittest.mock.patch("os.listdir", **listing):
                self.assertIsNone(self.agent.get_running_processes())
                self.assertIsNone(self.agent.get_process_snapshot()[0])

    def made_up_proc(self, table):
        """os.listdir and open over {pid: (name, state, ticks, rss kB)}."""
        files = {}
        for pid, (name, state, ticks, rss) in table.items():
            files[f"/proc/{pid}/stat"] = b"%d (%s) %s 1 1 1 0 -1 0 0 0 0 0 %d 0 0 0 20 0 1 0 5\n" % (pid, name, state, ticks)
            files[f"/proc/{pid}/status"] = b"Name:\t%s\nVmRSS:\t%d kB\n" % (name, rss)
        real_open, real_listdir = open, os.listdir

        def fake_open(name, mode="r", *args, **kw):
            if not str(name).startswith("/proc/"):
                return real_open(name, mode, *args, **kw)
            if str(name) not in files:
                raise FileNotFoundError(name)
            return io.TextIOWrapper(io.BytesIO(files[str(name)]), encoding="utf-8", errors=kw.get("errors"))

        return (unittest.mock.patch("builtins.open", fake_open),
                unittest.mock.patch("os.listdir", lambda d=".": [str(p) for p in table] if d == "/proc" else real_listdir(d)))

    # A dead nginx read as a running one. And a name that is no UTF-8 ended the
    # list there, so everything after it read as missing.
    def test_a_dead_process_does_not_run_and_an_odd_name_ends_nothing(self):
        files, listing = self.made_up_proc({1: (b"init", b"S", 1, 900), 7: (b"caf\xe9 (x) S", b"S", 1, 10),
                                            8: (b"nginx", b"Z", 1, 0), 9: (b"sshd", b"S", 1, 10)})
        with files, listing:
            self.assertEqual(self.agent.get_running_processes(), ["caf\ufffd (x) S", "init", "nginx <defunct>", "sshd"])

    def test_the_rankings_are_null_until_there_is_something_to_compare(self):
        with unittest.mock.patch.object(self.agent, "STATE_DIR", self.dir), \
                unittest.mock.patch.object(self.agent, "_boot_id", return_value="b"), \
                unittest.mock.patch("os.cpu_count", return_value=1), \
                unittest.mock.patch("os.sysconf", return_value=100), \
                unittest.mock.patch("time.monotonic", side_effect=[100.0, 110.0, 110.0, 110.0]):
            files, listing = self.made_up_proc({1: (b"init", b"S", 50, 2048), 9: (b"busy", b"R", 0, 1024)})
            with files, listing:
                self.assertEqual(self.agent.get_process_snapshot(), (0, None, [
                    {"name": "init", "cpu": None, "ram_mb": 2.0}, {"name": "busy", "cpu": None, "ram_mb": 1.0}]))
            files, listing = self.made_up_proc({1: (b"init", b"S", 50, 2048), 9: (b"busy", b"R", 500, 1024)})
            with files, listing:
                self.assertEqual(self.agent.get_process_snapshot(), (0, [{"name": "busy", "cpu": 50.0, "ram_mb": 1.0}], [
                    {"name": "init", "cpu": 0.0, "ram_mb": 2.0}, {"name": "busy", "cpu": 50.0, "ram_mb": 1.0}]))

    def test_openvpn_is_counted_only_where_it_is(self):
        for pids, installed, want in (("12 34\n", None, 2), ("", "/usr/sbin/openvpn", 0), ("", None, None)):
            with unittest.mock.patch("subprocess.run", return_value=types.SimpleNamespace(stdout=pids)), \
                    unittest.mock.patch("shutil.which", return_value=installed):
                self.assertEqual(self.agent.get_openvpn_tunnels(), want)

    def test_ports_nobody_read_are_null(self):
        head = "  sl  local_address rem_address   st\n"
        listens = head + "   0: 00000000:01BB 00000000:0000 0A 00000000:00000000\n   1: 0100007F:0016 0200007F:9C40 01\n"
        for name, there, files, want in (
                ("listed", True, unittest.mock.mock_open(read_data=listens), [443]),
                ("nothing listens", True, unittest.mock.mock_open(read_data=head), []),
                ("not readable", True, unittest.mock.Mock(side_effect=OSError("denied")), None),
                ("a line of nonsense", True, unittest.mock.mock_open(read_data=head + "0: nonsense x 0A\n"), None),
                ("no such files", False, unittest.mock.mock_open(read_data=listens), None)):
            with self.subTest(name), unittest.mock.patch("os.path.exists", return_value=there), \
                    unittest.mock.patch("builtins.open", files):
                self.assertEqual(self.agent.get_listening_ports(), want)

    @unittest.skipUnless(sys.platform == "linux", "a whole report needs /proc")
    def test_the_report_says_null_and_gets_through(self):
        self.assertIn("python3", " ".join(self.agent.get_running_processes()))
        for names, want in ((None, None), (["b", "a"], ["b", "a"])):
            out = io.StringIO()
            with unittest.mock.patch.object(self.agent, "get_running_processes", return_value=names), \
                    unittest.mock.patch.object(self.agent, "get_listening_ports", return_value=names and [22]), \
                    unittest.mock.patch.object(sys, "argv", ["agent.py", "--dry-run"]), \
                    unittest.mock.patch("sys.stdout", out):
                self.agent.main()
            report = json.loads(out.getvalue())
            self.assertEqual([report["processes"], report["ports"]], [want, names and [22]])
            self.assertIsInstance(report["discovered_services"], list)


class StateDirFallback(unittest.TestCase):
    # R191: without write access beside the script, only STATE_DIR moved to
    # /tmp; the log and the network, disk I/O and fork counters stayed.
    @unittest.skipIf(hasattr(os, 'geteuid') and os.geteuid() == 0, 'root writes anywhere')
    def test_everything_moves_to_tmp(self):
        d = tempfile.mkdtemp(prefix="bk-agent-ro.")
        self.addCleanup(shutil.rmtree, d, True)
        shutil.copy(AGENT_SRC, os.path.join(d, "agent.py"))
        os.chmod(d, 0o555)
        self.addCleanup(os.chmod, d, 0o755)
        spec = importlib.util.spec_from_file_location("bk_agent_ro_" + uuid.uuid4().hex, os.path.join(d, "agent.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for path in (mod.LOG_FILE, mod.NET_STATE_FILE, mod.DISKIO_STATE_FILE, mod.FORKRATE_STATE_FILE):
            self.assertTrue(path.startswith('/tmp/'), path)
        self.assertTrue(mod.STATE_DIR_FALLBACK)


class CpuTimes(AgentTestCase):
    # R196: the total is the eight time fields, steal included; guest and
    # guest_nice are already inside user and nice and were counted twice.
    def test_guest_is_not_counted_twice(self):
        idle, steal, iowait, total = self.agent.cpu_times("cpu  200 0 0 1000 0 0 0 50 100 0")
        self.assertEqual((idle, steal, iowait, total), (1000.0, 50.0, 0.0, 1250.0))


class NetworkBytes(AgentTestCase):
    # R195: tunnels carried the same bytes over the physical interface.
    def test_tunnels_are_not_counted_twice(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'linux', 'fixtures', 'net_dev_tunnels')
        self.assertEqual(self.agent.get_network_bytes(path), (1000000, 2000000, 10))


class CloudProvider(AgentTestCase):
    # R77: a guess from DMI was shown as a fact - every Hyper-V machine read
    # "Azure". Only a marker no other host carries names a provider.
    def provider(self, vendor="", product="", bios="", asset_tag=""):
        return self.agent.cloud_provider_from_dmi(vendor, product, bios, asset_tag)

    def test_azure_only_with_its_asset_tag(self):
        self.assertEqual(self.provider("Microsoft Corporation", "Virtual Machine", "Microsoft Corporation",
                                       "7783-7084-3265-9085-8269-3286-77"), "Azure")
        self.assertIsNone(self.provider("Microsoft Corporation", "Virtual Machine", "Microsoft Corporation", ""))

    def test_named_vendors(self):
        self.assertEqual(self.provider("Amazon EC2", "m5.large", "Amazon EC2"), "AWS")
        self.assertEqual(self.provider("Google", "Google Compute Engine", "Google"), "Google Cloud")
        self.assertEqual(self.provider("DigitalOcean", "Droplet", "DigitalOcean"), "DigitalOcean")
        self.assertEqual(self.provider("Hetzner", "vServer", "Hetzner"), "Hetzner")

    def test_a_plain_hypervisor_is_no_provider(self):
        self.assertIsNone(self.provider("Xen", "HVM domU", "Xen"))
        self.assertIsNone(self.provider("QEMU", "Standard PC (Q35 + ICH9, 2009)", "SeaBIOS"))


def smart_cases():
    """fixtures/smart_health.txt, which agent_sh_units.sh reads too."""
    with open(os.path.join(os.path.dirname(UPDATES), "smart_health.txt"), encoding="utf-8") as f:
        for line in f:
            if line.strip() and not line.startswith("#"):
                disks, want = [x.strip() for x in line.split("|")]
                answers = {}
                for disk in disks.split():
                    name, code, *reasons = disk.split(":")
                    verdict = "PASSED" if code == "0" else "FAILED!"
                    answers[name] = (f"SMART overall-health self-assessment test result: {verdict}\n"
                                     + "".join(f"- {SMART_REASONS[r]}\n" for r in reasons) + "\n", int(code))
                yield answers, want


SMART_REASONS = {"temperature": "temperature is above or below threshold", "spare": "available spare has fallen below threshold",
                 "readonly": "media has been placed in read only mode"}


class SmartProbe(AgentTestCase):
    def probe(self, drives, answers):
        """_probe_smart_status() over fake drives; answers maps a drive to its
        smartctl stdout and exit code, or to an exception to raise."""
        def run(cmd, **kw):
            a = answers[cmd[-1].rsplit('/', 1)[-1]]
            if isinstance(a, BaseException):
                raise a
            return types.SimpleNamespace(stdout=a[0], returncode=a[1])
        listdir = self.agent.os.listdir
        exists = self.agent.os.path.exists
        with unittest.mock.patch.object(self.agent.os, 'listdir',
                                        lambda p: drives if p == '/sys/class/block' else listdir(p)), \
             unittest.mock.patch.object(self.agent.os.path, 'exists',
                                        lambda p: p.startswith('/sys/class/block/') or exists(p)), \
             unittest.mock.patch.object(self.agent.subprocess, 'run', run):
            return self.agent._probe_smart_status()

    def test_no_disk_is_no_verdict_and_is_asked_again(self):
        # R45: "OK" about no disk at all was drawn green, and kept for a day.
        self.assertEqual(self.probe([], {}), ("N/A (Nebyly detekovány fyzické disky)", False))

    def test_a_timeout_does_not_stop_the_other_disks(self):
        # R194: the first drive that timed out ended the check as N/A, and a
        # failing drive after it was never asked.
        slow = self.agent.subprocess.TimeoutExpired('smartctl', 20)
        result, final = self.probe(['sda', 'sdb'], {'sda': slow, 'sdb': ('SMART overall-health: FAILED!', 8)})
        self.assertEqual((result, final), ("WARNING (Disk /dev/sdb selhal v SMART)", False))
        result, final = self.probe(['sda', 'sdb'], {'sda': slow, 'sdb': ('SMART overall-health: PASSED', 0)})
        self.assertEqual((result, final), ("N/A (SMART neodpověděl pro /dev/sda)", False))

    def test_a_hot_disk_is_no_failing_one(self):
        for answers, want in smart_cases():
            result, final = self.probe(sorted(answers), answers)
            self.assertEqual((result, final), (want, True))

    def test_a_healthy_set_is_final(self):
        self.assertEqual(self.probe(['sda'], {'sda': ('SMART overall-health: PASSED', 0)}), ("OK", True))


class WaitingUpdates(AgentTestCase):
    KEYS = ("manager", "pending", "security", "listed_at", "auto")

    def host(self, *tokens):
        d = tempfile.mkdtemp(prefix="host.", dir=self.dir)
        subprocess.run(["sh", os.path.join(UPDATES, "host.sh"), d, *tokens], check=True)
        return d

    def on(self, d):
        """The host's own tools and nothing else in PATH."""
        return unittest.mock.patch.dict(os.environ, {"PATH": os.path.join(d, "bin")})

    def test_every_made_up_server(self):
        with open(os.path.join(UPDATES, "cases.txt"), encoding="utf-8") as f:
            cases = [[x.strip() for x in line.split("|")] for line in f if line.strip() and not line.startswith("#")]
        self.assertGreater(len(cases), 40)
        for label, tokens, want in cases:
            with self.subTest(label):
                d = self.host(*tokens.split())
                with self.on(d):
                    got = self.agent._probe_updates(os.path.join(d, "root"))
                want = dict(zip(self.KEYS, (json.loads(w) if w[0] in "0123456789tf" else w for w in want.split())))
                want = {k: None if v == "-" else v for k, v in want.items()}
                self.assertEqual(got, want or None)
                self.assertFalse(os.path.exists(os.path.join(d, "violations")), "asked for more than an answer")

    def test_when_it_asks_again(self):
        root = os.path.join(self.host("debian", "lists"), "root")
        status = os.path.join(root, "var/lib/dpkg/status")
        now = 1800000000
        os.utime(status, (now - 5000, now - 5000))
        due = lambda ago: self.agent._updates_due(now - ago, now, root)
        self.assertEqual([due(x) for x in (0, 599, 4000, 86399)], [False] * 3 + [True], "asked before the last change")
        os.utime(status, (now - 100000, now - 100000))
        for name in ("etc", "etc/apt", "etc/apt/apt.conf.d"):
            os.makedirs(os.path.join(root, name), exist_ok=True)
        os.utime(os.path.join(root, "etc/apt/apt.conf.d"), (now - 100000, now - 100000))
        self.assertEqual([due(x) for x in (0, 600, 86399)], [False] * 3, "nothing has changed")
        self.assertEqual([due(x) for x in (86400, -60)], [True, True], "a day old, or from the future")
        with unittest.mock.patch.object(self.agent, "HEAVY_OP_INTERVAL_HOURS", 0):
            self.assertEqual([due(3599), due(3600)], [False, True], "zero hours is one, not every run")
        # Installed by hand, five minutes ago: too soon after the last answer
        # to ask again, then due whichever of the files says so.
        os.utime(status, (now - 300, now - 300))
        self.assertEqual([due(x) for x in (500, 600)], [False, True])
        for name in ("var/lib/apt/lists", "etc/apt/apt.conf.d"):
            os.utime(status, (now - 100000, now - 100000))
            self.assertFalse(due(3600), name)
            os.utime(os.path.join(root, name), (now - 300, now - 300))
            self.assertTrue(due(3600), name)
            os.utime(os.path.join(root, name), (now - 100000, now - 100000))
        for damaged in (None, "1800000000", 1.5, True, [1]):
            self.assertTrue(self.agent._updates_due(damaged, now, root), repr(damaged))

    def test_the_answer_is_kept_and_cleaned(self):
        block = {"manager": "apt", "pending": 4, "security": 3, "listed_at": 1700000000, "auto": True}
        cache = os.path.join(self.dir, "vps_agent_updates_cache.json")
        ask = unittest.mock.Mock(return_value=block)
        with unittest.mock.patch.object(self.agent, "_probe_updates", ask):
            self.assertEqual([self.agent.get_updates(), self.agent.get_updates()], [block, block])
            self.assertEqual(ask.call_count, 1)
            # What another version may have left there.
            for left in ("", "[]", "{", '{"asked_at": 1}', '{"updates": {"manager": "apt"}}'):
                with open(cache, "w") as f:
                    f.write(left)
                self.assertEqual(self.agent.get_updates(), block, left)
            ask.reset_mock()
            now = int(time.time())
            for kept, want in (
                    ({"manager": "zypper", "pending": 1}, None), ("apt 4 3", None), (None, None),
                    ({"manager": "apt", "pending": "4", "security": -1, "listed_at": 1.5, "auto": "yes", "more": 1},
                     {"manager": "apt", "pending": None, "security": None, "listed_at": None, "auto": None})):
                with open(cache, "w") as f:
                    json.dump({"asked_at": now, "updates": kept}, f)
                self.assertEqual(self.agent.get_updates(), want, repr(kept))
            self.assertEqual(ask.call_count, 0)

    def test_nothing_is_asked_where_it_cannot_be_kept_or_is_not_the_host(self):
        ask = unittest.mock.Mock(return_value={"manager": "apt"})
        with unittest.mock.patch.object(self.agent, "_probe_updates", ask):
            with unittest.mock.patch.object(self.agent.os, "access", lambda *a: False):
                self.assertIsNone(self.agent.get_updates())
            with unittest.mock.patch.object(self.agent, "DOCKER_MODE", True):
                self.assertIsNone(self.agent.get_updates())
        self.assertEqual(ask.call_count, 0)

    def test_a_tool_that_hangs_gives_nothing(self):
        d = self.host("debian")
        with open(os.path.join(d, "bin", "apt-get"), "w") as f:
            f.write("#!/bin/sh\nexec /bin/sleep 20\n")
        with self.on(d):
            t0 = time.time()
            self.assertEqual(self.agent._ask(["apt-get"], 1), (None, ""))
            self.assertLess(time.time() - t0, 10)
            self.assertEqual(self.agent._ask(["no-such-tool"], 1), (None, ""))


class NonceGate(AgentTestCase):
    def setUp(self):
        super().setUp()
        self.agent.REMOTE_ACTIONS_ENABLED = True
        self.agent.RESTART_SERVICES = "nginx"

    def gate(self, nonce="abc123", act_type="restart_service", svc="nginx", now=None):
        return self.agent._action_gate(act_type, nonce, svc, int(time.time()) if now is None else now)

    def test_a_nonce_is_single_use(self):
        self.assertIsNone(self.gate())
        self.assertIn("už byl použit", self.gate())
        self.assertIsNone(self.gate(nonce="other1"))

    def test_an_old_nonce_is_forgotten_after_sixty_seconds(self):
        now = int(time.time())
        self.assertIsNone(self.gate(now=now - 61))
        self.assertIsNone(self.gate(now=now))
        with open(self.agent.NONCE_FILE) as f:
            self.assertEqual(len(f.read().split("\n")), 2)

    def test_a_nonce_that_cannot_be_stored_refuses(self):
        self.agent.NONCE_FILE = os.path.join(self.dir, "missing-dir", "nonces")
        self.assertIn("nejde uložit", self.gate())

    def test_a_nonce_store_that_cannot_be_read_refuses(self):
        os.mkdir(self.agent.NONCE_FILE)
        self.assertIn("nejde přečíst", self.gate())

    def test_nonce_type_and_service_checks(self):
        self.assertIn("nonce", self.gate(nonce="ab-12"))
        self.assertIn("nonce", self.gate(nonce=""))
        self.assertIn("nonce", self.gate(nonce=None))
        self.assertIn("typ", self.gate(nonce="n2", act_type="restart,service"))
        self.assertIn("ALLOWED_ACTIONS", self.gate(nonce="n3", act_type="restart_wan"))
        self.assertIn("název služby", self.gate(nonce="n4", svc="../../tmp/x"))
        self.assertIn("název služby", self.gate(nonce="n5", svc="-H"))
        self.assertIn("není služba", self.gate(nonce="n6", svc="poweroff.target"))
        self.assertIn("RESTART_SERVICES", self.gate(nonce="n7", svc="nginx.service"))
        self.assertIsNone(self.gate(nonce="n8", act_type="reboot_server", svc=""))


class RestartServices(AgentTestCase):
    """What a remote restart may touch, and how it went."""

    def setUp(self):
        super().setUp()
        self.agent.REMOTE_ACTIONS_ENABLED = True
        self.agent.INIT_DIR = os.path.join(self.dir, "init.d")
        os.mkdir(self.agent.INIT_DIR)
        self.agent.SYSTEMD_DIR = os.path.join(self.dir, "systemd")
        self.slept = []
        patch = unittest.mock.patch.object(self.agent.time, "sleep", self.slept.append)
        patch.start()
        self.addCleanup(patch.stop)

    def script(self, name, text):
        path = os.path.join(self.agent.INIT_DIR, name)
        with open(path, "w") as f:
            f.write("#!/bin/sh\n" + text)
        os.chmod(path, 0o755)
        return path

    def systemctl(self, show="", restart=0, show_rc=0):
        """A systemd host whose systemctl gives these answers. Its questions
        are kept in self.asked."""
        os.makedirs(self.agent.SYSTEMD_DIR, exist_ok=True)
        self.asked = []

        def ask(cmd, timeout=20):
            self.asked.append(cmd)
            return show_rc, show
        self.agent._ask = ask
        self.agent.subprocess = types.SimpleNamespace(
            call=lambda cmd, **kw: (self.asked.append(cmd), restart)[1],
            DEVNULL=subprocess.DEVNULL, TimeoutExpired=subprocess.TimeoutExpired)

    def test_the_list(self):
        self.agent.RESTART_SERVICES = "teamspeak, nginx,,nginx;teamspeak nginx  my@1.service poweroff.target ../x"
        self.assertEqual(self.agent.restart_names(), ["teamspeak", "nginx", "my@1.service"])
        self.agent.RESTART_SERVICES = ",".join(f"s{i}" for i in range(12))
        self.assertEqual(self.agent.restart_names(), [f"s{i}" for i in range(10)])
        for key, value in (("REMOTE_ACTIONS_ENABLED", False), ("DOCKER_MODE", True), ("RESTART_SERVICES", ""),
                           ("ALLOWED_ACTIONS", "reboot_server"), ("ALLOWED_ACTIONS", "")):
            with self.subTest(key), unittest.mock.patch.object(self.agent, key, value):
                self.assertEqual(self.agent.restart_names(), [])
                self.assertIsNone(self.agent.get_restart_services())

    def test_the_list_is_read_from_agent_cfg_and_the_environment(self):
        with unittest.mock.patch.dict(os.environ, {"STATUS_RESTART_SERVICES": "from-env"}):
            self.assertEqual(load_agent(self.dir).RESTART_SERVICES, "from-env")
            with open(os.path.join(self.dir, "agent.cfg"), "w") as f:
                f.write('RESTART_SERVICES="from-cfg, other"\n')
            self.assertEqual(load_agent(self.dir).RESTART_SERVICES, "from-cfg, other")

    def test_states_of_init_scripts(self):
        for code, want in ((0, "active"), (1, "inactive"), (2, "inactive"), (3, "inactive"), (32, "failed"), (4, None)):
            self.script("svc", f'[ "$1" = status ] && exit {code}\nexit 99\n')
            self.assertEqual(self.agent.service_state("svc"), want, code)
        os.chmod(os.path.join(self.agent.INIT_DIR, "svc"), 0o644)
        os.mkdir(os.path.join(self.agent.INIT_DIR, "dir"))
        self.assertEqual([self.agent.service_state(n) for n in ("svc", "dir", "gone")], ["missing"] * 3)

    def test_states_of_systemd_units(self):
        for show, want in (("LoadState=loaded\nActiveState=active\n", "active"), ("ActiveState=failed\nLoadState=loaded\n", "failed"),
                           ("LoadState=not-found\nActiveState=inactive\n", "missing"), ("LoadState=masked\nActiveState=inactive\n", "masked"),
                           ("LoadState=bad-setting\nActiveState=inactive\n", None), ("ActiveState=active\n", None), ("", None),
                           # systemd 252 and 257: the daemon of an init script runs, it has ended, and a oneshot unit.
                           ("Type=forking\nLoadState=loaded\nActiveState=active\nSubState=running\n", "active"),
                           ("Type=forking\nLoadState=loaded\nActiveState=active\nSubState=exited\n", "exited"),
                           ("Type=oneshot\nLoadState=loaded\nActiveState=active\nSubState=exited\n", "active"),
                           # A unit that is no service has no type.
                           ("LoadState=loaded\nActiveState=active\nSubState=exited\n", "active")):
            self.systemctl(show)
            self.assertEqual(self.agent.service_state("svc"), want, show)
        self.assertEqual(self.asked, [["systemctl", "show", "-p", "LoadState", "-p", "ActiveState", "-p", "SubState", "-p", "Type", "svc"]])
        self.systemctl("LoadState=loaded\nActiveState=active\n", show_rc=1)
        self.assertIsNone(self.agent.service_state("svc"))

    def test_the_block_of_the_report(self):
        self.agent.RESTART_SERVICES = "svc, gone"
        self.script("svc", "exit 3\n")
        self.assertEqual(self.agent.get_restart_services(),
                         [{"name": "svc", "state": "inactive"}, {"name": "gone", "state": "missing"}])

    def test_a_service_that_hangs_costs_the_report_one_wait(self):
        self.agent.RESTART_SERVICES = "a, b, c"
        clock = [100.0]

        def slow(name):
            clock[0] += 5
            return None
        self.agent.service_state = slow
        with unittest.mock.patch.object(self.agent.time, "monotonic", lambda: clock[0]):
            block = self.agent.get_restart_services()
        self.assertEqual((clock[0], [s["state"] for s in block]), (105.0, [None] * 3))

    def test_how_a_restart_went(self):
        ok = "LoadState=loaded\nActiveState="
        for show, code, want in ((ok + "active\n", 0, ("executed", "restartována a běží")), (ok + "reloading\n", 0, ("executed", "a běží")),
                                 ("Type=forking\nSubState=exited\n" + ok + "active\n", 0, ("executed", "nevidí žádný běžící proces")),
                                 (ok + "failed\n", 0, ("failed", "nerozběhla (stav: failed)")),
                                 (ok + "activating\n", 0, ("failed", "nerozběhla (stav: activating)")),
                                 ("", 0, ("executed", "nejde zjistit")), (ok + "failed\n", 1, ("failed", "se nepodařil (stav: failed)")),
                                 ("LoadState=not-found\n", 5, ("failed", "se nepodařil (stav: missing)")),
                                 ("", 1, ("failed", "se nepodařil (stav: neznámý)"))):
            self.systemctl(show, code)
            self.slept.clear()
            status, message = self.agent.restart_service("svc")
            self.assertEqual(status, want[0], message)
            self.assertIn(want[1], message)
            self.assertEqual(self.asked[0], ["systemctl", "restart", "svc"])
            self.assertEqual(self.slept, [5] if code == 0 else [], "a restart that went through is given time to fail")

    def test_a_restart_of_an_init_script(self):
        log = os.path.join(self.dir, "log")
        self.script("svc", f'echo "$1" >> {log}\n')
        self.assertEqual(self.agent.restart_service("svc")[0], "executed")
        with open(log) as f:
            self.assertEqual(f.read().split(), ["restart", "status"])
        self.assertEqual(self.agent.restart_service("gone"), ("failed", "Služba 'gone' na serveru není"))

    def test_a_restart_that_never_ends(self):
        self.systemctl()

        def hang(cmd, **kwargs):
            raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])
        self.agent.subprocess.call = hang
        self.assertEqual(self.agent.restart_service("svc"), ("failed", "Restart služby 'svc' nedoběhl do dvou minut"))


class RemoteAction(AgentTestCase):
    KEY = "k-0123456789"

    def setUp(self):
        super().setUp()
        self.agent.AGENT_KEY = self.KEY
        self.agent.REMOTE_ACTIONS_ENABLED = True
        self.agent.RESTART_SERVICES = "nginx, broken"
        self.results = []
        self.calls = []
        self.agent.send_action_result = lambda i, s, m: self.results.append((i, s, m))
        self.agent.log_message = lambda msg: None

        def restart(name):
            self.calls.append(name)
            return ("failed", "nerozběhla se") if name == "broken" else ("executed", "běží")
        self.agent.restart_service = restart

    def body(self, ts=None, nonce="n0nce1", action="restart_service", svc="nginx", action_id=7, sig=None, raw=None):
        ts = int(time.time()) if ts is None else ts
        msg = f"action={action}|ts={ts}|nonce={nonce}"
        pending = {"action_id": action_id, "action": action, "timestamp": ts, "nonce": nonce,
                   "signature": sig or hmac.new(self.KEY.encode(), msg.encode(), hashlib.sha256).hexdigest(),
                   "service_name": svc}
        return json.dumps({"success": True, "pending_action": pending})

    def test_valid_action_runs_once_and_a_replay_is_refused(self):
        body = self.body()
        self.agent.handle_remote_action(body)
        self.agent.handle_remote_action(body)
        self.assertEqual(self.calls, ["nginx"])
        self.assertEqual([r[1] for r in self.results], ["executed", "failed"])
        self.assertIn("už byl použit", self.results[1][2])

    def test_non_numeric_timestamp_or_id_is_ignored(self):
        for body in (self.body(ts="12a"), self.body(ts=True), self.body(action_id="7;"), self.body(action_id=True),
                     self.body(ts="1e9"), '{"pending_action":{"action_id":1,"timestamp":{"a":1}}}'):
            self.agent.handle_remote_action(body)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.results, [])

    def test_a_string_timestamp_of_digits_is_signed_as_sent(self):
        self.agent.handle_remote_action(self.body(ts=str(int(time.time()))))
        self.assertEqual([r[1] for r in self.results], ["executed"])

    def test_bad_service_name_is_refused_after_the_signature(self):
        self.agent.handle_remote_action(self.body(svc="../../tmp/pwn"))
        self.assertEqual(self.calls, [])
        self.assertEqual(self.results[0][1], "failed")
        self.assertIn("název služby", self.results[0][2])

    def test_a_systemd_target_is_refused_after_the_signature(self):
        self.agent.handle_remote_action(self.body(svc="emergency.target"))
        self.assertEqual(self.calls, [])
        self.assertEqual(self.results[0][1], "failed")
        self.assertIn("není služba", self.results[0][2])

    def test_a_service_off_the_list_is_refused_after_the_signature(self):
        self.agent.handle_remote_action(self.body(svc="sshd"))
        self.assertEqual(self.calls, [])
        self.assertEqual(self.results[0][1], "failed")
        self.assertIn("RESTART_SERVICES", self.results[0][2])

    def test_the_server_hears_how_it_went(self):
        self.agent.handle_remote_action(self.body(svc="broken"))
        self.assertEqual(self.results, [(7, "failed", "nerozběhla se")])

    def test_bad_signature_burns_no_nonce(self):
        self.agent.handle_remote_action(self.body(sig="00ff"))
        self.assertEqual(self.calls, [])
        self.assertIn("HMAC", self.results[0][2])
        self.assertFalse(os.path.exists(self.agent.NONCE_FILE))

    def test_non_ascii_signature_does_not_crash(self):
        self.agent.handle_remote_action(self.body(sig="é" * 64))
        self.assertIn("HMAC", self.results[0][2])

    def test_expired_action_is_refused(self):
        self.agent.handle_remote_action(self.body(ts=int(time.time()) - 120))
        self.assertEqual(self.calls, [])
        self.assertIn("Vypršela", self.results[0][2])

    def test_no_pending_action_is_silent(self):
        self.agent.handle_remote_action('{"success":true}')
        self.agent.handle_remote_action('not json')
        self.agent.handle_remote_action('[1,2]')
        self.assertEqual((self.calls, self.results), ([], []))


def fake_agent_source(version, agent_type="python", selfcheck_version=None, extra=""):
    """A tiny stand-in for a downloaded agent: it answers --selfcheck the way
    the real one does (or wrongly, for the refusal tests) and carries the
    end sentinel."""
    sc_version = version if selfcheck_version is None else selfcheck_version
    return (
        "import json, os, sys\n"
        f"AGENT_VERSION = \"{version}\"\n"
        f"{extra}"
        "if '--selfcheck' in sys.argv and os.environ.get('BK_UPDATE_SELFCHECK') == '1':\n"
        f"    print(json.dumps({{'agent_type': '{agent_type}', 'agent_version': '{sc_version}',"
        f" 'payload': {{'agent_type': '{agent_type}', 'version': '{sc_version}'}}}}))\n"
        "    sys.exit(0)\n"
        f"# bk-agent-end {version}\n"
    ).encode()


class SelfUpdate(AgentTestCase):
    def setUp(self):
        super().setUp()
        self.logs = []
        self.agent.log_message = self.logs.append
        self.agent.log_debug = self.logs.append
        self.served = None
        self.downloads = 0

        def urlopen(url, timeout=None):
            self.downloads += 1
            return io.BytesIO(self.served)
        self.agent.urllib = types.SimpleNamespace(request=types.SimpleNamespace(urlopen=urlopen))
        with open(self.agent.SELF_PATH, "rb") as f:
            self.original = f.read()

    def offer(self, source, version, sha=None):
        self.served = source
        return {"update_available": True, "latest_version": version,
                "update_url": "http://example.invalid/agent.py",
                "update_sha256": sha or hashlib.sha256(source).hexdigest()}

    def assert_untouched(self):
        with open(self.agent.SELF_PATH, "rb") as f:
            self.assertEqual(f.read(), self.original)
        for suffix in (".new", ".prev", ".probation"):
            self.assertFalse(os.path.exists(self.agent.SELF_PATH + suffix), suffix)

    def test_good_update_swaps_keeps_prev_and_starts_probation(self):
        src = fake_agent_source("9.9.9")
        self.assertTrue(self.agent.self_update(self.offer(src, "9.9.9")))
        with open(self.agent.SELF_PATH, "rb") as f:
            self.assertEqual(f.read(), src)
        with open(self.agent.SELF_PATH + ".prev", "rb") as f:
            self.assertEqual(f.read(), self.original)
        with open(self.agent.PROBATION_FILE) as f:
            self.assertEqual(f.read().split(), ["9.9.9", self.agent.AGENT_VERSION, hashlib.sha256(src).hexdigest(), "0", "0"])
        self.assertFalse(os.path.exists(self.agent.SELF_PATH + ".new"))

    def test_older_and_same_versions_are_not_even_downloaded(self):
        for version in ("0.0.1", self.agent.AGENT_VERSION, "0.1.4-rc1"):
            self.assertFalse(self.agent.self_update(self.offer(fake_agent_source(version), version)))
        self.assertEqual(self.downloads, 0)
        self.assert_untouched()

    def test_sha_mismatch_is_refused(self):
        self.assertFalse(self.agent.self_update(self.offer(fake_agent_source("9.9.9"), "9.9.9", sha="0" * 64)))
        self.assert_untouched()

    def test_missing_or_wrong_sentinel_is_refused(self):
        src = fake_agent_source("9.9.9")
        cut = src[:src.rindex(b"# bk-agent-end")]
        self.assertFalse(self.agent.self_update(self.offer(cut, "9.9.9")))
        self.assertFalse(self.agent.self_update(self.offer(fake_agent_source("9.9.8"), "9.9.9")))
        self.assert_untouched()

    def test_syntax_error_is_refused(self):
        self.assertFalse(self.agent.self_update(self.offer(fake_agent_source("9.9.9", extra="def (:\n"), "9.9.9")))
        self.assert_untouched()

    def test_failing_selfcheck_is_refused(self):
        # The historic NameError: compiles, dies when run.
        crash = fake_agent_source("9.9.9", extra="name_that_does_not_exist\n")
        wrong_type = fake_agent_source("9.9.9", agent_type="bash")
        wrong_version = fake_agent_source("9.9.9", selfcheck_version="9.9.8")
        for src in (crash, wrong_type, wrong_version):
            self.assertFalse(self.agent.self_update(self.offer(src, "9.9.9")))
            self.assert_untouched()
        self.assertTrue(any("samokontrol" in m for m in self.logs))

    def test_selfcheck_is_bounded_by_a_timeout(self):
        self.agent.SELFCHECK_TIMEOUT_S = 1
        slow = fake_agent_source("9.9.9", extra="import time\ntime.sleep(30)\n")
        start = time.time()
        self.assertFalse(self.agent.self_update(self.offer(slow, "9.9.9")))
        self.assertLess(time.time() - start, 10)
        self.assert_untouched()
        self.assertTrue(any("vypršel čas" in m for m in self.logs))

    def test_a_refused_file_is_never_downloaded_again(self):
        cut = fake_agent_source("9.9.9")[:-5]
        self.assertFalse(self.agent.self_update(self.offer(cut, "9.9.9")))
        self.assertFalse(self.agent.self_update(self.offer(cut, "9.9.9")))
        self.assertEqual(self.downloads, 1)
        with open(self.agent.REFUSED_FILE) as f:
            self.assertEqual(f.read().split()[0], hashlib.sha256(cut).hexdigest())
        # Two days on (a fake clock): the verdict has no expiry.
        with unittest.mock.patch("time.time", return_value=time.time() + 2 * 86400):
            self.assertFalse(self.agent.self_update(self.offer(cut, "9.9.9")))
        self.assertEqual(self.downloads, 1)

    def test_a_timed_out_selfcheck_is_remembered_too(self):
        self.agent.SELFCHECK_TIMEOUT_S = 1
        slow = fake_agent_source("9.9.9", extra="import time\ntime.sleep(30)\n")
        self.assertFalse(self.agent.self_update(self.offer(slow, "9.9.9")))
        self.assertFalse(self.agent.self_update(self.offer(slow, "9.9.9")))
        self.assertEqual(self.downloads, 1)
        self.assertTrue(self.agent._is_refused(hashlib.sha256(slow).hexdigest()))

    def test_a_sha_mismatch_is_not_remembered(self):
        src = fake_agent_source("9.9.9")
        self.assertFalse(self.agent.self_update(self.offer(src, "9.9.9", sha="0" * 64)))
        self.assertFalse(os.path.exists(self.agent.REFUSED_FILE))
        self.assertTrue(self.agent.self_update(self.offer(src, "9.9.9")))

    def test_a_rolled_back_file_is_never_reinstalled(self):
        src = fake_agent_source("9.9.9")
        sha = hashlib.sha256(src).hexdigest()
        with open(self.agent.REFUSED_FILE, "w") as f:
            f.write(f"{sha} {int(time.time()) - 3600}\n")
        self.assertFalse(self.agent.self_update(self.offer(src, "9.9.9")))
        # A verdict from two days ago (the old limit was one day), and the
        # same with the clock moved on instead.
        with open(self.agent.REFUSED_FILE, "w") as f:
            f.write(f"{sha} {int(time.time()) - 2 * 86400}\n")
        self.assertFalse(self.agent.self_update(self.offer(src, "9.9.9")))
        with unittest.mock.patch("time.time", return_value=time.time() + 30 * 86400):
            self.assertFalse(self.agent.self_update(self.offer(src, "9.9.9")))
        self.assertEqual(self.downloads, 0)
        self.assert_untouched()

    def test_a_new_sha_of_the_same_version_is_taken(self):
        bad = fake_agent_source("9.9.9")
        self.agent._refuse_sha(hashlib.sha256(bad).hexdigest())
        fixed = fake_agent_source("9.9.9", extra="# republished with a fix\n")
        self.assertTrue(self.agent.self_update(self.offer(fixed, "9.9.9")))
        with open(self.agent.SELF_PATH, "rb") as f:
            self.assertEqual(f.read(), fixed)
        self.assertTrue(self.agent._is_refused(hashlib.sha256(bad).hexdigest()))

    def test_the_list_keeps_the_last_eight_newest_last(self):
        shas = [hashlib.sha256(str(i).encode()).hexdigest() for i in range(10)]
        for sha in shas:
            self.agent._refuse_sha(sha)
        def listed():
            with open(self.agent.REFUSED_FILE) as f:
                return [line.split()[0] for line in f.read().splitlines()]
        self.assertEqual(listed(), shas[2:])
        self.assertFalse(self.agent._is_refused(shas[0]))
        self.assertTrue(self.agent._is_refused(shas[2]))
        # Refused again: moved to the end, never twice.
        self.agent._refuse_sha(shas[4])
        self.assertEqual(listed(), shas[2:4] + shas[5:] + [shas[4]])
        # Not a sha: nothing written, nothing matched.
        self.agent._refuse_sha("not-a-sha")
        self.agent._refuse_sha(None)
        self.assertEqual(len(listed()), 8)
        self.assertFalse(self.agent._is_refused(""))
        self.assertFalse(self.agent._is_refused(None))

    def test_a_damaged_list_refuses_only_exact_shas(self):
        sha = hashlib.sha256(b"x").hexdigest()
        with open(self.agent.REFUSED_FILE, "wb") as f:
            f.write(b"garbage \xff\xfe line\n\n   \n" + sha.encode() + b"\n")
        self.assertTrue(self.agent._is_refused(sha))
        self.assertFalse(self.agent._is_refused("garbage"))
        self.agent._refuse_sha(hashlib.sha256(b"y").hexdigest())
        self.assertTrue(self.agent._is_refused(sha))


class Probation(AgentTestCase):
    def setUp(self):
        super().setUp()
        self.logs = []
        self.agent.log_message = self.logs.append
        self.execs = []

        class Exec(Exception):
            pass
        self.Exec = Exec

        def execv(path, args):
            self.execs.append(args)
            raise Exec()
        self.agent.os = types.SimpleNamespace(**{k: getattr(os, k) for k in dir(os) if not k.startswith("__")})
        self.agent.os.execv = execv
        self.prev_source = fake_agent_source("0.0.9")
        with open(self.agent.SELF_PATH + ".prev", "wb") as f:
            f.write(self.prev_source)

    def write(self, line):
        with open(self.agent.PROBATION_FILE, "w") as f:
            f.write(line + "\n")

    def read(self):
        with open(self.agent.PROBATION_FILE) as f:
            return f.read().split()

    def test_no_probation_file_is_no_probation(self):
        self.assertIsNone(self.agent._probation_check())

    def test_a_file_naming_another_version_is_dropped(self):
        self.write("9.9.6 0.0.9 abc 29 2")
        self.assertIsNone(self.agent._probation_check())
        self.assertFalse(os.path.exists(self.agent.PROBATION_FILE))

    def test_runs_are_counted_under_the_limits(self):
        v = self.agent.AGENT_VERSION
        self.write(f"{v} 0.0.9 abc 0 2")
        pb = self.agent._probation_check()
        self.assertEqual((pb["runs"], pb["rejected"]), (1, 2))
        self.assertEqual(self.read(), [v, "0.0.9", "abc", "1", "2"])

    def test_three_refusals_roll_back(self):
        v = self.agent.AGENT_VERSION
        self.write(f"{v} 0.0.9 abcdef 4 3")
        with self.assertRaises(self.Exec):
            self.agent._probation_check()
        with open(self.agent.SELF_PATH, "rb") as f:
            self.assertEqual(f.read(), self.prev_source)
        self.assertFalse(os.path.exists(self.agent.SELF_PATH + ".prev"))
        self.assertFalse(os.path.exists(self.agent.PROBATION_FILE))
        with open(self.agent.REFUSED_FILE) as f:
            self.assertEqual(f.read().split()[0], "abcdef")
        self.assertTrue(any("se už znovu nestáhne" in m for m in self.logs))
        self.assertEqual(self.execs[0][1], self.agent.SELF_PATH)

    def test_thirty_runs_without_a_report_roll_back(self):
        self.write(f"{self.agent.AGENT_VERSION} 0.0.9 abcdef 30 0")
        with self.assertRaises(self.Exec):
            self.agent._probation_check()

    def test_no_usable_prev_means_no_rollback(self):
        with open(self.agent.SELF_PATH, "rb") as f:
            current = f.read()
        with open(self.agent.SELF_PATH + ".prev", "wb") as f:
            f.write(b"def (:\n")
        self.write(f"{self.agent.AGENT_VERSION} 0.0.9 abcdef 30 0")
        self.assertIsNone(self.agent._probation_check())
        self.assertEqual(self.execs, [])
        with open(self.agent.SELF_PATH, "rb") as f:
            self.assertEqual(f.read(), current)


class SelfcheckGate(unittest.TestCase):
    """The mode itself, run as the updater runs it."""

    def run_agent(self, env_extra, kept=None):
        d = tempfile.mkdtemp(prefix="bk-agent-sc.")
        self.addCleanup(shutil.rmtree, d, True)
        for name, doc in (kept or {}).items():
            with open(os.path.join(d, name), "w") as f:
                json.dump(doc, f)
        path = os.path.join(d, "agent.py")
        shutil.copy(AGENT_SRC, path)
        env = dict(os.environ, **env_extra)
        env.pop("STATUS_VERBOSE", None)
        proc = subprocess.run([sys.executable, path, "--selfcheck"], env=env, capture_output=True, text=True, timeout=120)
        return proc, sorted(os.listdir(d))

    def test_without_the_updater_variable_it_does_nothing(self):
        proc, files = self.run_agent({"BK_UPDATE_SELFCHECK": ""})
        self.assertEqual((proc.returncode, proc.stdout), (2, ""))
        self.assertEqual(files, ["agent.py"])

    def test_it_prints_one_contract_line_and_writes_nothing(self):
        proc, files = self.run_agent({"BK_UPDATE_SELFCHECK": "1"})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.count("\n"), 1)
        doc = json.loads(proc.stdout)
        self.assertEqual((doc["agent_type"], doc["payload"]["agent_type"]), ("python", "python"))
        self.assertEqual(doc["payload"]["agent_key"], "")
        self.assertEqual(files, ["agent.py"])

    def test_it_takes_the_slow_answers_from_the_running_agent(self):
        block = {"manager": "apt", "pending": 41, "security": 7, "listed_at": 1700000000, "auto": True}
        kept = {"vps_agent_smart_cache.json": {"smart": "OK (kept)"},
                "vps_agent_updates_cache.json": {"asked_at": int(time.time()), "updates": block}}
        proc, files = self.run_agent({"BK_UPDATE_SELFCHECK": "1"}, kept)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)["payload"]
        self.assertEqual((payload["smart"], payload["updates"]), ("OK (kept)", block))
        self.assertEqual(files, ["agent.py"] + sorted(kept))


class Machine(AgentTestCase):
    """The disks and the failed units."""

    MOUNTS = """22 1 254:1 / / rw,relatime shared:1 - ext4 /dev/vda1 rw,errors=remount-ro
30 22 0:25 / /run rw - tmpfs tmpfs rw
31 22 254:16 / /srv/my\\040data ro,noatime - xfs /dev/vdb rw
32 22 254:16 /sub /srv/my\\040data/sub rw - xfs /dev/vdb rw
33 22 0:50 / /mnt/nas rw - nfs4 nas:/ rw
34 22 7:1 / /snap/core/1 ro - ext4 /dev/loop1 ro
35 22 254:32 / /var/lib/db rw,relatime - ext4 /dev/vdc rw,errors=remount-ro,emergency_ro
nonsense
"""

    def disks(self, mounts, **settings):
        st = types.SimpleNamespace(f_frsize=4096, f_blocks=1000, f_bfree=400, f_bavail=350)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "mountinfo")
            with open(path, "w") as f:
                f.write(mounts)
            with unittest.mock.patch.multiple(self.agent, MOUNTINFO=path, **settings), unittest.mock.patch.object(self.agent.os, "statvfs", return_value=st) as asked:
                found = self.agent.get_filesystems()
        return found, [call.args[0] for call in asked.call_args_list]

    def test_disks(self):
        found, asked = self.disks(self.MOUNTS, DOCKER_MODE=False)
        self.assertEqual([(d["mount"], d["device"], d["fstype"], d["ro"]) for d in found],
                         [("/", "/dev/vda1", "ext4", False), ("/srv/my data", "/dev/vdb", "xfs", True), ("/var/lib/db", "/dev/vdc", "ext4", True)])
        self.assertEqual({k: found[0][k] for k in ("total_kb", "used_kb", "avail_kb", "used_pct")},
                         {"total_kb": 4000, "used_kb": 2400, "avail_kb": 1400, "used_pct": 64})
        self.assertNotIn("/mnt/nas", asked, "a network disk that is gone would hold the agent")

    def test_disks_in_docker_are_those_of_the_host(self):
        with tempfile.TemporaryDirectory() as host:
            mounts = (f"1 0 0:9 / / rw - overlay overlay rw\n2 1 254:1 /etc/hosts /etc/hosts rw - ext4 /dev/vda1 rw\n"
                      f"3 1 254:1 / {host} ro - ext4 /dev/vda1 rw\n4 3 254:16 / {host}/srv ro - xfs /dev/vdb ro\n"
                      f"5 3 254:32 / {host}/var/db ro - ext4 /dev/vdc rw,emergency_ro\n")
            found, asked = self.disks(mounts, DOCKER_MODE=True, HOST_ROOT=host)
            self.assertEqual([(d["mount"], d["ro"]) for d in found], [("/", False), ("/srv", True), ("/var/db", True)])
            self.assertEqual(asked, [host, f"{host}/srv", f"{host}/var/db"])
        self.assertIsNone(self.disks(self.MOUNTS, DOCKER_MODE=True, HOST_ROOT="/no/such")[0])

    def test_disks_nobody_read(self):
        with unittest.mock.patch.multiple(self.agent, MOUNTINFO="/no/such", DOCKER_MODE=False):
            self.assertIsNone(self.agent.get_filesystems())

    def units(self, rc, out, **settings):
        with tempfile.TemporaryDirectory() as systemd, unittest.mock.patch.object(self.agent, "_ask", return_value=(rc, out)), \
                unittest.mock.patch.multiple(self.agent, **{"SYSTEMD_DIR": systemd, "DOCKER_MODE": False, "IGNORE_UNITS": "", **settings}):
            return self.agent.get_failed_units()

    def test_failed_units(self):
        listed = "\u25cf a.service loaded failed failed A\nmnt-my\\x2ddisk.mount loaded failed failed B\nc.timer x\n"
        self.assertEqual(self.units(0, listed, IGNORE_UNITS="a, c.timer"), {"total": 1, "units": ["mnt-my\\x2ddisk.mount"]})
        self.assertEqual(self.units(0, ""), {"total": 0, "units": []})
        many = self.units(0, "".join(f"u{i}.service x\n" for i in range(25)))
        self.assertEqual((many["total"], len(many["units"])), (25, 20))
        for unknown in (self.units(1, ""), self.units(0, "", SYSTEMD_DIR="/no/such"), self.units(0, "", DOCKER_MODE=True)):
            self.assertIsNone(unknown)

    def test_what_the_run_before_cost(self):
        with unittest.mock.patch.object(self.agent, "RUN_STATE_FILE", os.path.join(self.dir, "run.json")), \
                unittest.mock.patch.object(self.agent, "_boot_id", return_value="b") as boot, \
                unittest.mock.patch.object(self.agent.os, "times", side_effect=[(1.0, .5, .25, .25, 9), (3.0, 0, 0, 0, 9), (1.0, 0, 0, 0, 9)]):
            self.assertIsNone(self.agent.get_prev_cpu_ms())
            self.assertEqual(self.agent.get_prev_cpu_ms(), 2000)
            boot.return_value = "another"
            self.assertIsNone(self.agent.get_prev_cpu_ms(), "a run before the restart says nothing")


if __name__ == "__main__":
    unittest.main()
