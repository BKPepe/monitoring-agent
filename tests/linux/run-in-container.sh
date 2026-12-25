#!/bin/bash
# Runs inside the Debian container (see ../run_linux_e2e.sh): each agent
# twice, the second run under a busy `yes` so the CPU ranking has something
# to rank. --dry-run prints the payload and needs no key.
set -e
cp /work/agent/agent.sh /work/agent/agent.py /agent/
cp /harness/fake_ts3.py /agent/fake_ts3.py
cd /agent

# A stand-in TeamSpeak ServerQuery on 10011. Both Linux agents ask it, and
# until now nothing ever exercised that code at all - agent.sh talked to it
# over bash's socket redirection, which a hosting malware scanner treated as
# a reverse shell and quarantined the whole agent for.
python3 /agent/fake_ts3.py &
ts3_pid=$!
sleep 1
# The busy `yes` runs through both runs: a process's CPU is its ticks between
# two runs, so the ranking has it only when the first run saw it too.
nproc > /work/out/nproc.txt
yes > /dev/null & yp=$!
bash agent.sh --dry-run > /work/out/sh1.json 2>/work/out/sh1.err
python3 agent.py --dry-run > /work/out/py1.json 2>/work/out/py1.err
sleep 3
# In the second runs the server's settings allow the restart of two services,
# and it has one of them.
printf '#!/bin/sh\n[ "$1" = status ]\n' > /etc/init.d/teamspeak
chmod +x /etc/init.d/teamspeak
export STATUS_REMOTE_ACTIONS_ENABLED=1 STATUS_RESTART_SERVICES="teamspeak, nginx"
bash agent.sh --dry-run > /work/out/sh2.json 2>/work/out/sh2.err
python3 agent.py --dry-run > /work/out/py2.json 2>/work/out/py2.err
unset STATUS_REMOTE_ACTIONS_ENABLED STATUS_RESTART_SERVICES
rm /etc/init.d/teamspeak
kill "$yp"

# The same query once more with python3 made unusable, so the nc fallback is
# the one answering. Without this the second transport would ship untested.
# (The agents append the system directories to PATH only when missing, so a
# directory put first still wins.)
mkdir -p /agent/nopython
printf '#!/bin/sh\nexit 1\n' > /agent/nopython/python3
chmod +x /agent/nopython/python3
PATH="/agent/nopython:$PATH" bash agent.sh --dry-run > /work/out/sh3.json 2>/work/out/sh3.err

kill "$ts3_pid" 2>/dev/null || true

# A stopped virtual server carries no client counts (R81), and without the
# permission for serverlist the agents ask each port with "use port=N" and
# "serverinfo", which answers only after the "use" line's own ok (R246).
for mode in offline denied; do
    BK_FAKE_TS3_MODE=$mode python3 /agent/fake_ts3.py & ts3_pid=$!
    sleep 1
    bash agent.sh --dry-run > "/work/out/sh_ts3_$mode.json" 2>"/work/out/sh_ts3_$mode.err"
    PATH="/agent/nopython:$PATH" bash agent.sh --dry-run > "/work/out/shnc_ts3_$mode.json" 2>"/work/out/shnc_ts3_$mode.err"
    python3 agent.py --dry-run > "/work/out/py_ts3_$mode.json" 2>"/work/out/py_ts3_$mode.err"
    kill "$ts3_pid" 2>/dev/null || true
    wait "$ts3_pid" 2>/dev/null || true
done

if grep -qi traceback /work/out/py1.err /work/out/py2.err; then cat /work/out/py2.err >&2; exit 1; fi

# cron's environment: PATH=/usr/bin:/bin and nothing else. A tool in an sbin
# directory - here a stand-in zerotier-cli, which Debian installs in
# /usr/sbin - has to be found there too, or every cron run reports null for
# what the manual test measured. Fresh directories, so both runs are first
# runs and compare like with like.
printf '#!/bin/sh\necho "200 listnetworks 8056c2e21c000001 home 02:aa:bb:cc:dd:ee OK PRIVATE ztabc 10.147.17.5/24"\n' > /usr/sbin/zerotier-cli
chmod +x /usr/sbin/zerotier-cli
for mode in i c; do
    mkdir -p "/cron/$mode"
    cp agent.sh agent.py "/cron/$mode/"
done
bash /cron/i/agent.sh --dry-run > /work/out/cron_sh_i.json 2>/work/out/cron_sh_i.err
env -i PATH=/usr/bin:/bin HOME=/root bash /cron/c/agent.sh --dry-run > /work/out/cron_sh_c.json 2>/work/out/cron_sh_c.err
python3 /cron/i/agent.py --dry-run > /work/out/cron_py_i.json 2>/work/out/cron_py_i.err
env -i PATH=/usr/bin:/bin HOME=/root python3 /cron/c/agent.py --dry-run > /work/out/cron_py_c.json 2>/work/out/cron_py_c.err
rm -f /usr/sbin/zerotier-cli

# A NUT server with a fractional charge: "99.5" lost its point and read 995 %.
mkdir -p /ups/bin
printf '#!/bin/sh\ncase "$1" in -l) echo myups ;; *) printf "battery.charge: 99.5\\nups.status: OL\\n" ;; esac\n' > /ups/bin/upsc
chmod +x /ups/bin/upsc
PATH="/ups/bin:$PATH" bash agent.sh --dry-run > /work/out/sh_ups.json 2>/work/out/sh_ups.err
PATH="/ups/bin:$PATH" python3 agent.py --dry-run > /work/out/py_ups.json 2>/work/out/py_ups.err

# A network disk whose server is gone: df never answers for the whole list,
# only for a path or the local disks. The run ends in time and with them.
mkdir -p /hang/bin
printf '#!/bin/sh\ncase "$*" in *l|*/) exec %s "$@" ;; esac\nexec sleep 300\n' "$(command -v df)" > /hang/bin/df
chmod +x /hang/bin/df
SECONDS=0
PATH="/hang/bin:$PATH" timeout 60 bash agent.sh --dry-run > /work/out/sh_hang.json 2>/work/out/sh_hang.err || true
echo "$SECONDS" > /work/out/sh_hang.secs
# Killed while df hangs. What is left of that run must not hold the lock, so
# the next one starts at once.
PATH="/hang/bin:$PATH" bash agent.sh --dry-run > /dev/null 2>&1 & first=$!
for _ in $(seq 1 100); do pgrep -f 'sleep 300' > /dev/null && break; sleep 0.1; done
kill -9 "$first" 2>/dev/null; wait "$first" 2>/dev/null || true
pgrep -f 'sleep 300' > /dev/null && echo yes > /work/out/sh_hang.left
bash agent.sh --dry-run > /work/out/sh_hang_next.json 2>/work/out/sh_hang_next.err

# A run as an ordinary user: /proc/1/io is root's alone, and the agent read
# "the kernel cannot account I/O" from not being able to open it.
mkdir -p /nonroot && cp agent.sh /nonroot/ && chown -R nobody /nonroot
su -s /bin/bash nobody -c "bash /nonroot/agent.sh --dry-run" > /work/out/sh_nonroot.json 2>/work/out/sh_nonroot.err

# agent.sh's functions on their own, on this image's bash and awk.
bash /harness/agent_sh_units.sh /agent/agent.sh > /work/out/sh_units.txt 2>&1 \
    || { cat /work/out/sh_units.txt >&2; exit 1; }
tail -n 1 /work/out/sh_units.txt

# agent.py's unit tests, on this image's Python.
BK_AGENT_PY=/agent/agent.py python3 -m unittest discover -s /work/tests -p 'test_agent_py.py' > /work/out/py_unit.txt 2>&1 \
    || { cat /work/out/py_unit.txt >&2; exit 1; }
tail -n 3 /work/out/py_unit.txt

# Remote actions, --selfcheck, self-update and rollback against a fake server.
bash /harness/run-security-cases.sh
