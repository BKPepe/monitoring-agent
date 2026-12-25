#!/usr/bin/env python3
"""Asserts on the dry-run payloads of agent.sh and agent.py (two runs each)."""
import json
import os
import sys

out = sys.argv[1]
failed = []


def check(label, cond):
    print(("ok   " if cond else "FAIL "), label)
    if not cond:
        failed.append(label)


for kind in ("sh", "py"):
    r1 = json.load(open(f"{out}/{kind}1.json"))
    r2 = json.load(open(f"{out}/{kind}2.json"))
    check(f"{kind}: first run has no CPU delta to report (null, not 0.0)", r1["cpu"] is None and r1["net"] is None)
    check(f"{kind}: second run measures CPU, RAM, disk", all(isinstance(r2[k], (int, float)) for k in ("cpu", "ram", "hdd")))
    check(f"{kind}: counters delta on the second run", isinstance(r2["fork_rate"], int) and isinstance(r2["net"], (int, float)))
    check(f"{kind}: unmeasured tools are null, not false/0", r2["tailscale_up"] is None and r2["zerotier_networks"] is None and r2["ups_status"] is None)
    check(f"{kind}: no value is the string 'null'", all(v != "null" for v in r2.values()))
    check(f"{kind}: process list and top lists present", isinstance(r2["processes"], list) and r2["processes"] and isinstance(r2["top_ram_processes"], list) and r2["top_ram_processes"])
    check(f"{kind}: version reported", isinstance(r2.get("version"), str) and r2["version"] != "")
    check(f"{kind}: uptime and boot_time consistent", isinstance(r2["uptime"], int) and isinstance(r2["boot_time"], int))
    check(f"{kind}: only what the server's own settings list is offered for a restart",
          "restart_services" in r1 and r1["restart_services"] is None
          and r2["restart_services"] == [{"name": "teamspeak", "state": "active"}, {"name": "nginx", "state": "missing"}])
    check(f"{kind}: how the disks are mounted", r2["filesystems"] is not None and all(isinstance(fs["ro"], bool) for fs in r2["filesystems"]))
    check(f"{kind}: without systemd nothing is known of its units", "failed_units" in r2 and r2["failed_units"] is None)
    check(f"{kind}: the run itself: how long, what the one before cost, what time it is",
          r1["agent_prev_cpu_ms"] is None and r2["agent_prev_cpu_ms"] > 0 and r2["agent_run_ms"] > 0 and abs(r2["agent_time"] - r2["boot_time"] - r2["uptime"]) < 60)
    # The image comes without package lists and without systemd, and apt
    # answers "nothing to do" there: that is not zero updates.
    check(f"{kind}: without package lists nothing is known of the updates",
          r2.get("updates") == {"manager": "apt", "pending": None, "security": None, "listed_at": None, "auto": None})

# TeamSpeak, asked over each transport the agents have.
for kind, label in (("sh2", "bash agent via python3"), ("sh3", "bash agent via nc"), ("py2", "python agent")):
    servers = json.load(open(f"{out}/{kind}.json")).get("teamspeak_servers") or []
    first = servers[0] if servers else {}
    check(
        f"teamspeak: {label} reads the virtual server",
        first.get("port") == 9987 and first.get("clients_online") == 7 and first.get("clients_max") == 32,
    )
    check(f"teamspeak: {label} decodes the escaped name", first.get("name") == "Blood Kings")

# A stopped virtual server is left out, not stored as 0/0 (R81); without the
# serverlist permission the per-port fallback still reads the server (R246).
for kind, label in (("sh", "bash agent via python3"), ("shnc", "bash agent via nc"), ("py", "python agent")):
    for mode in ("offline", "denied"):
        servers = json.load(open(f"{out}/{kind}_ts3_{mode}.json")).get("teamspeak_servers") or []
        # agent.py asks serverlist only: without the permission it has none.
        want = [] if (kind, mode) == ("py", "denied") else [(9987, 7, 32)]
        check(f"teamspeak {mode}: {label} lists {'nothing' if not want else 'only the running server, 7/32'}",
              [(s.get("port"), s.get("clients_online"), s.get("clients_max")) for s in servers] == want)

# cron's bare environment (env -i PATH=/usr/bin:/bin) against an ordinary
# run: the agents add the sbin directories themselves, so what one measures
# the other measures too. zerotier-cli is a stub in /usr/sbin.
for kind in ("sh", "py"):
    ri = json.load(open(f"{out}/cron_{kind}_i.json"))
    rc = json.load(open(f"{out}/cron_{kind}_c.json"))
    check(f"{kind}: a tool in /usr/sbin is found under cron's PATH", ri.get("zerotier_networks") == 1 and rc.get("zerotier_networks") == 1)
    measured = {k for k, v in ri.items() if v is not None}
    lost = sorted(k for k in measured if rc.get(k) is None)
    check(f"{kind}: everything measured in an ordinary run is measured under cron's env{' (lost: ' + ', '.join(lost) + ')' if lost else ''}", not lost)

# A fractional battery charge is a percentage, not ten times one.
for kind in ("sh", "py"):
    ups = json.load(open(f"{out}/{kind}_ups.json"))
    check(f"{kind}: UPS charge 99.5 is 99 %, status OL", ups.get("ups_battery_pct") == 99 and ups.get("ups_status") == "OL")

# A network disk whose server is gone kept the run waiting for ever, with the
# lock that turns the next runs away.
def load(name):
    text = open(f"{out}/{name}").read()
    return json.loads(text) if text.startswith("{") else {}


hang, after = load("sh_hang.json"), load("sh_hang_next.json")
secs = int(open(f"{out}/sh_hang.secs").read())
mounts = [f["mount"] for f in json.load(open(f"{out}/sh2.json"))["filesystems"]]
check(f"sh: a df that never answers costs the run seconds, not its report ({secs} s)",
      5 <= secs < 30 and isinstance(hang.get("hdd"), (int, float)) and isinstance(hang.get("inode_usage"), (int, float)))
check(f"sh: and the machine's own disks are in it ({', '.join(mounts)})",
      bool(mounts) and [f["mount"] for f in hang.get("filesystems") or []] == mounts)
check("sh: the log says that the list is not whole", "df neodpovedel do 5 s" in open(f"{out}/sh_hang.err").read())
check("sh: what a killed run left behind does not turn the next one away",
      os.path.exists(f"{out}/sh_hang.left") and isinstance(after.get("hdd"), (int, float)))

# I/O accounting is the kernel's, not the user's: the same answer as root.
nonroot = json.load(open(f"{out}/sh_nonroot.json"))
check("sh: io_accounting as an ordinary user is root's answer",
      nonroot.get("io_accounting") == json.load(open(f"{out}/sh2.json")).get("io_accounting"))

sh2 = json.load(open(f"{out}/sh2.json"))
top = sh2["top_cpu_processes"]
# A share of the whole machine: `yes` keeps one core busy, so 100 % / cores,
# with room for the scheduler.
ncpu = max(1, int(open(f"{out}/nproc.txt").read().strip() or 1))
check(f"sh: the busy `yes` tops the CPU ranking as a share of {ncpu} cores",
      bool(top) and top[0]["name"] == "yes" and 50 / ncpu <= top[0]["cpu"] <= 100 / ncpu + 5)
pytop = json.load(open(f"{out}/py2.json"))["top_cpu_processes"]
check(f"py: the busy `yes` tops the CPU ranking as a share of {ncpu} cores",
      bool(pytop) and pytop[0]["name"] == "yes" and 50 / ncpu <= pytop[0]["cpu"] <= 100 / ncpu + 5)
check("sh: the first run has no CPU ranking to compare with, null and not empty", json.load(open(f"{out}/sh1.json"))["top_cpu_processes"] is None)
check("sh: top entries carry both cpu and ram_mb", all("cpu" in p and "ram_mb" in p for p in top))
print(f"{'all passed' if not failed else str(len(failed)) + ' failed'}")
sys.exit(1 if failed else 0)
