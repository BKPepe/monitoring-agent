#!/bin/sh
# Runs inside the busybox container (see ../run_openwrt_e2e.sh). The router
# tools the agent shells out to are replaced by the canned stubs in bin/, so
# every parser in agent_openwrt.sh sees realistic output and the payload can
# be asserted field by field. /sys and /proc are replaced too, where the agent
# reads them through its dry-run seam: mkroot.sh builds the owner's Turris
# Omnia plus one synthetic device per parser branch the Omnia cannot show.
#
# The payload runs (every run is a dry run, nothing is ever POSTed):
#   r1   first run: no deltas, no caches
#   r2   11 s later: the disks, /proc/stat, the conntrack counters, the uptime
#        and the WAN byte counters all moved, and the log is oversized
#   r2b  what the work started behind r2's payload has found, and a run in
#        which nothing at all moved since the one before it
#   r3   a bare access point: no netifd interface, no hostapd_cli, smartctl,
#        iw, and no conntrack file either
#   r4   the router with eMMC, and a smartctl that ignores TERM
#   r5   a SMART lock held by a live process
# Then, on a clean private directory, the scenario runs - wpppoe and wwalk1..5
# (one branch of the WAN walk each), wsmart, wlock, wspeed*/wack* (where the
# speedtest results come from and what a 200 really acknowledges), wupl1..7
# (which uplink carried a speedtest), wpath1..13 (the path the packets take,
# the port's MIB split and the SFP module), wfw1..3 (what "the firewall is up"
# is read from), wdns1/wdns3 (the DNS probe's exit status), wresf with
# wres1..14 (whom the resolver asks, and is that encrypted), wrun1..7 (the
# run's own clock and the runs that produced no report) and wlog1..9 (the
# masked error lines behind the log count, and who may switch them off),
# wsc1 (which socket counts as a listening port),
# wupd1..15 with wprob1..7, wconf0..2, wlim0..1 and wreb0..5 (the self-update:
# swap, end mark, self-check, direction, probation, rollback, a reboot in the
# probation), wcron0/wcron (a cron PATH without sbin), wlte1..2 (LTE_API),
# wcfg1..5 with wcfgu (the cfg's integers are decimal and clamped), whl1..5,
# wlogin1..2, wnoplmn1..2, wcut1..2 and wdead (the modem's session, what is
# cached of its answers), wnum1 with wjnum (a value that is no JSON number is
# null), wst1..3 (the modem's answer changing, in syslog), wreg1 (the file
# --register sends its token from), wbnd1..10 with wbndl (a tool that
# hangs: killed, skipped once, abandoned while the kernel holds it),
# wrej1..6 (a refused report and the heartbeat after it), wfdb0..6 (the
# forwarding database every 5 minutes) - and the hardening runs
# (runs-g28.sh, remote actions w19_1..18).
set -e
mkdir -p /usr/share/libubox /etc/config /etc/init.d /root/agent /work/out

# The busybox in this image is a defconfig build and carries applets OpenWrt
# does not compile in. Removing them makes the harness answer the question it
# is actually asked: does this run on a ROUTER. `stat` is the one that bit us -
# the log trim silently never ran on any router while the test looked fine
# (OpenWrt: CONFIG_STAT is not set).
rm -f /bin/stat /usr/bin/stat
# Same story: no `timeout` on a router (CONFIG_TIMEOUT is not set), so a
# watchdog built on it would pass here and hang there.
rm -f /bin/timeout /usr/bin/timeout
# Neither is tc an applet of a router image: sqm-scripts brings it, and the
# owner's router does not have it (REAL_FACTS). Without removing busybox's own
# the "no tc, so the queue drops are unknown" case could not be built at all.
rm -f /bin/tc /usr/bin/tc
# OpenWrt has a root-only /var/run tmpfs; the agent keeps its lock and caches there.
mkdir -p /var/run
cp /work/stubs/jshn.sh /usr/share/libubox/jshn.sh
touch /etc/config/mwan3 /etc/config/sqm /etc/config/librespeed /etc/init.d/dnsmasq /etc/init.d/uhttpd
# G20: the weakest of the three signals 0.1.6 accepted, kept alive on purpose.
# It answers "enabled" in EVERY run below, including the ones where no
# firewall rule is in the kernel at all - so a fall-back to it is visible.
printf '#!/bin/sh\n[ "$1" = enabled ] && exit 0\nexit 1\n' > /etc/init.d/firewall
chmod +x /etc/init.d/firewall
cp /work/agent/agent_openwrt.sh /root/agent/agent_openwrt.sh
export PATH="/work/stubs/bin:$PATH"
OUT=/work/out
PRIV=/var/run/status-agent-openwrt
sh /work/stubs/mkroot.sh /tmp/fakeroot > /dev/null
sh /work/stubs/mkroot.sh /tmp/fakeroot-emmc emmc > /dev/null
# /srv went read-only, and so did the USB disk after a fault: ext4 on a new
# kernel says rw and adds emergency_ro. / is mounted twice, the later line is
# the one in use.
cat > /tmp/fakeroot/proc/mounts <<'EOF_MOUNTS'
/dev/sda1 / btrfs ro,noatime 0 0
/dev/sda1 / btrfs rw,noatime,ssd 0 0
/dev/sda1 /srv btrfs ro,noatime 0 0
/dev/sdb1 /mnt/usb\040#1\040"disk" ext4 rw,relatime,errors=remount-ro,emergency_ro 0 0
EOF_MOUNTS
export STATUS_TEST_ROOT=/tmp/fakeroot
# The stubs first: a wrong stub makes every parser check on it wrong too.
sh /work/stubs/selftest.sh
cd /root/agent
# The golden check (../golden.py) takes the payloads from this list, never
# from a glob of out/, which holds kept copies and planted files too:
# `pl TAG` before a run whose TAG.json is a payload, `pl -TAG` before one that
# must print nothing (a lock held, a rollback). Runs to /dev/null are not in it.
pl() { echo "openwrt $1" >> "$OUT/payload_runs.txt"; }
# run TAG: one dry run; afterwards the disk caches as that run left them.
run() {
    pl "$1"
    sh agent_openwrt.sh --dry-run > "$OUT/$1.json" 2> "$OUT/e${1#r}.txt"
    for _f in smart.cache disks.static; do
        cp "$PRIV/$_f" "$OUT/$1_$_f" 2>/dev/null || true
    done
}
stub_off() { for _s; do mv "/work/stubs/bin/$_s" "/work/stubs/$_s.off"; done; }
stub_on() { for _s; do mv "/work/stubs/$_s.off" "/work/stubs/bin/$_s"; done; }

# --- librespeed results ------------------------------------------------------
# Where they land is a uci option, not a constant: reForis and the cron
# wrapper both honour librespeed.client.data_dir. The stub answers /srv/speed,
# and /tmp/librespeed-data - the hard-coded default of 0.1.6 - holds a file
# that NO run reading uci may ever send.
#
# The addresses in these fixtures are from the documentation ranges of
# RFC 5737; nothing here belongs to the owner. They are in the files on
# purpose: "the client block never leaves the router" is only provable when
# there is something to leak.
speed_file() {
    mkdir -p "$1/2026-09"
    cat > "$1/2026-09/$2.json"
}
mkdir -p /srv/speed
# A run that failed: no speed anywhere, so it is not an item at all.
speed_file /srv/speed "2026-09-20T05:10:00+02:00" <<'M'
{"timestamp":"2026-09-20T05:10:00.000000000+02:00","error":"connection reset by peer"}
M
# The Go client, and the result that W01 destroyed: 1850.23 Mbit/s became
# 0.0148 because "more than 1000 must be bytes per second".
speed_file /srv/speed "2026-09-20T05:23:41+02:00" <<'M'
[{"timestamp":"2026-09-20T05:23:41.123456789+02:00","server":{"name":"Prague, Czech Republic (CESNET)","url":"https://speed.example/backend/empty.php?id=42"},"client":{"ip":"198.51.100.5","hostname":"host.example","region":"","country":"CZ","org":"AS64496 Example ISP"},"bytes_sent":1692000000,"bytes_received":2531000000,"ping":2.1,"jitter":0.3,"upload":902.4,"download":1850.23,"share":"https://speed.example/results/1234.png"}]
M
# The owner's own Rust port. Only it writes a "tls" block, which is the one
# piece of evidence in the file about which tool wrote it.
speed_file /srv/speed "2026-09-20T05:41:02+02:00" <<'M'
[{"timestamp":"2026-09-20T05:41:02.000000000+02:00","server":{"name":"Praha (CESNET)","url":"https://speed.example/backend/"},"client":{"ip":"198.51.100.5","org":"AS64496 Example ISP"},"bytes_sent":900000000,"bytes_received":1200000000,"ping":3.4,"jitter":0.6,"upload":410.5,"download":880.75,"share":"","tls":{"version":"TLS1.3","cipher":"TLS_AES_128_GCM_SHA256"}}]
M
# A half-finished measurement: the download is there, the upload is not.
speed_file /srv/speed "2026-09-20T06:02:00+02:00" <<'M'
[{"timestamp":"2026-09-20T06:02:00.000000000+02:00","server":{"name":"Brno"},"bytes_received":500000000,"ping":5.0,"jitter":1.2,"download":120.5}]
M
# The hard-coded default directory. Only a run whose uci cannot answer may
# ever send this one.
speed_file /tmp/librespeed-data "2019-01-01T00:00:00+01:00" <<'M'
[{"timestamp":"2019-01-01T00:00:00.000000000+01:00","server":{"name":"Fallback"},"bytes_sent":1,"bytes_received":2,"ping":9.9,"jitter":9.9,"upload":1.5,"download":2.5}]
M
# 60 results in one directory: at most 50 leave per report, and the OLDEST
# first - a router that was offline for a week catches up in order instead of
# sending a payload the ingest would shed.
mkdir -p /srv/speed60/2026-09
_i=1
while [ $_i -le 60 ]; do
    _h=$(( (_i - 1) / 60 + 1 ))
    _m=$(( (_i - 1) % 60 ))
    [ $_m -lt 10 ] && _m="0$_m"
    printf '[{"timestamp":"2026-09-19T0%s:%s:00.000000000+02:00","server":{"name":"S%s"},"bytes_sent":1000,"bytes_received":2000,"ping":1.0,"jitter":0.1,"upload":10.0,"download":%s.0}]\n' \
        "$_h" "$_m" "$_i" "$_i" > "/srv/speed60/2026-09/2026-09-19T0$_h:$_m:00+02:00.json"
    _i=$((_i + 1))
done
# The payload runs leave ethtool out: "no ethtool" is the null path, and it
# has to be pinned somewhere. The owner's router does have it (Turris OS
# ships the small ethtool, and its ring drops reach the server), so the wpath
# runs below put it back to prove the parser.
stub_off ethtool

run r1
# 11 s, not 2: the second survey sample is +12,000 ms of channel time, and the
# agent believes a delta only if that much wall clock has really passed. The
# gate is never loosened for the test, and there is no fake clock.
sleep 11
cp /tmp/fakeroot/proc/diskstats.2 /tmp/fakeroot/proc/diskstats
# The same 11 s in the fake root: the second /proc/stat sample (core 0 drowning
# in softirq), the busy conntrack counters, an uptime 11.00 s later - the rate
# is measured against THAT, not against the clock - and 15.4 MB received plus
# 2.2 MB sent on the WAN device of the default stub answers.
cp /tmp/fakeroot/proc/stat.2 /tmp/fakeroot/proc/stat
cp /tmp/fakeroot/proc/net/stat/nf_conntrack.2 /tmp/fakeroot/proc/net/stat/nf_conntrack
echo "1011.00 1522.00" > /tmp/fakeroot/proc/uptime
echo 15400000 > /tmp/fakeroot/sys/class/net/eth0/statistics/rx_bytes
echo 2200000 > /tmp/fakeroot/sys/class/net/eth0/statistics/tx_bytes
# A log well over the 64 KB ceiling, so the next run has to trim it. Written
# before the second run because the trim happens on the first log line.
head -c 200000 /dev/zero | tr "\\0" "x" > /tmp/status-agent-openwrt.log
run r2
wc -c < /tmp/status-agent-openwrt.log | tr -cd "0-9" > $OUT/logsize.txt
run r2b
# hostapd-utils, smartmontools and iw are optional packages.
stub_off hostapd_cli smartctl iw
# (a subshell with export: an assignment in front of a FUNCTION call is not
# exported by every shell)
# A kernel without conntrack accounting: the three event counters must come
# back null, not as the zeros of a table nobody could read.
mv /tmp/fakeroot/proc/net/stat/nf_conntrack /tmp/fakeroot/proc/net/stat/nf_conntrack.off
( export BK_STUB_NO_WAN=1; run r3 )
mv /tmp/fakeroot/proc/net/stat/nf_conntrack.off /tmp/fakeroot/proc/net/stat/nf_conntrack
stub_on hostapd_cli smartctl iw
if [ -d /tmp/status-agent-openwrt.lock ]; then echo "lock directory left behind" >&2; exit 1; fi
# 10 s is the floor of the timeout's clamp: sde's smartctl sleeps through it.
echo "SMART_TIMEOUT_SEC=10" > /root/agent/agent_openwrt.cfg
# Its syslog lines (bin/logger) are filed between "# r4" and "# end".
echo "# r4" >> $OUT/logger.log
( export STATUS_TEST_ROOT=/tmp/fakeroot-emmc; run r4 )
echo "# end" >> $OUT/logger.log
# sde's smartctl ignores TERM (the ignore survives its `exec`), so the watchdog
# has to reach for KILL. Both are recorded right here: after the KILL nothing
# of that probe may be left running, and the lock must be free again. The
# process check has to happen BEFORE the `sleep 300` below, whose name would
# match the same grep.
if [ -d "$PRIV/smart.lock" ]; then echo yes; else echo no; fi > $OUT/r4_lock.txt
ps 2>/dev/null | grep "[s]leep 30" | wc -l | tr -cd "0-9" > $OUT/r4_procs.txt
rm -f /root/agent/agent_openwrt.cfg
# What an unkillable smartctl leaves behind, which a container cannot produce
# for real: the lock, owned by a process that is still alive.
sleep 300 &
_held=$!
mkdir -p "$PRIV/smart.lock"
echo "$_held" > "$PRIV/smart.lock/pid"; echo sda > "$PRIV/smart.lock/dev"
echo $(( $(date +%s) - 1000 )) > "$PRIV/smart.lock/since"
run r5
if [ -d "$PRIV/smart.lock" ]; then echo yes; else echo no; fi > $OUT/r5_lock.txt

# --- from here on: scenario runs, each on a private directory of its own ---
# The payload runs' call logs are COUNTED ("asked once, then cached", "one
# smartctl call per disk"), and later runs would add to them: they are put
# aside in core/. A scenario run starts without caches and rightly asks again.
kill "$_held" 2>/dev/null || true
rm -rf "$PRIV" /tmp/status-agent-openwrt-private
mkdir -p $OUT/core
for _log in $OUT/*_calls.log $OUT/iwinfo_scan.log; do
    [ -f "$_log" ] && mv "$_log" $OUT/core/
done
# The owner's line: PPPoE over VLAN 848 over eth2. The rate state is planted
# with the counters of the PPP netdev 11.00 s of uptime ago, so this run has
# to answer 100.0 / 10.0 Mbit/s. The port eth2 below it carries 0.7 GB more,
# which is what a rate read off the port instead of the l3 device would show.
mkdir -p "$PRIV"
printf '100000|pppoe-wan|39669766851|2433851191\n' > "$PRIV/wan-rate.state"
pl wpppoe
BK_STUB_WAN=pppoe sh agent_openwrt.sh --dry-run > $OUT/wpppoe.json 2> $OUT/wpppoe.err
rm -rf "$PRIV" /tmp/status-agent-openwrt-private

# --- wwalk1..wwalk5: one branch of the WAN walk each (WAN 3.1.1) ------------
# The Omnia has one WAN line and can show one branch per run; mkroot.sh builds
# the netdev chain of each one and jshn.sh/bin/ubus answer the matching dump.
# wwalk1 additionally carries a COMPLETE rate state that names another device
# (eth9): 11 s passed and the counters are there, and the rate still has to be
# null - a delta between two different interfaces is a fabricated number.
mkdir -p "$PRIV"
printf '100000|eth9|40420604195|2752225303\n' > "$PRIV/wan-rate.state"
# These five runs also read a conntrack file from a kernel that prints its
# counters in another order (no insert_failed at all). It is full of hex
# numbers, and not one of them may be reported: the header has to be read,
# not skipped.
cp /tmp/fakeroot/proc/net/stat/nf_conntrack /tmp/fakeroot/proc/net/stat/nf_conntrack.keep
cp /tmp/fakeroot/proc/net/stat/nf_conntrack.other /tmp/fakeroot/proc/net/stat/nf_conntrack
for _w in "wwalk1 eth2" "wwalk2 brwan" "wwalk3 brwan2" "wwalk4 ppp0" "wwalk5 dsa"; do
    # shellcheck disable=SC2086
    set -- $_w
    pl "$1"
    BK_STUB_WAN="$2" sh agent_openwrt.sh --dry-run > "$OUT/$1.json" 2> "$OUT/$1.err"
    rm -rf "$PRIV" /tmp/status-agent-openwrt-private
    mkdir -p "$PRIV"
done
mv /tmp/fakeroot/proc/net/stat/nf_conntrack.keep /tmp/fakeroot/proc/net/stat/nf_conntrack
rm -rf "$PRIV" /tmp/status-agent-openwrt-private
# --- wsmart: a disk that falls asleep between two readings -------------------
# No r-run can show this: sdb is already asleep the first time anybody looks
# at it, so there is nothing to carry over. Here it HAS a reading (planted,
# two hours old, so it is due again) and the disk counters say it is awake, so
# it is really probed - and the probe answers "in standby, no data". The last
# real reading has to survive that, stamped with ITS own time, instead of
# turning into a row of nulls that reads as "this disk is now unknown".
rm -rf "$PRIV" /tmp/status-agent-openwrt-private
mkdir -p "$PRIV"
_old=$(( $(date +%s) - 7200 ))
echo "$_old" > $OUT/wsmart_ts.txt
printf 'S|sdb|1953525168|%s|%s|0|ok|5400|"exit_bits":0,"passed":true,"in_drivedb":true,"protocol":"ATA","model":"WD Elements 25A2","rotation_rpm":5400,"temperature_c":38,"power_on_hours":9000,"power_cycles":120,"unsafe_shutdowns":null,"reallocated_sectors":0,"pending_sectors":0,"offline_uncorrectable":null,"reported_uncorrect":0,"crc_errors":0,"runtime_bad_blocks":null,"media_errors":null,"critical_warning":null,"available_spare_pct":null,"wear_pct":null,"wear_source":null,"written_bytes":null,"written_source":null,"error_log_count":0,"selftest_count":0\n' "$_old" "$_old" > "$PRIV/smart.cache"
# The disk-rate state is planted too, with counters far below the current
# ones: that is what "this disk is working" looks like to the agent.
{ date +%s; echo "sdb|1|1"; } > /tmp/status-agent-openwrt-diskdev.state
pl wsmart
sh agent_openwrt.sh --dry-run > $OUT/wsmart.json 2> $OUT/wsmart.err
cp "$PRIV/smart.cache" $OUT/wsmart_smart.cache
pl wsmart2
sh agent_openwrt.sh --dry-run > $OUT/wsmart2.json 2> $OUT/wsmart2.err
rm -rf "$PRIV" /tmp/status-agent-openwrt-private

# --- wlock: a probe is already running ---------------------------------------
# r5 shows the lock a HUNG smartctl leaves behind, where no disk is due anyway.
# This is the ordinary case: the cache is empty, so every disk is due, and a
# refresh from a minute ago is still working. Not one new smartctl may start -
# two of them on the same bus is how a marginal USB bridge is brought down.
mkdir -p "$PRIV"
sleep 300 &
_busy=$!
mkdir -p "$PRIV/smart.lock"
echo "$_busy" > "$PRIV/smart.lock/pid"; echo sda > "$PRIV/smart.lock/dev"; date +%s > "$PRIV/smart.lock/since"
wc -l < $OUT/smartctl_calls.log | tr -cd "0-9" > $OUT/wlock_before.txt
pl wlock
sh agent_openwrt.sh --dry-run > $OUT/wlock.json 2> $OUT/wlock.err
wc -l < $OUT/smartctl_calls.log | tr -cd "0-9" > $OUT/wlock_after.txt
if [ -d "$PRIV/smart.lock" ]; then echo yes; else echo no; fi > $OUT/wlock_lock.txt
kill "$_busy" 2>/dev/null || true
rm -rf "$PRIV" /tmp/status-agent-openwrt-private

# --- wspeed*: where the results come from and what is re-sent ----------------
fresh() { rm -rf "$PRIV" /tmp/status-agent-openwrt-private; mkdir -p "$PRIV"; }
fresh
# Without the uci option the agent has to look in the hard-coded default, and
# only there: the file waiting in /tmp/librespeed-data belongs to no other run.
pl wspeedfb
BK_STUB_LIBRESPEED=off sh agent_openwrt.sh --dry-run > $OUT/wspeedfb.json 2> $OUT/wspeedfb.err
fresh
pl wspeed60
BK_STUB_SPEED_DIR=/srv/speed60 sh agent_openwrt.sh --dry-run > $OUT/wspeed60.json 2> $OUT/wspeed60.err
fresh
# W01 repair. 0.1.6 kept the newest sent name in /tmp and never offered the
# older results again, so the rows the server has to repair would never come
# back. The upgrade DELETES that file instead of migrating it - the natural
# thing to do would switch the repair off and no payload would look wrong.
echo "0.1.6" > /tmp/status-agent-openwrt-version.stamp
printf '2026-09-20T06:02:00+02:00\n' > /tmp/status-agent-librespeed.state
pl wspeedold
sh agent_openwrt.sh --dry-run > $OUT/wspeedold.json 2> $OUT/wspeedold.err
if [ -f /tmp/status-agent-librespeed.state ]; then echo yes; else echo no; fi > $OUT/wspeedold_state.txt

# --- wack1..wack5: a bare 200 is not a receipt (WAN 3.1.6) -------------------
# The server wraps its speedtest INSERT in a try/catch and answers 200 even
# when nothing was stored, so the answer has to NAME what it dealt with.
# Everything below goes through the response seam: line 1 is the HTTP code.
resp() { printf '%s\n%s\n' "$1" "$2" > /tmp/wack-resp.json; }
fresh
# The POST never arrives: the mark must stay where it is.
resp 000 ''
# The agent exits non-zero when the report did not arrive, which is the point
# of this run - `set -e` must not take it for a broken harness.
pl wack1
STATUS_TEST_RESPONSE=/tmp/wack-resp.json sh agent_openwrt.sh --dry-run > $OUT/wack1.json 2> $OUT/wack1.err || true
if [ -f "$PRIV/pending.state" ]; then echo yes; else echo no; fi > $OUT/wack1_pending.txt
# A bare 200 with no ack key at all: everything is offered again.
resp 200 '{"status":"ok"}'
pl wack2
STATUS_TEST_RESPONSE=/tmp/wack-resp.json sh agent_openwrt.sh --dry-run > $OUT/wack2.json 2> $OUT/wack2.err
# An ack naming the SECOND of the three items: only the third may be left.
resp 200 '{"status":"ok","speedtests_acked":"2026-09-20T05:41:02+02:00"}'
pl wack3
STATUS_TEST_RESPONSE=/tmp/wack-resp.json sh agent_openwrt.sh --dry-run > $OUT/wack3.json 2> $OUT/wack3.err
# ... and an ack for a timestamp this report never sent is no answer to it.
resp 200 '{"status":"ok","speedtests_acked":"2027-01-01T00:00:00+01:00"}'
pl wack4
STATUS_TEST_RESPONSE=/tmp/wack-resp.json sh agent_openwrt.sh --dry-run > $OUT/wack4.json 2> $OUT/wack4.err
resp 200 '{"status":"ok","speedtests_acked":"2026-09-20T06:02:00+02:00"}'
pl wack5
STATUS_TEST_RESPONSE=/tmp/wack-resp.json sh agent_openwrt.sh --dry-run > $OUT/wack5.json 2> $OUT/wack5.err
if [ -f "$PRIV/sent.state" ]; then echo yes; else echo no; fi > $OUT/wack5_sent.txt
pl wack6
STATUS_TEST_RESPONSE=/tmp/wack-resp.json sh agent_openwrt.sh --dry-run > $OUT/wack6.json 2> $OUT/wack6.err
# A test running right now writes no file yet: only pidof can see it.
pl wactive
BK_STUB_TEST_RUNNING=1 sh agent_openwrt.sh --dry-run > $OUT/wactive.json 2> $OUT/wactive.err
# A file the server never confirms - a run that failed has no speeds and is
# never sent - must not hold speedtest_active up for good (R198). wstk1 has
# no previous run to compare with: true once. wstk2, a minute later, lists
# nothing new: false. wstk3 finds a new result: true.
fresh
speed_file /srv/speedstuck "2026-09-21T00:00:00+02:00" <<'M'
{"timestamp":"2026-09-21T00:00:00.000000000+02:00","error":"connection reset by peer"}
M
cp /tmp/fakeroot/proc/uptime /tmp/wstk-uptime.save
bump_uptime() {
    read -r _su _si < /tmp/fakeroot/proc/uptime
    awk -v u="$_su" -v i="$_si" 'BEGIN { printf "%.2f %.2f\n", u + 60, i }' > /tmp/fakeroot/proc/uptime
}
pl wstk1
BK_STUB_SPEED_DIR=/srv/speedstuck sh agent_openwrt.sh --dry-run > $OUT/wstk1.json 2> $OUT/wstk1.err
bump_uptime
pl wstk2
BK_STUB_SPEED_DIR=/srv/speedstuck sh agent_openwrt.sh --dry-run > $OUT/wstk2.json 2> $OUT/wstk2.err
speed_file /srv/speedstuck "2026-09-21T00:05:00+02:00" <<'M'
[{"timestamp":"2026-09-21T00:05:00.000000000+02:00","server":{"name":"Brno"},"bytes_sent":1000,"bytes_received":2000,"ping":4.0,"jitter":0.5,"upload":50.5,"download":100.25}]
M
bump_uptime
pl wstk3
BK_STUB_SPEED_DIR=/srv/speedstuck sh agent_openwrt.sh --dry-run > $OUT/wstk3.json 2> $OUT/wstk3.err
cp /tmp/wstk-uptime.save /tmp/fakeroot/proc/uptime

# --- wupl1..wupl7: which uplink carried a speedtest (0.1.11) ----------------
# The Turris cron test is not bound to the WAN and follows the default route,
# which at night can be the LTE backup. The byte counters of the WAN (eth0)
# and the modem port (eth3) between a snapshot from before the test and now
# say which one carried it. The kernel uptime is the ring's clock, so the
# runs move it by hand; the counters move by what each "test" would add.
uplrun() {
    echo "$2.00 1500.00" > /tmp/fakeroot/proc/uptime
    pl "$1"
    BK_STUB_SPEED_DIR=/srv/speedup BK_STUB_LTE_DEV=eth3 sh agent_openwrt.sh --dry-run > "$OUT/$1.json" 2> "$OUT/$1.err"
}
ctr() { echo "$3" > "/tmp/fakeroot/sys/class/net/$1/statistics/$2"; }
# Everything moved here is put back afterwards: the later runs read it too.
mkdir -p /tmp/upl-save
cp /tmp/fakeroot/proc/uptime /tmp/upl-save/uptime
for _c in eth0/statistics/rx_bytes eth0/statistics/tx_bytes eth3/statistics/rx_bytes eth3/statistics/tx_bytes; do
    cp "/tmp/fakeroot/sys/class/net/$_c" "/tmp/upl-save/${_c%%/*}.${_c##*/}"
done
fresh
mkdir -p /srv/speedup
ctr eth0 rx_bytes 1000000000; ctr eth0 tx_bytes 200000000
ctr eth3 rx_bytes 3000000; ctr eth3 tx_bytes 2000000
# A result that was there before 0.1.11 ever ran: nothing saw it start.
speed_file /srv/speedup "2026-09-24T03:00:00+02:00" <<'M'
[{"timestamp":"2026-09-24T03:00:00.000000000+02:00","server":{"name":"Old","url":"https://speed.example/"},"bytes_sent":80000000,"bytes_received":100000000,"ping":37.7,"jitter":2.0,"upload":44.08,"download":47.18}]
M
uplrun wupl1 2000
uplrun wupl2 2100
# The night test over LTE: 105 MB in and 84 MB out on the modem port, the WAN
# only its own background. http, as the owner's router ran it.
speed_file /srv/speedup "2026-09-25T03:10:00+02:00" <<'M'
[{"timestamp":"2026-09-25T03:10:00.000000000+02:00","server":{"name":"Praha","url":"http://speed.example/backend/"},"bytes_sent":80000000,"bytes_received":100000000,"ping":37.75,"jitter":2.1,"upload":44.08,"download":47.18}]
M
ctr eth3 rx_bytes 108000000; ctr eth3 tx_bytes 86000000
ctr eth0 rx_bytes 1005000000; ctr eth0 tx_bytes 201000000
uplrun wupl3 2160
# Offered again (no receipt in a dry run): no longer fresh, so the verdict
# comes from uplink.cache, not from a window that no longer holds the test.
uplrun wupl4 2220
uplrun wupl5 2400
# The same line over the fibre: 500 MB each way on eth0, the modem idle.
speed_file /srv/speedup "2026-09-25T03:20:00+02:00" <<'M'
[{"timestamp":"2026-09-25T03:20:00.000000000+02:00","server":{"name":"Praha","url":"https://speed.example/backend/"},"bytes_sent":500000000,"bytes_received":500000000,"ping":3.49,"jitter":0.4,"upload":436.1,"download":393.2}]
M
ctr eth0 rx_bytes 1540000000; ctr eth0 tx_bytes 720000000
ctr eth3 rx_bytes 108010000; ctr eth3 tx_bytes 86010000
uplrun wupl6 2460
# Counters that went backwards (a modem reset) prove nothing: null.
speed_file /srv/speedup "2026-09-25T03:30:00+02:00" <<'M'
[{"timestamp":"2026-09-25T03:30:00.000000000+02:00","server":{"name":"Praha"},"bytes_sent":80000000,"bytes_received":100000000,"ping":30.0,"jitter":2.0,"upload":40.0,"download":45.0}]
M
ctr eth3 rx_bytes 90000000; ctr eth3 tx_bytes 70000000
uplrun wupl7 2520
cp /tmp/upl-save/uptime /tmp/fakeroot/proc/uptime
for _d in eth0 eth3; do for _k in rx_bytes tx_bytes; do
    cp "/tmp/upl-save/$_d.$_k" "/tmp/fakeroot/sys/class/net/$_d/statistics/$_k"
done; done

# --- wecho1..wecho7: does the LTE backup carry data ---------------------------
#   wecho1  nothing known yet: one echo through the modem's device, it answers
#   wecho2  the next run asks nothing and says what it knows
#   wecho3  a quarter of an hour later the echo is lost: not a verdict yet
#   wecho4  the next run asks again, lost
#   wecho5  the third one in a row is "false"
#   wecho6  asked again only after another quarter of an hour
#   wecho7  and it answers again
wecho() { # NAME [VAR=VALUE...]
    _we=$1; shift
    echo "# $_we" >> $OUT/ping_calls.log
    pl "$_we"
    env "$@" sh agent_openwrt.sh --dry-run > "$OUT/$_we.json" 2> "$OUT/$_we.err"
    echo "# end" >> $OUT/ping_calls.log
}
wecho_later() { # the state is a quarter of an hour old
    read -r _ws_at _ws_rest < "$PRIV/lte-echo.state"
    echo "$((_ws_at - 900)) $_ws_rest" > "$PRIV/lte-echo.state"
}
fresh
wecho wecho1
wecho wecho2
wecho_later
wecho wecho3 BK_STUB_PING_LOST=lo
wecho wecho4 BK_STUB_PING_LOST=lo
wecho wecho5 BK_STUB_PING_LOST=lo
wecho wecho6 BK_STUB_PING_LOST=lo
wecho_later
wecho wecho7

# --- wpath1..wpath8: the path the packets take (WAN 3.1.5) -------------------
# Every run starts on an empty private directory, because the answer is cached
# for an hour and a second run would only read the cache back.
stub_on ethtool
fresh
echo "# wpath1" >> $OUT/ping_calls.log
pl wpath1
BK_STUB_WAN=eth2 sh agent_openwrt.sh --dry-run > $OUT/wpath1.json 2> $OUT/wpath1.err
echo "# end" >> $OUT/ping_calls.log
# The next run reads wpath1's hourly cache, but the drop counter is a counter
# and is read again (R42): it moved from 12 to 99. Then tc is gone, and the
# counter is unknown rather than the cached 12.
pl wpath1b
BK_STUB_WAN=eth2 BK_STUB_TC_DROPPED=99 sh agent_openwrt.sh --dry-run > $OUT/wpath1b.json 2> $OUT/wpath1b.err
stub_off tc
pl wpath1c
BK_STUB_WAN=eth2 sh agent_openwrt.sh --dry-run > $OUT/wpath1c.json 2> $OUT/wpath1c.err
stub_on tc
fresh
# A driver whose MIB carries neither counter name: null, never 0.
pl wpath2
BK_STUB_WAN=eth2 BK_STUB_ETHTOOL=other sh agent_openwrt.sh --dry-run > $OUT/wpath2.json 2> $OUT/wpath2.err
fresh
# Offloading configured off and really not in the kernel, and the uci label
# that says "0" instead of being absent.
pl wpath3
BK_STUB_WAN=eth2 BK_STUB_UCI_FLOW=off BK_STUB_NFT=noflow BK_STUB_UCI_STEERING=0 \
    sh agent_openwrt.sh --dry-run > $OUT/wpath3.json 2> $OUT/wpath3.err
fresh
# Nothing installed: no nft, no tc, no ethtool. Every one of them is a null.
stub_off nft tc ethtool
pl wpath4
BK_STUB_WAN=eth2 sh agent_openwrt.sh --dry-run > $OUT/wpath4.json 2> $OUT/wpath4.err
stub_on nft tc
fresh
# A router with no SQM configuration at all: "not installed" is not "off".
mv /etc/config/sqm /etc/config/sqm.off
pl wpath5
BK_STUB_WAN=eth2 sh agent_openwrt.sh --dry-run > $OUT/wpath5.json 2> $OUT/wpath5.err
mv /etc/config/sqm.off /etc/config/sqm
fresh
# No ubus answer at all: the LAN side is unknown, not empty.
pl wpath6
( export BK_STUB_NO_WAN=1; sh agent_openwrt.sh --dry-run > $OUT/wpath6.json 2> $OUT/wpath6.err )
fresh
# Both gigabit cables are out: the fastest port LINKED is lan1 at 100, and
# every port still supports 1000. A cap read off a negotiated rate cannot tell
# the two apart.
pl wpath7
BK_STUB_WAN=eth2 BK_STUB_UBUS_DEV=lan1only sh agent_openwrt.sh --dry-run > $OUT/wpath7.json 2> $OUT/wpath7.err
fresh
# The owner's file with its WAN queue switched off as well: a section that
# names the very port the traffic takes, and is disabled. "Configured once"
# is not "shaping now", so nothing may be reported for it.
pl wpath8
BK_STUB_WAN=eth2 BK_STUB_SQM=off sh agent_openwrt.sh --dry-run > $OUT/wpath8.json 2> $OUT/wpath8.err
fresh

# --- wpath9..wpath12: the port's MIB split and the SFP module (0.1.13) -----
# wpath1 is the owner's line: the six counters, a module whose PHY registers
# a hwmon (i2csfp11) and whose own sensor reads 49 C against its limits. What
# the Omnia cannot show at the same time:
#   wpath9   a driver with the two ring names and nothing else: those two are
#            numbers, the other four are null, the ring is the same 7
#   wpath10  an optical-like module: RX power with its own limits, and no PHY
#            hwmon - which is "none seen", never "optical"
#   wpath11  no module hwmon at all: nothing to read, and the PHY is not seen
#   wpath12  a second cage: nothing says which module is the WAN's, so every
#            module value is null
# The fake root is put back after each of them: the later runs read it too.
stub_on ethtool
BK_STUB_WAN=eth2 BK_STUB_ETHTOOL=partial sh agent_openwrt.sh --dry-run > $OUT/wpath9.json 2> $OUT/wpath9.err
fresh
hwmon_of() {
    for _h in /tmp/fakeroot/sys/class/hwmon/hwmon*; do
        [ "$(cat "$_h/name")" = "$1" ] && { echo "$_h"; return 0; }
    done
    return 1
}
_sfp=$(hwmon_of sfp); _phy=$(hwmon_of i2csfp11)
mv "$_phy" /tmp/hwmon-phy.off
echo 350 > "$_sfp/power2_input"; echo 50 > "$_sfp/power2_min"; echo 20 > "$_sfp/power2_lcrit"
BK_STUB_WAN=eth2 sh agent_openwrt.sh --dry-run > $OUT/wpath10.json 2> $OUT/wpath10.err
rm -f "$_sfp/power2_input" "$_sfp/power2_min" "$_sfp/power2_lcrit"
fresh
mv "$_sfp" /tmp/hwmon-sfp.off
BK_STUB_WAN=eth2 sh agent_openwrt.sh --dry-run > $OUT/wpath11.json 2> $OUT/wpath11.err
mv /tmp/hwmon-sfp.off "$_sfp"; mv /tmp/hwmon-phy.off "$_phy"
fresh
mkdir /tmp/fakeroot/sys/class/hwmon/hwmon99
echo sfp1 > /tmp/fakeroot/sys/class/hwmon/hwmon99/name
echo 31000 > /tmp/fakeroot/sys/class/hwmon/hwmon99/temp1_input
BK_STUB_WAN=eth2 sh agent_openwrt.sh --dry-run > $OUT/wpath12.json 2> $OUT/wpath12.err
rm -rf /tmp/fakeroot/sys/class/hwmon/hwmon99
stub_off ethtool
fresh
# wpath13: zero-padded readings of the one module. A bare 049000 is no JSON
# number and the server refused the whole report for it; each file that holds
# one is null on its own, while the plain values next to it - 0 included -
# are still sent. Read without ethtool, as wpath4 shows the module is.
echo 049000 > "$_sfp/temp1_input"; printf '%s\n' -075000 > "$_sfp/temp1_crit"
echo 0350 > "$_sfp/power2_input"; echo 50 > "$_sfp/power2_min"; echo 0 > "$_sfp/power2_lcrit"
BK_STUB_WAN=eth2 sh agent_openwrt.sh --dry-run > $OUT/wpath13.json 2> $OUT/wpath13.err
echo 49000 > "$_sfp/temp1_input"; echo 75000 > "$_sfp/temp1_crit"
rm -f "$_sfp/power2_input" "$_sfp/power2_min" "$_sfp/power2_lcrit"
fresh

# --- wport1..wport3: the wired switch ports ---------------------------------
# The payload runs already carry the owner's switch (lan0 3 devices, lan1 1
# behind a 100 Mbit partner, lan2/lan3 unplugged, lan4 2) and wpath7 carries
# the same switch with both gigabit cables out. What is left is the two ways
# the answer is NOT a list of ports:
#   wport1  a switch with nothing plugged in: every count is a measured 0,
#           and the noise rows (permanent, vlan 4095, multicast) that are
#           still there may not turn into devices.
#   wport2  no `bridge` on the router: the section is null. An empty list
#           would say "no devices anywhere", which is a different claim.
#   wport3  ubus answers nothing at all: null again, and lan_port_cap too.
fresh
pl wport1
BK_STUB_FDB=empty sh agent_openwrt.sh --dry-run > $OUT/wport1.json 2> $OUT/wport1.err
fresh
stub_off bridge
pl wport2
sh agent_openwrt.sh --dry-run > $OUT/wport2.json 2> $OUT/wport2.err
stub_on bridge
fresh
pl wport3
( export BK_STUB_NO_WAN=1; sh agent_openwrt.sh --dry-run > $OUT/wport3.json 2> $OUT/wport3.err )
fresh

# --- wfdb0..wfdb6: the forwarding database every 5 minutes (C3) ---------------
# The counts are kept for the FDB's own ageing time, 300 s, under a key of the
# bridge and every DSA port with its carrier. bridge_calls.log says, per run,
# whether `bridge` was asked again:
#   wfdb0   a run that fills the cache
#   wfdb1   the same switch a moment later: not asked, the same counts
#   wfdb2   both gigabit cables out, so a carrier in the key changed: asked,
#           and the ports are wpath7's
#   wfdb3   wfdb0's cache, 301 s old: asked
#   wfdb4   wfdb0's cache under another key: asked
#   wfdb5   wfdb0's cache with a damaged count line: asked
#   wfdb6   the dump fails: every count and the total are null, not 0, and
#           no cache is written
fdb() { # TAG [VAR=VALUE...]: one dry run; its fdb.cache is filed under TAG
    _ft=$1; shift
    echo "# $_ft" >> $OUT/bridge_calls.log
    pl "$_ft"
    env "$@" sh agent_openwrt.sh --dry-run > "$OUT/$_ft.json" 2> "$OUT/$_ft.err" || true
    cp "$PRIV/fdb.cache" "$OUT/${_ft}_fdb.cache" 2>/dev/null || echo none > "$OUT/${_ft}_fdb.cache"
}
reseed() { # SED-SCRIPT: wfdb0's cache, changed, as the private one
    sed "$1" "$OUT/wfdb0_fdb.cache" > "$PRIV/fdb.cache"
}
fdb wfdb0
fdb wfdb1
fdb wfdb2 BK_STUB_UBUS_DEV=lan1only
reseed "1s/.*/$(( $(date +%s) - 301 ))/"
fdb wfdb3
reseed '2s/.*/br-lan x/'
fdb wfdb4
reseed 's/^lan0 .*/lan0 1+/'
fdb wfdb5
rm -f "$PRIV/fdb.cache"
fdb wfdb6 BK_STUB_FDB=fail
echo "# end" >> $OUT/bridge_calls.log
fresh

# --- wfw1..wfw3: what "the firewall is up" is read from (G20) ---------------
# fw4 loads ONE table, `inet fw4`, and loads it whole. A kernel holding
# somebody else's table, a kernel holding nothing, and a router without nft
# are three different answers, and not one of them may come from
# /etc/init.d/firewall - which says the service MAY start and answers
# "enabled" in all three.
pl wfw1
BK_STUB_NFT=foreign sh agent_openwrt.sh --dry-run > $OUT/wfw1.json 2> $OUT/wfw1.err
fresh
pl wfw2
BK_STUB_NFT=empty sh agent_openwrt.sh --dry-run > $OUT/wfw2.json 2> $OUT/wfw2.err
fresh
# nft that cannot ask the kernel is no answer either (R243): an empty list
# from a failed nft read as "the rules are not loaded", three times an alert.
# Its calls go to a log of their own: the count of "list ruleset" calls is a
# check about the other runs.
mv $OUT/nft_calls.log $OUT/nft_calls.keep 2>/dev/null || true
pl wfw4
BK_STUB_NFT=fail sh agent_openwrt.sh --dry-run > $OUT/wfw4.json 2> $OUT/wfw4.err
mv $OUT/nft_calls.log $OUT/wfw4_nft_calls.log 2>/dev/null || true
mv $OUT/nft_calls.keep $OUT/nft_calls.log 2>/dev/null || true
fresh
# The rates are timed by the kernel's uptime (R244): between these two runs
# NTP stepped the clock back by a day while the router ran 60 s - the wall
# clock would give a negative interval and no rate at all.
cp /tmp/fakeroot/proc/uptime /tmp/wclk-uptime.save
pl wclk1
BK_STUB_DATE_S=1790086400 sh agent_openwrt.sh --dry-run > $OUT/wclk1.json 2> $OUT/wclk1.err
read -r _wu _wi < /tmp/fakeroot/proc/uptime
awk -v u="$_wu" -v i="$_wi" 'BEGIN { printf "%.2f %.2f\n", u + 60, i }' > /tmp/fakeroot/proc/uptime
pl wclk2
BK_STUB_DATE_S=1790000000 sh agent_openwrt.sh --dry-run > $OUT/wclk2.json 2> $OUT/wclk2.err
cp /tmp/wclk-uptime.save /tmp/fakeroot/proc/uptime
fresh
# Tailscale up with two peers (R41): "BackendState": "Running" has a space
# after the colon, and TailscaleIPs is also at the top and in Self.
pl wts1
BK_STUB_TAILSCALE=up sh agent_openwrt.sh --dry-run > $OUT/wts1.json 2> $OUT/wts1.err
fresh
# A Turris has /etc/config/resolver whichever resolver it runs (R75): here
# Unbound, chosen in uci and running.
# No top for this run, so the agent asks pidof, whose stub says unbound runs.
mkdir -p /etc/config /tmp/notop && : > /etc/config/resolver
printf '#!/bin/sh\nexit 1\n' > /tmp/notop/top && chmod +x /tmp/notop/top
pl wdnsu
PATH="/tmp/notop:$PATH" BK_STUB_PIDOF_RUNNING=unbound BK_STUB_RESOLVER=unbound \
    sh agent_openwrt.sh --dry-run > $OUT/wdnsu.json 2> $OUT/wdnsu.err
rm -rf /etc/config/resolver /tmp/notop
fresh
# dnsmasq as the resolver: its counters come from ubus (R130). Without top
# the agent asks pidof, whose stub says dnsmasq runs.
mkdir -p /tmp/notop
printf '#!/bin/sh\nexit 1\n' > /tmp/notop/top && chmod +x /tmp/notop/top
pl wdnsm
PATH="/tmp/notop:$PATH" BK_STUB_PIDOF_RUNNING=dnsmasq sh agent_openwrt.sh --dry-run > $OUT/wdnsm.json 2> $OUT/wdnsm.err
fresh
# --- wresf, wres1..wres14: whom the resolver asks, and is that encrypted ------
# The card used to say DoT because /etc/config/resolver names port 853, which
# is the port the router LISTENS on, while the queries left in the clear.
#   wresf      the function alone over dns/ (dns/README.md), one line a file
#   wres1      Knot Resolver 5 forwards to the provider, a phone at home is
#              connected to the router's own port 853
#   wres2      the same with a TLS server chosen
#   wres3      the file is gone and nothing is connected: unknown
#   wres4      the file is gone, one connection from here to a port 853
#   wres5      that connection beside a file that says plain: not the resolver
#   wres6      version 6: the JSON file forwards nowhere, the YAML one does
#   wres7      dnsmasq handed over to https-dns-proxy
#   wres8      https-dns-proxy runs, nobody told dnsmasq
#   wres9      dnsmasq asks the proxy and a public server as well
#   wres10     dnsmasq has a server of its own next to the provider's
#   wres11..13 AdGuard Home: a plain server, a DoH one (the filter lists are
#              https:// in both), the list in a file of its own
#   wres14     Unbound of OpenWrt, the zone is in unbound_ext.conf
sed -n '/^bk_dns_forward() {/,/^}/p' agent_openwrt.sh > /tmp/dnsf.sh
( . /tmp/dnsf.sh
  for _f in /work/stubs/dns/*.config /work/stubs/dns/*.json /work/stubs/dns/*.yaml /work/stubs/dns/*.conf /work/stubs/dns/none; do
      if bk_dns_forward "$_f"; then echo "${_f##*/} $_df_how $_df_srv"; else echo "${_f##*/} rc=1 $_df_how$_df_srv"; fi
  done ) > $OUT/wresf.txt
resrun() { # TAG RUNNING [DHCP LINES]
    pl "$1"
    PATH="/tmp/notop:$PATH" BK_STUB_PIDOF_RUNNING="$2" BK_STUB_DHCP="$3" \
        sh agent_openwrt.sh --dry-run > "$OUT/$1.json" 2> "$OUT/$1.err"
    fresh
}
DNSF=/work/stubs/dns
FTCP=/tmp/fakeroot/proc/net/tcp
_tcph='  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode'
_in='   0: 010200C0:0355 640200C0:C350 01 00000000:00000000 00:00000000 00000000     0        0 4242 1'
_out='   1: 020200C0:9C40 357100CB:0355 01 00000000:00000000 00:00000000 00000000     0        0 4243 1'
printf "config resolver 'common'\n\toption port_tls '853'\n\toption net_tls '1'\n" > /etc/config/resolver
printf '%s\n%s\n' "$_tcph" "$_in" > "$FTCP"
cp $DNSF/kresd5-provider.config /tmp/kresd.config
resrun wres1 "kresd dnsmasq"
cp $DNSF/kresd5-tls.config /tmp/kresd.config
resrun wres2 "kresd dnsmasq"
rm -f /tmp/kresd.config
resrun wres3 "kresd dnsmasq"
printf '%s\n%s\n%s\n' "$_tcph" "$_in" "$_out" > "$FTCP"
resrun wres4 "kresd dnsmasq"
cp $DNSF/kresd5-provider.config /tmp/kresd.config
resrun wres5 "kresd dnsmasq"
rm -f /tmp/kresd.config "$FTCP"
mkdir -p /var/run/knot-resolver /etc/knot-resolver
cp $DNSF/kresd6-recursion.json /var/run/knot-resolver/config.json
cp $DNSF/hand-kresd6-tls.yaml /etc/knot-resolver/config.yaml
resrun wres6 "kresd dnsmasq"
rm -rf /var/run/knot-resolver /etc/knot-resolver /etc/config/resolver
mkdir -p /tmp/resolv.conf.d
printf '# Interface wan\nnameserver 192.0.2.53\nnameserver 192.0.2.54\n# Interface lte\nnameserver 192.0.2.54\nnameserver 2001:db8::53\n' > /tmp/resolv.conf.d/resolv.conf.auto
_dn="dhcp.@dnsmasq[0]=dnsmasq
dhcp.@dnsmasq[0].domain='lan'"
_doh="$_dn
dhcp.@dnsmasq[0].server='/mask.icloud.com/' '/company.example/192.0.2.9' '127.0.0.1#5053' '127.0.0.1#5054'"
resrun wres7 "dnsmasq https-dns-proxy" "$_doh
dhcp.@dnsmasq[0].doh_server='127.0.0.1#5053' '127.0.0.1#5054'
dhcp.@dnsmasq[0].noresolv='1'"
resrun wres8 "dnsmasq https-dns-proxy cloudflared" "$_dn"
resrun wres9 "dnsmasq https-dns-proxy" "$_doh '203.0.113.5#53'
dhcp.@dnsmasq[0].noresolv='1'"
resrun wres10 dnsmasq "$_dn
dhcp.@dnsmasq[0].server='/company.example/192.0.2.9' '203.0.113.5'"
_agy() { # SERVER FILE - the part of AdGuardHome.yaml the agent reads, and the filter lists after it
    printf 'dns:\n  port: 53\n  upstream_dns:\n    - %s\n    - "[/company.example/]192.0.2.9"\n  upstream_dns_file: "%s"\n  bootstrap_dns:\n    - 192.0.2.10\nfilters:\n  - enabled: true\n    url: https://lists.example.net/filter_1.txt\n' "$1" "$2" > /etc/adguardhome.yaml
}
_agy 203.0.113.5 ""
resrun wres11 "AdGuardHome dnsmasq"
_agy https://dns.example.net/dns-query/SECRETID ""
resrun wres12 "AdGuardHome dnsmasq"
_agy https://dns.example.net/dns-query/SECRETID /etc/upstreams.txt
resrun wres13 "AdGuardHome dnsmasq"
rm -f /etc/adguardhome.yaml
mkdir -p /var/lib/unbound
cp $DNSF/unbound-openwrt-recursion.conf /var/lib/unbound/unbound.conf
cp $DNSF/hand-unbound-two.conf /var/lib/unbound/unbound_ext.conf
resrun wres14 "unbound dnsmasq"
rm -rf /var/lib/unbound /tmp/resolv.conf.d /tmp/notop /tmp/dnsf.sh
# Process memory is the resident set, never VSZ (R258). busybox top up to
# 1.36 prints only VSZ: a real process gets a VSZ of 999m in a shadow top,
# and its ram_mb must be the VmRSS of /proc/PID/status. PID 999999 is gone
# by the time the agent looks: unknown memory, so CPU list only. procps top
# prints RES, which is used as it is.
sleep 600 &
_rss_pid=$!
mkdir -p /tmp/rsstop
cat > /tmp/rsstop/top <<EOT
#!/bin/sh
cat <<'EOP'
Mem: 100000K used, 400000K free, 0K shrd, 0K buff, 50000K cached
CPU:   5% usr   2% sys   0% nic  93% idle   0% io   0% irq   0% sirq
Load average: 0.10 0.20 0.30 1/80 1234
  PID  PPID USER     STAT   VSZ %VSZ CPU %CPU COMMAND
$_rss_pid     1 root     S     999m 200%   0  50% /usr/bin/AdGuardHome -c /etc/adguardhome.yaml
999999     1 root     S    1024m 205%   0  40% /usr/bin/gone
EOP
EOT
chmod +x /tmp/rsstop/top
pl wrss1
PATH="/tmp/rsstop:$PATH" sh agent_openwrt.sh --dry-run > $OUT/wrss1.json 2> $OUT/wrss1.err
# The resident set the agent must have read, taken after its run: straight
# after the fork the process can still be in its setup (152 kB against the
# 1,880 kB it settles at, seen under load).
awk '/^VmRSS:/ { print $2 }' "/proc/$_rss_pid/status" > $OUT/wrss1.rss
cat > /tmp/rsstop/top <<EOT
#!/bin/sh
cat <<'EOP'
top - 10:00:00 up 1 day,  1:00,  0 users,  load average: 0.10, 0.20, 0.30
  PID USER      PR  NI    VIRT    RES    SHR S  %CPU  %MEM     TIME+ COMMAND
$_rss_pid root      20   0 1048576  20480   1000 S  30.0   4.0   0:01.00 AdGuardHome
EOP
EOT
pl wrss2
PATH="/tmp/rsstop:$PATH" sh agent_openwrt.sh --dry-run > $OUT/wrss2.json 2> $OUT/wrss2.err
# wait reports the kill (143), which set -e must not take for a failure.
kill "$_rss_pid" 2>/dev/null; wait "$_rss_pid" 2>/dev/null || true
rm -rf /tmp/rsstop
fresh
# A QMI modem without ModemManager, and ModemManager (R107). uqmi answers
# only with -d and the device the qmi interface names; mmcli prints the
# signal-to-noise ratio as "s/n". Both override the HiLink values the stubs
# answer in every run.
mknod /dev/cdc-wdm0 c 180 176
pl wqmi
PATH="/work/stubs/modem-qmi:$PATH" sh agent_openwrt.sh --dry-run > $OUT/wqmi.json 2> $OUT/wqmi.err
rm -f /dev/cdc-wdm0
fresh
pl wmm
PATH="/work/stubs/modem-mm:$PATH" sh agent_openwrt.sh --dry-run > $OUT/wmm.json 2> $OUT/wmm.err
fresh
# A client-mode uplink next to the access points (R74): its one "station"
# is the AP it joined, which is no client of this router.
pl wsta1
BK_STUB_WIFI_STA=1 sh agent_openwrt.sh --dry-run > $OUT/wsta1.json 2> $OUT/wsta1.err
fresh
# mwan3's gateway is the one member of the policy the catch-all IPv4 rule
# uses, and every interface keeps the state mwan3 names (R73).
for _m in balance failover down; do
    pl "wmw-$_m"
    BK_STUB_MWAN3=$_m sh agent_openwrt.sh --dry-run > "$OUT/wmw-$_m.json" 2> "$OUT/wmw-$_m.err"
    fresh
done
# Neither nft nor iptables: unknown, not "off". The image has no iptables
# applet at all, which is what a router without the compat layer looks like.
stub_off nft
pl wfw3
sh agent_openwrt.sh --dry-run > $OUT/wfw3.json 2> $OUT/wfw3.err
stub_on nft
fresh

# --- wdns1, wdns3: the DNS probe keeps its exit status (G41) ----------------
# The answering case is every payload run: the stub resolves. Here the
# resolver refuses - instantly, which is the point: three milliseconds are not
# a latency - and then there is no resolver client at all.
# wdns1 also has an nft too old for -t: the agent lists the ruleset again
# without it, and the firewall answers must be the payload runs' answers.
pl wdns1
BK_STUB_DNS=fail BK_STUB_NFT_NOTERSE=1 sh agent_openwrt.sh --dry-run > $OUT/wdns1.json 2> $OUT/wdns1.err
fresh
stub_off nslookup
mv /bin/nslookup /bin/nslookup.off
pl wdns3
sh agent_openwrt.sh --dry-run > $OUT/wdns3.json 2> $OUT/wdns3.err
mv /bin/nslookup.off /bin/nslookup
stub_on nslookup
fresh

# --- wrun1..wrun7: the run's own clock and the skipped runs (G42) -----------
# A second agent while the first still holds the lock: it writes no report at
# all, and the report after it is the only place that can say so.
sleep 300 &
_busy=$!
mkdir -p "$PRIV/run.lock"
echo "$_busy" > "$PRIV/run.lock/pid"
pl -wrun1
sh agent_openwrt.sh --dry-run > $OUT/wrun1.json 2> $OUT/wrun1.err
kill "$_busy" 2>/dev/null || true
rm -rf "$PRIV/run.lock"
# A POST that never arrives (line 1 of the canned answer is 000); the agent
# exits non-zero, which is correct here and must not stop the harness.
resp 000 ''
pl wrun2
STATUS_TEST_RESPONSE=/tmp/wack-resp.json sh agent_openwrt.sh --dry-run > $OUT/wrun2.json 2> $OUT/wrun2.err || true
# The report the server takes carries both counters - and afterwards they are
# dealt with, so the next one is back to a measured zero.
resp 200 '{"status":"ok"}'
pl wrun3
STATUS_TEST_RESPONSE=/tmp/wack-resp.json sh agent_openwrt.sh --dry-run > $OUT/wrun3.json 2> $OUT/wrun3.err
pl wrun4
STATUS_TEST_RESPONSE=/tmp/wack-resp.json sh agent_openwrt.sh --dry-run > $OUT/wrun4.json 2> $OUT/wrun4.err
fresh
# The run's own length. logread (one call per run, between the two uptime
# reads) moves the fake router's uptime 4.20 s forward, so the answer is
# exactly 4200 ms; the run after it reports the same number as the PREVIOUS
# run's total, which the EXIT trap wrote after the POST.
pl wrun5
BK_STUB_UPTIME_BUMP=1 sh agent_openwrt.sh --dry-run > $OUT/wrun5.json 2> $OUT/wrun5.err
pl wrun6
sh agent_openwrt.sh --dry-run > $OUT/wrun6.json 2> $OUT/wrun6.err
fresh
# No uptime to read: the run cannot time itself and says so.
mv /tmp/fakeroot/proc/uptime /tmp/fakeroot/proc/uptime.off
pl wrun7
sh agent_openwrt.sh --dry-run > $OUT/wrun7.json 2> $OUT/wrun7.err
mv /tmp/fakeroot/proc/uptime.off /tmp/fakeroot/proc/uptime
fresh

# --- wtake1..wtake5: the run lock has a maximum age (WW-07) -----------------
# `pid` is what it always was (an older agent reads it with $(cat) and a digit
# check); `info` = "<uptime cs when the lock was taken> <the holder's start
# time>" (field 22 of /proc/PID/stat). The age runs on the fake router's clock
# (the uptime of agent_run_ms), the identity on the container's real /proc,
# and every holder below is a real process:
#   wtake1  400 s old, a shell with a child: both are killed, the run goes on
#           and says so (runs_skipped_killed 1); wtake1b delivers that fact
#           with an accepted report, wtake1c is back to a measured 0
#   wtake2  30 s old: an ordinary busy minute - no report, the holder lives,
#           and wtake2b counts the skip
#   wtake3  400 s old, but the start time is not the holder's: the PID now
#           belongs to another process; nothing is killed, the lock is taken
#   wtake4  400 s old and a zombie (busybox crond reaps its children every
#           10 s, so a holder that just died is usually one): taken over
#   wtake5  400 s old and it survives SIGKILL. PID 1 of the container stands
#           in for a holder stuck in the kernel (D state), which no container
#           can make; it is also the run's ancestor, and an ancestor is never
#           signalled. The lock stays, no report.
pstat() { # PID -> "STATE START", or "gone"
    if read -r _ps < "/proc/$1/stat" 2>/dev/null; then
        _ps=${_ps##*") "}; set -- $_ps; echo "$1 ${20}"
    else
        echo gone
    fi
}
upcs() { read -r _u _ < /tmp/fakeroot/proc/uptime; echo "${_u%.*}${_u#*.}"; }
plant() { # PID START AGE_S
    mkdir -p "$PRIV/run.lock"; echo "$1" > "$PRIV/run.lock/pid"
    echo "$(( $(upcs) - $3 * 100 )) $2" > "$PRIV/run.lock/info"
}
child_of() { # PPID [STATE] -> the first child (in that state)
    for _d in /proc/[0-9]*; do
        read -r _s < "$_d/stat" 2>/dev/null || continue
        _s=${_s##*") "}; set -- $_s
        [ "$2" = "$_cp" ] && { [ -z "$_cst" ] || [ "$1" = "$_cst" ]; } && { echo "${_d#/proc/}"; return 0; }
    done
    return 0
}
mkholder() { # -> H (a shell that execs sleep) and C, its child
    sh -c 'sleep 1000 & exec sleep 1001' &
    H=$!; C=""; _n=0; _cp=$H; _cst=""
    while [ -z "$C" ] && [ $_n -lt 50 ]; do C=$(child_of); [ -z "$C" ] && sleep 0.1; _n=$((_n + 1)); done
}
fresh
mkholder
set -- $(pstat "$H"); plant "$H" "$2" 400
echo "# wtake1" >> $OUT/logger.log
pl wtake1
sh agent_openwrt.sh --dry-run > $OUT/wtake1.json 2> $OUT/wtake1.err
echo "# end" >> $OUT/logger.log
echo "holder=$(pstat "$H") child=$(pstat "$C")" > $OUT/wtake1_procs.txt
if [ -d "$PRIV/run.lock" ]; then echo yes; else echo no; fi > $OUT/wtake1_lock.txt
kill -9 "$H" "$C" 2>/dev/null || true
resp 200 '{"status":"ok"}'
pl wtake1b
STATUS_TEST_RESPONSE=/tmp/wack-resp.json sh agent_openwrt.sh --dry-run > $OUT/wtake1b.json 2> $OUT/wtake1b.err
pl wtake1c
sh agent_openwrt.sh --dry-run > $OUT/wtake1c.json 2> $OUT/wtake1c.err
fresh
mkholder
set -- $(pstat "$H"); plant "$H" "$2" 30
pl -wtake2
sh agent_openwrt.sh --dry-run > $OUT/wtake2.json 2> $OUT/wtake2.err
echo "holder=$(pstat "$H" | cut -c1) child=$(pstat "$C" | cut -c1)" > $OUT/wtake2_procs.txt
kill -9 "$H" "$C" 2>/dev/null || true
rm -rf "$PRIV/run.lock"
pl wtake2b
sh agent_openwrt.sh --dry-run > $OUT/wtake2b.json 2> $OUT/wtake2b.err
fresh
mkholder
set -- $(pstat "$H"); plant "$H" "$(( $2 + 7 ))" 400
pl wtake3
sh agent_openwrt.sh --dry-run > $OUT/wtake3.json 2> $OUT/wtake3.err
echo "holder=$(pstat "$H" | cut -c1) child=$(pstat "$C" | cut -c1)" > $OUT/wtake3_procs.txt
kill -9 "$H" "$C" 2>/dev/null || true
fresh
# A zombie: `sleep 0.1` ends, and its parent (exec'd into sleep 1002) never
# reaps it.
sh -c 'sleep 0.1 & exec sleep 1002' &
ZP=$!; Z=""; _n=0; _cp=$ZP; _cst=Z
while [ -z "$Z" ] && [ $_n -lt 50 ]; do sleep 0.1; Z=$(child_of); _n=$((_n + 1)); done
set -- $(pstat "$Z"); plant "$Z" "$2" 400
pl wtake4
sh agent_openwrt.sh --dry-run > $OUT/wtake4.json 2> $OUT/wtake4.err
echo "zombie=$(pstat "$Z" | cut -c1)" > $OUT/wtake4_procs.txt
kill -9 "$ZP" 2>/dev/null || true
fresh
set -- $(pstat 1); plant 1 "$2" 400
echo "# wtake5" >> $OUT/logger.log
pl -wtake5
sh agent_openwrt.sh --dry-run > $OUT/wtake5.json 2> $OUT/wtake5.err
echo "# end" >> $OUT/logger.log
{ cat "$PRIV/run.lock/pid"; cat "$PRIV/skipped"; } > $OUT/wtake5_lock.txt 2>/dev/null || true
if [ -e "$PRIV/run.lock/killed" ]; then echo yes; else echo no; fi > $OUT/wtake5_killed.txt
rm -rf "$PRIV/run.lock"
fresh

# --- wtake6..wtake8: what a takeover leaves behind ----------------------------
#   wtake6  a REAL run hangs in its first df (BK_STUB_DF_HOLD) after it has
#           read run.total and run.cpu of the run before it (wtake6a), and is
#           taken over 400 s later: the report says null for both, not the
#           numbers of wtake6a - a killed run runs no EXIT trap
#   wtake7  a run whose lock another run holds by the time it ends (a
#           stand-in PID goes into run.lock/pid while it waits 5 s in df):
#           its EXIT trap leaves that lock, and run.total, alone
#   wtake8  a lock marked `killed` whose PID is gone: a takeover signalled a
#           run the kernel still held (the lock was kept for it), and it has
#           died since - the run that reclaims the lock counts it. wtake5's
#           holder is an ancestor, never signalled, so it gets no mark.
# Not covered here: a process that no signal ends (D state). The takeover's
# other half - the holder dies, its child stays in D and keeps the lock -
# needs a frozen filesystem (fsfreeze), which only a privileged container has.
held() { # until the held run has reached its df
    _n=0; while [ -f /tmp/df.hold ] && [ $_n -lt 600 ]; do sleep 0.1; _n=$((_n + 1)); done
}
fresh
pl wtake6a
sh agent_openwrt.sh --dry-run > $OUT/wtake6a.json 2> $OUT/wtake6a.err
{ cat "$PRIV/run.total"; cat "$PRIV/run.cpu"; } > $OUT/wtake6a_files.txt 2>/dev/null || true
touch /tmp/df.hold
BK_STUB_DF_HOLD=/tmp/df.hold sh agent_openwrt.sh --dry-run > /dev/null 2> $OUT/wtake6h.err &
W=$!
held
read -r _ws _wst < "$PRIV/run.lock/info" || true
echo "$(( $(upcs) - 40000 )) $_wst" > "$PRIV/run.lock/info"
pl wtake6
sh agent_openwrt.sh --dry-run > $OUT/wtake6.json 2> $OUT/wtake6.err
wait "$W" 2>/dev/null || true
echo "wedged=$(pstat "$W")" > $OUT/wtake6_procs.txt
fresh
touch /tmp/df.hold
pl wtake7
BK_STUB_DF_HOLD=/tmp/df.hold BK_STUB_DF_HOLD_S=5 sh agent_openwrt.sh --dry-run > $OUT/wtake7.json 2> $OUT/wtake7.err &
W=$!
held
sleep 1000 &
S7=$!
echo "$S7" > "$PRIV/run.lock/pid"
wait "$W" || true
{ echo "$S7"; cat "$PRIV/run.lock/pid" 2>/dev/null || echo none; if [ -e "$PRIV/run.total" ]; then echo total; else echo no-total; fi; } > $OUT/wtake7_lock.txt
kill -9 "$S7" 2>/dev/null || true
wait "$S7" 2>/dev/null || true
fresh
sh -c 'exit 0' &
D8=$!
wait "$D8" || true
plant "$D8" 1 400
: > "$PRIV/run.lock/killed"
pl wtake8
sh agent_openwrt.sh --dry-run > $OUT/wtake8.json 2> $OUT/wtake8.err
if [ -d "$PRIV/run.lock" ]; then echo yes; else echo no; fi > $OUT/wtake8_lock.txt
fresh

# --- wtake9: a syslog that takes nothing (0.1.12.1) --------------------------
# wtake1 once more, with a logger that never returns (BK_STUB_LOGGER=hang:
# logd stopped, syslog-ng on a disk that hangs). Its line may cost the
# takeover a second, never the takeover itself: the holder and its child are
# killed and the run takes the lock - its first df (BK_STUB_DF_HOLD) marks the
# moment it got past the lock, timed on the container's own clock - and the
# logger it started is not left behind. A run that waited for its logger
# would never get that far, so both waits below have a deadline, and a run
# still there at the second one is killed.
realcs() { read -r _u _ < /proc/uptime; echo "${_u%.*}${_u#*.}"; }
fresh
mkholder
set -- $(pstat "$H"); plant "$H" "$2" 400
touch /tmp/df.hold
echo "# wtake9" >> $OUT/logger.log
_t0=$(realcs)
pl wtake9
BK_STUB_LOGGER=hang BK_STUB_DF_HOLD=/tmp/df.hold BK_STUB_DF_HOLD_S=1 sh agent_openwrt.sh --dry-run > $OUT/wtake9.json 2> $OUT/wtake9.err &
W=$!
held
_t1=$(realcs)
_wl=none; read -r _wl 2>/dev/null < "$PRIV/run.lock/pid" || true
_n=0
while [ $_n -lt 1200 ]; do
    case "$(pstat "$W")" in gone|Z*) break ;; esac
    sleep 0.1; _n=$((_n + 1))
done
case "$(pstat "$W")" in gone|Z*) _wend=done ;; *) _wend=hung; kill -9 "$W" 2>/dev/null || true ;; esac
wait "$W" 2>/dev/null || true
echo "# end" >> $OUT/logger.log
rm -f /tmp/df.hold
if [ "$_wl" = "$W" ]; then _wl=run; else _wl="pid$_wl"; fi
echo "holder=$(pstat "$H") child=$(pstat "$C") lock=$_wl claim_cs=$((_t1 - _t0)) end=$_wend" > $OUT/wtake9_procs.txt
# What became of each logger the run started: gone, or a zombie nobody has
# reaped yet - never still running. One that is gets killed here.
: > $OUT/wtake9_loggers.txt
if [ -f $OUT/logger_hung.log ]; then
    while read -r _lp _; do
        pstat "$_lp" >> $OUT/wtake9_loggers.txt
        kill -9 "$_lp" 2>/dev/null || true
    done < $OUT/logger_hung.log
fi
kill -9 "$H" "$C" 2>/dev/null || true
fresh

# --- wskip1..wskip2c: the skip counters are folded (IO-03) -------------------
#   wskip1  25,000 lines from a month the server was out of reach, 200 more
#           appended WHILE the run folds them, and a POST that fails: every
#           line is counted exactly once - by this run or left for the next
#   wskip2  a total already near the server's range check, lines of an older
#           agent on top (with a "p"): each counter stops at 100,000;
#           wskip2b is accepted and clears it, wskip2c measures 0 again
fresh
awk 'BEGIN { for (i = 0; i < 25000; i++) print "l" }' > "$PRIV/skipped"
( _i=0; while [ $_i -lt 200 ]; do printf 'l\n' >> "$PRIV/skipped"; _i=$((_i + 1)); done ) &
_app=$!
resp 000 ''
pl wskip1
STATUS_TEST_RESPONSE=/tmp/wack-resp.json sh agent_openwrt.sh --dry-run > $OUT/wskip1.json 2> $OUT/wskip1.err || true
wait "$_app" || true
cat "$PRIV/skipped.total" > $OUT/wskip1_total.txt 2>/dev/null || true
if [ -f "$PRIV/skipped" ]; then wc -l < "$PRIV/skipped" | tr -cd '0-9'; else echo 0; fi > $OUT/wskip1_left.txt
if [ -s "$PRIV/skipped.fold" ]; then echo yes; else echo no; fi > $OUT/wskip1_fold.txt
fresh
printf '99999 100000 7\n' > "$PRIV/skipped.total"
printf 'l\nl\nl\np\n' > "$PRIV/skipped"
pl wskip2
sh agent_openwrt.sh --dry-run > $OUT/wskip2.json 2> $OUT/wskip2.err
resp 200 '{"status":"ok"}'
pl wskip2b
STATUS_TEST_RESPONSE=/tmp/wack-resp.json sh agent_openwrt.sh --dry-run > $OUT/wskip2b.json 2> $OUT/wskip2b.err
pl wskip2c
sh agent_openwrt.sh --dry-run > $OUT/wskip2c.json 2> $OUT/wskip2c.err
fresh

# --- wlp1..wlp3: the debug copy of the payload only when it helps (IO-11) ----
# A plain --dry-run keeps writing it (wlog1, w18 and wpriv read it). Through
# the response seam the run is a cron run: a failed POST keeps the copy
# (wlp1), an accepted one removes it (wlp2), and the owner's flag file keeps
# it on every run (wlp3).
resp 000 ''
pl wlp1
STATUS_TEST_RESPONSE=/tmp/wack-resp.json sh agent_openwrt.sh --dry-run > $OUT/wlp1.json 2> $OUT/wlp1.err || true
ls -l "$PRIV/last-payload.json" 2>/dev/null | cut -c1-10 > $OUT/wlp1_mode.txt
cp "$PRIV/last-payload.json" $OUT/wlp1_last.json 2>/dev/null || true
resp 200 '{"status":"ok"}'
pl wlp2
STATUS_TEST_RESPONSE=/tmp/wack-resp.json sh agent_openwrt.sh --dry-run > $OUT/wlp2.json 2> $OUT/wlp2.err
if [ -e "$PRIV/last-payload.json" ]; then echo yes; else echo no; fi > $OUT/wlp2_file.txt
touch "$PRIV/last-payload.on"
pl wlp3
STATUS_TEST_RESPONSE=/tmp/wack-resp.json sh agent_openwrt.sh --dry-run > $OUT/wlp3.json 2> $OUT/wlp3.err
cp "$PRIV/last-payload.json" $OUT/wlp3_last.json 2>/dev/null || true
fresh

# --- wrej1..wrej6: a refused report is followed by a heartbeat (E3) -----------
# The seam writes the heartbeat next to the canned answer instead of POSTing.
#   wrej1   400: a heartbeat of a fixed shape - who, version, uptime, the code,
#           the payload's length, no member named (the report is valid JSON
#           here) - and the run's one log line says so
#   wrej1b  the next report is accepted: the refused minute counted as not
#           stored, and no heartbeat
#   wrej2   413: a heartbeat; the member scan runs on a 400 only
#   wrej3..5  401, 500 and 000: no heartbeat
#   wrej6   a member that is no JSON (sqm_enabled from a planted WAN path
#           cache): the 400's heartbeat names it, and only it. Not listed
#           with pl: its payload is invalid on purpose.
hb() { # TAG CODE BODY
    resp "$2" "$3"
    rm -f /tmp/wack-resp.json.heartbeat
    _rc=0
    STATUS_TEST_RESPONSE=/tmp/wack-resp.json sh agent_openwrt.sh --dry-run > "$OUT/$1.json" 2> "$OUT/$1.err" || _rc=$?
    echo "$_rc" > "$OUT/$1_rc.txt"
    if [ -e /tmp/wack-resp.json.heartbeat ]; then cp /tmp/wack-resp.json.heartbeat "$OUT/$1_hb.json"
    else echo none > "$OUT/$1_hb.json"; fi
    # The heartbeat holds the key: nothing of it stays in /tmp.
    rm -f /tmp/wack-resp.json.heartbeat
    grep 'Odeslani selhalo' /tmp/status-agent-openwrt.log 2>/dev/null | tail -n 1 > "$OUT/$1_log.txt" || true
}
echo "AGENT_KEY=HBTESTKEY01" > /root/agent/agent_openwrt.cfg
pl wrej1
hb wrej1 400 '{"success":false,"message":"Neplatny JSON format: Syntax error"}'
pl wrej1b
hb wrej1b 200 '{"status":"ok"}'
pl wrej2
hb wrej2 413 ''
pl wrej3
hb wrej3 401 '{"success":false}'
pl wrej4
hb wrej4 500 ''
pl wrej5
hb wrej5 000 ''
fresh
printf '%s\n{}\nmaybe\nnull\nnull\nnull\n\nend\n' "$(date +%s)" > "$PRIV/wan-path.cache"
hb wrej6 400 '{"success":false,"message":"Neplatny JSON format: Syntax error"}'
rm -f /root/agent/agent_openwrt.cfg
fresh

# --- wdl0..wdl2: the run's deadline (WW-04) -----------------------------------
# The POST's limit is what is left of 58 s after the start, minus 5 s for the
# name lookup, between 5 and 20 s; the service checks wait for the next minute
# below 12 s. logread moves the fake uptime (BK_STUB_UPTIME_ADD), so the run
# reaches its POST 0, 40 and 50 s late. The seam stands in for the POST, and
# the answer asks for one service check.
resp 200 '{"status":"ok","service_checks":[{"monitor_id":7,"process":"dnsmasq","port":53}]}'
pl wdl0
STATUS_TEST_RESPONSE=/tmp/wack-resp.json sh agent_openwrt.sh --dry-run > $OUT/wdl0.json 2> $OUT/wdl0.err
pl wdl1
BK_STUB_UPTIME_ADD=40 STATUS_TEST_RESPONSE=/tmp/wack-resp.json sh agent_openwrt.sh --dry-run > $OUT/wdl1.json 2> $OUT/wdl1.err
pl wdl2
BK_STUB_UPTIME_ADD=50 STATUS_TEST_RESPONSE=/tmp/wack-resp.json sh agent_openwrt.sh --dry-run > $OUT/wdl2.json 2> $OUT/wdl2.err
fresh

# --- wbnd1..wbnd7: bounded calls (C1, 0.1.15) ---------------------------------
# A tool that waits in the kernel no longer holds the run. df stands in for
# every bounded tool; each run's wall time is taken on the container's clock.
#   wbnd1  df_root hangs: killed after 5 s, hdd null, the run goes on (the
#          filesystem list is df_fs, its own tag), timeout:df_root
#   wbnd2  the next run skips df_root once: skipped:df_root
#   wbnd3  and the one after asks again: no token
#   wbnd4  a df_fs process the kernel still holds (planted: a live PID and
#          its start time in bnd.skip) is skipped while it lives: stuck:df_fs
#   wbnd5  it is gone: asked again, and syslog says so
#   wbnd6  df_root hangs and leaves a process outside its tree on the FIFO:
#          stuck:df_root, abandoned without waiting, the later calls of the
#          run get 1 s, and the FIFO is not left behind
#   wbnd7  the next run skips df_root once
bnd() { # TAG [VAR=VALUE...]: one dry run, its wall time and bnd.skip filed under TAG
    _bt=$1; shift
    _b0=$(realcs)
    pl "$_bt"
    env "$@" sh agent_openwrt.sh --dry-run > "$OUT/$_bt.json" 2> "$OUT/$_bt.err" || true
    echo $(( $(realcs) - _b0 )) > "$OUT/${_bt}_cs.txt"
    cat "$PRIV/bnd.skip" > "$OUT/${_bt}_skip.txt" 2>/dev/null || : > "$OUT/${_bt}_skip.txt"
    if [ -e "$PRIV/bnd.fifo" ]; then echo fifo; else echo none; fi > "$OUT/${_bt}_fifo.txt"
}
fresh
touch /tmp/df.hold
bnd wbnd1 BK_STUB_DF_HOLD=/tmp/df.hold BK_STUB_DF_HOLD_S=30
bnd wbnd2
bnd wbnd3
sleep 300 &
_bs=$!
read -r _bl < "/proc/$_bs/stat"; set -- ${_bl##*") "}
printf 'df_fs %s %s\n' "$_bs" "${20}" > "$PRIV/bnd.skip"
echo "# wbnd4" >> $OUT/logger.log
bnd wbnd4
kill -9 "$_bs" 2>/dev/null; wait "$_bs" 2>/dev/null || true
echo "# wbnd5" >> $OUT/logger.log
bnd wbnd5
echo "# end" >> $OUT/logger.log
fresh
touch /tmp/df.escape
echo "# wbnd6" >> $OUT/logger.log
bnd wbnd6 BK_STUB_DF_ESCAPE=/tmp/df.escape
echo "# end" >> $OUT/logger.log
bnd wbnd7
for _p in /proc/[0-9]*; do
    read -r _pc 2>/dev/null < "$_p/cmdline" || continue
    case "$_pc" in sleep60) kill -9 "${_p#/proc/}" 2>/dev/null ;; esac
done
rm -f /tmp/df.hold /tmp/df.escape
fresh

# --- wbnd8..wbnd10: the other bounded tools (C1) -------------------------------
# btrfs, nft, wg, top and logread under the same bound. BK_STUB_HANG names the
# stubs that hang (nft, wg, logread); top and btrfs hang from a PATH of their
# own: the container's top is busybox's (a stub in bin/ would change which
# form the agent picks), and there is no btrfs by default.
#   wbnd8   all five hang: each is killed at its bound, and what it would
#           have told is unknown - btrfs_errors, firewall_enabled and the
#           counters, wireguard_peers and both top lists are null, and the
#           WAN path is not cached with an unknown flowtable
#   wbnd9   the next run skips all five once, without calling them
#   wbnd10  they answer again (btrfs from a stub that counts 3 errors), and
#           the top snapshot and the log ring are left as empty files
mkdir -p /tmp/hangbin /tmp/okbin
printf '#!/bin/sh\nexec sleep 30\n' > /tmp/hangbin/top
cp /tmp/hangbin/top /tmp/hangbin/btrfs
cat > /tmp/okbin/btrfs <<'EOF_BTRFS'
#!/bin/sh
printf '[/dev/sda2].write_io_errs    0\n[/dev/sda2].read_io_errs     2\n'
printf '[/dev/sda2].flush_io_errs    0\n[/dev/sda2].corruption_errs  1\n'
printf '[/dev/sda2].generation_errs  0\n'
EOF_BTRFS
chmod +x /tmp/hangbin/top /tmp/hangbin/btrfs /tmp/okbin/btrfs
fresh
echo "# wbnd8" >> $OUT/nft_calls.log
bnd wbnd8 BK_STUB_HANG="nft wg logread" PATH="/tmp/hangbin:$PATH"
ls -A "$PRIV" > $OUT/wbnd8_priv.txt
echo "# wbnd9" >> $OUT/nft_calls.log
bnd wbnd9 PATH="/tmp/hangbin:$PATH"
echo "# wbnd10" >> $OUT/nft_calls.log
bnd wbnd10 PATH="/tmp/okbin:$PATH"
echo "# end" >> $OUT/nft_calls.log
printf 'top.out %s logread.out %s\n' "$(wc -c < "$PRIV/top.out" | tr -d ' ')" \
    "$(wc -c < "$PRIV/logread.out" | tr -d ' ')" > $OUT/wbnd10_scratch.txt
for _p in /proc/[0-9]*; do
    read -r _pc 2>/dev/null < "$_p/cmdline" || continue
    case "$_pc" in sleep30) kill -9 "${_p#/proc/}" 2>/dev/null ;; esac
done
rm -rf /tmp/hangbin /tmp/okbin
fresh

# --- wbnd11..wbnd13: a radio, Tailscale and netifd (C1, 0.1.17) ----------------
#   wbnd11  the driver of phy0-ap0 is stuck, so is tailscale, and netifd gives
#           ubus no answer: the other radios are there, this one with
#           only what hostapd said of it, and nobody knows how many clients there are
#   wbnd12  the next run asks neither of the two that were killed
#   wbnd13  and the one after does. No file with the clients' addresses stays.
echo "# wbnd11" >> $OUT/iwinfo_calls.log
bnd wbnd11 BK_STUB_HANG="radio tailscale netifd"
echo "# wbnd12" >> $OUT/iwinfo_calls.log
bnd wbnd12 BK_STUB_HANG="radio tailscale"
echo "# wbnd13" >> $OUT/iwinfo_calls.log
bnd wbnd13
echo "# end" >> $OUT/iwinfo_calls.log
ls -A "$PRIV" > $OUT/wbnd13_priv.txt
fresh

# --- wbndl: bk_bounded itself, lifted from the agent (C1) ----------------------
# What a full run cannot make happen on cue: a child of the shell that exits
# at the wrong moment, and a bound the run cuts short.
#   race     60 calls, each right after a child that exits at once: the open
#            of the FIFO is interrupted (EINTR) in a quarter to a third of
#            them on busybox 1.36, and every call must still be bounded and
#            answered (a skipped block used to leave a wait with no bound)
#   stretch  a child gone 3 s into a 5 s bound restarts busybox's read -t:
#            the call still ends within the bound and one slice
#   capped, late  the bound cut to 1 s by an earlier stuck call, then by the
#            run's deadline: "budget", and no skip line for the next run
#   rwq, rwh  the read-write fallback (the fourth open), forced: a quick
#            tool answers within a slice, a hung one is a timeout, not stuck
# A watchdog ends the shell if a call is not bounded after all.
sed -n -e '/^bk_proc_start() {/,/^}/p' -e '/^bk_lock_tree() {/,/^}/p' -e '/^bk_alive() {/,/^}/p' \
    -e '/^bk_bnd_note() {/,/^}/p' -e '/^bk_bnd_load() {/,/^}/p' -e '/^bk_bnd_cs() {/,/^}/p' \
    -e '/^bk_bnd_wait() {/,/^}/p' -e '/^bk_bounded() {/,/^}/p' agent_openwrt.sh > /tmp/bndl.sh
sed 's/_bb_try=0$/_bb_try=3/' /tmp/bndl.sh > /tmp/bndl-rw.sh
bndl() { # LIFTED-FILE: the agent's bounded calls in a shell of their own
    BK_PRIVATE_DIR=/tmp/bndl.d; rm -rf "$BK_PRIVATE_DIR"; mkdir -p "$BK_PRIVATE_DIR"
    BK_BND_FIFO=$BK_PRIVATE_DIR/bnd.fifo; BK_BND_SKIP=$BK_PRIVATE_DIR/bnd.skip
    BK_BND_RESERVE_S=10; BK_NL='
'
    bk_bnd_fifo=""; bk_bnd_skip=""; bk_bnd_stuck=""; bk_bnd_errs=""
    bk_syslog() { echo "syslog: $1"; }
    bk_proc_where() { _pw=wchan; }
    bk_time_left() { _left=""; }
    . "$1"
}
watched() { # OUTFILE CMD...: CMD in the background, killed after 90 s
    _wo=$1; shift
    "$@" > "$_wo" 2>&1 &
    _wl=$!
    # Looks once a second, so it leaves no sleep behind once CMD is reaped.
    ( _wn=0
      while [ "$_wn" -lt 90 ] && kill -0 "$_wl" 2>/dev/null; do sleep 1; _wn=$((_wn + 1)); done
      kill -9 "$_wl" 2>/dev/null ) &
    _wk=$!
    wait "$_wl" 2>/dev/null || true
    wait "$_wk" 2>/dev/null || true
}
bndl_main() {
    # The agent runs without set -e: a read -t that times out is no error.
    set +e
    bndl /tmp/bndl.sh
    _ok=0; _i=0
    while [ "$_i" -lt 60 ]; do
        _i=$((_i + 1))
        true &
        bk_bounded 5 race "$BK_PRIVATE_DIR/out" echo "answer $_i"
        _a=""; read -r _a < "$BK_PRIVATE_DIR/out"
        [ "$_bb_rc" = 0 ] && [ "$_a" = "answer $_i" ] && _ok=$((_ok + 1))
    done
    echo "race $_ok/$_i"
    sleep 3 &
    _t0=$(realcs)
    bk_bounded 5 stretch "$BK_PRIVATE_DIR/out" sleep 30
    echo "stretch $_bb_rc $(( $(realcs) - _t0 ))"
    bk_bnd_stuck=1
    bk_bounded 5 capped "$BK_PRIVATE_DIR/out" sleep 30
    echo "capped $_bb_rc"
    bk_bnd_stuck=""
    bk_time_left() { _left=11; }
    bk_bounded 5 late "$BK_PRIVATE_DIR/out" sleep 30
    echo "late $_bb_rc"
    echo "errs$bk_bnd_errs"
    echo "skip $(tr '\n' ' ' < "$BK_BND_SKIP")"
}
bndl_rw() {
    # The agent runs without set -e: a read -t that times out is no error.
    set +e
    bndl /tmp/bndl-rw.sh
    _t0=$(realcs)
    bk_bounded 5 rwq "$BK_PRIVATE_DIR/out" echo quick
    _a=""; read -r _a < "$BK_PRIVATE_DIR/out"
    echo "rwq $_bb_rc $_a $(( $(realcs) - _t0 ))"
    bk_bounded 2 rwh "$BK_PRIVATE_DIR/out" sleep 30
    echo "rwh $_bb_rc"
    echo "errs$bk_bnd_errs"
}
watched $OUT/wbndl.txt bndl_main
watched $OUT/wbndl_rw.txt bndl_rw
for _p in /proc/[0-9]*; do
    read -r _pc 2>/dev/null < "$_p/cmdline" || continue
    case "$_pc" in sleep30) kill -9 "${_p#/proc/}" 2>/dev/null ;; esac
done
rm -rf /tmp/bndl.d /tmp/bndl.sh /tmp/bndl-rw.sh

# --- wsc1: what "the port listens" is read from (R6) --------------------------
# A service check asks for the port when its process is not found, and Service
# Discovery counts a listening port as evidence. A port also stands in the
# remote column of every outgoing connection: the agent's own HTTPS POST
# leaves a TIME_WAIT socket with remote :01BB (443) for a minute, and that
# kept a stopped service on 443 UP. Only the local column counts, for TCP in
# LISTEN (0A) only, for UDP a bound socket without a peer (07). Every port the
# old grep would have credited stands in the fake tables:
#   443   only the remote port of a TIME_WAIT            -> not running
#   22    LISTEN on 0.0.0.0                              -> running
#   80    LISTEN on :: (tcp6)                            -> running
#   53    UDP bound on 0.0.0.0                           -> running
#   5353  UDP bound on :: (udp6, a dual-stack daemon)    -> running
#   8080  CLOSE_WAIT left by a server that stopped       -> not running
#   1883  the local port of a connected UDP socket (01), and the remote port
#         of an outgoing TCP session to a broker         -> not running
# Discovery runs with its cache set aside and a config for Dropbear and
# Mosquitto: Dropbear has its port (22); Mosquitto's 1883 is only the client
# session and the connected socket, so it stays below the 50 % a report needs.
PNH='  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode'
UNH='   sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode ref pointer drops'
{ echo "$PNH"
  echo '   0: 00000000:0016 00000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 1001 1 0000000000000000 100 0 0 10 0'
  echo '   1: 0101A8C0:C350 0A0200C0:01BB 06 00000000:00000000 03:00000F9B 00000000     0        0 0 3 0000000000000000'
  echo '   2: 0101A8C0:1F90 0B0200C0:D431 08 00000000:00000000 00:00000000 00000000     0        0 1003 1 0000000000000000 20 4 0 10 -1'
  echo '   3: 0101A8C0:D6D8 0C0200C0:075B 01 00000000:00000000 02:000005DC 00000000     0        0 1007 2 0000000000000000 20 4 30 10 -1'
} > /tmp/fakeroot/proc/net/tcp
{ echo "$PNH"
  echo '   0: 00000000000000000000000000000000:0050 00000000000000000000000000000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 1004 1 0000000000000000 100 0 0 10 0'
} > /tmp/fakeroot/proc/net/tcp6
{ echo "$UNH"
  echo '  10: 00000000:0035 00000000:0000 07 00000000:00000000 00:00000000 00000000     0        0 1005 2 0000000000000000 0'
  echo '  11: 0101A8C0:075B 0A0200C0:E1F0 01 00000000:00000000 00:00000000 00000000     0        0 1006 2 0000000000000000 0'
} > /tmp/fakeroot/proc/net/udp
{ echo "$UNH"
  echo '  20: 00000000000000000000000000000000:14E9 00000000000000000000000000000000:0000 07 00000000:00000000 00:00000000 00000000     0        0 1008 2 0000000000000000 0'
} > /tmp/fakeroot/proc/net/udp6
SVC_CACHE=/tmp/status-agent-openwrt-services.cache
if [ -f "$SVC_CACHE" ]; then mv "$SVC_CACHE" "$SVC_CACHE.keep"; fi
mkdir -p /etc/mosquitto
: > /etc/config/dropbear; : > /etc/mosquitto/mosquitto.conf
resp 200 '{"status":"ok","service_checks":[{"monitor_id":7,"process":"","port":443},{"monitor_id":8,"process":"","port":22},{"monitor_id":9,"process":"","port":80},{"monitor_id":10,"process":"","port":53},{"monitor_id":11,"process":"","port":8080},{"monitor_id":12,"process":"","port":1883},{"monitor_id":13,"process":"","port":5353}]}'
pl wsc1
STATUS_TEST_RESPONSE=/tmp/wack-resp.json sh agent_openwrt.sh --dry-run > $OUT/wsc1.json 2> $OUT/wsc1.err
rm -f /tmp/fakeroot/proc/net/tcp /tmp/fakeroot/proc/net/tcp6 /tmp/fakeroot/proc/net/udp /tmp/fakeroot/proc/net/udp6 \
    /etc/config/dropbear /etc/mosquitto/mosquitto.conf "$SVC_CACHE"
if [ -f "$SVC_CACHE.keep" ]; then mv "$SVC_CACHE.keep" "$SVC_CACHE"; fi
fresh
# Docker, WireGuard, Sentinel and OpenVPN running as they run on a router
# (R106): dockerd with its socket and /etc/config/dockerd, a WireGuard
# interface with a peer that handshook and the netifd handler on UDP 51820,
# sentinel-proxy with /etc/config/sentinel, openvpn on UDP 1194. The socket
# is syslogd's /dev/log, the one unix socket busybox can make here.
if [ -f "$SVC_CACHE" ]; then mv "$SVC_CACHE" "$SVC_CACHE.keep"; fi
mkdir -p /lib/netifd/proto /var/run
: > /etc/config/dockerd; : > /etc/config/sentinel; : > /etc/config/openvpn; : > /lib/netifd/proto/wireguard.sh
syslogd -O /dev/null
ln -s /dev/log /var/run/docker.sock
{ echo "$UNH"
  echo '  10: 00000000:04AA 00000000:0000 07 00000000:00000000 00:00000000 00000000     0        0 1011 2 0000000000000000 0'
  echo '  11: 00000000:CA6C 00000000:0000 07 00000000:00000000 00:00000000 00000000     0        0 0 2 0000000000000000 0'
} > /tmp/fakeroot/proc/net/udp
pl wsvc1
BK_STUB_PIDOF_RUNNING="dockerd sentinel-proxy openvpn" sh agent_openwrt.sh --dry-run > $OUT/wsvc1.json 2> $OUT/wsvc1.err
# The same router as a WireGuard client: no listen_port in uci, so no port
# is claimed, though something listens on 51820.
rm -f "$SVC_CACHE"
pl wsvc2
BK_STUB_WG_PORT=none BK_STUB_PIDOF_RUNNING="dockerd sentinel-proxy openvpn" sh agent_openwrt.sh --dry-run > $OUT/wsvc2.json 2> $OUT/wsvc2.err
killall syslogd 2>/dev/null || true
rm -f /etc/config/dockerd /etc/config/sentinel /etc/config/openvpn /lib/netifd/proto/wireguard.sh \
    /var/run/docker.sock /tmp/fakeroot/proc/net/udp "$SVC_CACHE"
if [ -f "$SVC_CACHE.keep" ]; then mv "$SVC_CACHE.keep" "$SVC_CACHE"; fi
fresh

# --- wupd1, wupd2: the self-update swap (IO-07) ------------------------------
# The update itself runs only after a real 200 and never under the response
# seam, so the swap is one function, taken out of the agent by name and run
# here (inside an `if`, because of `set -e`). The target lives in the
# container's overlay root and the download in /dev/shm (tmpfs): two
# filesystems, like /usr/bin (overlay) and /tmp (tmpfs) on a router - the case
# that turned 0.1.8's `mv` into unlink + copy. Not on /work: Docker Desktop's
# bind mount itself fails an open now and then while a rename runs (5 of 101
# samples, measured), which no router filesystem does.
#   wupd1  a poller reads the target's size the whole time: it may only ever
#          see the old or the new size, never a missing or a short file;
#          afterwards the target is the new file, executable, with no .bak
#          and no .new next to it - and the old file is agent_openwrt.sh.prev
#          (W1-B), a hard link: the rollback costs no flash
#   wupd2  the flash has 100 kB left (the df stub): nothing is written, the
#          target is untouched and the reason is "space" - and the .new an
#          interrupted swap left behind is gone, or it would hold that room
#          for good
# The swap self-checks the new copy (bk_selfcheck, which runs it with
# --selfcheck), so that function and bk_slurp come along.
sed -n -e '/^bk_dirname() {/,/^}/p' -e '/^bk_slurp() {/,/^}/p' -e '/^BK_SELFCHECK_TIMEOUT_S=/p' \
    -e '/^bk_selfcheck() {/,/^}/p' -e '/^bk_upd_room() {/,/^}/p' -e '/^bk_self_replace() {/,/^}/p' agent_openwrt.sh > /tmp/sr.sh
UPD=/root/upd; NEWF=/dev/shm/upd-new.sh
rm -rf "$UPD"; mkdir -p "$UPD"
cp agent_openwrt.sh "$UPD/agent_openwrt.sh"
{ sed 's/^AGENT_VERSION=.*/AGENT_VERSION="9.9.9"/' agent_openwrt.sh; echo "# the update of wupd1"; } > "$NEWF"
{ wc -c < "$UPD/agent_openwrt.sh" | tr -cd '0-9'; echo; wc -c < "$NEWF" | tr -cd '0-9'; echo; } > $OUT/wupd1_sizes.txt
rm -f /tmp/upd.done /tmp/upd-seen.txt
# Every sample is a size, or "missing" when the target could not be opened.
( while [ ! -f /tmp/upd.done ]; do
      _sz=$(wc -c < "$UPD/agent_openwrt.sh" 2>/dev/null) || _sz=missing
      echo "${_sz:-missing}" | tr -d ' '
  done >> /tmp/upd-seen.txt ) &
_poll=$!
sleep 0.3
( BK_NL='
'; BK_CR=$(printf '\r'); BK_PRIVATE_DIR=/dev/shm; . /tmp/sr.sh
  if bk_self_replace "$NEWF" "$UPD/agent_openwrt.sh" 9.9.9; then echo "rc=0 err=$_sr_err prev=$_sr_prev"; else echo "rc=1 err=$_sr_err prev=$_sr_prev"; fi ) > $OUT/wupd1_rc.txt
sleep 0.3
touch /tmp/upd.done
wait "$_poll" || true
sort -u /tmp/upd-seen.txt > $OUT/wupd1_seen.txt
if cmp -s "$NEWF" "$UPD/agent_openwrt.sh"; then echo same; else echo differ; fi > $OUT/wupd1_cmp.txt
if cmp -s agent_openwrt.sh "$UPD/agent_openwrt.sh.prev"; then echo same; else echo differ; fi > $OUT/wupd1_prev.txt
ls -A "$UPD" > $OUT/wupd1_dir.txt
ls -l "$UPD/agent_openwrt.sh" | cut -c1-10 > $OUT/wupd1_mode.txt
rm -f "$UPD/agent_openwrt.sh.prev"
cp agent_openwrt.sh "$UPD/agent_openwrt.sh"
printf 'half of an agent\n' > "$UPD/agent_openwrt.sh.new"
( export BK_STUB_DF_AVAIL=100; BK_NL='
'; BK_CR=$(printf '\r'); BK_PRIVATE_DIR=/dev/shm; . /tmp/sr.sh
  if bk_self_replace "$NEWF" "$UPD/agent_openwrt.sh" 9.9.9; then echo "rc=0 err=$_sr_err need=$_sr_need"; else echo "rc=1 err=$_sr_err need=$_sr_need"; fi ) > $OUT/wupd2_rc.txt
if cmp -s agent_openwrt.sh "$UPD/agent_openwrt.sh"; then echo same; else echo differ; fi > $OUT/wupd2_cmp.txt
ls -A "$UPD" > $OUT/wupd2_dir.txt
wc -l < /tmp/upd-seen.txt | tr -cd '0-9' > $OUT/wupd1_samples.txt
rm -rf "$UPD" "$NEWF" /tmp/upd-seen.txt /tmp/upd.done /tmp/sr.sh

# --- wupd3..wupd15, wprob1..7, wconf0..2: the whole self-update (W1-B) --------
# Through the real agent, on a COPY in /root/upd (its own cfg: AUTO_UPDATE=1),
# on canned answers, with STATUS_TEST_UPDATE letting the run go on into the
# update, and update-curl.sh as the server's file store (/srv/upd). After
# every refusal the target must be byte-identical to the agent it was:
#   wupd3   an OLDER version offered: refused before any download
#   wupd4   the SAME version offered: the same
#   wupd5   a download cut short (its own sha, so the sha check passes): no
#           end mark, refused - and remembered next to the agent on the
#           flash (agent_openwrt.sh.refused): wupd5b downloads nothing
#   wupd6   the end mark names another version than the one offered
#   wupd7   the self-check answers as another agent type
#   wupd8   the self-check hangs: killed after 10 s with everything it
#           started, refused and remembered like any other verdict
#   wupd9   the sha does not match: refused and NOT remembered on the flash
#           (a transfer can fail once). wupd9b, a minute later, leaves the
#           file alone and says so in its report, wupd9c an hour later
#           downloads it again
#   wupd10  --selfcheck by hand, without the updater's variable: refused,
#           exit 2, nothing printed; wupd10b as the updater runs it
#   wupd11  the next release as it will be published: taken, the old file
#           kept as .prev, the probation started
#   wupd12  no room on the flash (the df stub), so nothing comes down and no
#           mark is written, wupd12b a minute later says it in its report.
#           wupd12c: another sha is tried at once, though there is no room
#           either. wupd12d: there is room now, but the six hours are not
#           over. wupd12e: they are, and the version is taken
#   wupd13  the folder takes no mark: nothing comes down, wupd13b waits
#   wupd14  the server has no such file: wupd14b waits, wupd14c asks an hour
#           later
#   wupd15  a file refused for good says so in the report too, and switched
#           off (wupd15b) the update says nothing
#   wprob1..2  the server is out of reach (000): the runs count, nothing is
#           refused, the new version stays - an outage is no verdict
#   wprob3..5  the server answers 400 to every report: three refusals
#   wprob6  the next run rolls it back to .prev and remembers its sha
#   wprob7  after a reboot (the tmpfs is gone) the old version is offered the
#           same file again: no download - the verdict is on the flash
#   wbad1   two days later (the verdict dated back 48 h): still no download,
#           a remembered file has no expiry
#   wbad2   the same version published again as other bytes (a new sha):
#           downloaded, checked and taken like any release
#   wbadl   the list itself (its functions lifted from the agent): the last
#           8 shas, newest last, a sha refused again moves to the end once
#   wconf0..2  the same release again on a fresh install (reset_upd removes
#           the remembered verdict with the rest), and the first accepted
#           report ends the probation: update.lastok, .prev gone; a later
#           report changes nothing
#   wlim0..1  the same release again, and 30 runs without any 200 behind it
#           (planted): the next run rolls it back though nothing was refused
#   wreb0..5  a reboot inside the probation: the tmpfs counters are gone after
#           one refusal, the flash mark next to .prev is not - the count starts
#           again, and three refusals after the reboot still roll it back
UPD=/root/upd
rm -rf "$UPD" /srv/upd /tmp/curlbin
mkdir -p "$UPD" /srv/upd /tmp/curlbin
cp /work/stubs/update-curl.sh /tmp/curlbin/curl
chmod +x /tmp/curlbin/curl
# A release as the server holds it: another AGENT_VERSION and its end mark.
mkrel() { # VERSION [VERSION IN THE END MARK]
    sed -e "s/^AGENT_VERSION=.*/AGENT_VERSION=\"$1\"/" -e "s/^# bk-agent-end .*/# bk-agent-end ${2:-$1}/" agent_openwrt.sh
}
mkrel 9.9.9 > /srv/upd/good.sh
# The same release republished with a fix: another sha, the same version and
# end mark (the comment goes in before the last line).
{ sed '$d' /srv/upd/good.sh; echo '# republished'; tail -n 1 /srv/upd/good.sh; } > /srv/upd/good2.sh
head -c 150000 /srv/upd/good.sh > /srv/upd/cut.sh
mkrel 9.9.9 9.9.8 > /srv/upd/wrongend.sh
sed 's/"agent_type":"openwrt","agent_version"/"agent_type":"bash","agent_version"/' /srv/upd/good.sh > /srv/upd/badtype.sh
sed 's/printf .{"agent_type":"openwrt","agent_version"/sleep 37; &/' /srv/upd/good.sh > /srv/upd/hang.sh
for _f in good good2 cut wrongend badtype hang; do
    printf '%s %s\n' "$_f" "$(sha256sum /srv/upd/$_f.sh | cut -d' ' -f1)"
done > $OUT/upd_fixtures.txt
usha() { sha256sum "/srv/upd/$1.sh" | cut -d' ' -f1; }
offer() { # FILE SHA VERSION: a 200 that offers FILE
    printf '200\n{"status":"ok","update_available":true,"update_url":"http:\\/\\/upd.test\\/%s.sh","update_sha256":"%s","latest_version":"%s"}\n' \
        "$1" "$2" "$3" > /tmp/upd-resp.json
}
# The verdicts live on the flash next to the agent, so `fresh` (a reboot)
# keeps them; each refusal case starts without the one before it.
forget() { rm -f "$UPD/agent_openwrt.sh.refused"; }
reset_upd() {
    rm -f "$UPD"/agent_openwrt.sh*
    cp agent_openwrt.sh "$UPD/agent_openwrt.sh"
    echo "AUTO_UPDATE=1" > "$UPD/agent_openwrt.cfg"
}
urun() { # TAG [-]: one cron-like run of the copy; what it left is filed under TAG
    # (-: a run that rolls back and prints no payload)
    echo "# $1" >> $OUT/upd_curl.log
    _rc=0
    pl "${2:+-}$1"
    ( cd "$UPD" && PATH="/tmp/curlbin:$PATH" STATUS_TEST_RESPONSE=/tmp/upd-resp.json STATUS_TEST_UPDATE=1 \
        sh "$UPD/agent_openwrt.sh" --dry-run > "$OUT/$1.json" 2> "$OUT/$1.err" ) || _rc=$?
    echo "$_rc" > "$OUT/$1_rc.txt"
    if cmp -s agent_openwrt.sh "$UPD/agent_openwrt.sh"; then echo old
    elif cmp -s /srv/upd/good.sh "$UPD/agent_openwrt.sh"; then echo new
    else echo other; fi > "$OUT/$1_target.txt"
    if [ -e "$UPD/agent_openwrt.sh.prev" ]; then
        if cmp -s agent_openwrt.sh "$UPD/agent_openwrt.sh.prev"; then echo old; else echo other; fi
    else echo none; fi > "$OUT/$1_prev.txt"
    ls -A "$UPD" > "$OUT/$1_dir.txt"
    cat "$UPD/agent_openwrt.sh.probation" > "$OUT/$1_mark.txt" 2>/dev/null || echo none > "$OUT/$1_mark.txt"
    # probation, the remembered shas (one line, entries joined by ","), lastok
    {
        cat "$PRIV/update.probation" 2>/dev/null || echo none
        if [ -f "$UPD/agent_openwrt.sh.refused" ]; then
            tr '\n' ',' < "$UPD/agent_openwrt.sh.refused" | sed 's/,$//'; echo
        else
            echo none
        fi
        cat "$PRIV/update.lastok" 2>/dev/null || echo none
        cat "$PRIV/update.failed" 2>/dev/null || echo none
    } > "$OUT/$1_state.txt"
    for _f in update.dl update.check; do
        [ -e "$PRIV/$_f" ] && echo "$_f"
    done > "$OUT/$1_leftover.txt" || true
}
fresh
reset_upd
offer good "$(usha good)" 0.1.10
urun wupd3
offer good "$(usha good)" "$(sed -n 's/^AGENT_VERSION="\(.*\)"$/\1/p' agent_openwrt.sh)"
urun wupd4
offer cut "$(usha cut)" 9.9.9
urun wupd5
urun wupd5b
fresh; forget
offer wrongend "$(usha wrongend)" 9.9.9
urun wupd6
fresh; forget
offer badtype "$(usha badtype)" 9.9.9
urun wupd7
fresh; forget
offer hang "$(usha hang)" 9.9.9
urun wupd8
ps 2>/dev/null | grep -c "[s]leep 37" > $OUT/wupd8_procs.txt || true
fresh; forget
offer good 0000000000000000000000000000000000000000000000000000000000000000 9.9.9
cp /tmp/fakeroot/proc/uptime /tmp/upd-uptime.save
later() { # SECONDS on the router's own clock
    read -r _u1 _u2 < /tmp/fakeroot/proc/uptime
    echo "$(( ${_u1%%.*} + $1 )).00 $_u2" > /tmp/fakeroot/proc/uptime
}
urun wupd9
later 60
urun wupd9b
later 3600
urun wupd9c
fresh; forget
offer good "$(usha good)" 9.9.9
export BK_STUB_DF_AVAIL=120
urun wupd12
later 60
urun wupd12b
offer good2 "$(usha good2)" 9.9.9
urun wupd12c
unset BK_STUB_DF_AVAIL
later 21500
urun wupd12d
later 200
urun wupd12e
fresh; reset_upd
offer good "$(usha good)" 9.9.9
mkdir "$UPD/agent_openwrt.sh.probation"
urun wupd13
later 60
urun wupd13b
rmdir "$UPD/agent_openwrt.sh.probation"
fresh
offer nosuch "$(usha good)" 9.9.9
urun wupd14
later 60
urun wupd14b
later 3600
urun wupd14c
fresh
offer wrongend "$(usha wrongend)" 9.9.9
urun wupd15
later 60
urun wupd15a
echo "AUTO_UPDATE=0" > "$UPD/agent_openwrt.cfg"
urun wupd15b
cp /tmp/upd-uptime.save /tmp/fakeroot/proc/uptime
fresh; reset_upd
# --selfcheck is answered before the private directory, the lock and the
# log: nothing of the run may be left behind by either call.
wc -c < /tmp/status-agent-openwrt.log | tr -cd '0-9' > $OUT/wupd10_log_before.txt
_rc=0; sh "$UPD/agent_openwrt.sh" --selfcheck > $OUT/wupd10.out 2> $OUT/wupd10.err || _rc=$?
echo "$_rc" > $OUT/wupd10_rc.txt
_rc=0; BK_UPDATE_SELFCHECK=1 sh "$UPD/agent_openwrt.sh" --selfcheck > $OUT/wupd10b.out 2> $OUT/wupd10b.err || _rc=$?
echo "$_rc" > $OUT/wupd10b_rc.txt
wc -c < /tmp/status-agent-openwrt.log | tr -cd '0-9' > $OUT/wupd10_log_after.txt
ls -A "$PRIV" > $OUT/wupd10_priv.txt
fresh
offer good "$(usha good)" 9.9.9
urun wupd11
# From here the copy IS 9.9.9: first the server is out of reach, then every
# report it sends is refused.
printf '000\n\n' > /tmp/upd-resp.json
urun wprob1
urun wprob2
printf '400\n{"error":"Invalid JSON"}\n' > /tmp/upd-resp.json
for _i in 3 4 5; do urun "wprob$_i"; done
urun wprob6 -
fresh
offer good "$(usha good)" 9.9.9
urun wprob7
# The verdict dated two days back: with the old day-long memory this run
# would download and install the file again.
printf '%s %s\n' "$(usha good)" "$(( $(date +%s) - 172800 ))" > "$UPD/agent_openwrt.sh.refused"
urun wbad1
offer good2 "$(usha good2)" 9.9.9
urun wbad2
fresh
# The list itself, from the agent's own functions: ten verdicts keep the last
# eight, newest last; one refused again moves to the end once; a damaged
# line or a non-hex sha refuses nothing.
sed -n -e '/^BK_UPD_BAD_MAX=/p' -e '/^bk_upd_bad() {/,/^}/p' -e '/^bk_upd_is_bad() {/,/^}/p' agent_openwrt.sh > /tmp/badl.sh
(
    BK_UPD_BAD=/tmp/badl.refused; rm -f "$BK_UPD_BAD"
    . /tmp/badl.sh
    s() { printf '%s' "$1" | sha256sum | cut -d' ' -f1; }
    for _i in 1 2 3 4 5 6 7 8 9 10; do bk_upd_bad "$(s "$_i")"; done
    echo "after10 $(cut -d' ' -f1 "$BK_UPD_BAD" | tr '\n' ' ')"
    echo "tsok $(awk '$2 ~ /^[0-9]+$/ && NF == 2' "$BK_UPD_BAD" | wc -l | tr -cd '0-9')"
    for _i in 1 2 3 10; do if bk_upd_is_bad "$(s "$_i")"; then echo "is$_i yes"; else echo "is$_i no"; fi; done
    bk_upd_bad "$(s 5)"
    echo "readd $(cut -d' ' -f1 "$BK_UPD_BAD" | tr '\n' ' ')"
    bk_upd_bad "not-a-sha"
    bk_upd_bad ""
    echo "invalid $(wc -l < "$BK_UPD_BAD" | tr -cd '0-9')"
    printf 'garbage line here\n\n' >> "$BK_UPD_BAD"
    if bk_upd_is_bad "$(s 5)"; then echo "damaged5 yes"; else echo "damaged5 no"; fi
    if bk_upd_is_bad "garbage"; then echo "damagedg yes"; else echo "damagedg no"; fi
    if bk_upd_is_bad ""; then echo "empty yes"; else echo "empty no"; fi
) > $OUT/wbadl.txt 2>&1
rm -f /tmp/badl.sh /tmp/badl.refused
reset_upd
offer good "$(usha good)" 9.9.9
urun wconf0
printf '200\n{"status":"ok"}\n' > /tmp/upd-resp.json
urun wconf1
urun wconf2
fresh
reset_upd
offer good "$(usha good)" 9.9.9
urun wlim0
printf '9.9.9 %s 30 0\n' "$(usha good)" > "$PRIV/update.probation"
printf '000\n\n' > /tmp/upd-resp.json
urun wlim1 -
fresh
reset_upd
offer good "$(usha good)" 9.9.9
urun wreb0
printf '400\n{"error":"Invalid JSON"}\n' > /tmp/upd-resp.json
urun wreb1
fresh
for _i in 2 3 4; do urun "wreb$_i"; done
urun wreb5 -
# A key the server no longer knows is no verdict on the version (R187):
# four reports answered 401 after an update count no refusal, and the new
# version stays. They are still runs without a report: at the 30-run limit
# a 401 rolls back like no answer at all (w401c1, w401c2).
fresh
reset_upd
offer good "$(usha good)" 9.9.9
urun w401a
printf '401\n{"success":false,"message":"Neplatny klic agenta nebo monitor neexistuje."}\n' > /tmp/upd-resp.json
for _i in 1 2 3 4; do urun "w401b$_i"; done
printf '9.9.9 %s 29 0\n' "$(usha good)" > "$PRIV/update.probation"
urun w401c1
urun w401c2 -
rm -rf "$UPD" /srv/upd /tmp/curlbin /tmp/upd-resp.json
fresh

# --- wcron0, wcron: the PATH of a cron job (LC-02) ---------------------------
# Debian's cron hands a job PATH=/usr/bin:/bin, and some OpenWrt builds leave
# out the sbin directories too; every tool that lives there then read as "not
# installed". `bridge` is the one 0.1.11 looked for by hand in /usr/sbin, and
# that special case is gone: here it is ONLY in /usr/sbin and the run's PATH
# does not name that directory. The switch ports must still be the same as a
# run with the full PATH (wcron0).
fresh
pl wcron0
sh agent_openwrt.sh --dry-run > $OUT/wcron0.json 2> $OUT/wcron0.err
fresh
stub_off bridge
cp /work/stubs/bridge.off /usr/sbin/bridge
pl wcron
PATH="/work/stubs/bin:/bin" sh agent_openwrt.sh --dry-run > $OUT/wcron.json 2> $OUT/wcron.err
rm -f /usr/sbin/bridge
stub_on bridge
fresh

# --- wbud0..wbud6: what a run costs, and the budget it must stay in (W1-7) ---
# The agent reports the CPU of its previous run (agent_prev_cpu_ms, taken by
# its EXIT trap from /proc/$$/stat), and a warm run of this harness is held to
# a fork budget, memory ceilings and a tmpfs budget - the numbers and why they are what they
# are sit next to the checks in assert_openwrt_payload.py.
#   wbud0  cold, on a clean private directory: there is no previous run - null
#   wbud1  warm, under busybox `time`: its forks from the PID namespace's
#          last-PID counter, its CPU and its largest process from wait4()
#   wbud2  warm again: reports wbud1's CPU, which must match what `time` saw;
#          its own forks and memory are held to the budget too; then the
#          private directory it leaves is listed (the tmpfs budget)
#   wbud6  warm, the shell's heap and stack sampled while it runs
#   wbud3  killed by SIGKILL while it waits on `wg`, long after it took the
#          lock: it has emptied run.cpu and never writes it back
#   wbud4  so it reports null, not wbud6's CPU (the dead holder's lock is
#          simply reclaimed: its PID is gone)
#   wbud5  run.cpu is there, but the version stamp is another version's
#          (a self-update just happened): null, not the old version's cost
# The detached SMART reader of a cold run forks on its own, into the same PID
# counter: the warm runs wait until it is gone.
fresh
resp 200 '{"status":"ok"}'
settle() {
    _st=0
    while ps | grep -q '[-]-smart-refresh' && [ "$_st" -lt 60 ]; do sleep 1; _st=$((_st + 1)); done
}
# PID delta minus 2: the fork of `time` itself and the one of the agent's sh
# (env execs it, no fork). A delta that went down wrapped at pid_max: "wrap",
# and the check reads the other warm run.
bud() {
    pl "$1"
    read -r _x _x _x _x _bp0 < /proc/loadavg
    time -f '%U %S %M' -o $OUT/$1_time.txt env STATUS_TEST_RESPONSE=/tmp/wack-resp.json \
        sh agent_openwrt.sh --dry-run > $OUT/$1.json 2> $OUT/$1.err
    read -r _x _x _x _x _bp1 < /proc/loadavg
    if [ "$_bp1" -ge "$_bp0" ]; then echo $((_bp1 - _bp0 - 2)); else echo wrap; fi > $OUT/$1_forks.txt
}
# busybox `time` prints %M as ru_maxrss * page size / 1024, and ru_maxrss is
# in kB already: the checks divide by the page size in kB, read here.
awk '/^KernelPageSize:/ { print $2; exit }' /proc/self/smaps > $OUT/wbud_pagekb.txt
pl wbud0
STATUS_TEST_RESPONSE=/tmp/wack-resp.json sh agent_openwrt.sh --dry-run > $OUT/wbud0.json 2> $OUT/wbud0.err
settle
bud wbud1
bud wbud2
# What the warm runs leave in the private directory: on a router that is
# tmpfs, i.e. RAM, one page per file at least. "BYTES PATH" per regular file.
find "$PRIV" -type f | while read -r _f; do
    printf '%s %s\n' "$(wc -c < "$_f" | tr -cd '0-9')" "${_f#"$PRIV"/}"
done > $OUT/wbud_priv.txt
# wbud6: warm, its shell's memory sampled every 20 ms from /proc/PID/status
# (the sleeps fork, so this is not a fork-counted run). RssAnon is the heap
# and stack - what a variable holding a big output grows - and unlike VmHWM
# it does not carry the busybox text, whose size depends on the CPU the image
# was built for. A sample misses a peak shorter than 20 ms, so this is a
# floor of the real peak: it can let a spike through, never fail a good run.
pl wbud6
STATUS_TEST_RESPONSE=/tmp/wack-resp.json sh agent_openwrt.sh --dry-run > $OUT/wbud6.json 2> $OUT/wbud6.err &
_bud=$!
_ban=0; _bhwm=""; _bn=0
while [ -d "/proc/$_bud" ]; do
    while read -r _k _v _x; do
        case "$_k" in
            RssAnon:) [ "$_v" -gt "$_ban" ] && _ban=$_v ;;
            VmHWM:) _bhwm=$_v ;;
        esac
    done < "/proc/$_bud/status" 2>/dev/null || true
    _bn=$((_bn + 1))
    sleep 0.02
done
wait "$_bud" 2>/dev/null || true
echo "$_ban $_bhwm $_bn" > $OUT/wbud6_mem.txt
mkdir -p /tmp/hangbin
printf '#!/bin/sh\necho $$ > /tmp/hang.pid\nexec sleep 60\n' > /tmp/hangbin/wg
chmod +x /tmp/hangbin/wg
rm -f /tmp/hang.pid
pl -wbud3
PATH="/tmp/hangbin:$PATH" STATUS_TEST_RESPONSE=/tmp/wack-resp.json sh agent_openwrt.sh --dry-run > $OUT/wbud3.json 2> $OUT/wbud3.err &
_bud=$!
_st=0
while [ ! -s /tmp/hang.pid ] && [ "$_st" -lt 300 ]; do sleep 0.1; _st=$((_st + 1)); done
# The size of run.cpu while wbud3 hangs: 0 = read and emptied.
wc -c < "$PRIV/run.cpu" 2>/dev/null | tr -cd '0-9' > $OUT/wbud3_runcpu.txt || true
kill -9 "$_bud" 2>/dev/null || true
kill "$(cat /tmp/hang.pid 2>/dev/null)" 2>/dev/null || true
wait "$_bud" 2>/dev/null || true
rm -rf /tmp/hangbin /tmp/hang.pid
pl wbud4
STATUS_TEST_RESPONSE=/tmp/wack-resp.json sh agent_openwrt.sh --dry-run > $OUT/wbud4.json 2> $OUT/wbud4.err
# wbud4 left its CPU in run.cpu; an older version is what the stamp says now.
cp "$PRIV/run.cpu" $OUT/wbud4_runcpu.txt 2>/dev/null || true
echo "0.0.0-old" > /tmp/status-agent-openwrt-version.stamp
pl wbud5
STATUS_TEST_RESPONSE=/tmp/wack-resp.json sh agent_openwrt.sh --dry-run > $OUT/wbud5.json 2> $OUT/wbud5.err
fresh

# --- wlog1..wlog9: the error lines behind log_errors_24h (W1-C3) -----------
# The payload runs carry the plain stub log (two error lines, a fixed date);
# these runs serve a log written relative to the stub's own clock, so every
# ts and the window can be checked to the second.
#   wlog1  the masking fixture (BK_STUB_LOG=pii): addresses, names, a DUID,
#          an e-mail, bytes that are not ASCII, and a cut through an address
#   wlog2  every date layout, in CEST: a zone-less time read without the
#          router's offset would be two hours off
#   wlog3  LOG_LINES_ENABLED=0 on the router: no lines, the counts still go
#   wlog4  the server answers "log_lines":false - this report was already
#          collected and carries the lines, the NEXT one must not
#   wlog5  ... on a fresh private directory (what a reboot leaves) and an
#          answer without the key: still off, the switch lives on flash
#   wlog6  "log_lines": true (with a space): this report is still off, the
#          switch is gone afterwards
#   wlog7  and the lines are back
#   wlog8  no log at all: every log field is null, never 0 and never []
#   wlog9  the lines that would make masking expensive: cut to 256 before
#          the masks, at a space; a printk stamp does not split repeats
BK_LOG_OFF=/root/agent/agent_openwrt.loglines-off
rm -f "$BK_LOG_OFF" $OUT/logread_now.log
fresh
# The stub notes its clock in logread_now.log; each run's note is kept.
pl wlog1
BK_STUB_LOG=pii sh agent_openwrt.sh --dry-run > $OUT/wlog1.json 2> $OUT/wlog1.err
mv $OUT/logread_now.log $OUT/wlog1_now.txt
cp "$PRIV/last-payload.json" $OUT/wlog1_last.json 2>/dev/null || true
fresh
pl wlog2
TZ=CET-1CEST,M3.5.0,M10.5.0/3 BK_STUB_LOG=formats sh agent_openwrt.sh --dry-run > $OUT/wlog2.json 2> $OUT/wlog2.err
mv $OUT/logread_now.log $OUT/wlog2_now.txt
fresh
echo "LOG_LINES_ENABLED=0" > /root/agent/agent_openwrt.cfg
pl wlog3
BK_STUB_LOG=pii sh agent_openwrt.sh --dry-run > $OUT/wlog3.json 2> $OUT/wlog3.err
rm -f /root/agent/agent_openwrt.cfg
fresh
resp 200 '{"status":"ok","log_lines":false}'
pl wlog4
BK_STUB_LOG=pii STATUS_TEST_RESPONSE=/tmp/wack-resp.json sh agent_openwrt.sh --dry-run > $OUT/wlog4.json 2> $OUT/wlog4.err
if [ -f "$BK_LOG_OFF" ]; then echo yes; else echo no; fi > $OUT/wlog4_flag.txt
fresh
resp 200 '{"status":"ok"}'
pl wlog5
BK_STUB_LOG=pii STATUS_TEST_RESPONSE=/tmp/wack-resp.json sh agent_openwrt.sh --dry-run > $OUT/wlog5.json 2> $OUT/wlog5.err
if [ -f "$BK_LOG_OFF" ]; then echo yes; else echo no; fi > $OUT/wlog5_flag.txt
resp 200 '{"status":"ok", "log_lines": true}'
pl wlog6
BK_STUB_LOG=pii STATUS_TEST_RESPONSE=/tmp/wack-resp.json sh agent_openwrt.sh --dry-run > $OUT/wlog6.json 2> $OUT/wlog6.err
if [ -f "$BK_LOG_OFF" ]; then echo yes; else echo no; fi > $OUT/wlog6_flag.txt
pl wlog7
BK_STUB_LOG=pii sh agent_openwrt.sh --dry-run > $OUT/wlog7.json 2> $OUT/wlog7.err
fresh
# busybox's own logread applet answers nothing without its syslogd.
stub_off logread
pl wlog8
sh agent_openwrt.sh --dry-run > $OUT/wlog8.json 2> $OUT/wlog8.err
stub_on logread
fresh
rm -f $OUT/logread_now.log
pl wlog9
BK_STUB_LOG=cut sh agent_openwrt.sh --dry-run > $OUT/wlog9.json 2> $OUT/wlog9.err
mv $OUT/logread_now.log $OUT/wlog9_now.txt
fresh
pl wlog10
BK_STUB_LOG=severity sh agent_openwrt.sh --dry-run > $OUT/wlog10.json 2> $OUT/wlog10.err
rm -f "$BK_LOG_OFF" $OUT/logread_now.log
fresh

# --- 0.1.10: a manual --dry-run leaves the cron run's cost alone ------------
# A dry run at a terminal (STATUS_TEST_TTY=1 stands in for one) prints and
# never POSTs, like an owner poking at it over SSH. The figures the cron run before it measured must
# still be there for the next real report, and nothing of its own written.
fresh
echo 1234 > "$PRIV/run.cpu"; echo 5678 > "$PRIV/run.total"
pl wdry
STATUS_TEST_TTY=1 sh agent_openwrt.sh --dry-run > $OUT/wdry.json 2> $OUT/wdry.err
{ cat "$PRIV/run.cpu"; cat "$PRIV/run.total"; } > $OUT/wdry_cost.txt 2>/dev/null
[ -d "$PRIV/run.lock" ] && echo yes > $OUT/wdry_lock.txt || echo no > $OUT/wdry_lock.txt
fresh

# --- 0.1.10: bk_js drops every control character JSON forbids raw -----------
# A TAB in a modem's operator name (or any 0x01-0x1F) made json_decode refuse
# the whole report. The function is taken from the agent itself and fed the
# characters; the host parses what comes out.
{ echo 'BK_CR=$(printf "\r"); BK_NL="'; echo '"'
  sed -n '/^bk_js() {/,/^}/p' agent_openwrt.sh
  echo 'bk_js "$(printf "a\tb\001c\037d\"e\\\\f\rg")"; printf "%s" "$_jr"'
} > /tmp/wjs.sh
sh /tmp/wjs.sh > $OUT/wjs.txt 2> $OUT/wjs.err

# --- wlte1, wlte2: the modem's web API can be switched off (0.1.12.1) --------
# LTE_API=off in agent_openwrt.cfg: not one request to the modem, while what
# netifd says about the link (up, uptime, address) is still reported. Any
# other value is the default, auto: a collector must not go off by a typo.
# Every run here files its modem calls between "# TAG" and "# end" in
# hilink_calls.log, and its syslog lines in logger.log (by_run reads them),
# because the runs around it call the stub modem and logger too.
hl() { # TAG [MODE]: one dry run against the stub modem in MODE (bin/wget)
    echo "# $1" >> $OUT/hilink_calls.log; echo "# $1" >> $OUT/logger.log
    pl "$1"
    BK_STUB_HILINK_MODE="${2:-canonical}" sh agent_openwrt.sh --dry-run > "$OUT/$1.json" 2> "$OUT/$1.err"
    echo "# end" >> $OUT/hilink_calls.log; echo "# end" >> $OUT/logger.log
}
fresh
echo "LTE_API=off" > /root/agent/agent_openwrt.cfg
hl wlte1
echo "LTE_API=nope" > /root/agent/agent_openwrt.cfg
hl wlte2
rm -f /root/agent/agent_openwrt.cfg
fresh
# Only a DHCP ethernet modem has the web API (R236): a QMI link is asked
# nothing (wlte3). The API is at the gateway of the link's default route,
# which need not be .1 of its address (wlte4).
export BK_STUB_LTE_PROTO=qmi
hl wlte3
unset BK_STUB_LTE_PROTO
fresh
export BK_STUB_LTE_GW=192.168.8.254
hl wlte4
unset BK_STUB_LTE_GW
fresh
# A Wi-Fi client uplink is DHCP too: its device has phy80211, and its .1 is
# the upstream router, which is asked nothing (wlte5).
mkdir -p /tmp/fakeroot/sys/class/net/wlan9
: > /tmp/fakeroot/sys/class/net/wlan9/phy80211
export BK_STUB_LTE_DEV=wlan9
hl wlte5
unset BK_STUB_LTE_DEV
rm -rf /tmp/fakeroot/sys/class/net/wlan9
fresh
# --help says what a dry run really does - it asks the modem and the radios
# like a cron run - and names the switch.
sh agent_openwrt.sh --help > $OUT/help.txt 2>&1

# --- wcfg1..5, wcfgu: the cfg's integers are decimal and clamped -----------
# ash reads a leading 0 as octal: 08 ended the run before its first log line,
# 024 went out as a bare 024 the server refuses, and 0 asked the modem for
# the operator every minute. Each run is `|| true`: a run that aborts fails
# its own checks, not the whole harness under `set -e`.
#   wcfg1  HEAVY_OP_INTERVAL_HOURS=08: 8 h
#   wcfg2  024: 24 h, in valid JSON
#   wcfg3  0, cold: 1 h, and the operator is asked
#   wcfg4  0 again: the operator cache holds for that hour
#   wcfg5  SMART 090 and 010 in the cfg, 20 digits from the environment: 168 h
fresh
echo "HEAVY_OP_INTERVAL_HOURS=08" > /root/agent/agent_openwrt.cfg
hl wcfg1 || true
echo "HEAVY_OP_INTERVAL_HOURS=024" > /root/agent/agent_openwrt.cfg
hl wcfg2 || true
fresh
echo "HEAVY_OP_INTERVAL_HOURS=0" > /root/agent/agent_openwrt.cfg
hl wcfg3 || true
hl wcfg4 || true
printf 'SMART_INTERVAL_MINUTES=090\nSMART_TIMEOUT_SEC=010\n' > /root/agent/agent_openwrt.cfg
( export STATUS_HEAVY_OP_INTERVAL_HOURS=99999999999999999999; hl wcfg5 ) || true
rm -f /root/agent/agent_openwrt.cfg
fresh
# The helper itself on the busybox ash of this image, taken from the agent.
{ sed -n '/^bk_cfg_uint() {/,/^}/p' agent_openwrt.sh
  cat <<'M'
for v in 08 024 0 000 1 168 169 999999999 000000000008 99999999999999999999 "" abc -1 7.5; do
    bk_cfg_uint "$v" 24 1 168; printf '[%s]=%s\n' "$v" "$_t"
done
bk_cfg_uint 090 60 60 10080; printf 'smart[090]=%s\n' "$_t"
bk_cfg_uint 010 60 10 180; printf 'timeout[010]=%s\n' "$_t"
M
} > /tmp/wcfgu.sh
sh /tmp/wcfgu.sh > $OUT/wcfgu.txt 2> $OUT/wcfgu.err || true

# --- whl*, wlogin*, wnoplmn*, wcut*, wdead: session and caches (0.1.12.1) ----
# A token firmware (E3372h-320) refuses every GET without the session that
# /api/webserver/SesTokInfo hands out; 0.1.12 asked for a new one every run.
#   whl1    cold: status, SesTokInfo, then status, pin, signal and operator
#           with the session - and the session is kept
#   whl2    the next run sends the kept one: status and signal, 2 requests
#   whl3    the kept session is 241 s old: a new one is asked for
#   whl4    a session the modem never handed out (125003): replaced, once
#   whl5    another LTE device (eth3): the old device's session is not sent
#   wlogin1..2  a modem that wants a login (100003) everywhere: one SesTokInfo
#           a run, no session kept, and its errors are no SIM state to cache
#   wnoplmn1..2  current-plmn answers an error: no operator cache, asked again
#   wcut1..2  status, pin and operator break off before </response>: what is
#           whole in them is read, nothing is cached, the next run asks again
#   wdead   the modem answers nothing: one request, then nothing
# hlfiles records what a run left of the modem in the private directory:
# the caches by name, the session by mode, device, address and whether it
# is the stub's own - never the session or the token themselves.
hlfiles() { # TAG
    {
        for _f in hilink-pin.cache hilink-plmn.cache; do
            if [ -f "$PRIV/$_f" ]; then echo "$_f"; fi
        done
        if [ -f "$PRIV/hilink.session" ]; then
            _hm=$(ls -l "$PRIV/hilink.session" | cut -c1-10)
            { read -r _ht; read -r _hd; read -r _hi; read -r _hs; read -r _hk; } < "$PRIV/hilink.session" || true
            if [ "$_hs" = "SessionID=stub-ses-0001" ]; then _hs=stub; else _hs=other; fi
            if [ "$_hk" = "stub-tok-0001" ]; then _hk=stub; else _hk=other; fi
            echo "session $_hm $_hd $_hi $_hs $_hk"
        fi
    } > "$OUT/$1_files.txt"
}
fresh
hl whl1 token; hlfiles whl1
hl whl2 token; hlfiles whl2
sed -i "1s/.*/$(( $(date +%s) - 241 ))/" "$PRIV/hilink.session" || true
hl whl3 token; hlfiles whl3
printf '%s\n' "$(date +%s)" lo 192.168.8.100 SessionID=gone gone > "$PRIV/hilink.session"
hl whl4 token; hlfiles whl4
( export BK_STUB_LTE_DEV=eth3; hl whl5 token ); hlfiles whl5
fresh
hl wlogin1 login; hlfiles wlogin1
hl wlogin2 login; hlfiles wlogin2
fresh
hl wnoplmn1 noplmn; hlfiles wnoplmn1
hl wnoplmn2 noplmn; hlfiles wnoplmn2
fresh
hl wcut1 cut; hlfiles wcut1
hl wcut2 cut; hlfiles wcut2
fresh
hl wdead dead; hlfiles wdead
fresh
# --- wnum1, wjnum: a value that is no JSON number is null -------------------
# One member the server's json_decode refuses voids the whole minute report.
# The modem garbles every number it can (bin/wget badnum): each such value is
# null on its own, the bound ">=-51dBm" keeps its -51, and the rest of the
# payload still parses.
hl wnum1 badnum
fresh
# The helpers themselves on the busybox ash of this image, taken from the
# agent; bk_xml_num with the XML lookup replaced by $XV. The newline case
# prints over two lines, which the check reads as "j[1 2]".
{ sed -n -e '/^bk_uint() {/,/^}/p' -e '/^bk_jnum() {/,/^}/p' \
      -e '/^        bk_xml_num() {/,/^        }/p' agent_openwrt.sh
  cat <<'M'
bk_xml_tag() { _xr=$XV; }
u() { if bk_uint "$1"; then printf 'u[%s]=y\n' "$1"; else printf 'u[%s]=n\n' "$1"; fi; }
j() { if bk_jnum "$1"; then printf 'j[%s]=y\n' "$1"; else printf 'j[%s]=n\n' "$1"; fi; }
x() { XV=$1; bk_xml_num rsrp; printf 'x[%s]=%s\n' "$1" "$_xr"; }
for v in 0 10 123456789012345678 "" 007 08 1.2.3 -5 1234567890123456789; do u "$v"; done
for v in 0 -0 7 -95 12.5 -10.0 0.05 1234567 "" - -- 007 01 00.5 1. -1. .5 -.5 1.2.3 -95-97 0x1A2B 1e5 inf nan 0123; do j "$v"; done
j "1
2"
for v in -85dBm -6.0dB '&gt;=-51dBm' '&lt;=-140dBm' '-95 dBm' ' -85dBm ' -95dBm/-97dBm 0x1A2B3C 1234ABCD 007 12. Unknown N/A ""; do x "$v"; done
M
} > /tmp/wjnum.sh
sh /tmp/wjnum.sh > $OUT/wjnum.txt 2> $OUT/wjnum.err || true
# --- wst1..3: the modem stops answering and answers again (0.1.12.1) --------
# A modem that answers writes nothing (no hilink.state, no line); one that
# goes silent and comes back is one line each way in syslog, and the state
# file says where it is now.
hl wst1; cat "$PRIV/hilink.state" > $OUT/wst1_state.txt 2>/dev/null || echo none > $OUT/wst1_state.txt
hl wst2 dead; cat "$PRIV/hilink.state" > $OUT/wst2_state.txt 2>/dev/null || echo none > $OUT/wst2_state.txt
hl wst3; cat "$PRIV/hilink.state" > $OUT/wst3_state.txt 2>/dev/null || echo none > $OUT/wst3_state.txt
fresh
# What the agent logged in these runs, for the check that no session or token
# is in any file of out/ (their stderr is there already).
cp /tmp/status-agent-openwrt.log $OUT/hl_agent_log.txt 2>/dev/null || true

# --- wreg1: --register keeps its token in a file only root can open ---------
# 0.1.13 wrote the body to /tmp/status-agent-register.$$ with a plain `>`: a
# file another user had made under a guessed PID kept its owner and mode, and
# that user read the token. mktemp makes the file new, 0600 and unguessable.
# The agent is a copy, because --register writes its cfg next to itself and
# the real one must keep its own. The image has no curl or uclient-fetch, so
# the wget put in front of the stubs (whose wget is the modem) is the one
# asked: it files what it found behind --post-file= and answers a key. It
# files its $PPID too: ash execs the last command of a $(...) in place, so
# that is the agent's $$, the old name's suffix. Once this container's PIDs
# reach six digits, the name pattern alone would let the old name through.
mkdir -p /tmp/wreg/bin
cp agent_openwrt.sh /tmp/wreg/agent_openwrt.sh
cat > /tmp/wreg/bin/wget <<'M'
#!/bin/sh
for _a; do case "$_a" in --post-file=*) _pf=${_a#--post-file=} ;; esac; done
{
    echo "file $_pf"
    ls -l "$_pf" | cut -c1-10
    if grep -q '"token":"wreg-tok-0001"' "$_pf"; then echo body; else echo nobody; fi
    echo "ppid $PPID"
    case " $* " in *wreg-tok-0001*) echo argv ;; esac
} >> /work/out/wreg1_wget.txt 2>&1
printf '{"agent_key":"K"}\n'
M
chmod +x /tmp/wreg/bin/wget
BK_REG_TOKEN=wreg-tok-0001 PATH="/tmp/wreg/bin:$PATH" sh /tmp/wreg/agent_openwrt.sh --register - http://localhost:9/ \
    < /dev/null > $OUT/wreg1.txt 2> $OUT/wreg1.err || true
ls -d /tmp/status-agent-register* > $OUT/wreg1_left.txt 2>/dev/null || true
{ ls -l /tmp/wreg/agent_openwrt.cfg | cut -c1-10; cat /tmp/wreg/agent_openwrt.cfg; } > $OUT/wreg1_cfg.txt 2>/dev/null || true
rm -rf /tmp/wreg

# Agent hardening (identity cache, last payload, remote actions); the version
# stamp it needs was written by the runs above and lives outside $PRIV.
sh /work/stubs/runs-g28.sh

# The assertions run on the HOST, as whoever started the harness; everything in
# here runs as root. Files the agent writes 0600 by design (the last payload,
# the private directory) keep that mode through `cp`, so on a Linux host the
# reader hits EACCES - on macOS it does not, because Docker maps ownership to
# the calling user, which is why this only ever failed in CI. The modes that
# the tests actually assert are captured as text next to the artifacts
# (*_mode.txt, *_dirmode.txt), so relaxing the COPIES proves nothing less.
#
# Write, not just read: the harness deletes its temp directory on exit, and
# removing a file needs write permission on the DIRECTORY holding it. With
# a+rX the assertions passed and the cleanup then failed the whole job.
chmod -R a+rwX "$OUT" 2>/dev/null || true
