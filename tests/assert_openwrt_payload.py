#!/usr/bin/env python3
"""Asserts on the dry-run payloads produced by run_openwrt_e2e.sh.

Every expectation here matches the canned tool output in openwrt-stubs/bin;
a failing check means a parser in agent_openwrt.sh reads the wrong column,
fabricates a value, or emits invalid JSON."""
import collections
import glob
import hashlib
import ipaddress
import json
import os
import re
import sys

out = sys.argv[1]

def payload(name):
    """A run's payload. Every check below reads a parsed payload, so invalid
    JSON is the first failure and is reported as one FAIL line: a greedy
    `%%#*` split cuts the output at the '#' of an SSID and what is left is
    not JSON, and a traceback here would hide which run broke."""
    try:
        return json.load(open(f"{out}/{name}.json"))
    except (FileNotFoundError, ValueError) as exc:
        print(f"FAIL  payload: {name}.json is missing or is not valid JSON: {exc}")
        sys.exit(1)

d1 = payload("r1")
d = payload("r2")
d3 = payload("r3")  # no "wan" interface at all
d2b, d4, d5 = (payload(r) for r in ("r2b", "r4", "r5"))
# The payload runs' call logs: run-in-container.sh moves them to core/ before
# the scenario runs. Counting checks read core/ only; "never" checks read both.
def log_lines(name, core_only=False):
    lines = []
    for path in [f"{out}/core/{name}"] + ([] if core_only else [f"{out}/{name}"]):
        try:
            lines += open(path).read().splitlines()
        except FileNotFoundError:
            pass
    return lines
calls = log_lines("hilink_calls.log", core_only=True)
def hilink_calls(path):
    return sum(1 for c in calls if c.endswith(path))

try:
    log_size = int(open(f"{out}/logsize.txt").read().strip())
except (FileNotFoundError, ValueError):
    log_size = -1

# --- agent hardening runs (openwrt-stubs/runs-g28.sh) ---

def load(name):
    return json.load(open(f"{out}/{name}"))

def text(name):
    try:
        return open(f"{out}/{name}").read().strip()
    except FileNotFoundError:
        return None

def by_run(name):
    """'# tag' lines split a log into {tag: [lines]}."""
    runs, tag = {}, None
    for line in (text(name) or "").splitlines():
        if line.startswith("# "):
            tag = line[2:].split()[0]
            runs[tag] = []
        elif tag is not None:
            runs[tag].append(line)
    return runs

w17a, w17b, w17c = load("w17a.json"), load("w17b.json"), load("w17c.json")
w18, w18b = load("w18.json"), load("w18b.json")
# The kept copies may be missing or broken - that is a failed check, not a crash
# that hides every other result.
def load_kept(name):
    try:
        return load(name)
    except (FileNotFoundError, ValueError):
        return None
w18_kept, w18b_kept = load_kept("w18_last_payload.json"), load_kept("w18b_last_payload.json")
act_calls = by_run("action_calls.log")
act_results = by_run("action_results.log")
# The agent's sha256sum calls per remote-action run: an HMAC it computed is
# two of them (inner and outer pass), an answer refused before any
# signature none.
signed = by_run("sha256sum_calls.log")
# The agent's HMAC, cut out of it by name and run on busybox in the
# container (hmac_vectors.out), against Python's hmac: the harness signs
# with that function, so these vectors are what make it an oracle. Keys
# with a "6" or a "\" (a NUL byte in a pad), of 1, 64, 65 and 112 bytes,
# two that differ only in the last byte, a quote, UTF-8.
import hmac as _hmac
import hashlib as _hashlib
_vec = [l.rstrip("\n").split("\t", 1) for l in open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "openwrt-stubs", "hmac_vectors.txt"), encoding="utf-8")]
hmac_expected = [_hmac.new(k.encode(), m.encode(), _hashlib.sha256).hexdigest() for k, m in _vec]
hmac_got = (text("hmac_vectors.out") or "").split()
resp1 = json.loads(open(f"{out}/w19_1.resp").read().split("\n", 1)[1])["pending_action"]

def refused(tag, reason):
    """One result, status failed, the reason named, and nothing was called."""
    res = act_results.get(tag, [])
    return len(res) == 1 and res[0].split("|")[1] == "failed" and reason in res[0] and act_calls.get(tag) == []

def uplink(item):
    return (item.get("uplink"), item.get("uplink_evidence"), item.get("iface"))


def by_stamp(p, ts):
    return next((i for i in p["speedtests"] if i["timestamp"] == ts), {})


def disk_names(payload):
    return {x["device"] for x in payload["disk_devices"]}
def disk_dev(payload, name):
    """The disk, or an empty stand-in: a payload that lost a disk has to turn
    its check red on its own line, not end the run with a traceback."""
    return next((x for x in payload["disk_devices"] if x["device"] == name), {})
def write_kbps(payload, name):
    """The write rate as a number, or None for "not measured" AND for a disk
    that is not in the payload at all - both are compared, never ordered."""
    v = disk_dev(payload, name).get("write_kbps")
    return v if isinstance(v, (int, float)) else None
seam_lines = [l.strip() for l in (text("seam_guard_all.txt") or "").splitlines()]
iwinfo_calls = log_lines("iwinfo_calls.log")
wpppoe = payload("wpppoe")
# One branch of the WAN walk per run (WAN 3.1.1): the port itself, a bridge
# over one port, a bridge over two, a lone ppp netdev, a dead DSA port.
wk1, wk2, wk3, wk4, wk5 = (payload(f"wwalk{n}") for n in range(1, 6))
# The speedtest hand-over and the path state, one scenario run each
# (openwrt-stubs/run-in-container.sh).
wack = [payload(f"wack{n}") for n in range(1, 7)]
wactive = payload("wactive")
wspeedfb, wspeed60, wspeedold = (payload(n) for n in ("wspeedfb", "wspeed60", "wspeedold"))
wpath = [payload(f"wpath{n}") for n in range(1, 14)]
wupl = {n: payload(f"wupl{n}") for n in (1, 3, 4, 6, 7)}
# The gap runs of INDEX 5.1 step 7: what "the firewall is up" is read from
# (G20), the DNS probe's exit status (G41), and the run's own clock together
# with the runs that never produced a report (G42).
wfw1, wfw2, wfw3, wfw4 = (payload(f"wfw{n}") for n in (1, 2, 3, 4))
wclk2 = payload("wclk2")
wts1, wdnsu = payload("wts1"), payload("wdnsu")
wdnsm = payload("wdnsm")
wres = {i: payload(f"wres{i}") for i in range(1, 15)}
def res(i):
    return wres[i]["dns_engine"], wres[i]["dns_encryption"], wres[i]["dns_servers"]
RES_PLAIN = "Nešifrované DNS (UDP/53)"
RES_PROVIDER = "192.0.2.53,192.0.2.54,2001:db8::53"
RES_KNOT = "Knot Resolver (kresd)"
RES_TLS = "203.0.113.53,203.0.113.54,2001:db8:1::53"
wrss1, wrss2 = payload("wrss1"), payload("wrss2")
# C1: the bounded calls (run-in-container.sh wbnd1..wbnd7).
wbnd = {t: payload(t) for t in ("wbnd1", "wbnd2", "wbnd3", "wbnd4", "wbnd5", "wbnd6", "wbnd7",
                                 "wbnd8", "wbnd9", "wbnd10", "wbnd11", "wbnd12", "wbnd13")}
nft_runs = by_run("nft_calls.log")
iwinfo_runs = by_run("iwinfo_calls.log")
def bnd_radios(t):
    """{radio: (channel, clients)} of a run."""
    return {r["radio"]: (r["channel"], r["clients"]) for r in wbnd[t]["wifi_radios"]}
def bnd_cs(t):
    v = text(f"{t}_cs.txt") or ""
    return int(v) if v.isdigit() else 10 ** 9
bnd_log = by_run("logger.log")
# wbndl: bk_bounded lifted from the agent, "NAME FIELD..." per line.
def bndl(name):
    return {l.split()[0]: l.split()[1:] for l in (text(name) or "").splitlines() if l.strip()}
wbndl, wbndl_rw = bndl("wbndl.txt"), bndl("wbndl_rw.txt")
def bndl_cs(d, key, i):
    v = (d.get(key) or [])[i:i + 1]
    return int(v[0]) if v and v[0].isdigit() else 10 ** 9
wsta1 = payload("wsta1")
# E3: the refused-report runs and the heartbeats the seam wrote.
wrej = {t: payload(t) for t in ("wrej1", "wrej1b", "wrej2", "wrej3", "wrej4", "wrej5")}
def hbeat(t):
    try:
        return json.load(open(f"{out}/{t}_hb.json"))
    except (FileNotFoundError, ValueError):
        return None
def wrej6_invalid():
    try:
        json.load(open(f"{out}/wrej6.json"))
        return False
    except ValueError:
        return True
HB_KEYS = {"agent_key", "agent_type", "version", "uptime", "payload_rejected", "rejected_http", "payload_len", "suspect_keys"}
ping_runs = by_run("ping_calls.log")
# R338: the real runs' client calls, and the bodies they were handed.
post_runs = by_run("post_argv.log")
def post_bodies(c):
    bodies, i = [], 0
    while os.path.exists(f"{out}/wpost-{c}_body_{i}.json"):
        try:
            bodies.append(json.load(open(f"{out}/wpost-{c}_body_{i}.json")))
        except ValueError:
            bodies.append({})
        i += 1
    return bodies
def post_kinds(c):
    return ["action_result" if "action_result" in b else "service_check_results" if "service_check_results" in b else "report"
            for b in post_bodies(c)]
def post_report(c):
    return next((b for b in post_bodies(c) if "action_result" not in b and "service_check_results" not in b), {})
w401 = [(text(f"w401b{i}_target.txt"), (text(f"w401b{i}_state.txt") or "").split("\n")[0]) for i in range(1, 5)]
wpath1b, wpath1c = payload("wpath1b"), payload("wpath1c")
wstk = [payload(f"wstk{n}") for n in range(1, 4)]
wmw = {m: payload(f"wmw-{m}") for m in ("balance", "failover", "down")}
wsvc1 = payload("wsvc1")
wqmi, wmm = payload("wqmi"), payload("wmm")
uqmi_calls = log_lines("uqmi_calls.log")
wsvc = {s["name"]: s for s in wsvc1["discovered_services"]}
wsvc2 = {s["name"]: s for s in payload("wsvc2")["discovered_services"]}
with open(f"{out}/wrss1.rss") as _f:
    wrss_mb = int(_f.read().strip()) / 1024


def rss_rows(rows):
    """The rows with ram_mb checked against the harness's own VmRSS read
    (the agent prints one decimal) and then set to "rss", so the rest is an
    exact comparison."""
    return [dict(r, ram_mb="rss") if isinstance(r.get("ram_mb"), float) and abs(r["ram_mb"] - wrss_mb) <= 0.051 else r for r in rows]
wdns1, wdns3 = payload("wdns1"), payload("wdns3")
wrun2, wrun3, wrun4 = (payload(f"wrun{n}") for n in (2, 3, 4))
wrun5, wrun6, wrun7 = (payload(f"wrun{n}") for n in (5, 6, 7))

wport1, wport2, wport3 = (payload(f"wport{n}") for n in (1, 2, 3))

def lan_ports(p):
    """A run's wired switch ports, in the order the switch printed them. A run
    that reports no port section at all answers with an empty list here, which
    is why every check below also names what it expects of the section."""
    return ((p.get("lan_ports") or {}).get("ports")) or []

def lan_port(p, name):
    return next((q for q in lan_ports(p) if q.get("name") == name), {})

def stamps(p):
    """The timestamps a payload offers, in the order it offers them."""
    return [i["timestamp"] for i in (p.get("speedtests") or [])]

def path_of(p, key):
    wp = p.get("wan_path")
    return wp.get(key) if isinstance(wp, dict) else None

# Every payload file of every run, as text: what must never leave the router
# is searched for in all of them, not only in the one that was meant to hold it.
payload_text = "".join(
    open(f, errors="replace").read()
    for f in sorted(glob.glob(f"{out}/*.json")) if os.path.isfile(f))
uci_asked = collections.Counter(log_lines("uci_calls.log", core_only=True))
# The switch is read on EVERY run, so the six payload runs (r1, r2, r2b, r3,
# r4, r5) must show six dumps - one each. Two a run would be the hourly
# WAN-path block asking ubus for the same 27 kB again. The forwarding
# database is kept for 300 s on the same switch (C3): r1 asks, the runs after
# it take the cache, and r3 - the access point whose ubus has no netifd at
# all - never saw a switch to ask about.
FDB_CORE_READS = 1
dev_dumps = sum(1 for c in log_lines("ubus_calls.log", core_only=True)
                if c == "call network.device status")
fdb_reads = len(log_lines("bridge_calls.log", core_only=True))
# C3: the wfdb runs, and whether each one asked `bridge`.
wfdb = {t: payload(t) for t in ("wfdb0", "wfdb1", "wfdb2", "wfdb3", "wfdb4", "wfdb5", "wfdb6")}
fdb_runs = by_run("bridge_calls.log")
def fdb_asked(t):
    return len([l for l in fdb_runs.get(t, []) if l.startswith("fdb show br")])
def lan_counts(p):
    lp = p.get("lan_ports") or {}
    return ([(x.get("name"), x.get("clients")) for x in lp.get("ports") or []], lp.get("clients_total"))

# No address that belongs to somebody may live in this suite: neither in a
# fixture nor in a payload the fixtures produce. Allowed are the documentation
# ranges (RFC 5737 192.0.2/198.51.100/203.0.113, RFC 3849 2001:db8::/32), the
# private ones (RFC 1918, ULA fc00::/7), loopback and link-local - exactly what
# Python's is_private/is_loopback/is_link_local cover.
ADDR_RE = re.compile(
    r"\b(?:\d{1,3}\.){3}\d{1,3}\b"
    r"|\b[0-9a-fA-F]{1,4}(?::[0-9a-fA-F]{1,4}){7}\b"
    r"|(?<![0-9a-fA-F:])[0-9a-fA-F]{0,4}(?::[0-9a-fA-F]{0,4}){0,6}::"
    r"[0-9a-fA-F]{0,4}(?::[0-9a-fA-F]{1,4}){0,6}(?![0-9a-fA-F:])")
def public_addrs(s):
    bad = set()
    for lit in ADDR_RE.findall(s):
        # `a[::2]` in a test script is a slice, not an address; a real one
        # always carries a group of at least two hex digits.
        if ":" in lit and not any(len(g) >= 2 for g in lit.split(":")):
            continue
        try:
            ip = ipaddress.ip_address(lit)
        except ValueError:
            continue
        if not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified):
            bad.add(lit)
    return bad
fixture_addrs = set()
for _dir, _subdirs, _names in os.walk(os.path.dirname(os.path.abspath(__file__))):
    _subdirs[:] = [x for x in _subdirs if x != "__pycache__"]
    for _n in sorted(_names):
        fixture_addrs |= public_addrs(open(os.path.join(_dir, _n), errors="replace").read())
def wan_keys(p, *keys):
    return [p.get(k, "MISSING") for k in keys]
# WAN e2e #14: everything 0.1.7 adds to the minute report at the top level.
# The softnet keys are LATER (X3), `cpu_core_max_system_pct` has no consumer
# (X9), and the probe's own state and items are wave 2.
# The port's MIB split and the SFP module in wan_path (0.1.13), in the order
# the checks compare them.
SPLIT_KEYS = ("rx_overrun", "rx_discard", "bad_crc_event", "mac_receive_error",
              "refill_errors", "oversize_received")
SFP_KEYS = ("sfp_temp_mc", "sfp_temp_max_mc", "sfp_temp_crit_mc", "sfp_rx_power_uw",
            "sfp_rx_power_min_uw", "sfp_rx_power_lcrit_uw", "sfp_phy_hwmon")
WAN_NEW_KEYS = (
    "cpu_cores", "cpu_core_max_pct", "cpu_core_max_index", "cpu_core_max_softirq_pct",
    "wan_link_dev", "wan_link_mbit", "wan_carrier_down_count", "wan_rx_mbps", "wan_tx_mbps",
    "wan_rx_errors", "wan_tx_errors", "wan_rx_dropped", "wan_tx_dropped",
    "conntrack_insert_failed", "conntrack_drop", "conntrack_early_drop",
    "speedtest_active", "agent_time", "dns_resolver_ok", "agent_run_ms",
    "agent_prev_total_ms", "runs_skipped_lock", "runs_skipped_post", "wan_path")
selftest = (text("stub_selftest.txt") or "").splitlines()

wg = d["wireguard_peers"]
def by_radio(payload):
    """The run's radios by name. A radio that fell out of the payload - the awk
    died, the radio list is empty - answers every field with None, so its own
    checks fail on their own lines instead of ending the run with a KeyError
    that hides all the others."""
    absent = collections.defaultdict(lambda: None)
    m = collections.defaultdict(lambda: absent)
    for r in payload["wifi_radios"]:
        m[r["radio"]] = collections.defaultdict(lambda: None, r)
    return m
radios, radios3, radios1, radios2b = (by_radio(x) for x in (d, d3, d1, d2b))
def gen_sum(r):
    """Associated stations the generation counter saw."""
    g = r["clients_gen"] or {}
    return sum(g.get(k) or 0 for k in ("legacy", "wifi4", "wifi5", "wifi6", "wifi7"))

def by_disk(payload):
    """The run's physical disks by name. A disk that fell out of the payload -
    the awk died, storage_disks came back null - answers every field with None
    (and an all-None `smart`), so its own checks fail on their own lines
    instead of ending the run with a KeyError that hides all the others."""
    absent = collections.defaultdict(lambda: None)
    absent["smart"] = collections.defaultdict(lambda: None)
    m = collections.defaultdict(lambda: absent)
    for x in payload["storage_disks"] or []:
        row = collections.defaultdict(lambda: None, x)
        row["smart"] = collections.defaultdict(lambda: None, x.get("smart") or {})
        m[x["name"]] = row
    return m
def disk_list(payload):
    return [x["name"] for x in payload["storage_disks"] or []]
def smart_values(run, name):
    """Everything under `smart` except the state itself."""
    return {k: v for k, v in run[name]["smart"].items() if k != "state"}
sd1, sd, sd2b, sd3, sd4, sd5 = (by_disk(x) for x in (d1, d, d2b, d3, d4, d5))
sdw = by_disk(payload("wsmart2"))
wlock = payload("wlock")
smartctl_calls = log_lines("smartctl_calls.log")
smartctl_core = log_lines("smartctl_calls.log", core_only=True)
def smartctl_devs(lines):
    return [c.split()[-1] for c in lines]
def cache_line(name, dev):
    """One disk's line of a kept smart.cache, split on |; [] when it has none."""
    for line in (text(name) or "").splitlines():
        f = line.split("|")
        if len(f) > 2 and f[1] == dev:
            return f
    return []
# Nothing that identifies a drive may reach a payload or a state file. The
# decoys are planted in the fake sysfs (wwid, vpd_pg80, serial, cid) and in
# smartctl's answer whenever -q noserial is missing from argv.
leaked = sorted(
    os.path.relpath(f, out) for f in glob.glob(f"{out}/*") + glob.glob(f"{out}/core/*")
    if os.path.isfile(f) and re.search("DECOYSERIAL|SERIALLEAK|4276994270", open(f, errors="replace").read()))
checks = {
    "wireguard: the interface line is skipped, two peers remain": len(wg) == 2,
    "wireguard: public_key is the peer's key, not the private key": wg[0]["public_key"].startswith("PEERONEpubke"),
    "wireguard: handshake/rx/tx come from the right columns": (wg[0]["latest_handshake"], wg[0]["rx_bytes"], wg[0]["tx_bytes"]) == (1725000000, 12345, 67890),
    "wireguard: IPv6 endpoint without port and brackets": wg[1]["endpoint"] == "2001:db8::1",
    "mwan3: active gateway is the online interface": d["mwan3_active_gw"] == "wan",
    "mwan3: interface list online/offline": [(p["interface"], p["status"]) for p in d["mwan3_policies"]] == [("wan", "online"), ("wwan", "offline")],
    "sqm: dropped read after the word, ecn not measured": wpath[0]["sqm_dropped"] == 12 and wpath[0]["sqm_ecn"] is None,
    "service restarts counted from one logread": d["service_restarts"] == {"dnsmasq": 2, "uhttpd": 1},
    "log errors counted": d["log_errors_24h"] == 2,
    "wifi: enabled radio has channel, clients, power, noise": radios["wlan0"]["channel"] == 6 and radios["wlan0"]["clients"] == 3 and radios["wlan0"]["tx_power"] == 20 and radios["wlan0"]["noise"] == -95,
    "wifi: an SSID with a quote, a backslash and a # round-trips exactly": radios["wlan0"]["ssid"] == 'Kafe "U Pepy" #1 \\o/',
    "omnia: band comes from the frequency (5180 -> 5GHz, 5955 -> 6GHz, 2437 and 2432 -> 2.4GHz)": [radios[r]["band"] for r in ("phy0-ap0", "wlan6", "wlan0", "phy3-ap0")] == ["5GHz", "6GHz", "2.4GHz", "2.4GHz"],
    "omnia: both radios of the owner's router are reported - phy0-ap0 on channel 36 with 4 clients, phy3-ap0 on channel 5 with 6": (radios["phy0-ap0"]["channel"], radios["phy0-ap0"]["clients"], radios["phy0-ap0"]["tx_power"], radios["phy0-ap0"]["noise"]) == (36, 4, 23, -92) and (radios["phy3-ap0"]["channel"], radios["phy3-ap0"]["clients"]) == (5, 6),
    "omnia: a driver that reports no noise (phy3-ap0) gives null, not 0 and not another radio's value": radios["phy3-ap0"]["noise"] is None and radios["phy3-ap0"]["tx_power"] == 20,
    "wifi: disabled radio reports null, not channel 0 at 0 dBm": radios["wlan1"]["channel"] is None and radios["wlan1"]["tx_power"] is None and radios["wlan1"]["noise"] is None and radios["wlan1"]["ssid"] is None and radios["wlan1"]["clients"] == 0,
    # wlan0 3 + wlan1 0 + phy0-ap0 4 + wlan7 0 + phy3-ap0 6 + wlan6 1 (its
    # assoclist says "No information available", so the count comes from ubus)
    "wifi_clients_count is the sum over radios": d["wifi_clients_count"] == 14,
    "wifi: op classes stop at the 0x00/0x82 delimiter - the decoy tail 87 85 does not make a client 6 GHz capable": radios["wlan0"]["clients_6ghz_capable"] == 1 and radios["wlan0"]["clients_caps_known"] == 3,
    "wifi 6e: a radio hostapd does not answer for is unknown, not zero": radios["wlan1"]["clients_6ghz_capable"] is None and radios["wlan1"]["clients_caps_known"] is None,
    "wifi 6e: without hostapd_cli support is unknown and the client count stays": radios3["wlan0"]["clients_6ghz_capable"] is None and radios3["wlan0"]["clients_caps_known"] is None and radios3["wlan0"]["clients"] == 3,
    # --- Wi-Fi collector (CORE 2.2, 2.6; e2e #2-#17, #20, #39, #42, #43) ---
    "wifi: a disabled radio has band null, not a guessed 2.4GHz": (radios["wlan1"]["band"], radios["wlan1"]["frequency_mhz"], radios["wlan1"]["htmode"], radios["wlan1"]["encryption"]) == (None, None, None, None),
    "wifi: no hwmodes key and no bssid or mac address anywhere in the payload": not any(k in json.dumps(d) for k in ('"hwmodes"', '"bssid"', '"access_point"')) and not re.search(r'([0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}', json.dumps(d["wifi_radios"])),
    "omnia: HE80 on channel 36, phy0, mode ap, tx 23, noise -92": [radios["phy0-ap0"][k] for k in ("htmode", "phy", "mode", "tx_power", "noise", "channel")] == ["HE80", "phy0", "ap", 23, -92, 36],
    "omnia: phy3-ap0 runs HT20 - the generation and width the app shows (Wi-Fi 4, 20 MHz) are read from that one field": radios["phy3-ap0"]["htmode"] == "HT20" and radios["phy3-ap0"]["htmodes_supported"] == ["HT20", "HT40"],
    "omnia: encryption mixed WPA2/WPA3 -> wpa2_wpa3, not enterprise; wlan0 -> wpa2; wlan6 -> wpa3": [radios[r]["encryption"] for r in ("phy0-ap0", "phy3-ap0", "wlan0", "wlan6")] == ["wpa2_wpa3", "wpa2_wpa3", "wpa2", "wpa3"] and radios["phy0-ap0"]["encryption_enterprise"] is False,
    "wifi: mixed WPA/WPA2 (TKIP) -> wpa_wpa2, never wpa2 - the version-1 test runs before the WPA2 one": radios["wlan7"]["encryption"] == "wpa_wpa2",
    "omnia: station statistics come from assoclist (median -54, min -75, weakest SNR 17, 1 weak, mean TX 736.8)": [radios["phy0-ap0"][k] for k in ("signal_median", "signal_min", "snr_min", "clients_weak", "bitrate_tx_avg_mbps")] == [-54, -75, 17, 1, 736.8],
    "wifi: the mean TX rate is the stations' one, not the AP-side Bit Rate (wlan0 72.0, not 130.0)": radios["wlan0"]["bitrate_tx_avg_mbps"] == 72.0,
    "wifi: a station with an unknown signal is left out of the statistics, not counted as 0": (radios["wlan0"]["signal_median"], radios["wlan0"]["signal_min"], radios["wlan0"]["clients"]) == (-53, -60, 3),
    "wifi: an SNR printed next to an unknown noise is not a measurement (wlan0: snr_min 35, not -45)": radios["wlan0"]["snr_min"] == 35,
    "omnia: a radio without noise reports no SNR either, but still ranks its stations (phy3-ap0)": radios["phy3-ap0"]["snr_min"] is None and (radios["phy3-ap0"]["signal_median"], radios["phy3-ap0"]["signal_min"]) == (-63, -71),
    "omnia: generations 2x Wi-Fi 6, 1x Wi-Fi 5, 1x Wi-Fi 4; the weakest client is Wi-Fi 4": radios["phy0-ap0"]["clients_gen"] == {"source": "hostapd_cli", "legacy": 0, "wifi4": 1, "wifi5": 1, "wifi6": 2, "wifi7": 0} and radios["phy0-ap0"]["weakest_gen"] == 4,
    "omnia: 6 GHz capable 2 of 4 KNOWN - on an HE AP a station without [HE] is known-not-capable": [radios["phy0-ap0"][k] for k in ("clients_6ghz_capable", "clients_caps_known", "clients_opclass_known")] == [2, 4, 2],
    "wifi: on a non-HE AP a station without [HE] is NOT known without its op-class list (phy3-ap0: 0 of 6)": [radios["phy3-ap0"][k] for k in ("clients_caps_known", "clients_6ghz_capable", "clients_opclass_known")] == [0, 0, 0],
    "wifi: an unassociated station ([AUTH] only) is not counted": gen_sum(radios["wlan0"]) == 3 and radios["wlan0"]["clients_caps_known"] == 3,
    "omnia: AKM - 4 of 4 stations WPA3, 0 WPA2; wlan0 2 WPA2 and 1 WPA3": [radios["phy0-ap0"][k] for k in ("clients_akm_known", "clients_wpa3", "clients_wpa2", "clients_8021x")] == [4, 4, 0, 0] and [radios["wlan0"][k] for k in ("clients_akm_known", "clients_wpa2", "clients_wpa3")] == [3, 2, 1],
    "omnia: with no AKM line SAE is read from [MFP] - 3 of phy3-ap0's 6 stations are WPA2, the other 3 stay unknown": [radios["phy3-ap0"][k] for k in ("clients_akm_known", "clients_wpa2", "clients_wpa3")] == [3, 3, 0],
    "wifi: 5 GHz capable is reported on the 2.4 GHz radio only (wlan0 3; 5 and 6 GHz radios null)": [radios[r]["clients_5ghz_capable"] for r in ("wlan0", "phy0-ap0", "wlan7", "wlan6")] == [3, None, None, None],
    "omnia: stations that sent no op-class list are not 5 GHz capable and not counted as known (phy3-ap0: 0 of 0)": (radios["phy3-ap0"]["clients_5ghz_capable"], radios["phy3-ap0"]["clients_opclass_known"]) == (0, 0),
    "omnia: busy_pct is null/warming_up on the first run and 3.5 on the second, busy_other 1.2 (the decoy in-use block on 2437 MHz is ignored)": (radios1["phy0-ap0"]["busy_pct"], radios1["phy0-ap0"]["busy_state"]) == (None, "warming_up") and [radios["phy0-ap0"][k] for k in ("busy_pct", "busy_other_pct", "busy_state")] == [3.5, 1.2, "measured"],
    "wifi: the channel load is the last minute, not the lifetime average (wlan7: 10.0 % busy and 5.0 % foreign from the deltas, while its counters since boot say 74.0 % and 12.4 %)": (radios["wlan7"]["busy_pct"], radios["wlan7"]["busy_other_pct"], radios["wlan7"]["busy_state"]) == (10.0, 5.0, "measured"),
    "wifi: an implausible survey delta (wlan0: +60,000 ms of channel time in about 11 s) stays null and warming_up": (radios["wlan0"]["busy_pct"], radios["wlan0"]["busy_state"]) == (None, "warming_up"),
    "omnia: a driver with no survey data at all is unsupported on EVERY run, never 0 % (phy3-ap0)": all((r["phy3-ap0"]["busy_pct"], r["phy3-ap0"]["busy_state"]) == (None, "unsupported") for r in (radios1, radios, radios2b)),
    "wifi: without iw busy is null with busy_state not_installed; never 0": (radios3["phy0-ap0"]["busy_pct"], radios3["phy0-ap0"]["busy_state"]) == (None, "not_installed"),
    "wifi: without hostapd_cli generations come from ubus, wifi7 is null, AKM and op-class counts are null, nested capabilities.vht is not a flag": radios3["phy0-ap0"]["clients_gen"] == {"source": "ubus", "legacy": 0, "wifi4": 1, "wifi5": 1, "wifi6": 2, "wifi7": None} and [radios3["phy0-ap0"][k] for k in ("clients_akm_known", "clients_opclass_known", "clients_wpa2")] == [None, None, None],
    "wifi: an AP with nobody connected is a measured zero - of the six payload runs only r3, which has no hostapd_cli, asks ubus about wlan7": [radios["wlan7"][k] for k in ("clients", "clients_weak", "clients_akm_known", "clients_opclass_known", "clients_caps_known")] == [0, 0, 0, 0, 0] and radios["wlan7"]["clients_gen"] == {"source": "hostapd_cli", "legacy": 0, "wifi4": 0, "wifi5": 0, "wifi6": 0, "wifi7": 0} and radios["wlan7"]["signal_median"] is None and sum("hostapd.wlan7" in c for c in log_lines("ubus_calls.log", core_only=True)) == 1,
    "wifi: a radio whose assoclist says 'No information available' takes the count from hostapd (wlan6: 1 through ubus)": radios["wlan6"]["clients"] == 1 and radios["wlan6"]["clients_gen"]["source"] == "ubus" and radios["wlan6"]["clients_weak"] is None,
    "wifi: the card facts come from the daily cache - one htmodelist and one freqlist call per radio across all runs": sorted(c for c in log_lines("iwinfo_calls.log", core_only=True) if c.endswith(("htmodelist", "freqlist"))) == sorted(f"{r} {c}" for r in ("wlan0", "wlan1", "phy0-ap0", "wlan6", "wlan7", "phy3-ap0") for c in ("htmodelist", "freqlist")),
    "wifi: htmodes_supported and phy_has_6ghz come from that cache - only the 6 GHz radio has a 6 GHz band": [radios[r]["phy_has_6ghz"] for r in ("wlan6", "phy0-ap0", "wlan0")] == [True, False, False] and radios["phy0-ap0"]["htmodes_supported"][-1] == "HE160",
    "payload budget: wifi_radios stays under 5500 B for six radios": len(json.dumps(d["wifi_radios"], separators=(",", ":"))) <= 5500,
    "firewall: accept/drop/reject sums and enabled from one ruleset": (d["fw_accepted"], d["fw_dropped"], d["fw_rejected"], d["firewall_enabled"]) == (200, 5, 3, True),
    "firewall: one terse nft listing per payload run (-t leaves the set elements out) and never a second": log_lines("nft_calls.log", core_only=True) == ["-t list ruleset"] * 6,
    "firewall: an nft without -t is asked again without it and answers the same (wdns1); an empty kernel is asked twice (wfw2)": collections.Counter(log_lines("nft_calls.log"))["list ruleset"] == 2 and (wdns1["fw_accepted"], wdns1["fw_dropped"], wdns1["fw_rejected"], wdns1["firewall_enabled"]) == (200, 5, 3, True) and path_of(wdns1, "flowtable_active") is True,
    "netifd: the interface dump is loaded into jshn once per run - five payload runs have a dump (r3 has none), none loads it twice": sorted(collections.Counter(log_lines("jshn_calls.log", core_only=True)).values()) == [1] * 5,
    "top: both rankings list the container's processes, never [] - the agent itself and its sampler are left out": all(isinstance(p[k], list) and len(p[k]) >= 1 and all(set(x) == {"name", "cpu", "ram_mb"} and isinstance(x["name"], str) and x["name"] for x in p[k]) for p in (d1, d) for k in ("top_cpu_processes", "top_ram_processes")),
    "wan: interface up and the bound echo answered": d["wan_up"] is True and d["wan_internet"] is True,
    "dhcp: no lease file is unknown, reservations counted": d["dhcp_leases_count"] is None and d["dhcp_reservations_count"] == 3,
    "cpu: null on the first run, a number on the second": d1["cpu"] is None and isinstance(d["cpu"], (int, float)),
    "oom_kills is a number": isinstance(d["oom_kills"], int),
    "no value is the string 'null'": all(v != "null" for v in d.values()),
    "no wan interface: wan_up and wan_internet are null, not false": d3["wan_up"] is None and d3["wan_internet"] is None and d3["wan_proto"] is None,
    "wan: address and gateway from the one interface dump": d["wan_ipv4"] == "203.0.113.10" and d["wan_gateway"] == "203.0.113.1" and d["wan_proto"] == "dhcp",
    "lan: subnet from the same dump": d["lan_subnet"] == "192.168.1.1/24",
    "lte: interface found by name, address and uptime read": d["lte_up"] is True and d["lte_ipv4"] == "192.168.8.100" and d["lte_uptime"] == 700,
    "hilink: registration and SIM verdict": d["lte_connected"] is True and d["lte_sim_state"] == "ready" and d["lte_conn_code"] == 901 and d["lte_service_code"] == 2 and d["lte_sim_status_code"] == 1 and d["lte_sim_pin_left"] == 3,
    "hilink: signal, band, PLMN, operator": d["lte_rsrp"] == -85 and d["lte_band"] == "B20" and d["lte_plmn"] == "23001" and d["lte_carrier"] == "T-Mobile CZ",
    # The number and its unit are read now, not the digits of the whole text:
    # the stub's plain values come through unchanged.
    "hilink: RSSI and PCI as the modem printed them": (d["lte_rssi"], d["lte_pci"]) == (-61, 123),
    # It says where the router stands, so the agent leaves it in the modem.
    "hilink: the number of the cell is not sent": "lte_cell_id" not in d and "1234567" not in json.dumps(d),
    # r1, r2, r2b, r4, r5; r3 has no interface at all and so no modem to ask
    "hilink: registration asked every run": hilink_calls("/api/monitoring/status") == 5,
    "hilink: SIM state and operator asked once, then served from the cache": hilink_calls("/api/pin/status") == 1 and hilink_calls("/api/net/current-plmn") == 1,
    "no interfaces at all: LTE stays unknown": d3["lte_up"] is None and d3["lte_connected"] is None,
    "link roles: the WAN device is reported, the LTE rate is measured on the second run": d["wan_l3_device"] == "eth0" and d1["net_lte"] is None and isinstance(d["net_lte"], (int, float)),
    "no interfaces at all: no WAN device, no LTE rate": d3["wan_l3_device"] is None and d3["net_lte"] is None,
    "the log is trimmed on a router that has no stat applet": 0 < log_size <= 40000,
    "version reported": d.get("version") == "0.1.18",
    # --- storage and SMART (CORE 2.3, 2.7; CORE e2e #22-#39, #44, #45) ---
    # CORE e2e #22
    "omnia: storage_disks has sda and no loop*, mtdblock*, zram* - and no mmcblk0; emmc is null":
        disk_list(d) == ["nvme0n1", "sda", "sdb", "sdc", "sdd"] and sd["sda"]["emmc"] is None,
    # CORE e2e #23
    "omnia: sda is sata on ata1, 120034123776 B, not rotational, sysfs model KINGSTON SUV500M":
        [sd["sda"][k] for k in ("transport", "port", "size_bytes", "rotational", "removable", "model")]
        == ["sata", "ata1", 120034123776, False, False, "KINGSTON SUV500M"]
        and [sd["sdb"]["transport"], sd["sdb"]["port"], sd["sdb"]["rotational"], sd["sdb"]["model"]] == ["usb", "usb:4-1", True, "WD Elements 25A2"]
        and [sd["nvme0n1"]["transport"], sd["nvme0n1"]["port"]] == ["nvme", "nvme0"]
        and sd["sdc"]["removable"] is True,
    # CORE e2e #24
    "storage: partitions join df by device, shortest mount wins, a mount with a space, a # and quotes survives exactly":
        sd["sda"]["partitions"] == [{"name": "sda1", "size_bytes": 120033075200, "mount": "/", "fstype": "btrfs", "used_pct": 19}]
        and sd["sdb"]["partitions"] == [{"name": "sdb1", "size_bytes": 1000203837440, "mount": '/mnt/usb #1 "disk"', "fstype": "ext4", "used_pct": 53}]
        and sd["nvme0n1"]["partitions"] == [{"name": "nvme0n1p1", "size_bytes": 256059465728, "mount": None, "fstype": None, "used_pct": None}],
    # CORE e2e #25
    "smart: first run is pending with every value null; second run is ok":
        sd1["sda"]["smart"]["state"] == "pending" and all(v is None for v in smart_values(sd1, "sda").values())
        and sd["sda"]["smart"]["state"] == "ok" and sd["sda"]["smart"]["checked_at"] > 0,
    # CORE e2e #26
    "omnia: SMART values - passed, 67 C, 24750 h, 230 cycles, 227 unclean, realloc 0, pending 0, reported 0, crc 0, 183 = 3, error log 0, self-tests 0, smart model KINGSTON SUV500MS120G":
        [sd["sda"]["smart"][k] for k in ("passed", "in_drivedb", "protocol", "model", "rotation_rpm", "temperature_c",
                                         "power_on_hours", "power_cycles", "unsafe_shutdowns", "reallocated_sectors",
                                         "pending_sectors", "reported_uncorrect", "crc_errors", "runtime_bad_blocks",
                                         "error_log_count", "selftest_count", "exit_bits")]
        == [True, True, "ATA", "KINGSTON SUV500MS120G", 0, 67, 24750, 230, 227, 0, 0, 0, 0, 3, 0, 0, 0],
    # CORE e2e #27
    "omnia: attribute 198 is absent, so offline_uncorrectable is null, not 0":
        sd["sda"]["smart"]["offline_uncorrectable"] is None and sd["sda"]["smart"]["reallocated_sectors"] == 0,
    # CORE e2e #28
    "omnia: temperature is temperature.current (67), never the packed raw 194 (292058955843)":
        sd["sda"]["smart"]["temperature_c"] == 67,
    # CORE e2e #29
    "omnia: 241 Host_Writes_GiB 420 -> 450971566080 B, source attr241; wear 0 from attr231":
        [sd["sda"]["smart"][k] for k in ("written_bytes", "written_source", "wear_pct", "wear_source")]
        == [450971566080, "attr241", 0, "attr231"],
    # CORE e2e #30
    "smart: without the drive database (sdd) 241/231/183/174 are NOT interpreted - wear, unsafe shutdowns and bad blocks null; written comes from devstat only":
        sd["sdd"]["smart"]["in_drivedb"] is False
        and [sd["sdd"]["smart"][k] for k in ("wear_pct", "wear_source", "unsafe_shutdowns", "runtime_bad_blocks")] == [None, None, None, None]
        and [sd["sdd"]["smart"][k] for k in ("written_bytes", "written_source")] == [450971566080, "devstat"]
        and sd["sdd"]["smart"]["temperature_c"] == 67,
    # CORE e2e #31
    "smart: every smartctl call carries --json=g, -q noserial and (non-NVMe) -n standby,3":
        len(smartctl_calls) > 0 and all("--json=g" in c and "-q noserial" in c for c in smartctl_calls)
        and all(("-n standby,3" in c) != ("/dev/nvme" in c) for c in smartctl_calls),
    # CORE e2e #32
    "smart: at most one call per disk across all runs (hourly cache)":
        sorted(smartctl_devs(smartctl_core)) == ["/dev/nvme0n1", "/dev/sda", "/dev/sdb", "/dev/sdc", "/dev/sdd", "/dev/sde"],
    # CORE e2e #33
    "smart: an idle spinning disk is not touched (r1: idle_skipped, no /dev/sdb in the call log); once active it is probed and r2b reports standby with null values and checked_at null":
        sd1["sdb"]["smart"]["state"] == "idle_skipped" and "sdb" not in (text("r1_smart.cache") or "")
        and all(v is None for v in smart_values(sd1, "sdb").values())
        and sd2b["sdb"]["smart"]["state"] == "standby" and all(v is None for v in smart_values(sd2b, "sdb").values()),
    # A disk that falls asleep between two readings (CORE 2.7.4: with `standby`
    # the values are the PREVIOUS reading and checked_at is that reading's time)
    "smart: a disk that goes to standby keeps its last real reading and ITS time - never a row of nulls":
        cache_line("wsmart_smart.cache", "sdb")[4:7] == [text("wsmart_ts.txt"), "3", "standby"]
        and sdw["sdb"]["smart"]["state"] == "standby"
        and [sdw["sdb"]["smart"][k] for k in ("temperature_c", "power_on_hours", "power_cycles", "rotation_rpm")] == [38, 9000, 120, 5400]
        and str(sdw["sdb"]["smart"]["checked_at"]) == text("wsmart_ts.txt"),
    # CORE 2.7.4: "A live PID in the lock means: spawn nothing."
    "smart: while a refresh is running nothing new is spawned - four disks are due and unread, not one smartctl is called, the lock is left alone":
        text("wlock_before.txt") == text("wlock_after.txt") and (text("wlock_before.txt") or "") != ""
        and [x["smart"]["state"] for x in wlock["storage_disks"]] == ["pending", "pending", "idle_skipped", "pending", "pending"]
        and text("wlock_lock.txt") == "yes"
        and isinstance(wlock["agent_tools"]["smart_probe_running_s"], int)
        and 0 <= wlock["agent_tools"]["smart_probe_running_s"] < 900,
    # CORE e2e #34
    "smart: Unknown USB bridge -> unsupported; NVMe critical warning -> failing":
        sd["sdc"]["smart"]["state"] == "unsupported" and all(v is None for v in smart_values(sd, "sdc").values())
        and sd["nvme0n1"]["smart"]["state"] == "failing"
        and [sd["nvme0n1"]["smart"][k] for k in ("critical_warning", "media_errors", "available_spare_pct", "exit_bits", "passed",
                                                 "wear_pct", "wear_source", "written_bytes", "written_source", "protocol")]
        == [4, 2, 100, 8, False, 3, "nvme", 614400000000, "nvme", "NVMe"],
    # CORE e2e #35
    "smart: without smartctl every value is null and state is not_installed, although smart.cache still exists":
        disk_list(d3) == disk_list(d)
        and all(sd3[n]["smart"]["state"] == "not_installed" and all(v is None for v in smart_values(sd3, n).values()) for n in disk_list(d3))
        and "sda" in (text("r3_smart.cache") or ""),
    # CORE e2e #36
    "privacy: DECOYSERIAL, 4276994270 and SERIALLEAK appear in no payload and no cache file":
        leaked == [],
    # INDEX section 4, NEW: the owner's own addresses are what the masking of
    # the fixtures is about, and a resolver somebody really runs is an address
    # too. Both halves are checked: what the suite carries in, and what the
    # agent prints out of it.
    "privacy: every address in the fixtures and in the payloads they produce is a documentation or private one":
        fixture_addrs == set() and public_addrs(payload_text) == set(),
    # CORE e2e #37
    "emmc: life_time 0x02 0x01 -> life_a 2, life_b 1, pre_eol 1, state not_applicable; boot and rpmb partitions are not disks":
        sd4["mmcblk0"]["emmc"] == {"life_a": 2, "life_b": 1, "pre_eol": 1}
        and sd4["mmcblk0"]["transport"] == "emmc" and sd4["mmcblk0"]["port"] == "mmc0"
        and sd4["mmcblk0"]["smart"]["state"] == "not_applicable" and all(v is None for v in smart_values(sd4, "mmcblk0").values())
        and disk_list(d4) == ["mmcblk0", "nvme0n1", "sda", "sdb", "sdc", "sdd", "sde"]
        and [p["name"] for p in sd4["mmcblk0"]["partitions"]] == ["mmcblk0p1", "mmcblk0p2"]
        and "/dev/mmcblk0" not in smartctl_devs(smartctl_calls),
    # CORE e2e #38
    # R80: atoi() in busybox sort put the writers past 2 GiB last.
    "top I/O: ranked as numbers, 3 GB before 2.5 GB before 1 kB, init with nothing written left out":
        [(x["name"], x["write_bytes"]) for x in d["top_io_processes"]]
        == [("bigwriter", 3000000000), ("second", 2500000000), ("small", 1000)],
    # R189: the mount point was its first word, and a quote in it would have
    # broken the JSON had the rest come along.
    "filesystems: a mount point with a space, a # and quotes arrives whole, escaped":
        [f["mount"] for f in d["filesystems"]] == ["/", "/srv", '/mnt/usb #1 "disk"']
        and d["filesystems"][2]["device"] == "/dev/sdb1" and d["filesystems"][2]["fstype"] == "ext4",
    "filesystems: which of them is read-only, null when nobody could look":
        [f["ro"] for f in d["filesystems"]] == [False, True, True] and {f["ro"] for f in d4["filesystems"]} == {None},
    "agent_tools: flags typed; smart_probe_running_s null when idle":
        d["agent_tools"] == {"smartctl": True, "smart_drivedb": False, "hostapd_cli": True, "iw": True, "pkg_manager": None,
                             "smart_probe_age_s": d["agent_tools"]["smart_probe_age_s"], "smart_probe_running_s": None,
                             "librespeed_cli": False, "ethtool": False, "tc": True}
        and isinstance(d["agent_tools"]["smart_probe_age_s"], int)
        and d1["agent_tools"]["smart_probe_age_s"] is None
        and [d3["agent_tools"][k] for k in ("smartctl", "hostapd_cli", "iw")] == [False, False, False],
    # CORE e2e #39
    "payload budget: storage_disks <= 5000 B for 5 disks, wifi_radios <= 4500 B for 5 radios":
        len(json.dumps(d["storage_disks"], separators=(",", ":"))) <= 5000 and len(disk_list(d)) == 5
        and len(json.dumps(d["wifi_radios"], separators=(",", ":"))) <= 4500,
    # CORE e2e #44
    "smart: a smartctl that ignores TERM is killed with KILL - sde is error with rc 124, no smartctl process is left, smart.lock is gone":
        sd4["sde"]["smart"]["state"] == "pending"
        and cache_line("r4_smart.cache", "sde")[4:7] == ["", "124", "error"]
        and text("r4_procs.txt") == "0" and text("r4_lock.txt") == "no",
    # CORE e2e #45
    "smart: a lock held by a live PID blocks every probe - r5 adds no line to smartctl_calls.log, sda is stuck with its previous values, agent_tools.smart_probe_running_s >= 1000, smart.lock still exists after the run":
        sd5["sda"]["smart"]["state"] == "stuck" and sd5["sda"]["smart"]["temperature_c"] == 67
        and sd5["sda"]["smart"]["checked_at"] == sd["sda"]["smart"]["checked_at"]
        and (d5["agent_tools"]["smart_probe_running_s"] or 0) >= 1000
        and text("r5_lock.txt") == "yes"
        and smartctl_devs(smartctl_core).count("/dev/sda") == 1,
    # The dry-run seam and the harness itself (CORE 2.7.1, 6.1; release contract X18-X20)
    "seam: disk_devices is read from the fake root - the Omnia's disks, none of the CI runner's": disk_names(d) == {"sda", "sdb", "sdc", "sdd", "nvme0n1", "mtdblock0"} and disk_names(d4) == disk_names(d) | {"mmcblk0", "sde"},
    "seam: the disks that moved between r1 and r2 have a write rate, the idle ones a measured 0": [write_kbps(d, "sdc"), write_kbps(d1, "sda")] == [0, None] and "sda" in disk_names(d1) and 0 < (write_kbps(d, "sda") or 0) < 300 and 0 < (write_kbps(d, "sdb") or 0) < 10,
    "seam: every test variable is read on one line, and that line asks for --dry-run": seam_lines == [
        '[ "$DRY_RUN" = "1" ] && [ -n "$STATUS_TEST_RESPONSE" ] && BK_TEST_RESPONSE="$STATUS_TEST_RESPONSE"',
        'BK_ROOT=""',
        '[ "$DRY_RUN" = "1" ] && [ -n "$STATUS_TEST_ROOT" ] && BK_ROOT="$STATUS_TEST_ROOT"',
        '[ "$DRY_RUN" = "1" ] && [ -n "$STATUS_TEST_TTY" ] && BK_TEST_TTY="$STATUS_TEST_TTY"',
        '[ "$DRY_RUN" = "1" ] && [ -n "$STATUS_TEST_UPDATE" ] && BK_TEST_UPDATE="$STATUS_TEST_UPDATE"'],
    "wifi: every iwinfo call carries exactly one command": len(iwinfo_calls) > 0 and all(len(c.split()) <= 2 for c in iwinfo_calls),
    "wifi: iwinfo was never asked to scan": log_lines("iwinfo_scan.log") == [],
    "harness: the stubs refuse and answer like the real tools (openwrt-stubs/selftest.sh, 93 checks)": len(selftest) == 93 and all(l.startswith("ok ") for l in selftest),
    "harness: all six payload runs produced a payload of this version": all(x.get("version") == d["version"] for x in (d1, d2b, d3, d4, d5)),
    "wan: PPPoE over a VLAN (the owner's line) - the l3 device is the ppp netdev": (wpppoe["wan_proto"], wpppoe["wan_l3_device"], wpppoe["wan_up"]) == ("pppoe", "pppoe-wan", True),
    # --- W-A2 the WAN device walk (WAN 3.1.1; WAN e2e #5) ---
    "wan: a port that answers for itself is the port, and the rate is its own (eth2 at 2500)": (wk1["wan_link_dev"], wk1["wan_link_mbit"]) == ("eth2", 2500),
    "wan: the plain DHCP port of the default answers the same way (eth0 at 1000)": (d["wan_link_dev"], d["wan_link_mbit"]) == ("eth0", 1000),
    "wan: PPPoE over a VLAN - the rate is the 2500 the kernel really answers on eth2.848, the PORT is eth2 below it": (wpppoe["wan_link_dev"], wpppoe["wan_link_mbit"]) == ("eth2", 2500),
    "wan: the counters belong to the port - 120 dropped on eth2, never the 174 the VLAN above it drops on its own": wan_keys(wpppoe, "wan_rx_dropped", "wan_rx_errors", "wan_tx_errors", "wan_tx_dropped") == [120, 3, 1, 2],
    "wan: the link flap counter belongs to the port too - 4 on eth2, while the ppp netdev carrying the traffic says 0": (
        wpppoe["wan_carrier_down_count"] == 4),
    "wan: a DSA port reports its own flaps (7), the conduit below it is never asked": wk5["wan_carrier_down_count"] == 7,
    "wan: a bridge over ONE port is descended (br-wan -> eth2)": (wk2["wan_link_dev"], wk2["wan_link_mbit"]) == ("eth2", 2500),
    "wan: a bridge over TWO ports has no single port - the rate is the bridge's 2500 and every port counter is null": (
        (wk3["wan_link_mbit"], wk3["wan_link_dev"]) == (2500, None)
        and wan_keys(wk3, "wan_rx_errors", "wan_tx_errors", "wan_rx_dropped", "wan_tx_dropped", "wan_carrier_down_count") == [None] * 5),
    "wan: a lone ppp netdev answers nothing at all - no rate, no port, and no zero in their place": (
        wan_keys(wk4, "wan_link_mbit", "wan_link_dev", "wan_rx_errors", "wan_rx_dropped", "wan_carrier_down_count") == [None] * 5),
    "wan: a DSA port whose carrier is down IS the port, and its -1 is an answer - not the 1000 of the conduit below it": (
        (wk5["wan_link_dev"], wk5["wan_link_mbit"]) == ("wan", None)
        and (wk5["wan_rx_errors"], wk5["wan_rx_dropped"]) == (9, 11)),
    "wan: without a netifd interface there is no port and no counter, only nulls": (
        wan_keys(d3, "wan_link_dev", "wan_link_mbit", "wan_rx_errors", "wan_rx_dropped", "wan_carrier_down_count") == [None] * 5),
    # --- W-A3 per-core CPU (WAN 3.1.2; WAN e2e #6) ---
    "wan: the first run has no earlier sample, so the whole per-core block is null": (
        wan_keys(d1, "cpu", "cpu_cores", "cpu_core_max_pct", "cpu_core_max_index", "cpu_core_max_softirq_pct") == [None] * 5),
    "wan: the BUSIEST core is reported, not the average - core 0 at 98.2 % while the aggregate of the same snapshot says 52.4": (
        wan_keys(d, "cpu_core_max_pct", "cpu_core_max_index", "cpu", "cpu_cores") == [98.2, 0, 52.4, 2]),
    "wan: the packet-path share of that core is 95.5 %, irq and softirq of the same interval": d["cpu_core_max_softirq_pct"] == 95.5,
    "wan: counters that did not move are not a measurement - the run right after reports null again": (
        wan_keys(d2b, "cpu", "cpu_cores", "cpu_core_max_pct", "cpu_core_max_index", "cpu_core_max_softirq_pct") == [None] * 5),
    "wan: a sample older than the one before it (another root) is null, never a negative delta": wan_keys(d4, "cpu", "cpu_core_max_pct", "cpu_cores") == [None] * 3,
    # --- W-A3 WAN byte rates (WAN 3.1.3; WAN e2e #8) ---
    "wan: the rate is null on the first run and a number on the second - 11.2 / 1.6 Mbit/s over 11.00 s of UPTIME, not of the clock": (
        (d1["wan_rx_mbps"], d1["wan_tx_mbps"]) == (None, None) and (d["wan_rx_mbps"], d["wan_tx_mbps"]) == (11.2, 1.6)),
    "wan: the rate is measured on the l3 device - 100.0 / 10.0 on pppoe-wan, not on the port eth2 with its 0.7 GB more": (
        (wpppoe["wan_rx_mbps"], wpppoe["wan_tx_mbps"]) == (100.0, 10.0)),
    "wan: a state that names another device gives no rate, however complete it is": (wk1["wan_rx_mbps"], wk1["wan_tx_mbps"]) == (None, None),
    # --- W-A3 conntrack event counters (WAN 3.1.4; WAN e2e #7) ---
    "wan: the real conntrack capture has no drops - three measured zeros, which is not the same as null": (
        wan_keys(d1, "conntrack_insert_failed", "conntrack_drop", "conntrack_early_drop") == [0, 0, 0]),
    "wan: columns 10-12 are summed over both CPUs and read as HEX - 3 / 1 / 18, where a decimal 0x12 would say 12": (
        wan_keys(d, "conntrack_insert_failed", "conntrack_drop", "conntrack_early_drop") == [3, 1, 18]),
    "wan: a conntrack file whose header does not name the three columns is not read at all, however much hex it holds": (
        wan_keys(wk4, "conntrack_insert_failed", "conntrack_drop", "conntrack_early_drop") == [None] * 3),
    "wan: a kernel without the conntrack file reports null, not zero": (
        wan_keys(d3, "conntrack_insert_failed", "conntrack_drop", "conntrack_early_drop") == [None] * 3),
    # 0.1.12 opened the file before its 2>/dev/null applied: "can't open" on
    # stderr every run, which the real-image gate fails on GitHub's runner.
    "wan: ... and says nothing about the missing file on stderr": (
        text("e3.txt") is not None and "nf_conntrack" not in text("e3.txt")),
    "wan: 0.1.7 sends no top-level softnet key (they live in the probe diagnostics)": not [k for k in d if k.startswith("softnet")],
    # --- W-A1 the speedtest pick-up (WAN 3.1.7, 3.1.6; WAN e2e #1-#4a, #13) ---
    "speed: 1850.23 Mbit/s arrives as 1850.23 - the result is Mbit/s, there is no bytes-per-second heuristic":
        d1["speedtests"][0]["download_mbps"] == 1850.23 and d1["speedtests"][0]["upload_mbps"] == 902.4,
    "speed: the client block never leaves the router - no client, no address, no share, no backend url in any payload":
        # The KEY "client": a radio in client mode says "mode":"client".
        not re.search(r'"client"\s*:|198\.51\.100|"share"\s*:|speed\.example', payload_text),
    "speed: a result carries its server name, its bytes and who started it; a missing upload is null, not 0":
        [(i["server"], i["bytes_received"], i["bytes_sent"], i["started_by"], i["iface"], i["link_mbit"], i["diagnostics"])
         for i in d1["speedtests"]] ==
        [("Prague, Czech Republic (CESNET)", 2531000000, 1692000000, "turris", None, 1000, {"v": 1, "cpu_measured": False}),
         ("Praha (CESNET)", 1200000000, 900000000, "turris", None, 1000, {"v": 1, "cpu_measured": False}),
         ("Brno", 500000000, None, "turris", None, 1000, {"v": 1, "cpu_measured": False})]
        and d1["speedtests"][2]["upload_mbps"] is None,
    "speed: the tool is named only where the file proves it - the tls block is the Rust port, the Go file stays null":
        [i["tool"] for i in d1["speedtests"]] == [None, "rust", None],
    "speed: a file without a speed is not a result - four files, three items":
        len(d1["speedtests"]) == 3,
    "speed: the results directory is the uci option; the hard-coded default is used only when uci cannot answer":
        stamps(d1) == ["2026-09-20T05:23:41+02:00", "2026-09-20T05:41:02+02:00", "2026-09-20T06:02:00+02:00"]
        and stamps(wspeedfb) == ["2019-01-01T00:00:00+01:00"],
    "speed: a dry run commits nothing - the next run offers the same three results again":
        stamps(d) == stamps(d1),
    "speed: sixty results, fifty leave, oldest first":
        len(wspeed60["speedtests"]) == 50
        and stamps(wspeed60)[0] == "2026-09-19T01:00:00+02:00"
        and stamps(wspeed60)[-1] == "2026-09-19T01:49:00+02:00",
    "speed: W01 repair - the old /tmp state file is deleted, not migrated, so the older results go out once more":
        stamps(wspeedold) == stamps(d1) and text("wspeedold_state.txt") == "no",
    "speed: a report that never arrived commits nothing - pending.state stays and every item is offered again":
        text("wack1_pending.txt") == "yes" and stamps(wack[0]) == stamps(d1) and stamps(wack[1]) == stamps(d1),
    "speed: a bare 200 is not a receipt - an answer without speedtests_acked sends everything again":
        stamps(wack[1]) == stamps(d1),
    "speed: an ack naming the second of three leaves only the third":
        stamps(wack[2]) == stamps(d1) and stamps(wack[3]) == ["2026-09-20T06:02:00+02:00"],
    "speed: an ack for a timestamp this report never sent is no answer to it":
        stamps(wack[4]) == ["2026-09-20T06:02:00+02:00"]
        and stamps(wack[5]) == [] and text("wack5_sent.txt") == "yes",
    "speed: speedtest_active is an interval flag - true while results are new or a client runs, false on the run after":
        d1["speedtest_active"] is True and wack[5]["speedtest_active"] is False
        and wactive["speedtest_active"] is True and wactive["speedtests"] == [],
    "speed: one result stays under 400 B on the wire":
        max(len(json.dumps(i, separators=(",", ":"))) for i in d1["speedtests"]) <= 400,
    "uplink: a result nobody saw start (there before the first run) says null, never a guess (wupl1, r2)":
        [uplink(i) for i in wupl[1]["speedtests"]] == [(None, None, None)]
        and all(uplink(i) == (None, None, None) for i in d1["speedtests"]),
    "uplink: the night test that the modem port counted is backup, eth3, on the counters' evidence (wupl3)":
        uplink(by_stamp(wupl[3], "2026-09-25T03:10:00+02:00")) == ("backup", "counters", "eth3"),
    "uplink: offered again it keeps the verdict of the run that saw it start (wupl4, wupl6)":
        uplink(by_stamp(wupl[4], "2026-09-25T03:10:00+02:00")) == ("backup", "counters", "eth3")
        and uplink(by_stamp(wupl[6], "2026-09-25T03:10:00+02:00")) == ("backup", "counters", "eth3"),
    "uplink: the test the WAN counted with the modem idle is wan, eth0 (wupl6)":
        uplink(by_stamp(wupl[6], "2026-09-25T03:20:00+02:00")) == ("wan", "counters", "eth0"),
    "uplink: counters that went backwards prove nothing - null (wupl7)":
        uplink(by_stamp(wupl[7], "2026-09-25T03:30:00+02:00")) == (None, None, None),
    "uplink: proto is the scheme of server.url only, null without one, and the url never leaves (wupl7)":
        [i["proto"] for i in wupl[7]["speedtests"]] == ["https", "http", "https", None]
        and "speed.example" not in json.dumps(wupl[7]["speedtests"]),
    # --- W-A4 the path the packets take (WAN 3.1.5 with X5; WAN e2e #9, #21) ---
    # The ubus device dump is no longer part of this: the switch is read every
    # run (see the "lan:" checks), and the hourly block reuses that one walk.
    "wan: the path state is read once an hour - six payload runs, one read of each uci option":
        [uci_asked[k] for k in ("-q get firewall.@defaults[0].flow_offloading",
                                "-q get network.@globals[0].packet_steering",
                                "-q show sqm")] == [1, 1, 1]
        and path_of(d1, "checked_at") == path_of(d5, "checked_at"),
    "wan: packet steering is the runtime mask of every RX queue, never the uci label - rx-0 = 2 with two empty queues is on":
        (path_of(wpath[0], "packet_steering"), path_of(wpath[0], "packet_steering_active"), path_of(wpath[0], "wan_rps_mask"))
        == ("unset", True, "2")
        and (path_of(d1, "packet_steering"), path_of(d1, "packet_steering_active"), path_of(d1, "wan_rps_mask"))
        == ("unset", False, "0")
        and (path_of(wpath[2], "packet_steering"), path_of(wpath[2], "packet_steering_active")) == ("0", True),
    "wan: a port whose RX queues the kernel does not expose answers unknown, not off":
        path_of(wk5, "packet_steering_active") is None and path_of(wk5, "wan_rps_mask") is None
        and wk5["wan_link_dev"] == "wan",
    "wan: with no physical port there is nothing to read the path state from":
        [path_of(wk3, k) for k in ("packet_steering_active", "wan_rps_mask", "wan_threaded_napi", "wan_rx_ring_drops")]
        == [None] * 4 and wk3["wan_link_dev"] is None,
    "wan: threaded NAPI is read from the port itself":
        path_of(wpath[0], "wan_threaded_napi") is False,
    "wan: ring drops are rx_discard + rx_overrun (5 + 2); a driver without those names answers null, never 0":
        path_of(wpath[0], "wan_rx_ring_drops") == 7
        and path_of(wpath[1], "wan_rx_ring_drops") is None
        and path_of(wpath[3], "wan_rx_ring_drops") is None and wpath[3]["agent_tools"]["ethtool"] is False
        and path_of(d1, "wan_rx_ring_drops") is None and d1["agent_tools"]["ethtool"] is False,
    # --- the port's MIB split and the SFP module (0.1.13) ---
    "wan: the port's own counters, each on its own - overrun 2, discard 5, CRC 3, MAC receive 1, refill 4, oversize a measured 0 - and the ring still their sum (wpath1)":
        [path_of(wpath[0], k) for k in SPLIT_KEYS] == [2, 5, 3, 1, 4, 0]
        and path_of(wpath[0], "wan_rx_ring_drops") == 7,
    "wan: no ethtool, or a driver without the names, answers null for every one of the six, never 0 (wpath2, wpath4, d1)":
        all(path_of(p, k) is None for p in (wpath[1], wpath[3], d1) for k in SPLIT_KEYS)
        and all(isinstance(p.get("wan_path"), dict) and set(SPLIT_KEYS) <= set(p["wan_path"]) for p in (wpath[1], wpath[3], d1)),
    "wan: a driver with only the ring names - those two are numbers, the other four null, the ring the same 7 (wpath9)":
        [path_of(wpath[8], k) for k in SPLIT_KEYS] == [2, 5, None, None, None, None]
        and path_of(wpath[8], "wan_rx_ring_drops") == 7,
    "wan: wherever both are measured, rx_discard + rx_overrun is exactly the ring":
        all(path_of(p, "rx_discard") + path_of(p, "rx_overrun") == path_of(p, "wan_rx_ring_drops")
            for p in wpath if isinstance(path_of(p, "rx_discard"), int) and isinstance(path_of(p, "rx_overrun"), int)),
    "wan: skb_alloc_errors is not sent - with hardware buffer management it never moves":
        all(isinstance(p.get("wan_path"), dict) and "skb_alloc_errors" not in p["wan_path"] for p in wpath[:3] + wpath[8:]),
    "wan: the split costs no second ethtool call - one `-S eth2` per hourly read with ethtool present (wpath1-3, wpath9-12)":
        log_lines("ethtool_calls.log") == ["-S eth2"] * 7,
    "sfp: the module's own sensor against its own limits, no RX power on a copper module, the PHY inside it seen (wpath1, d1)":
        all([path_of(p, k) for k in SFP_KEYS] == [49000, 70000, 75000, None, None, None, True] for p in (wpath[0], d1)),
    "sfp: the PHY's die temperature (49.5 C) is not the module's and is never sent":
        not any(v == 49500 for p in wpath + [d1, d] for v in (p.get("wan_path") or {}).values()),
    "sfp: an optical-like module - RX power 350 uW against its own 50 / 20, and no PHY hwmon is false, not 'optical' (wpath10)":
        [path_of(wpath[9], k) for k in SFP_KEYS] == [49000, 70000, 75000, 350, 50, 20, False],
    "sfp: no module hwmon at all - every module value null, and a PHY not seen is false (wpath11)":
        [path_of(wpath[10], k) for k in SFP_KEYS] == [None] * 6 + [False],
    "sfp: two cages - nothing says which module is the WAN's, so every module value and the PHY flag are null (wpath12)":
        [path_of(wpath[11], k) for k in SFP_KEYS] == [None] * 7,
    "sfp: a zero-padded reading is null on its own - 049000, -075000 and 0350 are no JSON numbers; 70000, 50 and a plain 0 are still sent (wpath13)":
        [path_of(wpath[12], k) for k in SFP_KEYS] == [None, 70000, None, None, 50, 0, True],
    "sfp: the module is read without ethtool too - it is sysfs, not the MIB (wpath4)":
        [path_of(wpath[3], k) for k in SFP_KEYS] == [49000, 70000, 75000, None, None, None, True],
    "sfp: nothing that names a module leaves the router - no serial, vendor, part or EEPROM key in the path object":
        not any(re.search(r"serial|vendor|part|eeprom|_sn$|^sn_", k)
                for p in wpath + [d1, d] for k in (p.get("wan_path") or {})),
    "wan: flow offloading is configuration and the flowtable is the kernel - both are read, neither is assumed":
        [path_of(wpath[0], k) for k in ("flow_offloading", "flow_offloading_hw", "flowtable_active")] == [True, False, True]
        and [path_of(wpath[2], k) for k in ("flow_offloading", "flowtable_active")] == [False, False]
        and path_of(wpath[3], "flowtable_active") is None,
    "wan: SQM is the enabled queue on the WAN CHAIN - a queue on eth2 counts for a WAN on pppoe-wan, the stale LAN one never":
        path_of(wpath[0], "sqm") == [{"iface": "eth2", "download_kbps": 50000, "upload_kbps": None,
                                      "egress_dropped": 12, "ingress_dropped": 34}]
        and path_of(wpppoe, "sqm") == path_of(wpath[0], "sqm")
        and path_of(d1, "sqm") == [],
    "wan: a shaping rate of 0 means that direction is not shaped, not 0 kbit/s":
        path_of(wpath[0], "sqm")[0]["upload_kbps"] is None and wpath[0]["sqm_upload_kbps"] is None,
    "wan: egress and ingress drops come from two different qdiscs; without tc both are null":
        path_of(wpath[3], "sqm") == [{"iface": "eth2", "download_kbps": 50000, "upload_kbps": None,
                                      "egress_dropped": None, "ingress_dropped": None}]
        and wpath[3]["agent_tools"]["tc"] is False and d1["agent_tools"]["tc"] is True,
    "wan: a router with no SQM configuration says nothing - null, not 'switched off'":
        path_of(wpath[4], "sqm") is None and wpath[4]["sqm_enabled"] is None
        and all(wpath[4][k] is None for k in ("sqm_download_kbps", "sqm_upload_kbps", "sqm_dropped"))
        and d1["sqm_enabled"] is False,
    # INDEX section 4, NEW: the owner's file holds one stale, DISABLED section.
    # wpath1 proves the chain match (the section names eth1, the WAN is eth2),
    # so the `enabled` flag needs a queue that names the WAN port itself and is
    # switched off - configured once is not shaping now.
    "wan: a disabled sqm section is not a shaper, even when it names the WAN port itself":
        path_of(wpath[7], "sqm") == [] and wpath[7]["sqm_enabled"] is False
        and all(wpath[7][k] is None for k in ("sqm_download_kbps", "sqm_upload_kbps", "sqm_dropped"))
        and wpath[7]["wan_link_dev"] == "eth2",
    "wan: the legacy sqm keys follow the WAN queue, not the first section of the file":
        (wpath[0]["sqm_enabled"], wpath[0]["sqm_download_kbps"], wpath[0]["sqm_dropped"]) == (True, 50000, 12)
        and d1["sqm_download_kbps"] is None,
    "wan: the LAN cap is a capability and the LAN max is the current state - lan1 at 100 does not lower the cap":
        [path_of(d1, k) for k in ("lan_port_max_mbit", "lan_port_cap_mbit")] == [1000, 1000]
        and path_of(d1, "lan_conduits") == [{"dev": "eth1", "mbit": 1000}],
    "wan: capability is not the current state - with lan0's cable out the fastest LINKED port is 100, the cap stays 1000":
        [path_of(wpath[6], k) for k in ("lan_port_max_mbit", "lan_port_cap_mbit")] == [100, 1000]
        and path_of(wpath[6], "lan_conduits") == [{"dev": "eth1", "mbit": 1000}],
    "wan: only bridge members count for the LAN cap - eth3, the USB modem at 150H, is no LAN port":
        path_of(d1, "lan_port_max_mbit") == 1000 and path_of(wpath[6], "lan_port_max_mbit") == 100
        and "150" not in json.dumps(path_of(d1, "lan_conduits")),
    "wan: without ubus the LAN side is unknown, not empty":
        [path_of(wpath[5], k) for k in ("lan_port_max_mbit", "lan_port_cap_mbit", "lan_conduits")] == [None] * 3,
    # --- the wired switch ports (lan_ports) ---
    "lan: the owner's switch, port by port - link, rate, duplex and what each port supports":
        [(q.get("name"), q.get("link"), q.get("speed_mbit"), q.get("duplex"), q.get("max_mbit")) for q in lan_ports(d1)] == [
            ("lan0", True, 1000, "full", 1000), ("lan1", True, 100, "full", 1000),
            ("lan2", False, None, None, 1000), ("lan3", False, None, None, 1000),
            ("lan4", True, 1000, "full", 1000)],
    "lan: a port without carrier prints no speed, so the rate and the duplex are null - never 0":
        [(q.get("speed_mbit"), q.get("duplex")) for q in lan_ports(d1) if not q.get("link")] == [(None, None)] * 2,
    "lan: lan1 at 100 is the partner's limit, not a fault - the port supports 1000 and the other end advertises 100":
        lan_port(d1, "lan1").get("partner_max_mbit") == 100
        and lan_port(d1, "lan1").get("max_mbit") == 1000
        and lan_port(d1, "lan0").get("partner_max_mbit") == 1000,
    "lan: an unplugged port has no link partner to advertise anything":
        [q.get("partner_max_mbit") for q in lan_ports(d1) if not q.get("link")] == [None, None],
    "lan: devices are counted per port, and one MAC learnt in two VLANs is one device":
        [(q.get("name"), q.get("clients")) for q in lan_ports(d1)] == [
            ("lan0", 3), ("lan1", 1), ("lan2", 0), ("lan3", 0), ("lan4", 2)]
        and (d1.get("lan_ports") or {}).get("clients_total") == 6,
    "lan: the rows that are not a client are dropped - permanent, vlan 4095 and the router's own addresses":
        lan_port(d1, "lan2").get("clients") == 0 and lan_port(d1, "lan3").get("clients") == 0,
    # The stub carries three of these WITHOUT `permanent` (lan0 a solicited-node
    # group, lan4 SSDP, lan3 broadcast), so the permanent rule cannot cover for
    # this one: lan0 stays 3, lan4 stays 2 and lan3 stays 0.
    "lan: a multicast or broadcast group is not a device, even when the row is not `permanent`":
        (lan_port(d1, "lan0").get("clients"), lan_port(d1, "lan4").get("clients"),
         lan_port(d1, "lan3").get("clients")) == (3, 2, 0),
    "lan: only the switch's own ports are ports - the radios and the conduit are bridge members, not lan ports":
        [q.get("name") for q in lan_ports(d1)] == ["lan0", "lan1", "lan2", "lan3", "lan4"]
        and (d1.get("lan_ports") or {}).get("clients_total") == 6,
    "lan: the conduit every wired client shares is carried with its own rate":
        (d1.get("lan_ports") or {}).get("conduits") == [{"dev": "eth1", "link": True, "speed_mbit": 1000, "duplex": "full"}]
        and (d1.get("lan_ports") or {}).get("bridge") == "br-lan",
    "lan: both gigabit cables out - two ports lose the link and their rate, the third still links at 100":
        [(q.get("name"), q.get("link"), q.get("speed_mbit")) for q in lan_ports(wpath[6]) if q.get("name") in ("lan0", "lan1", "lan4")]
        == [("lan0", False, None), ("lan1", True, 100), ("lan4", False, None)],
    "lan: a switch with nothing plugged in reads a measured 0 on every port, not null":
        [q.get("clients") for q in lan_ports(wport1)] == [0] * 5
        and (wport1.get("lan_ports") or {}).get("clients_total") == 0
        and [q.get("name") for q in lan_ports(wport1)] == ["lan0", "lan1", "lan2", "lan3", "lan4"],
    "lan: without `bridge` the router cannot say which port a device is on - the section is null, not an empty list":
        wport2.get("lan_ports") is None and wport2["version"] == d1["version"],
    "lan: without ubus there are no ports to report either":
        wport3.get("lan_ports") is None,
    "lan: not one MAC address leaves the router - the counts are built and thrown away inside awk":
        not re.search(r'"[0-9a-fA-F]{2}(:[0-9a-fA-F]{2}){5}"', json.dumps([p.get("lan_ports") for p in (d1, d, wpath[6], wport1)])),
    "lan: the whole port section stays under 800 B on the wire":
        len(json.dumps(d1.get("lan_ports"), separators=(",", ":"))) <= 800,
    "lan: the switch is read every run, not once an hour - r2b reports it although the WAN path came from the cache":
        d2b.get("lan_ports") == d1.get("lan_ports") and d2b["wan_path"] == d1["wan_path"],
    "lan: one ubus device dump per payload run and never two; the forwarding database once, the later runs inside its 300 s (C3)":
        (dev_dumps, fdb_reads) == (6, FDB_CORE_READS),
    "lan: the counts come from the cache inside 300 s and on the same switch, and are the same counts (C3)":
        [fdb_asked(t) for t in ("wfdb0", "wfdb1")] == [1, 0]
        and lan_counts(wfdb["wfdb1"]) == lan_counts(wfdb["wfdb0"]) and lan_counts(wfdb["wfdb0"])[1] == 6,
    "lan: a carrier that changed, a cache 301 s old, another key or a damaged line asks the bridge again (C3)":
        [fdb_asked(t) for t in ("wfdb2", "wfdb3", "wfdb4", "wfdb5")] == [1, 1, 1, 1]
        and wfdb["wfdb2"].get("lan_ports") == wpath[6].get("lan_ports")
        and all(lan_counts(wfdb[t]) == lan_counts(wfdb["wfdb0"]) for t in ("wfdb3", "wfdb4", "wfdb5")),
    "lan: a dump that fails leaves every count and the total null, not 0, and writes no cache (C3)":
        fdb_asked("wfdb6") == 1 and lan_counts(wfdb["wfdb6"])[1] is None
        and lan_counts(wfdb["wfdb6"])[0] and all(c is None for _, c in lan_counts(wfdb["wfdb6"])[0])
        and text("wfdb6_fdb.cache") == "none",
    # 0.1.12 sent 329 B here (d1) and was held to 600. The MIB split and the
    # module facts of 0.1.13 are 13 keys more, sent every minute from the
    # hourly cache: 626 B in d1 and 698-714 B in the wpath runs, where they
    # are numbers. The cap is held on every run, so a full router - counters
    # of ten digits, not one - still has room under it, and a fourteenth key
    # of that size does not.
    "wan: the whole path object stays under 850 B on the wire, in every run that has one":
        max(len(json.dumps(p["wan_path"], separators=(",", ":"))) for p in wpath + [d1]
            if isinstance(p.get("wan_path"), dict)) <= 850,
    # WAN e2e #14, the minute half (a probe item is wave 2). Measured on the
    # run where every value is a real one, not a null: nulls are the cheap case.
    # 845 B in 0.1.12 under a cap of 1100; wan_path's 297 B more in 0.1.13
    # (1142 B) move the cap by the same 300.
    "payload budget: the new top-level keys and wan_path stay under 1400 B for a full run":
        "MISSING" not in wan_keys(d, *WAN_NEW_KEYS)
        and len(json.dumps({k: d[k] for k in WAN_NEW_KEYS}, separators=(",", ":"))) <= 1400,
    # G20, WAN e2e #13a: the firewall signal
    "gap: the firewall is the fw4 table in the kernel, not any ruleset - mwan3 alone is not a firewall":
        d1["firewall_enabled"] is True and wfw1["firewall_enabled"] is False,
    "gap: an nft that answers with an empty kernel says the rules are NOT loaded, although init.d calls the service enabled":
        wfw2["firewall_enabled"] is False,
    "gap: no nft and no iptables is unknown, not off - and still not what init.d claims":
        wfw3["firewall_enabled"] is None,
    "rates: a clock NTP stepped back a day between two runs still gives the WAN, IP and disk rates over the 60 s the router ran (R244)":
        all(isinstance(wclk2[k], (int, float)) for k in ("net", "net_ipv4_kbps")) and write_kbps(wclk2, "sda") is not None,
    "tailscale: running with two peers - the space after the colon and the TailscaleIPs of the top and of Self (R41)":
        (wts1["tailscale_up"], wts1["tailscale_peers"]) == (True, 2) and (d["tailscale_up"], d["tailscale_peers"]) == (None, None),
    "dns: a Turris running Unbound is Unbound, though /etc/config/resolver is there (R75)":
        wdnsu["dns_engine"] == "Unbound",
    "dns: dnsmasq's counters come from ubus - hits answered locally or stale, misses forwarded (R130)":
        wdnsm["dns_engine"] == "Dnsmasq"
        and (wdnsm["dns_queries"], wdnsm["dns_cache_hits"], wdnsm["dns_cache_misses"]) == (428, 305, 120),
    "dns: with another resolver dnsmasq's counters are not sent - it only hands out DHCP there (R130)":
        (wdnsu["dns_queries"], wdnsu["dns_cache_hits"], wdnsu["dns_cache_misses"]) == (None, None, None),
    "dns: whom a resolver asks is read from the file it was started with, by every form the init scripts and people write (17-1)":
        [line.strip() for line in (text("wresf.txt") or "").splitlines()] == [
            "hand-kresd5-domain.config none",
            "hand-kresd5-oneline.config tls 203.0.113.99,2001:db8::9",
            "hand-kresd6-lua-domain.config none",
            "hand-kresd6-lua-mixed.config rc=1",
            "hand-kresd6-lua.config tls 203.0.113.99,2001:db8::9",
            f"kresd5-comment.config plain {RES_PROVIDER}",
            "kresd5-own.config tls 203.0.113.99",
            f"kresd5-provider.config plain {RES_PROVIDER}",
            "kresd5-recursion.config none",
            f"kresd5-tls.config tls {RES_TLS}",
            f"kresd6-lua-provider.config plain {RES_PROVIDER}",
            f"kresd6-lua-tls.config tls {RES_TLS}",
            "kresd6-provider.json plain 2001:db8::53",
            "kresd6-recursion.json none",
            "kresd6-tls.json tls 2001:db8:1::53",
            "hand-kresd6-comment.yaml none",
            "hand-kresd6-domain.yaml none",
            "hand-kresd6-tls.yaml tls 203.0.113.99,2001:db8::9",
            "hand-unbound-comment.conf none",
            "hand-unbound-domain.conf none",
            "hand-unbound-two.conf tls 203.0.113.7",
            "unbound-openwrt-recursion.conf none",
            "unbound-openwrt-tls.conf tls 203.0.113.53,2001:db8:1::53",
            f"unbound-turris-tls.conf tls {RES_TLS}",
            "none rc=1",
        ],
    "dns: port 853 the router listens on and a phone connected to it are no proof of an encrypted way out (17-1)":
        res(1) == (RES_KNOT, f"{RES_PLAIN} - v konfiguraci není TLS upstream", RES_PROVIDER),
    "dns: a TLS server chosen on a Turris is DoT, and Servery names that one, not the provider's (17-1)":
        res(2) == (RES_KNOT, "DoT dle konfigurace", RES_TLS),
    "dns: a resolver whose file cannot be read says nothing, neither DoT nor plain (17-1)":
        res(3) == (RES_KNOT, None, None),
    "dns: a connection from the router to a foreign port 853 is proof, unless the file says plain (17-1)":
        res(4) == (RES_KNOT, "DoT - ověřeno (aktivní spojení na port 853)", None) and res(5) == res(1),
    "dns: Knot Resolver 6 forwards by its YAML file when the JSON one does not (17-1)":
        res(6) == (RES_KNOT, "DoT dle konfigurace", "203.0.113.99,2001:db8::9"),
    "dns: dnsmasq handed over to https-dns-proxy is DoH, and the provider's servers are not asked (17-1)":
        res(7) == ("Dnsmasq", "DoH dle konfigurace (https-dns-proxy)", None),
    "dns: a proxy that runs without dnsmasq knowing encrypts nothing, and neither does one with a public server beside it (17-1)":
        res(8) == ("Dnsmasq", RES_PLAIN, RES_PROVIDER) and res(9) == ("Dnsmasq", RES_PLAIN, "203.0.113.5"),
    "dns: Servery are the ones dnsmasq is told and the provider's from resolv.conf.d, each once (17-1)":
        res(10) == ("Dnsmasq", RES_PLAIN, f"203.0.113.5,{RES_PROVIDER}"),
    "dns: AdGuard Home is judged by its servers, never by the https:// of its filter lists (17-1)":
        res(11) == ("AdGuard Home", f"{RES_PLAIN} - v konfiguraci je nešifrovaný upstream", None)
        and res(12) == ("AdGuard Home", "DoH dle konfigurace (upstream https://)", None)
        and res(13) == ("AdGuard Home", "Nelze určit (z konfigurace AdGuard Home to neplyne)", None),
    "dns: the address of an AdGuard Home server, which can hold the id of an account, stays on the router":
        "SECRETID" not in json.dumps([wres[12], wres[13]]) and "dns.example.net" not in json.dumps([wres[12], wres[13]]),
    "dns: Unbound's zone in a file it includes counts (17-1)":
        res(14) == ("Unbound", "DoT dle konfigurace", "203.0.113.7"),
    "top: busybox prints VSZ, the memory is the VmRSS of /proc/PID/status - and unknown for a process gone since (R258)":
        rss_rows(wrss1["top_ram_processes"]) == [{"name": "AdGuardHome", "ram_mb": "rss", "cpu": 50.0}]
        and rss_rows(wrss1["top_cpu_processes"]) == [{"name": "AdGuardHome", "cpu": 50.0, "ram_mb": "rss"}, {"name": "gone", "cpu": 40.0, "ram_mb": None}],
    "sqm: the drop counter is read on every run, the queue's configuration comes from the hourly cache (R42)":
        (wpath1b["sqm_enabled"], wpath1b["sqm_download_kbps"], wpath1b["sqm_dropped"]) == (True, 50000, 99)
        and wpath1b["wan_path"] == wpath[0]["wan_path"],
    "sqm: a counter that cannot be read now is unknown, not the cached value (R42)":
        (wpath1c["sqm_enabled"], wpath1c["sqm_dropped"]) == (True, None),
    "speed: a result the server never confirms holds speedtest_active for one run, not for good (R198)":
        [p["speedtest_active"] for p in wstk] == [True, False, True]
        and [x["timestamp"] for x in wstk[2]["speedtests"]] == ["2026-09-21T00:05:00+02:00"],
    "mwan3: the gateway is the single member of the catch-all rule's policy - the https rule is not it (R73)":
        d["mwan3_active_gw"] == "wan" and wmw["failover"]["mwan3_active_gw"] == "wwan",
    "mwan3: a policy balancing over two members, or unreachable, has no single gateway (R73)":
        wmw["balance"]["mwan3_active_gw"] is None and wmw["down"]["mwan3_active_gw"] is None,
    "mwan3: every interface keeps the state mwan3 names (R73)":
        [(p["interface"], p["status"]) for p in wmw["failover"]["mwan3_policies"]]
        == [("wan", "online"), ("wwan", "online"), ("lte", "connecting"), ("wifi", "disabled")]
        and [(p["interface"], p["status"]) for p in wmw["down"]["mwan3_policies"]] == [("wan", "offline"), ("wwan", "offline")],
    "discovery: Docker, WireGuard, Sentinel and OpenVPN are found by the signals they really give (R106)":
        [(n, wsvc.get(n, {}).get("confidence"), wsvc.get(n, {}).get("evidence")) for n in
         ("Docker Engine", "WireGuard VPN", "Turris Sentinel / Pakon", "OpenVPN")]
        == [("Docker Engine", 74, ["process", "config", "active_verify"]),
            ("WireGuard VPN", 99, ["process", "port", "config", "active_verify"]),
            ("Turris Sentinel / Pakon", 74, ["process", "config", "active_verify"]),
            ("OpenVPN", 99, ["process", "port", "config", "active_verify"])],
    "discovery: a WireGuard client claims no port - its listen port is random - and still counts its interface, handler and handshake (R106)":
        (wsvc2.get("WireGuard VPN", {}).get("port"), wsvc2.get("WireGuard VPN", {}).get("confidence"),
         wsvc2.get("WireGuard VPN", {}).get("evidence")) == (0, 74, ["process", "config", "active_verify"]),
    "discovery: no process is claimed for WireGuard and no port for Docker, so an imported check asks what really exists (R106)":
        (wsvc.get("WireGuard VPN", {}).get("process"), wsvc.get("WireGuard VPN", {}).get("port")) == ("", 51820)
        and (wsvc.get("Docker Engine", {}).get("process"), wsvc.get("Docker Engine", {}).get("port")) == ("dockerd", 0),
    "lte: uqmi is asked on the qmi interface's device and its answer is read - signal, snr and operator (R107)":
        (wqmi["lte_rsrp"], wqmi["lte_rsrq"], wqmi["lte_sinr"], wqmi["lte_carrier"]) == (-88, -9, 8.2, "Example Mobile")
        and len(uqmi_calls) == 2 and all("-d /dev/cdc-wdm0" in c for c in uqmi_calls),
    "lte: mmcli's signal-to-noise ratio is its s/n line (R107)":
        (wmm["lte_rsrp"], wmm["lte_sinr"]) == (-88, 8),
    "update: a 401 is the key, not the version - four of them count no refusal and the new version stays (R187)":
        text("w401a_target.txt") == "new"
        and [t for t, _ in w401] == ["new"] * 4
        and [s.split(" ")[3:] for _, s in w401] == [["0"]] * 4
        and [int(s.split(" ")[2]) for _, s in w401] == sorted(int(s.split(" ")[2]) for _, s in w401),
    "update: a 401 is still a run without a report - at the 30-run limit the version goes back, as with no answer (R187)":
        text("w401c1_target.txt") == "new" and text("w401c2_target.txt") == "old",
    "register: a second --register replaces API_URL and AGENT_KEY, keeps every other line, and the file stays 0600 (R188)":
        text("wreg2_rc.txt") == "0"
        and (text("wreg2_cfg.txt") or "").splitlines() == [
            "LOG_LINES_ENABLED=0", "LTE_API=off", "ALLOWED_ACTIONS=restart_wan",
            'API_URL="http://new.example/agent_api.php"', 'AGENT_KEY="NEWKEY456"']
        and text("wreg2_mode.txt") == "-rw-------"
        and "agent_openwrt.cfg.new" not in (text("wreg2_dir.txt") or ""),
    "post: a real run with each client hands the report, the service checks and an action's result over as a 0600 file - the key is in no argv, and the file is gone afterwards (R338)":
        all(
            text(f"wpost-{c}_rc.txt") == "0"
            and post_runs.get(f"wpost-{c}") is not None
            and not any("POSTKEY789" in l for l in post_runs[f"wpost-{c}"])
            and sorted(post_kinds(c)) == ["action_result", "report", "service_check_results"]
            and all(text(f"wpost-{c}_mode_{i}.txt") == "-rw-------" for i in range(3))
            and "post.body" not in (text(f"wpost-{c}_priv.txt") or "")
            for c in ("curl", "uf", "wget")),
    "post: the report's body is the payload with the key, the client read it from the file (curl --data-binary @, --post-file) (R338)":
        all(post_report(c).get("agent_key") == "POSTKEY789" and post_report(c).get("version") == d["version"]
            for c in ("curl", "uf", "wget"))
        and any("--data-binary @" in l for l in post_runs.get("wpost-curl", []))
        and all(any("--post-file" in l for l in post_runs.get(f"wpost-{c}", [])) for c in ("uf", "wget")),
    "wan: the latency ping leaves through the WAN device, as the wan_internet echo does - never by the route, which may be the LTE backup (R44)":
        wpath[0]["wan_latency_ms"] == 2.3
        and [c for c in ping_runs.get("wpath1", []) if "-c 2" in c] == ["-I eth2 -c 2 -W 1 -w 3 203.0.113.1"],
    "lte: the echo through the backup, every 15 minutes, and three lost in a row are the verdict":
        [json.load(open(f"{out}/wecho{i}.json"))["lte_internet"] for i in range(1, 8)] == [True, True, True, True, False, False, True]
        and [len([c for c in ping_runs.get(f"wecho{i}", []) if "-I lo " in c]) for i in range(1, 8)] == [1, 0, 2, 2, 2, 0, 1],
    "lte: no backup, no echo": d3["lte_internet"] is None,
    "wan: no WAN device, no WAN latency (R44)":
        wpath[5]["wan_latency_ms"] is None,
    "wifi: a client-mode uplink's AP is no client of this router - the sum is the access points' stations only (R74)":
        wsta1["wifi_clients_count"] == d["wifi_clients_count"] == 14
        and [(r["mode"], r["clients"]) for r in wsta1["wifi_radios"] if r["radio"] == "wlan8"] == [("client", 1)],
    "post: a body that cannot be written goes the old way with a warning - the report still arrives (R338)":
        text("wpost-full_rc.txt") == "0"
        # The body spans lines in the shim's log: the payload is pretty-printed.
        and "curl " in "\n".join(post_runs.get("wpost-full", [])) and " -d {" in "\n".join(post_runs.get("wpost-full", []))
        and "POSTKEY789" in "\n".join(post_runs.get("wpost-full", []))
        and "Telo POSTu nejde zapsat" in (text("wpost-full_log.txt") or ""),
    "bounded: a run where every tool answers names nothing - collect_errors is [] (C1)":
        d1["collect_errors"] == [] and d["collect_errors"] == [],
    "bounded: a df that hangs is killed after 5 s and the run goes on - hdd null, the filesystem list still there, timeout:df_root (C1)":
        wbnd["wbnd1"]["collect_errors"] == ["timeout:df_root"] and wbnd["wbnd1"]["hdd"] is None
        and len(wbnd["wbnd1"]["filesystems"]) > 0 and bnd_cs("wbnd1") < 1500
        and text("wbnd1_skip.txt") == "df_root" and text("wbnd1_fifo.txt") == "none",
    "bounded: the next run skips that tag once, and the one after asks again (C1)":
        wbnd["wbnd2"]["collect_errors"] == ["skipped:df_root"] and wbnd["wbnd2"]["hdd"] is None and text("wbnd2_skip.txt") == ""
        and wbnd["wbnd3"]["collect_errors"] == [] and isinstance(wbnd["wbnd3"]["hdd"], int),
    "bounded: a process the kernel still holds keeps its tag skipped while it lives, then it is asked again and syslog says so (C1)":
        wbnd["wbnd4"]["collect_errors"] == ["stuck:df_fs"] and wbnd["wbnd4"]["filesystems"] is None
        and (text("wbnd4_skip.txt") or "").startswith("df_fs ")
        and wbnd["wbnd5"]["collect_errors"] == [] and len(wbnd["wbnd5"]["filesystems"]) > 0 and text("wbnd5_skip.txt") == ""
        and any("df_fs" in l and "uz skoncil" in l for l in bnd_log.get("wbnd5", [])),
    "bounded: a hang that leaves a process outside its tree on the FIFO is abandoned at once - stuck:df_root, the run still in time, no FIFO left (C1)":
        "stuck:df_root" in wbnd["wbnd6"]["collect_errors"] and bnd_cs("wbnd6") < 2000
        and text("wbnd6_skip.txt") == "df_root" and text("wbnd6_fifo.txt") == "none"
        and any("mimo jeho strom" in l for l in bnd_log.get("wbnd6", []))
        and wbnd["wbnd7"]["collect_errors"] == ["skipped:df_root"],
    "bounded: btrfs, nft, wg, top and logread that hang are each killed at their bound, and what they would have told is unknown, not empty (C1)":
        wbnd["wbnd8"]["collect_errors"] == ["timeout:btrfs", "timeout:nft", "timeout:wg", "timeout:top", "timeout:logread"]
        and wbnd["wbnd8"]["service_restarts"] is None and wbnd["wbnd10"]["service_restarts"] is not None
        and all(wbnd["wbnd8"][k] is None for k in ("btrfs_errors", "firewall_enabled", "fw_accepted", "fw_dropped",
                                                   "fw_rejected", "wireguard_peers", "top_cpu_processes", "top_ram_processes",
                                                   "log_errors_24h"))
        and wbnd["wbnd8"]["wan_path"]["flowtable_active"] is None
        and "wan-path.cache" not in (text("wbnd8_priv.txt") or "").split() and bnd_cs("wbnd8") < 4500,
    "bounded: the next run skips those five once without calling them, and the one after asks them again (C1)":
        wbnd["wbnd9"]["collect_errors"] == ["skipped:btrfs", "skipped:nft", "skipped:wg", "skipped:top", "skipped:logread"]
        and wbnd["wbnd9"]["firewall_enabled"] is None and nft_runs.get("wbnd9") == [] and bnd_cs("wbnd9") < 1500
        and wbnd["wbnd10"]["collect_errors"] == [] and wbnd["wbnd10"]["btrfs_errors"] == 3
        and wbnd["wbnd10"]["firewall_enabled"] is True and len(wbnd["wbnd10"]["wireguard_peers"]) == 2
        and len(wbnd["wbnd10"]["top_cpu_processes"]) > 0 and len(nft_runs.get("wbnd10", [])) > 0
        and text("wbnd10_scratch.txt") == "top.out 0 logread.out 0",
    "bounded: a radio whose driver is stuck costs one limit - it stays in the list with what hostapd said of it, the others are there, and nobody knows how many clients there are (C1)":
        wbnd["wbnd11"]["collect_errors"] == ["timeout:netifd", "timeout:tailscale", "timeout:wifi:phy0-ap0"]
        and wbnd["wbnd11"]["tailscale_up"] is None and wbnd["wbnd11"]["tailscale_peers"] is None
        and bnd_radios("wbnd11") == {**bnd_radios("wbnd13"), "phy0-ap0": (None, 4)}
        and wbnd["wbnd11"]["wifi_clients_count"] is None and bnd_cs("wbnd11") < 2500
        and len([c for c in iwinfo_runs.get("wbnd11", []) if c.startswith("phy0-ap0")]) == 1,
    "bounded: the next run leaves the stuck radio alone, the one after asks it, and no file with the clients' addresses stays (C1)":
        wbnd["wbnd12"]["collect_errors"] == ["skipped:tailscale", "skipped:wifi:phy0-ap0"]
        and [c for c in iwinfo_runs.get("wbnd12", ["phy0-ap0"]) if c.startswith("phy0-ap0")] == []
        and wbnd["wbnd12"]["wifi_clients_count"] is None
        and wbnd["wbnd13"]["collect_errors"] == [] and wbnd["wbnd13"]["wifi_clients_count"] == 14
        and bnd_radios("wbnd13")["phy0-ap0"][1] == 4
        and [f for f in (text("wbnd13_priv.txt") or "wifi.none").split() if f.startswith("wifi.")] == [],
    "bounded: a child gone just before each of 60 calls interrupts the FIFO's open, and every call is still bounded and answered, ash's \"can't open\" never shown (C1)":
        wbndl.get("race") == ["60/60"] and "can't open" not in (text("wbndl.txt") or ""),
    "bounded: a child gone 3 s into a 5 s bound restarts busybox's read -t, the call still ends within the bound and a slice (C1)":
        (wbndl.get("stretch") or [""])[0] == "124" and 450 <= bndl_cs(wbndl, "stretch", 1) < 700,
    "bounded: a bound cut short by a stuck call or by the run's deadline is budget, and the next run skips nothing for it (C1)":
        wbndl.get("capped") == ["124"] and wbndl.get("late") == ["124"]
        and wbndl.get("errs") == ["timeout:stretch", "budget:capped", "budget:late"] and wbndl.get("skip") == ["stretch"],
    "bounded: the read-write fallback (the fourth open) answers within a slice and calls a hung tool a timeout, not stuck (C1)":
        (wbndl_rw.get("rwq") or [""])[:2] == ["0", "quick"] and bndl_cs(wbndl_rw, "rwq", 2) < 200
        and wbndl_rw.get("rwh") == ["124"] and wbndl_rw.get("errs") == ["timeout:rwh"],
    "refused: a 400 is followed by a heartbeat of a fixed shape - key, type, version, uptime, the code, the length, no metric (E3)":
        (lambda h, p: h is not None and set(h) == HB_KEYS and h["agent_key"] == "HBTESTKEY01"
         and h["agent_type"] == "openwrt" and h["version"] == p["version"] and h["uptime"] == p["uptime"]
         and h["payload_rejected"] is True and h["rejected_http"] == 400 and h["suspect_keys"] == []
         and isinstance(h["payload_len"], int) and h["payload_len"] > 1000)(hbeat("wrej1"), wrej["wrej1"])
        and text("wrej1_rc.txt") == "1" and "(HTTP 400); zivotni signal zapsan. Odpoved:" in (text("wrej1_log.txt") or ""),
    "refused: the refused minute still counts as not stored in the next report, which brings no heartbeat (E3)":
        wrej["wrej1b"]["runs_skipped_post"] == 1 and text("wrej1b_hb.json") == "none" and text("wrej1b_rc.txt") == "0",
    "refused: a 413 brings a heartbeat without the member scan; 401, 500 and 000 bring none (E3)":
        (hbeat("wrej2") or {}).get("rejected_http") == 413 and (hbeat("wrej2") or {}).get("suspect_keys") == []
        and all(text(f"{t}_hb.json") == "none" for t in ("wrej3", "wrej4", "wrej5")),
    "refused: a member that is no JSON is named in the heartbeat, by name only (E3)":
        wrej6_invalid() and (hbeat("wrej6") or {}).get("suspect_keys") == ["sqm_enabled"]
        and "podezrele klice: \"sqm_enabled\"" in (text("wrej6_log.txt") or ""),
    "top: procps prints RES, the resident set in kB, taken as it is (R258)":
        wrss2["top_ram_processes"] == [{"name": "AdGuardHome", "ram_mb": 20.0, "cpu": 30.0}],
    "gap: an nft that cannot ask the kernel is unknown, not an empty kernel (R243)":
        wfw4["firewall_enabled"] is None and wfw4["fw_accepted"] is None,
    # G24: the five claim-defaults (sqm_enabled is the wpath5 check above)
    "gap: nothing is claimed about the DNS resolver when none of them was found":
        [d1[k] for k in ("dns_engine", "dns_encryption", "dns_servers")] == [None, None, None],
    "gap: the WAN reconnect counter is null until two samples have been compared, then a measured 0":
        d1["wan_reconnect_count"] is None and d["wan_reconnect_count"] == 0,
    # G30: the router's own clock
    "gap: every report carries the router's own clock, read again in each run":
        isinstance(d1["agent_time"], int) and d["agent_time"] - d1["agent_time"] >= 11
        and abs(d1["agent_time"] - os.path.getmtime(f"{out}/r1.json")) < 300,
    # G41, WAN e2e #15: the DNS probe keeps its exit status
    "gap: a refused lookup is not a latency - the resolver answers false and the time is null":
        wdns1["dns_resolver_ok"] is False and wdns1["dns_latency_ms"] is None,
    "gap: a lookup that answered gives true AND a number (busybox time writes to the timed command's stderr)":
        d1["dns_resolver_ok"] is True and isinstance(d1["dns_latency_ms"], int),
    "gap: with no resolver client on PATH both the answer and the time are null":
        [wdns3["dns_resolver_ok"], wdns3["dns_latency_ms"]] == [None, None],
    # G42, WAN e2e #16: the run's own clock and the runs that sent nothing
    "gap: the run's length comes from the kernel uptime - 4.20 s of it are 4200 ms":
        wrun5["agent_run_ms"] == 4200,
    "gap: without an uptime to read the run cannot time itself and says null, not 0":
        wrun7["agent_run_ms"] is None,
    "gap: the previous run's total, its POST included, arrives with the NEXT report":
        wrun5["agent_prev_total_ms"] is None and wrun6["agent_prev_total_ms"] == 4200,
    "gap: a run that met a live lock writes no report at all, and the next one counts it":
        text("wrun1.json") == "" and (wrun2["runs_skipped_lock"], wrun2["runs_skipped_post"]) == (1, 0),
    "gap: a POST that never arrived is counted the same way":
        (wrun3["runs_skipped_lock"], wrun3["runs_skipped_post"]) == (1, 1),
    "gap: an accepted report clears exactly the skips it carried, and 0 is then measured":
        (wrun4["runs_skipped_lock"], wrun4["runs_skipped_post"]) == (0, 0)
        and (d1["runs_skipped_lock"], d1["runs_skipped_post"]) == (0, 0),
    # WAN e2e #17
    "gap: identity cache is data, not code - a planted cache in either place runs nothing, the router keeps its name": not os.path.exists(f"{out}/PWNED") and (w17a["hostname"], w17a["model"]) == ("turris", "Turris Omnia"),
    "gap: identity cache is data, not code - shell code inside a well-formed cache arrives as text": (w17b["hostname"], w17b["model"]) == ("$(touch /work/out/PWNED)", "`touch /work/out/PWNED`"),
    "gap: identity cache older than 24 h is read again": (w17c["hostname"], w17c["model"]) == ("turris", "Turris Omnia"),
    # WAN e2e #18
    "gap: last payload is private and keyless - 0600 inside a 0700 directory": text("w18_mode.txt") == "-rw-------" and text("w18_dirmode.txt") == "drwx------",
    "gap: last payload is private and keyless - the key is sent, and is in no file under /tmp or the private directory": w18["agent_key"] == "SECRETKEY123" and text("w18_keyfiles.txt") == "",
    "gap: last payload is private and keyless - the world-readable copy of 0.1.6 is removed and not written again": text("w18_oldfile.txt") == "no" and text("w18b_oldfile.txt") == "no",
    "gap: last payload is private and keyless - the kept copy is the payload with a blank key": w18_kept == {**w18, "agent_key": ""},
    "gap: last payload is private and keyless - a key with a quote in it leaves no piece behind": w18b["agent_key"] == 'abc"SECRETKEY123' and text("w18b_keyfiles.txt") == "" and w18b_kept == {**w18b, "agent_key": ""} and text("w18b_mode.txt") == "-rw-------",
    # WAN e2e #23
    "gap: a version change drops the relocated identity cache, in either place of the private directory": (w18["hostname"], w18["model"]) == ("turris", "Turris Omnia") and text("w23_fallback.txt") == "no",
    "gap: a version change drops the relocated identity cache - and the stamp then reads the running version": text("w23_stamp.txt") == w18["version"] != "0.0.0",
    "gap: a version change drops every cache a new parser would read back (Wi-Fi, disks, SMART, WAN path, rates, the modem's session, the old speedtest state) - and nothing else: probe counters and unsent results stay": (text("w23_stale.txt") or "").splitlines() == [f"/tmp/status-agent-openwrt-private/{f}" for f in ("pending.state", "probe-out/1.json", "probe.attempts", "probe.count", "skipped")],
    # WAN e2e #19
    "gap: remote actions - positive control: signed and allowed, restart_wan runs": act_calls.get("w19_1") == ["/sbin/ifdown wan", "/sbin/ifup wan"] and act_results.get("w19_1") == ["1|executed|Restart WAN vyzadan (ifdown + ifup wan)"],
    "gap: remote actions - the agent signs action|ts|nonce of the answer: signed so by the harness it runs (w19_1), with one HMAC of two passes": signed.get("w19_1") == ["call ", "call "] and act_results.get("w19_1", [""])[0].startswith("1|executed|"),
    "gap: remote actions are single-use - the same nonce within 60 s is refused, no second ifdown": refused("w19_2", "nonce"),
    "gap: remote actions are allow-listed - signed reboot_router off the list is refused, no reboot": refused("w19_3", "ALLOWED_ACTIONS"),
    "gap: remote actions - a signature made with another key runs nothing": refused("w19_4", "HMAC") and signed.get("w19_4") == ["call ", "call "],
    "gap: remote actions - a signature 100 s old runs nothing and is not even checked": refused("w19_5", "30s") and signed.get("w19_5") == [],
    "gap: remote actions - positive control: restart_service restarts a plain name (list written with a space)": act_calls.get("w19_6") == ["/etc/init.d/dnsmasq restart"] and act_results.get("w19_6", [""])[0].startswith("6|executed|"),
    "gap: remote actions are path-safe - service_name ../x is refused, nothing under init.d is called": refused("w19_7", "sluzby"),
    "gap: remote actions are allow-listed - an empty ALLOWED_ACTIONS allows nothing": refused("w19_8", "ALLOWED_ACTIONS"),
    "gap: remote actions are allow-listed - a cfg without the line keeps the default list": act_results.get("w19_11") == ["11|executed|Obnoveni DHCP najmu na WAN vyzadano"],
    "gap: remote actions are single-use - a nonce used 100 s ago is free again": act_results.get("w19_9") == ["9|executed|Obnoveni DHCP najmu na WAN vyzadano"],
    "actions: an interface netifd does not know is a failed action, nothing is run - ifup itself would exit 0 (w19_19, R43)":
        act_calls.get("w19_19") == [] and act_results.get("w19_19") == ["19|failed|Rozhrani wg0 netifd nezna, nic se nedelo"],
    "actions: a failing ifup is a failed action with both exit codes, and ifup still follows ifdown (w19_23, R43)":
        act_calls.get("w19_23") == ["/sbin/ifdown wg0", "/sbin/ifup wg0"]
        and act_results.get("w19_23") == ["23|failed|Selhalo: ifdown wg0 rc=0, ifup wg0 rc=1"],
    "actions: reconnect_pppoe on a DHCP line runs nothing and says why (w19_20, R43)":
        act_calls.get("w19_20") == [] and act_results.get("w19_20") == ["20|failed|WAN nema proto pppoe (ma 'dhcp'), nic se nedelo"],
    "actions: a service whose restart fails is a failed action (w19_21, R43)":
        act_calls.get("w19_21") == ["/etc/init.d/dnsmasq restart"]
        and act_results.get("w19_21") == ["21|failed|Restart sluzby 'dnsmasq' skoncil chybou (rc=1)"],
    "actions: a renew netifd refuses is a failed action (w19_22, R43)":
        act_calls.get("w19_22") == ["ubus call network.interface.wan renew"]
        and act_results.get("w19_22") == ["22|failed|Selhalo: ubus renew rc=4"],
    "actions: the agent's HMAC-SHA256 is RFC 2104 - eleven vectors on busybox equal Python's hmac, and different keys give different MACs (R259)":
        len(hmac_got) == len(hmac_expected) == 11 and hmac_got == hmac_expected and len(set(hmac_got)) == 11,
    "actions: a sha256sum that gives no digest is no verdict on the signature - refused with that reason, nothing run, no nonce burnt (w19_24, R259)":
        act_calls.get("w19_24") == [] and text("w19_24_nonce.txt") == "0"
        and act_results.get("w19_24") == ["24|failed|Podpis nelze overit: sha256sum nebo hexdump na routeru chybi nebo nefunguje"],
    "gap: remote actions - a timestamp that is not a number runs nothing, signs nothing and does not end the run": text("w19_10_exit.txt") == "0" and act_calls.get("w19_10") == [] and act_results.get("w19_10") == [] and signed.get("w19_10") == [] and "arithmetic" not in (text("w19_10.err") or ""),
    "gap: private directory planted as a symlink in both places - replaced by a real 0700 directory, nothing written behind the link": text("wpriv_dirmode.txt") == "drwx------" and text("wpriv_mode.txt") == "-rw-------" and text("wpriv_planted.txt") == "" and load("wpriv.json").get("version") == d["version"],
    "gap: the response seam is read on one line, and that line asks for --dry-run": (text("seam_guard.txt") or "").splitlines() == ['[ "$DRY_RUN" = "1" ] && [ -n "$STATUS_TEST_RESPONSE" ] && BK_TEST_RESPONSE="$STATUS_TEST_RESPONSE"'],
    "gap: a run on a canned answer still prints the whole payload": all(load(f"w19_{i}.json").get("version") == d["version"] for i in (*range(1, 12), 19, 20, 21, 22, 23, 24)),
}

# --- W1-C3: the error lines behind log_errors_24h (wlog1..wlog8) ---
# bin/logread writes the pii and formats logs relative to its own clock and
# notes that clock; every ts below is exact to the second.
def stub_now(name):
    """The clock of the ONE logread call noted in NAME; more than one call
    means the run is not the one the expectations were written for."""
    rows = (text(name) or "").splitlines()
    try:
        return int(rows[0].split()[1]) if len(rows) == 1 else None
    except (IndexError, ValueError):
        return None
wl = {i: payload(f"wlog{i}") for i in range(1, 11)}
n1, n2 = stub_now("wlog1_now.txt"), stub_now("wlog2_now.txt")
LOG_KEYS = ("log_errors_24h", "log_warnings_24h", "log_window_secs", "log_errors_recent", "log_lines_state")
exp_pii = None if n1 is None else [
    {"ts": n1 - 600, "prog": "kresd", "msg": 'error resolving <host>. asked by <host>, <host> and <host>: "quote" back\\slash ?? ?', "count": 1},
    {"ts": n1 - 1200, "prog": "dnsmasq-dhcp", "msg": "DHCPACK(br-lan) <ipv4> <mac> <host>", "count": 1},
    {"ts": n1 - 1800, "prog": "odhcpd", "msg": "Failed to send reply to <ipv6>%br-lan (DUID <id>, <ipv6>)", "count": 1},
    {"ts": n1 - 2400, "prog": "hostapd", "msg": "wlan0: STA <mac> IEEE 802.1X: authentication failed for identity <email>", "count": 1},
    # Cut at 197 + "...": the address sat across the cut and is a whole tag.
    {"ts": n1 - 3000, "prog": "dnsmasq", "msg": "error: " + "x" * 182 + " <ipv4> ...", "count": 2},
]
exp_fmt = None if n2 is None else [
    {"ts": None, "prog": None, "msg": "error: continuation of a stack trace", "count": 1},
    {"ts": n2 - 600, "prog": "uhttpd", "msg": "error: TLS handshake failed", "count": 3},
    {"ts": n2 - 1800, "prog": "crond", "msg": "fatal: cannot open crontab", "count": 1},
    {"ts": n2 - 2400, "prog": "procd", "msg": "Instance ntpd::instance1 s in a crash loop 6 crashes, 0 seconds since last crash", "count": 1},
    # The printk stamp is dropped: ts is the time, and a stamp would split repeats.
    {"ts": n2 - 3000, "prog": "kernel", "msg": "mv88e6085 f1072004.mdio-mii:10: error: link down", "count": 1},
]
n9 = stub_now("wlog9_now.txt")
exp_cut = None if n9 is None else [
    {"ts": n9 - 60, "prog": "uhttpd", "msg": "error: ...", "count": 1},
    {"ts": n9 - 120, "prog": "dnsmasq", "msg": "error: " + " ".join(["<ipv4>"] * 16) + " ...", "count": 1},
    {"ts": n9 - 297, "prog": "kernel", "msg": "mt7915e 0000:01:00.0: error: message timeout", "count": 3},
]
# The plain stub log: fixed dates, read in the container's UTC.
exp_r2 = [
    {"ts": 1788339902, "prog": "dnsmasq", "msg": "failed to create listening socket", "count": 1},  # 2026-09-02 09:05:02Z
    {"ts": 1788339603, "prog": "odhcpd", "msg": "Failed to send RS", "count": 1},  # 09:00:03Z
]
# Every identifier the pii log plants. None may be anywhere in a report, and
# no piece of a cut address may be in the lines.
PLANTED = ("192.0.2.44", "198.51.100.23", "192.0.2.61", "02:5e:10", "02-5e-10", "025e10", "fe80::1c2",
           "2001:db8:42", "000100012b3c4d5e", "jana", "novakova", "example.org", "novakovi", "iphone",
           "desktop-7qk2m9a", "galaxy")
leaked_log = sorted(
    f"{f}: {s}" for f in [f"wlog{i}.json" for i in range(1, 10)] + ["wlog1_last.json"]
    for s in PLANTED if s in (text(f) or "").lower())
all_lines = [x for p in (d, wl[1], wl[2], wl[4], wl[7], wl[9]) for x in (p.get("log_errors_recent") or [])]
checks.update({
    "log: výchozí log routeru - obě chybové řádky s časem, programem a zprávou, okno od prvního řádku (r2)":
        d["log_errors_recent"] == exp_r2 and d["log_lines_state"] == "on"
        and isinstance(d["log_window_secs"], int) and 0 <= d["agent_time"] - d["log_window_secs"] - 1788339601 <= 60,
    "log: maskované řádky - MAC, IPv6, IPv4, e-mail, DUID, domácí doména, jména zařízení i klient DHCP; nejnovější první, stejná chyba jednou s počtem 2 (wlog1)":
        exp_pii is not None and wl[1]["log_errors_recent"] == exp_pii,
    "log: počty a okno z téhož průchodu - 6 chyb, 1 varování, okno 2 h k nejstaršímu řádku (wlog1)":
        (wl[1]["log_errors_24h"], wl[1]["log_warnings_24h"]) == (6, 1)
        and n1 is not None and isinstance(wl[1]["log_window_secs"], int) and 7200 - 60 <= wl[1]["log_window_secs"] <= 7200,
    "log: žádná zasazená adresa, MAC, e-mail ani jméno není v žádném hlášení ani v uložené kopii":
        leaked_log == [] and text("wlog1_last.json") is not None,
    "log: řez na 200 znaků jde až po maskování - v řádcích není ani kus adresy":
        not re.search(r"192\.0|198\.51|\d+\.\d+\.\d+\.\d+", json.dumps([x["msg"] for x in all_lines])) and len(all_lines) == 25,
    "log: každý řádek je tisknutelné ASCII o nejvýš 200 znacích":
        all(len(x["msg"]) <= 200 and all(32 <= ord(c) < 127 for c in x["msg"]) for x in all_lines),
    "log: každý formát data dá správný čas i v CEST - logd, ISO 8601 se Z i s +02:00, BSD bez roku; řádek bez data má ts i program null; 'ntpd::' není IPv6 (wlog2)":
        exp_fmt is not None and wl[2]["log_errors_recent"] == exp_fmt,
    "log: jen 5 nejnovějších různých řádků, dva starší zůstanou doma; okno sahá k nejstaršímu (ISO se Z) a počítá všech 9 (wlog2)":
        wl[2]["log_errors_24h"] == 9 and isinstance(wl[2]["log_window_secs"], int) and 5400 - 60 <= wl[2]["log_window_secs"] <= 5400
        and not any("Failed to send RS" in x["msg"] or "bind to" in x["msg"] for x in wl[2]["log_errors_recent"] or []),
    "log: LOG_LINES_ENABLED=0 na routeru - žádné řádky, počty a okno jdou dál (wlog3)":
        wl[3]["log_errors_recent"] is None and wl[3]["log_lines_state"] == "off_router"
        and (wl[3]["log_errors_24h"], wl[3]["log_warnings_24h"]) == (6, 1) and isinstance(wl[3]["log_window_secs"], int),
    "log: odpověď \"log_lines\":false - toto hlášení řádky už neslo, vypínač se uloží na flash (wlog4)":
        wl[4]["log_lines_state"] == "on" and len(wl[4]["log_errors_recent"] or []) == 5 and text("wlog4_flag.txt") == "yes",
    "log: vypnuto u monitoru - další hlášení bez řádků i po čistém privátním adresáři, odpověď bez klíče nic nemění (wlog5)":
        wl[5]["log_errors_recent"] is None and wl[5]["log_lines_state"] == "off_monitor"
        and (wl[5]["log_errors_24h"], wl[5]["log_warnings_24h"]) == (6, 1) and text("wlog5_flag.txt") == "yes",
    "log: \"log_lines\": true (s mezerou) - toto hlášení ještě bez řádků, vypínač pak zmizí (wlog6)":
        wl[6]["log_errors_recent"] is None and wl[6]["log_lines_state"] == "off_monitor" and text("wlog6_flag.txt") == "no",
    "log: po zapnutí se řádky vrátí (wlog7)":
        wl[7]["log_lines_state"] == "on" and len(wl[7]["log_errors_recent"] or []) == 5,
    "log: dlouhé řádky se před maskami zkrátí na 256 znaků u mezery (z 17. adresy nezbude kus), slovo bez mezery zmizí celé, opakovaná chyba jádra s jiným razítkem printk je jeden řádek s počtem 3 (wlog9)":
        exp_cut is not None and wl[9]["log_errors_recent"] == exp_cut and "198.51" not in json.dumps(wl[9]["log_errors_recent"]),
    "log: bez logu jsou všechna pole null - ne 0 a ne [] (wlog8)":
        [wl[8][k] for k in LOG_KEYS] == [None, None, None, None, "on"],
    # R190: user.*, authpriv.*, local*.* and crit/alert/emerg were not errors.
    "log: chyby a varování každé facility, i crit, alert a emerg; notice a soubor .err nic (wlog10)":
        (wl[10]["log_errors_24h"], wl[10]["log_warnings_24h"]) == (6, 3),
})
# --- WW-07, IO-03, IO-11, WW-04, IO-07: waits and writes ---
# (openwrt-stubs/run-in-container.sh: wtake*, wskip*, wlp*, wdl*, wupd*)
def maybe(name):
    """A payload that may legitimately be missing: None instead of a FAIL."""
    try:
        return json.load(open(f"{out}/{name}.json"))
    except (FileNotFoundError, ValueError):
        return None
def killed(p):
    return None if p is None else [p.get(k) for k in ("runs_skipped_lock", "runs_skipped_post", "runs_skipped_killed")]
def procs(name):
    """'holder=S 123 child=gone' -> {'holder': 'S', 'child': 'gone'} (state only)."""
    return {k: v.split()[0] for k, v in re.findall(r"(\w+)=(\S+(?: \d+)?)", text(name) or "")}
def err(name):
    return text(f"{name}.err") or ""
wt = {n: maybe(f"wtake{n}") for n in ("1", "1b", "1c", "2b", "3", "4")}
ws1, ws2, ws2b, ws2c = maybe("wskip1"), maybe("wskip2"), maybe("wskip2b"), maybe("wskip2c")
wlp1, wlp3 = maybe("wlp1"), maybe("wlp3")
wlp1_kept, wlp3_kept = load_kept("wlp1_last.json"), load_kept("wlp3_last.json")
wdl2 = maybe("wdl2")
wsc1 = maybe("wsc1")
ns_core = log_lines("nslookup_calls.log", core_only=True)
wt6a, wt6, wt8 = maybe("wtake6a"), maybe("wtake6"), maybe("wtake8")
try:
    ws1_total = [int(x) for x in (text("wskip1_total.txt") or "").split()]
    ws1_left = int(text("wskip1_left.txt") or "-1")
except ValueError:
    ws1_total, ws1_left = [], -1
try:
    upd_old, upd_new = (int(x) for x in (text("wupd1_sizes.txt") or "").split())
except ValueError:
    upd_old = upd_new = -1
# Read raw: text() strips, and an empty sample (a failed read) must count.
try:
    upd_seen = open(f"{out}/wupd1_seen.txt").read().split("\n")[:-1]
    upd_samples = int(text("wupd1_samples.txt") or "0")
except (FileNotFoundError, ValueError):
    upd_seen, upd_samples = [], 0
checks.update({
    "lock: a holder 400 s old is killed together with its child, and the run goes on and reports it (wtake1)":
        killed(wt["1"]) == [0, 0, 1] and procs("wtake1_procs.txt").get("holder") in ("gone", "Z")
        and procs("wtake1_procs.txt").get("child") in ("gone", "Z") and text("wtake1_lock.txt") == "no"
        and "ukoncuji ho" in err("wtake1"),
    "lock: the takeover goes with the next accepted report and is then a measured 0 (wtake1b, wtake1c)":
        killed(wt["1b"]) == [0, 0, 1] and killed(wt["1c"]) == [0, 0, 0]
        and d1["runs_skipped_killed"] == 0 and d["runs_skipped_killed"] == 0,
    "lock: a holder 30 s old is an ordinary busy minute - no report, nothing killed, the next report counts it (wtake2)":
        text("wtake2.json") == "" and procs("wtake2_procs.txt") == {"holder": "S", "child": "S"}
        and killed(wt["2b"]) == [1, 0, 0],
    "lock: a PID that belongs to another process by now is not killed, and its lock is taken (wtake3)":
        killed(wt["3"]) == [0, 0, 0] and procs("wtake3_procs.txt") == {"holder": "S", "child": "S"}
        and "patri jinemu procesu" in err("wtake3"),
    "lock: a holder that is a zombie already (busybox crond reaps every 10 s) is taken over (wtake4)":
        killed(wt["4"]) == [0, 0, 1] and procs("wtake4_procs.txt") == {"zombie": "Z"},
    "lock: a holder that survives SIGKILL keeps the lock - no report and no second run beside it (wtake5)":
        text("wtake5.json") == "" and (text("wtake5_lock.txt") or "").splitlines() == ["1", "l"]
        and "nejde ukoncit" in err("wtake5"),
    "zámek: po převzetí zaseknutého běhu hlásí další report agent_prev_total_ms i agent_prev_cpu_ms null - ne čísla běhu před ním (wtake6)":
        wt6a is not None and [x.isdigit() for x in (text("wtake6a_files.txt") or "").split()] == [True, True]
        and wt6 is not None and wt6["agent_prev_total_ms"] is None and wt6["agent_prev_cpu_ms"] is None
        and killed(wt6) == [0, 0, 1] and procs("wtake6_procs.txt").get("wedged") in ("gone", "Z"),
    "zámek: běh, jehož zámek mezitím drží jiný běh, ho na konci nesmaže a nepřepíše run.total (wtake7)":
        len((text("wtake7_lock.txt") or "").split()) == 3
        and text("wtake7_lock.txt").split()[0] == text("wtake7_lock.txt").split()[1]
        and text("wtake7_lock.txt").split()[2] == "no-total" and maybe("wtake7") is not None,
    "zámek: běh, který převzetí ukončilo, ale jádro ho ještě drželo, se započítá, až jeho zámek někdo převezme; předek běhu značku nedostane (wtake8, wtake5)":
        killed(wt8) == [0, 0, 1] and text("wtake8_lock.txt") == "no" and text("wtake5_killed.txt") == "no",
    "skipped: 25,000 old lines plus 200 appended during the fold - each counted once, now or by the next run (wskip1)":
        ws1 is not None and ws1["runs_skipped_lock"] >= 25000 and ws1["runs_skipped_post"] == 0
        and ws1_total == [ws1["runs_skipped_lock"], 1, 0] and ws1["runs_skipped_lock"] + ws1_left == 25200
        and text("wskip1_fold.txt") == "no",
    "skipped: each counter stops at 100,000 (the server's range check), lines of an older agent count too (wskip2)":
        killed(ws2) == [100000, 100000, 7] and killed(ws2b) == [100000, 100000, 7] and killed(ws2c) == [0, 0, 0],
    "last payload: a failed POST keeps the copy - private and keyless (wlp1)":
        wlp1 is not None and text("wlp1_mode.txt") == "-rw-------" and wlp1_kept == {**wlp1, "agent_key": ""},
    "last payload: an accepted report removes it, and the owner's flag keeps it on every run (wlp2, wlp3)":
        text("wlp2_file.txt") == "no" and wlp3 is not None and wlp3_kept == {**wlp3, "agent_key": ""},
    "deadline: on time the POST keeps its 20 s and the service checks run (wdl0)":
        "(limit 20 s)" in err("wdl0") and "Odeslany vysledky agent-side kontrol sluzeb." in err("wdl0"),
    "deadline: 40 s late the POST gets 58-40-5 = 13 s and the checks still run (wdl1)":
        "(limit 13 s)" in err("wdl1") and "Odeslany vysledky agent-side kontrol sluzeb." in err("wdl1"),
    "deadline: 50 s late the POST gets its floor of 5 s and the checks wait for the next minute (wdl2)":
        "(limit 5 s)" in err("wdl2") and "zbyva 8 s" in err("wdl2")
        and "Odeslany vysledky agent-side kontrol sluzeb." not in err("wdl2")
        and wdl2 is not None and wdl2["agent_run_ms"] == 50000,
    "service checks: only a listening local port counts (TCP LISTEN, UDP bound, IPv4 and IPv6), not the remote :443 of a TIME_WAIT, a CLOSE_WAIT or a connected UDP socket (wsc1)":
        all(f'"monitor_id":{m},"running":{v}' in err("wsc1")
            for m, v in ((7, "false"), (8, "true"), (9, "true"), (10, "true"), (11, "false"), (12, "false"), (13, "true"))),
    "discovery: Dropbear has its listening port; Mosquitto's 1883 is only a client session and a connected socket, so it is not reported (wsc1)":
        wsc1 is not None
        and [s["evidence"] for s in wsc1["discovered_services"] if s["name"] == "Dropbear SSH"] == [["port", "config"]]
        and not any(s["name"] == "Mosquitto MQTT" for s in wsc1["discovered_services"]),
    "dns: každý běh s payloadem se ptá bez -timeout - resolver, který odpoví za 2-5 s, je pomalý, ne mrtvý (dns_resolver_ok zůstává, co byl v 0.1.8)":
        len(ns_core) > 0 and set(ns_core) == {"example.com 127.0.0.1"},
    "update: the swap across filesystems is a rename - never a missing or short agent, no .bak, no .new, the old file kept as a hard-linked .prev (wupd1)":
        text("wupd1_rc.txt") == "rc=0 err= prev=link" and text("wupd1_cmp.txt") == "same" and upd_old > 0 and upd_new > 0
        and upd_samples >= 10 and len(upd_seen) > 0 and set(upd_seen) <= {str(upd_old), str(upd_new)}
        and (text("wupd1_dir.txt") or "").splitlines() == ["agent_openwrt.sh", "agent_openwrt.sh.prev"]
        and text("wupd1_prev.txt") == "same" and (text("wupd1_mode.txt") or "").startswith("-rwx"),
    "update: without room for the new file next to the old one nothing is written (wupd2)":
        (text("wupd2_rc.txt") or "").startswith("rc=1 err=space need=") and text("wupd2_cmp.txt") == "same"
        and text("wupd2_dir.txt") == "agent_openwrt.sh",
    "update: .new po přerušené výměně zmizí dřív, než se měří místo - jinak by na plném overlayi odmítal každou další aktualizaci (wupd2)":
        (text("wupd2_rc.txt") or "").startswith("rc=1 err=space") and text("wupd2_dir.txt") == "agent_openwrt.sh",
})
# --- W1-7: what a run costs, and the budget it must stay in ---
# (openwrt-stubs/run-in-container.sh: wbud0..wbud5)
#
# FORK_BUDGET holds one warm run of THIS harness - a verbose --dry-run with a
# canned 200, no cfg, the stub fixtures, the SMART cache fresh - to its forks,
# counted by the PID namespace's last-PID counter, so it is exact and the same
# on every host. Measured when wave 1 (W1-1..W1-7) was done: 195 in each of 9
# warm runs, back to back or 12 s apart; 0.1.8 before the wave: 510-515 in
# the same setup. The margin of 5 is one step of 4 - identical warm runs of
# 0.1.8 still alternated 511/515 here, and the audit saw 474/478 in 0.1.7;
# none was seen after the wave, but its cause was never pinned - plus the one
# extra fork a first warm run has shown in this wave (185 against 184 in the
# cron-like profile). So a change that adds a pipeline to the minute run
# fails here, or at the latest the one after it. Every change that saves forks
# lowers the budget in the same commit (plan: migration rule 1); raising it
# needs a reason in the commit, not a wider margin.
# FORK_SLACK makes that rule a check: a budget more than 9 forks above the
# measured run fails too (the margin of 5, plus one step of 4 in case the
# alternation ever lands below 195). Without it a budget raised "for room"
# would pass forever, and a saving would never be locked in.
#
# MAX_RSS_KB is the largest single process of such a run - the agent's shell
# or any child, ru_maxrss over the whole tree from wait4(). Measured
# 4,108-4,248 kB on arm64, the Wi-Fi awk (the shell itself is 2.7 MB).
# 6,144 kB is about 45 % above: the x86_64 runner of CI was not measured, and
# allocator and text size differ between the two. A change that holds a
# table or a tool output several MB big in one process fails. Below 2,048 kB
# the MEASUREMENT is broken (the shell alone is more), not the agent frugal -
# e.g. a busybox whose `time` stopped multiplying %M by the page size.
#
# SHELL_ANON_KB is the agent shell's own heap and stack (RssAnon, the largest
# of the 20 ms samples of wbud6): what a variable holding a whole tool output
# grows, and what the tree ceiling above cannot see under the Wi-Fi awk.
# Measured 488-504 kB on arm64 in this wave (0.1.8: 448-524 kB; an idle
# busybox sh is 128 kB). RssAnon leaves out the busybox text, the part
# that depends on the CPU, and both CI and this host are 64-bit, so the
# margin is for the allocator only: 768 kB, about 50 % above. A shell that
# keeps a few hundred kB of output in a variable fails. A sample can miss a
# spike shorter than 20 ms: this can let one through, never fail a good run.
# Below 256 kB the sampling is broken, not the shell small.
#
# PRIV_MAX_PAGES is what the warm runs leave in the private directory, in
# 4 kB pages - on a router that is tmpfs, so RAM, and a file of a few bytes
# still takes a whole page. Measured 26 pages (26 files, 4,117 B: the six
# Wi-Fi interfaces of the fixture have two files each); 0.1.8 left 24 (20
# files, one of them the 16.9 kB last-payload.json written by every run).
# The fixture is fixed, so the count is exact and has no margin: a new state
# file, or one that outgrows a page, raises it in its own commit, with the
# reason there. 0.1.11: 28 - uplink.ring (the counter snapshots the speedtest
# uplink is judged on) and uplink.cache (the verdict of a result not yet
# acknowledged), one page each. 0.1.15: 29 - fdb.cache (the bridge's client
# counts, kept for 300 s); the bounded calls' scratch files are left empty,
# no page, and their FIFO is no regular file. 0.1.17: 30 - lte-echo.state
# (when the backup was asked last and what came of it).
FORK_BUDGET = 183
FORK_SLACK = 9
MAX_RSS_KB = 6144
SHELL_ANON_KB = 768
PRIV_MAX_PAGES = 30
def bud(name):
    """(forks or None, CPU ms by wait4, max RSS kB) of a run under `time`."""
    forks = text(f"{name}_forks.txt")
    try:
        u, s, m = (text(f"{name}_time.txt") or "").splitlines()[-1].split()
        cpu, rss = round((float(u) + float(s)) * 1000), int(m) // int(text("wbud_pagekb.txt"))
    except (IndexError, ValueError, TypeError, ZeroDivisionError):
        cpu = rss = None
    return (int(forks) if forks and forks.isdigit() else None), cpu, rss
wb = {n: maybe(f"wbud{n}") for n in "012345"}
bud1, bud2 = bud("wbud1"), bud("wbud2")
bud_forks = [b[0] for b in (bud1, bud2) if b[0] is not None]
bud_rss = [b[2] for b in (bud1, bud2)]
print(f"info  budget: warm forks {bud1[0]}, {bud2[0]} (budget {FORK_BUDGET}); max RSS {bud1[2]}, {bud2[2]} kB "
      f"(ceiling {MAX_RSS_KB}); CPU by time {bud1[1]}, {bud2[1]} ms; wbud1 reported by wbud2: "
      f"{(wb['2'] or {}).get('agent_prev_cpu_ms', 'MISSING')} ms")
try:
    shell_anon, shell_hwm, shell_samples = (int(v) for v in (text("wbud6_mem.txt") or "").split())
except ValueError:
    shell_anon = shell_hwm = shell_samples = None
priv = []
for line in (text("wbud_priv.txt") or "").splitlines():
    size, _, name = line.partition(" ")
    priv.append((int(size) if size.isdigit() else None, name))
# ceil(size / 4096): tmpfs gives an empty file no page, any other at least one.
priv_pages = sum(-(-s // 4096) for s, _ in priv if s is not None)
print(f"info  memory: shell RssAnon peak {shell_anon} kB (VmHWM {shell_hwm} kB, {shell_samples} samples, "
      f"ceiling {SHELL_ANON_KB}); private dir {len(priv)} files, {sum(s or 0 for s, _ in priv)} B, "
      f"{priv_pages} pages (budget {PRIV_MAX_PAGES}): {' '.join(n for _, n in priv)}")
def prev_cpu(p):
    return "MISSING" if p is None else p.get("agent_prev_cpu_ms", "MISSING")
checks.update({
    "cost: every payload run carries agent_prev_cpu_ms, and the first run of all has no previous run - null, not 0":
        all(prev_cpu(p) != "MISSING" for p in (d1, d, d2b, d3, d4, d5))
        and d1["agent_prev_cpu_ms"] is None and prev_cpu(wb["0"]) is None,
    "cost: the previous run's CPU is what `time` measured for it - user + system, children included, 10 ms steps (wbud1 -> wbud2)":
        isinstance(prev_cpu(wb["2"]), int) and bud1[1] is not None
        and prev_cpu(wb["2"]) > 0 and prev_cpu(wb["2"]) % 10 == 0
        # Below: ticks truncated per field on both sides, and the `rm` of the
        # lock that runs after the trap. Above: rounding only.
        and bud1[1] - 60 <= prev_cpu(wb["2"]) <= bud1[1] + 20
        and isinstance(d["agent_prev_cpu_ms"], int) and d["agent_prev_cpu_ms"] > 0,
    "cost: a run killed before its EXIT trap leaves null for the next report, not the run before it (wbud3, wbud4)":
        text("wbud3_runcpu.txt") == "0" and prev_cpu(wb["4"]) is None,
    "cost: the first report of a new version does not carry the old version's run (wbud5)":
        (text("wbud4_runcpu.txt") or "").isdigit() and prev_cpu(wb["5"]) is None,
    f"budget: a warm run of the harness makes at most {FORK_BUDGET} forks (wbud1, wbud2)":
        len(bud_forks) > 0 and max(bud_forks) <= FORK_BUDGET,
    f"budget: the fork budget is at most {FORK_SLACK} above the measured warm run, so a saving lowers it (wbud1, wbud2)":
        len(bud_forks) > 0 and FORK_BUDGET - max(bud_forks) <= FORK_SLACK,
    f"budget: no process of a warm run holds more than {MAX_RSS_KB} kB, and the measurement is alive (wbud1, wbud2)":
        all(r is not None and 2048 <= r <= MAX_RSS_KB for r in bud_rss),
    f"budget: the agent shell's heap and stack stay under {SHELL_ANON_KB} kB, sampled while it runs (wbud6)":
        shell_anon is not None and shell_samples >= 3 and 256 <= shell_anon <= SHELL_ANON_KB
        and isinstance(prev_cpu(maybe("wbud6")), int),
    f"budget: the warm runs leave at most {PRIV_MAX_PAGES} tmpfs pages in the private directory (wbud2)":
        len(priv) > 0 and all(s is not None for s, _ in priv) and priv_pages <= PRIV_MAX_PAGES,
})
# The one check on the agent's SOURCE, not its output: busybox 1.37 reads a
# backslash in the replacement text of sub()/gsub() the POSIX way ("\\\\" is
# one backslash), 1.36 - the image this harness runs - the old way. An escaper
# built on it passes every payload check here and prints raw quotes on a
# newer router, whose report the server then refuses whole.
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "vps-agent", "agent_openwrt.sh"), encoding="utf-8") as _f:
    agent_src = _f.read()
awk_subs = re.findall(r'\bg?sub\(\s*/(?:\\.|[^/\\\n])*/\s*,\s*"((?:\\.|[^"\\\n])*)"', agent_src)
checks.update({
    "awk: žádné sub()/gsub() s obráceným lomítkem v náhradě - busybox 1.37+ ho čte jinak a uvozovky by šly do JSON syrové":
        len(awk_subs) >= 50 and [r for r in awk_subs if "\\" in r] == [],
})
# --- 0.1.10 ---------------------------------------------------------------
_wjs = text("wjs.txt")
try:
    _wjs_parsed = json.loads('"' + (_wjs or "") + '"')
except ValueError:
    _wjs_parsed = None
checks.update({
    "cost: a manual --dry-run neither takes the cron run's CPU and total nor writes its own (wdry)":
        text("wdry_cost.txt") == "1234\n5678" and text("wdry_lock.txt") == "no",
    "json: bk_js turns TAB and other control characters into spaces, so the string is valid JSON (wjs)":
        _wjs_parsed is not None and not any(ord(c) < 32 for c in _wjs_parsed)
        and '"' in _wjs_parsed and "\\" in _wjs_parsed,
})

# --- W1-B / W1-C / W1-E (security wave 1) ---------------------------------
# (openwrt-stubs/run-in-container.sh: wupd3..wupd11, wprob*, wconf*, wlim*,
# wreb*, wcron*; runs-g28.sh: w19_12..w19_18)
upd_curl = by_run("upd_curl.log")
upd_fix = dict(l.split() for l in (text("upd_fixtures.txt") or "").splitlines() if len(l.split()) == 2)
def upd(tag):
    """What an update run left: exit code, the target (old/new/other), its
    .prev (old/other/none), the agent directory, the state (probation, the
    remembered shas from the flash joined by ",", lastok), leftovers, the
    download calls, its log."""
    return {
        "rc": text(f"{tag}_rc.txt"), "target": text(f"{tag}_target.txt"), "prev": text(f"{tag}_prev.txt"),
        "dir": (text(f"{tag}_dir.txt") or "").splitlines(),
        "state": (text(f"{tag}_state.txt") or "").splitlines(),
        "leftover": text(f"{tag}_leftover.txt"), "curl": upd_curl.get(tag), "err": err(tag),
        "mark": text(f"{tag}_mark.txt"),
    }
U = {t: upd(t) for t in ["wupd3", "wupd4", "wupd5", "wupd5b", "wupd6", "wupd7", "wupd8", "wupd9", "wupd9b", "wupd9c",
                          "wupd12", "wupd12b", "wupd12c", "wupd12d", "wupd12e", "wupd13", "wupd13b",
                          "wupd14", "wupd14b", "wupd14c", "wupd15", "wupd15a", "wupd15b",
                          "wupd11", "wprob1", "wprob2", "wprob3", "wprob5", "wprob6", "wprob7", "wbad1", "wbad2",
                          "wconf0", "wconf1", "wconf2", "wlim0", "wlim1",
                          "wreb0", "wreb1", "wreb2", "wreb3", "wreb4", "wreb5"]}
DIR_ONLY = ["agent_openwrt.cfg", "agent_openwrt.sh"]
# A file refused for its bytes is remembered on the flash, next to the agent.
DIR_REFUSED = DIR_ONLY + ["agent_openwrt.sh.refused"]
def state(u, i):
    return u["state"][i] if len(u["state"]) > i else None
def untouched(u, remembered=False):
    """Refused: the agent is byte-identical, nothing else next to it (but the
    list of refused files when the verdict is about the bytes), no probation
    started, no download or check file left in the tmpfs."""
    return (u["target"] == "old" and u["dir"] == (DIR_REFUSED if remembered else DIR_ONLY)
            and state(u, 0) == "none" and u["leftover"] == "")
def failed(tag):
    """What the report of a run says about the update that did not come."""
    return payload(tag)["update_failed"]
def upd_need(size_of):
    """kB asked for next to the agent: the file and 64 kB, as bk_upd_room counts."""
    return len(size_of.encode()) // 1024 + 65
def remembered(u, name):
    """The list on the flash holds exactly the sha of fixture NAME."""
    return [e.split()[:1] for e in (state(u, 1) or "").split(",")] == [[upd_fix.get(name)]]
good_sha = upd_fix.get("good", "")
good2_sha = upd_fix.get("good2", "")
badl = dict(l.split(" ", 1) for l in (text("wbadl.txt") or "").splitlines() if " " in l)
badl_sha = {i: hashlib.sha256(str(i).encode()).hexdigest() for i in range(1, 11)}
agent_version = re.search(r'^AGENT_VERSION="([^"]+)"$', agent_src, re.M)
agent_version = agent_version.group(1) if agent_version else None
agent_lines = agent_src.split("\n")
wcron0, wcron = maybe("wcron0"), maybe("wcron")
checks.update({
    "update: the agent's LAST line is its end mark with its own version - they change together (W1-B)":
        agent_version is not None and agent_src.endswith("\n") and agent_lines[-2] == f"# bk-agent-end {agent_version}",
    "update: an older version offered is refused before any download, the agent untouched (wupd3)":
        untouched(U["wupd3"]) and U["wupd3"]["curl"] == [] and "neni novejsi" in U["wupd3"]["err"],
    "update: the same version offered is refused before any download (wupd4)":
        untouched(U["wupd4"]) and U["wupd4"]["curl"] == [] and "neni novejsi" in U["wupd4"]["err"],
    "update: a download cut short (its sha matching) has no end mark - refused, byte-identical, its sha remembered on the flash (wupd5)":
        untouched(U["wupd5"], remembered=True) and U["wupd5"]["curl"] == ["http://upd.test/cut.sh"]
        and "nekonci radkem '# bk-agent-end 9.9.9'" in U["wupd5"]["err"]
        and remembered(U["wupd5"], "cut"),
    "update: a file refused after its checks is not downloaded again (wupd5b)":
        untouched(U["wupd5b"], remembered=True) and U["wupd5b"]["curl"] == [] and "neprosla" in U["wupd5b"]["err"]
        and remembered(U["wupd5b"], "cut"),
    "update: an end mark of another version than the one offered is refused and remembered (wupd6)":
        untouched(U["wupd6"], remembered=True) and U["wupd6"]["curl"] == ["http://upd.test/wrongend.sh"] and "bk-agent-end 9.9.9" in U["wupd6"]["err"]
        and remembered(U["wupd6"], "wrongend"),
    "update: a self-check that answers as another agent type is refused, byte-identical, no .new left, remembered (wupd7)":
        untouched(U["wupd7"], remembered=True) and "vlastni kontrolou" in U["wupd7"]["err"] and "neni od OpenWrt agenta" in U["wupd7"]["err"]
        and remembered(U["wupd7"], "badtype"),
    "update: a self-check that hangs is killed after 10 s with what it started, refused, and remembered like any other verdict (wupd8)":
        untouched(U["wupd8"], remembered=True) and "neodpovedela do 10 s" in U["wupd8"]["err"] and text("wupd8_procs.txt") == "0"
        and remembered(U["wupd8"], "hang"),
    "update: a sha mismatch is no verdict - left alone for an hour, not downloaded every minute, and then tried again (wupd9, wupd9b, wupd9c)":
        untouched(U["wupd9"]) and untouched(U["wupd9b"]) and "Checksum nesouhlasi" in U["wupd9"]["err"]
        and U["wupd9"]["curl"] == ["http://upd.test/good.sh"] == U["wupd9c"]["curl"] and U["wupd9b"]["curl"] == []
        and state(U["wupd9b"], 1) == "none"
        and failed("wupd9") is None and failed("wupd9b") == {"version": "9.9.9", "why": "checksum", "need_kb": None, "free_kb": None},
    "update: without room nothing comes down and no mark is written, and the next report says how much is missing (wupd12, wupd12b)":
        untouched(U["wupd12"]) and U["wupd12"]["curl"] == [] == U["wupd12b"]["curl"] and U["wupd12"]["mark"] == "none"
        and U["wupd12"]["err"].count("neni misto na novou verzi 9.9.9") == 1 and "neni misto" not in U["wupd12b"]["err"]
        and failed("wupd12b") == {"version": "9.9.9", "why": "space", "need_kb": upd_need(agent_src), "free_kb": 120},
    "update: another file is tried at once, the same one after six hours of uptime (wupd12c, wupd12d, wupd12e)":
        "neni misto na novou verzi 9.9.9" in U["wupd12c"]["err"] and U["wupd12c"]["curl"] == []
        and untouched(U["wupd12d"]) and U["wupd12d"]["curl"] == []
        and U["wupd12e"]["target"] == "other" and U["wupd12e"]["prev"] == "old" and U["wupd12e"]["curl"] == ["http://upd.test/good2.sh"]
        and state(U["wupd12e"], 3) == "none",
    "update: a folder that takes no mark stops the update before the download, for six hours (wupd13, wupd13b)":
        [U[t]["target"] for t in ("wupd13", "wupd13b")] == ["old", "old"] and U["wupd13"]["curl"] == [] == U["wupd13b"]["curl"]
        and state(U["wupd13"], 0) == "none" and "nejde zapsat" in U["wupd13"]["err"] and "nejde zapsat" not in U["wupd13b"]["err"]
        and failed("wupd13b") == {"version": "9.9.9", "why": "write", "need_kb": None, "free_kb": None},
    "update: a file the server does not have is asked for once an hour, and no mark stays behind (wupd14, wupd14b, wupd14c)":
        untouched(U["wupd14"]) and U["wupd14"]["mark"] == "none"
        and [U[t]["curl"] for t in ("wupd14", "wupd14b", "wupd14c")] == [["http://upd.test/nosuch.sh"], [], ["http://upd.test/nosuch.sh"]]
        and failed("wupd14b")["why"] == "download",
    "update: a file refused for good is reported as refused, and with the update switched off nothing is (wupd15, wupd15a, wupd15b)":
        untouched(U["wupd15"], remembered=True) and U["wupd15a"]["curl"] == []
        and failed("wupd15a") == {"version": "9.9.9", "why": "refused", "need_kb": None, "free_kb": None} and failed("wupd15b") is None,
    "update: --selfcheck by hand is refused (exit 2, nothing on stdout) and leaves nothing behind (wupd10)":
        text("wupd10_rc.txt") == "2" and text("wupd10.out") == "" and "jen pro kontrolu aktualizace" in (text("wupd10.err") or "")
        and text("wupd10_priv.txt") == "" and text("wupd10_log_before.txt") == text("wupd10_log_after.txt"),
    "update: --selfcheck from the updater prints one JSON object with the type and the version (wupd10b)":
        text("wupd10b_rc.txt") == "0" and text("wupd10b.err") == ""
        and (text("wupd10b.out") or "").count("\n") == 0
        and json.loads(text("wupd10b.out") or "null") == {"agent_type": "openwrt", "agent_version": agent_version},
    "update: the next release (its version, its end mark) is taken; the old file stays as .prev and the probation starts (wupd11)":
        U["wupd11"]["rc"] == "0" and U["wupd11"]["target"] == "new" and U["wupd11"]["prev"] == "old"
        and U["wupd11"]["dir"] == ["agent_openwrt.cfg", "agent_openwrt.sh", "agent_openwrt.sh.prev", "agent_openwrt.sh.probation"]
        and U["wupd11"]["mark"] == f"9.9.9 {good_sha}"
        and state(U["wupd11"], 0) == f"9.9.9 {good_sha} 0 0" and U["wupd11"]["leftover"] == ""
        and "Agent aktualizovan na verzi 9.9.9" in U["wupd11"]["err"],
    "update: a server out of reach (000) during the probation counts runs, refuses nothing, keeps the version (wprob1, wprob2)":
        U["wprob1"]["target"] == "new" and state(U["wprob1"], 0) == f"9.9.9 {good_sha} 1 0"
        and U["wprob2"]["target"] == "new" and state(U["wprob2"], 0) == f"9.9.9 {good_sha} 2 0",
    "update: every 4xx answer to the new version counts as refused - after three it is still there (wprob3, wprob5)":
        U["wprob3"]["target"] == "new" and state(U["wprob3"], 0) == f"9.9.9 {good_sha} 3 1"
        and U["wprob5"]["target"] == "new" and U["wprob5"]["prev"] == "old" and state(U["wprob5"], 0) == f"9.9.9 {good_sha} 5 3",
    "update: the run after the third refusal puts the old version back, byte-identical, and remembers the sha (wprob6)":
        U["wprob6"]["target"] == "old" and U["wprob6"]["prev"] == "none" and U["wprob6"]["dir"] == DIR_REFUSED
        and state(U["wprob6"], 0) == "none" and remembered(U["wprob6"], "good")
        and "vracena predchozi verze" in U["wprob6"]["err"] and "odmitl 3" in U["wprob6"]["err"],
    "update: a reboot inside the probation (tmpfs gone after one refusal) restarts the count from the flash mark, and three refusals after it still roll back (wreb0..5)":
        U["wreb0"]["target"] == "new" and U["wreb0"]["mark"] == f"9.9.9 {good_sha}"
        and state(U["wreb1"], 0) == f"9.9.9 {good_sha} 1 1"
        and [state(U[f"wreb{i}"], 0) for i in (2, 3, 4)] == [f"9.9.9 {good_sha} {n} {n}" for n in (1, 2, 3)]
        and all(U[f"wreb{i}"]["target"] == "new" for i in (1, 2, 3, 4))
        and U["wreb5"]["target"] == "old" and U["wreb5"]["prev"] == "none" and U["wreb5"]["dir"] == DIR_REFUSED
        and U["wreb5"]["mark"] == "none" and state(U["wreb5"], 0) == "none"
        and remembered(U["wreb5"], "good") and "odmitl 3" in U["wreb5"]["err"],
    "update: 30 runs without one 200, nothing refused, also roll the new version back (wlim0, wlim1)":
        U["wlim0"]["target"] == "new" and U["wlim1"]["target"] == "old" and U["wlim1"]["dir"] == DIR_REFUSED
        and "za 30 behu" in U["wlim1"]["err"] and remembered(U["wlim1"], "good"),
    "update: after a reboot the old version is still not handed the rolled-back file (wprob7)":
        untouched(U["wprob7"], remembered=True) and U["wprob7"]["curl"] == [] and U["wprob7"]["rc"] == "0"
        and remembered(U["wprob7"], "good"),
    "update: a remembered file has no expiry - two days after the verdict it is still not downloaded (wbad1)":
        untouched(U["wbad1"], remembered=True) and U["wbad1"]["curl"] == [] and U["wbad1"]["rc"] == "0"
        and "neprosla" in U["wbad1"]["err"] and remembered(U["wbad1"], "good"),
    "update: the same version republished as other bytes (a new sha) is downloaded and taken; the old verdict stays (wbad2)":
        good2_sha not in ("", good_sha) and U["wbad2"]["rc"] == "0" and U["wbad2"]["curl"] == ["http://upd.test/good2.sh"]
        and U["wbad2"]["target"] == "other" and U["wbad2"]["prev"] == "old" and U["wbad2"]["mark"] == f"9.9.9 {good2_sha}"
        and state(U["wbad2"], 0) == f"9.9.9 {good2_sha} 0 0" and remembered(U["wbad2"], "good")
        and U["wbad2"]["dir"] == ["agent_openwrt.cfg", "agent_openwrt.sh", "agent_openwrt.sh.prev", "agent_openwrt.sh.probation", "agent_openwrt.sh.refused"]
        and "Agent aktualizovan na verzi 9.9.9" in U["wbad2"]["err"],
    "update: the list of refused files keeps the last 8, newest last, each sha once; a damaged line or a non-hex sha refuses nothing (wbadl)":
        badl.get("after10", "").split() == [badl_sha[i] for i in range(3, 11)] and badl.get("tsok") == "8"
        and [badl.get(f"is{i}") for i in (1, 2, 3, 10)] == ["no", "no", "yes", "yes"]
        and badl.get("readd", "").split() == [badl_sha[i] for i in (3, 4, 6, 7, 8, 9, 10, 5)]
        and badl.get("invalid") == "8" and badl.get("damaged5") == "yes"
        and badl.get("damagedg") == "no" and badl.get("empty") == "no",
    "update: the first accepted report ends the probation - update.lastok, .prev removed; later reports change nothing (wconf0..2)":
        U["wconf0"]["target"] == "new" and U["wconf0"]["prev"] == "old"
        and U["wconf1"]["target"] == "new" and U["wconf1"]["prev"] == "none" and state(U["wconf1"], 0) == "none"
        and re.fullmatch(r"9\.9\.9 \d+", state(U["wconf1"], 2) or "") is not None
        and "potvrzena" in U["wconf1"]["err"] and "potvrzena" not in U["wconf2"]["err"]
        and U["wconf2"]["target"] == "new" and U["wconf2"]["dir"] == DIR_ONLY,
    "actions: the shared service-name rule - a leading '-' is refused, nothing called (w19_12)":
        refused("w19_12", "sluzby"),
    "actions: the shared service-name rule lets a Windows instance name through; init.d has no such script (w19_13)":
        act_calls.get("w19_13") == [] and act_results.get("w19_13") == ["13|failed|Sluzba 'MSSQL$SQLEXPRESS' nenalezena nebo neni spustitelna"],
    "actions: the shared service-name rule - 129 characters and a space are refused (w19_14, w19_15)":
        refused("w19_14", "sluzby") and refused("w19_15", "sluzby"),
    "actions: a 19-digit timestamp is no number the agent takes - nothing runs, nothing is signed, the run goes on (w19_16)":
        text("w19_16_exit.txt") == "0" and act_calls.get("w19_16") == [] and act_results.get("w19_16") == []
        and signed.get("w19_16") == [] and "prilis dlouhe" in err("w19_16") and "out of range" not in err("w19_16"),
    "actions: a leading zero is no number the agent takes - 089 as the timestamp does not end the run on an octal error, 018 as the id is refused too (w19_17, w19_18)":
        all(text(f"{t}_exit.txt") == "0" and act_calls.get(t) == [] and act_results.get(t) == []
            and signed.get(t) == [] and "uvodni nulou" in err(t) and "arithmetic" not in err(t)
            for t in ("w19_17", "w19_18")),
    "path: a cron PATH without /usr/sbin still finds the tools there - the switch ports are those of a full PATH (wcron)":
        wcron0 is not None and wcron is not None and wcron0.get("lan_ports") is not None
        and wcron.get("lan_ports") == wcron0.get("lan_ports"),
})

# --- 0.1.12.1: the LTE modem's web API (run-in-container.sh: wlte*, help) ---
# Each of these runs files its modem calls between "# TAG" and "# end".
hl_calls = by_run("hilink_calls.log")
def lte(p, *keys):
    return None if p is None else [p.get(k, "MISSING") for k in keys]
wlte1, wlte2 = maybe("wlte1"), maybe("wlte2")
wlte3, wlte4, wlte5 = maybe("wlte3"), maybe("wlte4"), maybe("wlte5")
help_text = text("help.txt") or ""
checks.update({
    "lte_api: LTE_API=off asks the modem nothing at all, and netifd's view of the link is still reported (wlte1)":
        hl_calls.get("wlte1") == [] and lte(wlte1, "lte_up", "lte_ipv4", "lte_uptime") == [True, "192.168.8.100", 700],
    "lte_api: ... so what only the modem knows - signal, SIM, operator - is null, not a guess (wlte1)":
        lte(wlte1, "lte_rsrp", "lte_connected", "lte_sim_state", "lte_conn_code", "lte_carrier") == [None] * 5,
    "lte_api: any other value is auto - a typo does not switch the modem off (wlte2)":
        len(hl_calls.get("wlte2") or []) == 4 and lte(wlte2, "lte_rsrp", "lte_connected") == [-85, True],
    "lte_api: a QMI link has no web API and is asked nothing; netifd's view of it is still reported (wlte3, R236)":
        hl_calls.get("wlte3") == [] and lte(wlte3, "lte_up", "lte_ipv4", "lte_rsrp") == [True, "192.168.8.100", None],
    "lte_api: a Wi-Fi client uplink (phy80211) is no modem - its upstream router is asked nothing (wlte5, R236)":
        hl_calls.get("wlte5") == [] and lte(wlte5, "lte_up", "lte_rsrp") == [True, None],
    "lte_api: the web API is asked at the gateway of the link's default route (wlte4, R236)":
        len(hl_calls.get("wlte4") or []) == 4 and all("//192.168.8.254/api/" in c for c in hl_calls["wlte4"])
        and lte(wlte4, "lte_rsrp", "lte_connected") == [-85, True],
    "help: --dry-run says it asks the modem and the radios like a cron run and skips only the POST, actions and update; LTE_API=off is named":
        "pta se modemu i Wi-Fi radii" in help_text and "vynecha jen odeslani, vzdalene akce a aktualizaci" in help_text
        and "LTE_API=off" in help_text,
})
# The modem's session and what is cached of its answers (whl*, wlogin*,
# wnoplmn*, wcut*, wdead). The expected calls of a run: "tok " marks a
# request that carried the session, as the stub logs it.
HL = "http://192.168.8.1/api/"
def hl_expect(*paths):
    return [f"tok {HL}{p[4:]}" if p.startswith("tok ") else HL + p for p in paths]
hl_tags = ("whl1", "whl2", "whl3", "whl4", "whl5", "wlogin1", "wlogin2", "wnoplmn1", "wnoplmn2", "wcut1", "wcut2", "wdead")
hlp = {t: maybe(t) for t in hl_tags}
hl_files = {t: (text(f"{t}_files.txt") or "").splitlines() for t in hl_tags}
# Every file the harness keeps: the session and the token of the stub modem
# may be in none of them (stderr of every run, the agent's log, the payloads).
hl_secret_files = sorted(
    os.path.relpath(f, out) for f in glob.glob(f"{out}/**", recursive=True)
    if os.path.isfile(f) and re.search("stub-ses-0001|stub-tok-0001", open(f, errors="replace").read()))
SESSION_KEPT = "session -rw------- {} 192.168.8.100 stub stub"
checks.update({
    "hilink: a token firmware, cold - status, SesTokInfo, then status, pin, signal and operator with the session (whl1)":
        hl_calls.get("whl1") == hl_expect("monitoring/status", "webserver/SesTokInfo", "tok monitoring/status",
                                         "tok pin/status", "tok device/signal", "tok net/current-plmn")
        and lte(hlp["whl1"], "lte_rsrp", "lte_sim_state", "lte_carrier") == [-85, "ready", "T-Mobile CZ"],
    "hilink: the session is kept 0600 in the private directory, for this LTE device and address (whl1)":
        SESSION_KEPT.format("lo") in hl_files["whl1"],
    "hilink: the next run sends the kept session - status and signal, 2 requests, not 4 (whl2)":
        hl_calls.get("whl2") == hl_expect("tok monitoring/status", "tok device/signal")
        and lte(hlp["whl2"], "lte_rsrp", "lte_carrier") == [-85, "T-Mobile CZ"],
    "hilink: a kept session 241 s old is not sent - a new one is asked for (whl3)":
        hl_calls.get("whl3") == hl_expect("monitoring/status", "webserver/SesTokInfo", "tok monitoring/status", "tok device/signal"),
    "hilink: a session the modem refuses (125003) is replaced by a new one, once (whl4)":
        hl_calls.get("whl4") == hl_expect("tok monitoring/status", "webserver/SesTokInfo", "tok monitoring/status", "tok device/signal")
        and SESSION_KEPT.format("lo") in hl_files["whl4"],
    "hilink: another LTE device is not sent the old device's session (whl5)":
        hl_calls.get("whl5") == hl_expect("monitoring/status", "webserver/SesTokInfo", "tok monitoring/status", "tok device/signal")
        and SESSION_KEPT.format("eth3") in hl_files["whl5"],
    "hilink: a modem that wants a login (100003) is asked for a session once a run, not per endpoint - 5 requests, not 9 (wlogin1, wlogin2)":
        hl_calls.get("wlogin1") == hl_expect("monitoring/status", "webserver/SesTokInfo", "tok monitoring/status",
                                            "tok pin/status", "tok device/signal")
        and hl_calls.get("wlogin2") == hl_calls.get("wlogin1"),
    "hilink: ... and its errors are no data: no SIM cache, no session kept, every modem value null (wlogin1, wlogin2)":
        hl_files["wlogin1"] == [] and hl_files["wlogin2"] == []
        and all(lte(hlp[t], "lte_connected", "lte_sim_state", "lte_rsrp", "lte_carrier") == [None] * 4 for t in ("wlogin1", "wlogin2")),
    "hilink: an operator answer that is an error is not cached - null, and asked again the next run (wnoplmn1, wnoplmn2)":
        hl_calls.get("wnoplmn1") == hl_expect("monitoring/status", "pin/status", "device/signal", "net/current-plmn")
        and hl_calls.get("wnoplmn2") == hl_expect("monitoring/status", "device/signal", "net/current-plmn")
        and hl_files["wnoplmn2"] == ["hilink-pin.cache"]
        and lte(hlp["wnoplmn2"], "lte_carrier", "lte_rsrp", "lte_sim_state") == [None, -85, "ready"],
    "hilink: an answer cut short (no </response>) is not cached - pin and operator are asked again the next run (wcut1, wcut2)":
        hl_calls.get("wcut1") == hl_expect("monitoring/status", "pin/status", "device/signal", "net/current-plmn")
        and hl_calls.get("wcut2") == hl_calls.get("wcut1")
        and hl_files["wcut1"] == [] and hl_files["wcut2"] == [],
    "hilink: ... while what is whole in it is still read (wcut1, wcut2)":
        all(lte(hlp[t], "lte_connected", "lte_sim_state", "lte_sim_pin_left", "lte_carrier", "lte_rsrp") == [True, "ready", 3, "T-Mobile CZ", -85]
            for t in ("wcut1", "wcut2")),
    "hilink: a modem that answers nothing costs one request, and every value it would give is null (wdead)":
        hl_calls.get("wdead") == hl_expect("monitoring/status")
        and lte(hlp["wdead"], "lte_connected", "lte_rsrp", "lte_up") == [None, None, True],
    "hilink: the session and the token are in no log, payload or other file the runs leave": hl_secret_files == [],
})
# A value that is no JSON number is null on its own (wnum1, wjnum). 0.1.13
# kept 0-9 . - from anywhere in the modem's text and let 007, 1. and 1.2.3
# through; json refuses each of them as the server does, and with one of them
# the whole minute report was lost. strict() is that json: NaN and Infinity,
# which Python takes by default, are refused too.
def strict(name):
    def no_constant(c):
        raise ValueError(c)
    try:
        return json.load(open(f"{out}/{name}.json"), parse_constant=no_constant)
    except (FileNotFoundError, ValueError):
        return None
wnum1 = strict("wnum1")
WJNUM = ("u[0]=y u[10]=y u[123456789012345678]=y u[]=n u[007]=n u[08]=n u[1.2.3]=n u[-5]=n u[1234567890123456789]=n"
         " j[0]=y j[-0]=y j[7]=y j[-95]=y j[12.5]=y j[-10.0]=y j[0.05]=y j[1234567]=y"
         " j[]=n j[-]=n j[--]=n j[007]=n j[01]=n j[00.5]=n j[1.]=n j[-1.]=n j[.5]=n j[-.5]=n j[1.2.3]=n"
         " j[-95-97]=n j[0x1A2B]=n j[1e5]=n j[inf]=n j[nan]=n j[0123]=n j[1 2]=n"
         " x[-85dBm]=-85 x[-6.0dB]=-6.0 x[&gt;=-51dBm]=-51 x[&lt;=-140dBm]=-140 x[-95 dBm]=-95 x[ -85dBm ]=-85"
         " x[-95dBm/-97dBm]=null x[0x1A2B3C]=null x[1234ABCD]=null x[007]=null x[12.]=null x[Unknown]=null x[N/A]=null x[]=null")
checks.update({
    "number: a modem that garbles its numbers no longer voids the report - the payload is JSON the server takes (wnum1)":
        wnum1 is not None and all(v != "null" for v in wnum1.values()),
    "number: two RSRP values, 1.2.3, 007, a hex PCI and codes with a leading zero are each null (wnum1)":
        lte(wnum1, "lte_rsrp", "lte_rsrq", "lte_sinr", "lte_pci",
            "lte_conn_code", "lte_service_code", "lte_sim_pin_left") == [None] * 7,
    "number: ... while RSSI's bound >=-51dBm keeps its -51, and the plain codes and the rest of the modem's answer stay (wnum1)":
        lte(wnum1, "lte_rssi", "lte_sim_status_code", "lte_sim_code", "lte_sim_state", "lte_band", "lte_plmn", "lte_carrier")
        == [-51, 1, 257, "ready", "B20", "23001", "T-Mobile CZ"],
    "number: connection code 0901 is not 901 - the registration is unknown, not connected (wnum1)":
        lte(wnum1, "lte_connected") == [None],
    "number: bk_uint, bk_jnum and bk_xml_num on busybox ash - JSON's grammar, dB or dBm after the number, anything else null (wjnum)":
        " ".join((text("wjnum.txt") or "").split()) == WJNUM and err("wjnum") == "",
})
# The cfg's integers (wcfg1..5, wcfgu). 0.1.13 read a leading 0 as octal:
# 08 and SMART 090 ended the run (no payload), 024 went out as a bare 024
# that json refuses like the server does (maybe() is None), and 0 asked the
# modem for the operator every run.
wcfg = {n: maybe(f"wcfg{n}") for n in "12345"}
def heavy(n):
    return None if wcfg[n] is None else wcfg[n].get("heavy_op_interval_hours")
def plmn_asked(tag):
    return any(c.endswith("net/current-plmn") for c in hl_calls.get(tag) or [])
def cfg_ended(tag):
    """busybox's words for an octal number in $(( )) and a long one in `[`."""
    return re.search(r"arithmetic|out of range", err(tag)) is not None
WCFGU = ("[08]=8 [024]=24 [0]=1 [000]=1 [1]=1 [168]=168 [169]=168 [999999999]=168 [000000000008]=8"
         " [99999999999999999999]=168 []=24 [abc]=24 [-1]=24 [7.5]=24 smart[090]=90 timeout[010]=10")
checks.update({
    "cfg: HEAVY_OP_INTERVAL_HOURS=08 is 8 h, not an octal error that ends the run before its first log line (wcfg1)":
        heavy("1") == 8 and not cfg_ended("wcfg1"),
    "cfg: 024 is 24 h and goes out as a plain 24 - a bare 024 made the server refuse every report (wcfg2)":
        heavy("2") == 24 and '"heavy_op_interval_hours": 24,' in (text("wcfg2.json") or ""),
    "cfg: 0 is 1 h, no longer every minute - the cold run asks for the operator, the next one has it cached (wcfg3, wcfg4)":
        heavy("3") == heavy("4") == 1 and plmn_asked("wcfg3") and not plmn_asked("wcfg4")
        and hl_calls.get("wcfg4") == hl_expect("monitoring/status", "device/signal"),
    "cfg: SMART 090 and 010 in the cfg and 20 digits from the environment do not end the run, the interval is 168 h (wcfg5)":
        heavy("5") == 168 and not cfg_ended("wcfg5"),
    "cfg: bk_cfg_uint on busybox ash - a leading 0 is decimal, 0 is the floor, more than 9 digits the ceiling, junk the default (wcfgu)":
        " ".join((text("wcfgu.txt") or "").split()) == WCFGU and err("wcfgu") == "",
})
# --register's token file (wreg1). 0.1.13 opened /tmp/status-agent-register.$$
# with a plain `>`: a file another user had made under a guessed PID kept its
# owner and mode, and that user read the token. The modes are read in the
# container, where they are still root's (see the end of run-in-container.sh).
# The wget's parent is the agent, and the suffix must not be its PID: a
# six-digit $$ fits the name pattern as well as mktemp's characters do.
wreg_wget = (text("wreg1_wget.txt") or "").splitlines()
wreg_cfg = (text("wreg1_cfg.txt") or "").splitlines()
wreg_name = re.fullmatch(r"file /tmp/status-agent-register\.([A-Za-z0-9]{6})", wreg_wget[0]) if wreg_wget else None
wreg_ppid = re.fullmatch(r"ppid ([0-9]+)", wreg_wget[3]) if len(wreg_wget) == 4 else None
checks.update({
    "register: the token goes out from a file mktemp made - a name nobody can guess, 0600, the body in it and not in argv (wreg1)":
        wreg_name is not None and wreg_ppid is not None and wreg_name.group(1) != wreg_ppid.group(1)
        and wreg_wget[1:3] == ["-rw-------", "body"],
    "register: ... nothing of it is left in /tmp, and the key is in the cfg next to the agent, 0600 (wreg1)":
        text("wreg1_left.txt") == "" and wreg_cfg == ["-rw-------", 'API_URL="http://localhost:9/"', 'AGENT_KEY="K"']
        and "OK: Router zaregistrovan" in (text("wreg1.txt") or "") and err("wreg1") == "",
})
# What went to syslog: bin/logger writes "TAG: MESSAGE" per call to
# logger.log, and the runs that are checked file theirs by "# TAG" lines.
sys_lines = by_run("logger.log")
wst_state = [text(f"wst{n}_state.txt") for n in (1, 2, 3)]
SYS_QUIET = ("wlte1", "wlte2", "whl1", "whl2", "whl3", "whl4", "whl5", "wlogin2", "wnoplmn1", "wnoplmn2", "wcut1", "wcut2", "wst1")
r4_sys = sys_lines.get("r4") or []
r4_term = re.fullmatch(r"bk-agent: SMART: smartctl /dev/sde \(PID (\d+)\) neskoncil za 10 s, posilam TERM\.", r4_sys[0]) if r4_sys else None
r4_kill = re.fullmatch(r"bk-agent: SMART: smartctl /dev/sde \(PID (\d+)\) ignoruje TERM, posilam KILL\.", r4_sys[1]) if len(r4_sys) > 1 else None
wt5_sys = sys_lines.get("wtake5") or []
# wtake9: logger never returns (BK_STUB_LOGGER=hang files "PID TAG: MESSAGE"
# in logger_hung.log instead of logger.log).
wt9 = maybe("wtake9")
wt9_procs = procs("wtake9_procs.txt")
wt9_claim = wt9_procs.get("claim_cs", "")
wt9_hung = (text("logger_hung.log") or "").splitlines()
wt9_left = (text("wtake9_loggers.txt") or "").splitlines()
checks.update({
    "syslog: a modem that goes silent and answers again is exactly 2 lines, under the tag bk-agent (wst1..3)":
        [sys_lines.get(t) for t in ("wst1", "wst2", "wst3")] == [
            [], ["bk-agent: HiLink modem (lo) neodpovida: signal, SIM a operator zustanou prazdne."],
            ["bk-agent: HiLink modem (lo) zase odpovida."]],
    "syslog: ... and hilink.state is written only by a change - none while the modem answers, silent, then ok (wst1..3)":
        wst_state == ["none", "silent", "ok"],
    "syslog: an error code is one line, the same error the next run none (wlogin1, wlogin2)":
        sys_lines.get("wlogin1") == ["bk-agent: HiLink modem (lo) odpovida chybou 100003: signal, SIM a operator zustanou prazdne."]
        and sys_lines.get("wlogin2") == [],
    "syslog: a modem that answers - with a session, from the cache, cut short, or refusing only the operator - and one not asked (LTE_API=off) write nothing":
        all(sys_lines.get(t) == [] for t in SYS_QUIET),
    "syslog: a modem that answers nothing at all is one line (wdead)":
        sys_lines.get("wdead") == ["bk-agent: HiLink modem (lo) neodpovida: signal, SIM a operator zustanou prazdne."],
    "syslog: no line carries an address, a MAC, the session or the token":
        not any(re.search(r"\d+\.\d+\.\d+\.\d+|([0-9a-fA-F]{2}:){5}|stub-ses|stub-tok|SessionID", line)
                for lines in sys_lines.values() for line in lines),
    "syslog: taking over a wedged run is one line, the agent log keeps its own (wtake1)":
        len(sys_lines.get("wtake1") or []) == 1
        and re.fullmatch(r"bk-agent: Predchozi beh \(PID \d+\) drzi zamek 400 s, ukoncuji ho\.", sys_lines["wtake1"][0]) is not None
        and "ukoncuji ho" in err("wtake1"),
    "syslog: a holder that survives SIGKILL is named by its comm and wchan, read without its cmdline (wtake5)":
        len(wt5_sys) == 2 and "drzi zamek 400 s, ukoncuji ho" in wt5_sys[0]
        and re.fullmatch(r"bk-agent: Predchozi beh \(PID 1\) nejde ukoncit ani SIGKILL \(zustava PID 1, comm sh, wchan [A-Za-z0-9_.+:?-]+\), tento koncim\.", wt5_sys[1]) is not None,
    "syslog: the SMART watchdog writes TERM, then KILL, each with the disk, the seconds and the PID (r4)":
        len(r4_sys) == 2 and r4_term is not None and r4_kill is not None and r4_term.group(1) == r4_kill.group(1),
    "syslog: a syslog that takes nothing does not hold up a takeover - the holder and its child are killed, the run has the lock within 15 s and reports (wtake9)":
        wt9_procs.get("holder") in ("gone", "Z") and wt9_procs.get("child") in ("gone", "Z")
        and wt9_procs.get("lock") == "run" and wt9_claim.isdigit() and int(wt9_claim) <= 1500
        and wt9_procs.get("end") == "done" and killed(wt9) == [0, 0, 1],
    "syslog: ... its line went to a logger that never returned, which the run killed after a second and left nothing of, and the agent log says so (wtake9)":
        len(wt9_hung) == 1
        and re.fullmatch(r"\d+ bk-agent: Predchozi beh \(PID \d+\) drzi zamek 400 s, ukoncuji ho\.", wt9_hung[0]) is not None
        and len(wt9_left) == 1 and wt9_left[0].split()[0] in ("gone", "Z") and sys_lines.get("wtake9") == []
        and "ukoncuji ho" in err("wtake9") and "Syslog radek do 1 s neprevzal" in err("wtake9"),
})

# Checks written down before the collector that can pass them: the stubs
# already serve the real router, the Wi-Fi block of the agent is still the
# 0.1.6 one. A pending check does not fail the run, but one that PASSES does,
# so the list empties itself as the work lands and cannot go stale. It must be
# empty before a release: BK_E2E_STRICT=1 turns every pending check into a
# failure.
PENDING = set() if os.environ.get("BK_E2E_STRICT") == "1" else set()
unknown = PENDING - set(checks)
failed = [k for k, v in checks.items() if (k in PENDING) == bool(v)] + sorted(unknown)
for k, v in checks.items():
    if k in PENDING:
        print(("FAIL " if v else "todo "), k, "(passes now - take it off PENDING)" if v else "(pending)")
    else:
        print(("ok   " if v else "FAIL "), k)
for k in sorted(unknown):
    print("FAIL  PENDING names a check that does not exist:", k)
todo = len([k for k in PENDING if k in checks and not checks[k]])
print(f"{len(checks) - len(failed) - todo}/{len(checks) - todo} passed" + (f", {todo} pending" if todo else ""))
sys.exit(1 if failed else 0)
