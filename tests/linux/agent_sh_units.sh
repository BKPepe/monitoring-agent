#!/bin/bash
# Unit tests of agent.sh functions, cut out of the shipped script by name so
# they exercise its own code. Usage: agent_sh_units.sh path/to/agent.sh
set -u
src="$1"
fails=0
load() {  # load NAME: define the function NAME as agent.sh has it
    eval "$(sed -n "/^$1() {/,/^}/p" "$src")"
    declare -F "$1" >/dev/null || { echo "FAIL load $1"; exit 1; }
}
check() {  # check LABEL ACTUAL EXPECTED
    if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1: got '$2', want '$3'"; fails=$((fails + 1)); fi
}

load bk_cpu_from_stat
# user nice system idle iowait irq softirq steal guest guest_nice
check "cpu: steal counts in the total (half the time stolen is 50 %, not 100 %)" \
    "$(bk_cpu_from_stat "cpu  100 0 100 700 100 0 0 0 0 0" "cpu  150 0 150 800 100 0 0 200 0 0")" "75.0 50.0 0.0"
check "cpu: guest is inside user, not counted twice" \
    "$(bk_cpu_from_stat "cpu  100 0 0 900 0 0 0 0 0 0" "cpu  200 0 0 1000 0 0 0 0 100 0")" "50.0 0.0 0.0"
check "cpu: counters that did not move give nothing" \
    "$(bk_cpu_from_stat "cpu  1 2 3 4 5 6 7 8 0 0" "cpu  1 2 3 4 5 6 7 8 0 0")" ""

load bk_net_stats
# eth0 only: 1 MB in, 2 MB out, 1+2+3+4 errors; wg0, tailscale0, tun0 carried
# the same bytes over eth0 already, lo and docker0 are not the host's line.
check "net: tunnels, loopback and containers stay out of the traffic" \
    "$(bk_net_stats "$(dirname "$0")/fixtures/net_dev_tunnels")" "3000000,10"

# What the dashboard may restart: the names of RESTART_SERVICES, each once, as
# test_agent_py.py wants them from agent.py. What is left out is not a service.
for fn in bk_valid_service_name bk_service_unit_ok bk_restart_names; do load "$fn"; done
log_debug() { :; }
names() { # ENABLED ALLOWED LIST
    # shellcheck disable=SC2034 # bk_restart_names reads them
    REMOTE_ACTIONS_ENABLED=$1 ALLOWED_ACTIONS=$2 RESTART_SERVICES=$3
    bk_restart_names
    echo "${restart_names[*]-}"
}
check "restart: the names of the list" \
    "$(names 1 restart_service "teamspeak, nginx,,nginx;teamspeak nginx  my@1.service poweroff.target ../x *")" "teamspeak nginx my@1.service"
check "restart: ten at most" "$(names 1 "reboot_server, restart_service" "s0,s1,s2,s3,s4,s5,s6,s7,s8,s9,s10,s11")" "s0 s1 s2 s3 s4 s5 s6 s7 s8 s9"
check "restart: nothing without a list, the action or the consent" \
    "$(names 1 restart_service "")$(names 1 reboot_server nginx)$(names 1 "" nginx)$(names 0 restart_service nginx)" ""

# The signature of a remote action, over the vectors of agent_openwrt.sh and
# against Python's hmac.
load bk_hmac_sha256
vectors=/work/tests/hmac_vectors.txt
check "hmac: RFC 2104, as Python's hmac says" \
    "$(while IFS=$'\t' read -r k m; do bk_hmac_sha256 "$k" "$m"; done < "$vectors")" \
    "$(python3 -c 'import hashlib, hmac, sys
for line in open(sys.argv[1], encoding="utf-8"):
    k, m = line.rstrip("\n").split("\t", 1)
    print(hmac.new(k.encode(), m.encode(), hashlib.sha256).hexdigest())' "$vectors")"
check "hmac: over all eleven vectors" "$(wc -l < "$vectors")" "11"

# What waits to be updated: the same made-up servers, and the same answers, as
# test_agent_py.py wants from agent.py. A fresh directory for each, its bin/
# first in PATH.
updates="$(dirname "$0")/fixtures/updates"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
# What stands around a value in agent.cfg goes, what stands in it stays.
load bk_read_cfg
cfg() ( # LINE...
    # shellcheck disable=SC2034 # bk_read_cfg sets them
    API_URL=- AGENT_KEY=- ALLOWED_ACTIONS=- RESTART_SERVICES=-
    printf '%s\n' "$@" > "$tmp/agent.cfg"
    bk_read_cfg "$tmp/agent.cfg"
    echo "$API_URL|$AGENT_KEY|$ALLOWED_ACTIONS|$RESTART_SERVICES"
)
check "cfg: as the registration writes it" \
    "$(cfg 'API_URL="https://a.example/status/agent_api.php?x=1"' 'AGENT_KEY="0123abcd"')" "https://a.example/status/agent_api.php?x=1|0123abcd|-|-"
check "cfg: single quotes, none, spaces and the line ends of Windows" \
    "$(cfg $'API_URL=\'https://a.example\'\r' $'  AGENT_KEY = 0123abcd  \r' $'\tRESTART_SERVICES="a, b" ')" "https://a.example|0123abcd|-|a, b"
check "cfg: a list in brackets" "$(cfg 'ALLOWED_ACTIONS=("restart_service" "reboot_server")')" "-|-|restart_service reboot_server|-"
check "cfg: a comment, a line without a value and an unknown name set nothing" \
    "$(cfg '# AGENT_KEY="x"' "#it's = one" 'AGENT_KEY' 'export AGENT_KEY=x' 'MY_AGENT_KEY=x' '')" "-|-|-|-"
check "cfg: the last line without its end" "$(printf 'AGENT_KEY=ab' > "$tmp/agent.cfg"; bk_read_cfg "$tmp/agent.cfg"; echo "$AGENT_KEY")" "ab"

for fn in bk_exists bk_newest bk_apt_count bk_apt_auto bk_updates_apt bk_dnf_count bk_dnf_auto bk_updates_dnf \
    bk_updates_apk bk_updates bk_updates_due bk_updates_json; do load "$fn"; done
n=0
while IFS='|' read -r label tokens want; do
    case "$label" in ''|'#'*) continue ;; esac
    n=$((n + 1))
    # shellcheck disable=SC2086 # the tokens are words
    sh "$updates/host.sh" "$tmp/$n" $tokens || { echo "FAIL $label: host.sh"; fails=$((fails + 1)); continue; }
    check "$label" "$(PATH="$tmp/$n/bin:$PATH"; bk_updates "$tmp/$n/root")" "$(echo "$want" | xargs)"
    [ ! -e "$tmp/$n/violations" ] || check "$label: asks for an answer, no more" "$(sort -u "$tmp/$n/violations")" ""
done < "$updates/cases.txt"
check "updates: every made-up server was tried" "$([ "$n" -gt 40 ] && echo yes)" "yes"

# The processes without a ps that knows the columns (busybox): the same six,
# straight from a made-up /proc whose pages have 16 KiB. 24 is gone before it
# is read and 25 holds nonsense.
load bk_ps_from_proc
fake_stat() { # PID NAME STATE PPID RSS-IN-PAGES
    mkdir -p "$tmp/proc/$1"
    printf '%s (%s) %s %s 1 1 0 -1 4194560 1 2 3 4 5 6 7 8 20 0 1 0 900 1000 %s 18446744073709551615 1 1\n' "$@" > "$tmp/proc/$1/stat"
}
fake_stat 1 init S 0 256
fake_stat 20 "tmux: server" S 1 10
fake_stat 21 "x) S 9" R 1 1
fake_stat 22 "$(printf 'a\001"b\\c')" S 20 0
fake_stat 23 nginx Z 1 0
mkdir -p "$tmp/proc/24" "$tmp/proc/25" "$tmp/proc/net" && echo nonsense > "$tmp/proc/25/stat"
check "proc: the columns of ps" "$(getconf() { echo 16384; }; bk_ps_from_proc "$tmp/proc")" "$(printf '%s\n' \
    '1 0 S - 4096 init' '20 1 S - 160 tmux: server' '21 1 R - 16 x) S 9' '22 20 S - 0 a?"b\c' '23 1 Z - 0 nginx <defunct>')"
check "proc: pages of 4 KiB when getconf is not there" \
    "$(getconf() { return 127; }; bk_ps_from_proc "$tmp/proc" | head -n 1)" "1 0 S - 1024 init"
check "proc: nothing to read gives nothing" "$(bk_ps_from_proc "$tmp/none")" ""

# What the report says of them, by the shipped lines between ps and the rest.
listing=$(sed -n -e '/^bk_ps_raw=/p' -e '/^\[ -n "$bk_ps_raw" \] ||/p' -e '/^process_list=""$/,/^fi$/p' "$src")
processes() ( # WHAT-PS-SAYS WHAT-THE-KERNEL-SAYS
    said=$1 kernel=$2
    ps() { printf '%s' "$said"; }
    bk_ps_from_proc() { [ "$1" = /proc ] && printf '%s' "$kernel"; }
    eval "$listing"
    # shellcheck disable=SC2154 # the lines above set them
    echo "$processes_json $zombie_count_json"
)
check "processes: the names ps gave" "$(processes "1 0 Ss 0.0 100 init
7 1 Z 0.0 0 nginx <defunct>" "1 0 S - 100 wrong")" '["init", "nginx <defunct>"] 1'
check "processes: from the kernel when ps knows no such columns" "$(processes "" "1 0 S - 100 init")" '["init"] 0'
check "processes: null when nobody listed them, never an empty list" "$(processes "" "")" "null null"
check "processes: and that is what goes out" "$(grep -c '^  "processes": $processes_json,$' "$src")" "1"

# The ports the same way, by the shipped lines and a made-up /proc/net.
mkdir -p "$tmp/net"
listing=$(sed -n '/^ports_json=""$/,/^fi$/p' "$src" | sed "s#/proc/net/#$tmp/net/#g")
ports() ( eval "$listing"; echo "$ports_list_json" )
check "ports: null where the kernel's list cannot be read" "$(ports)" "null"
echo "  sl  local_address rem_address   st" > "$tmp/net/tcp"
check "ports: nothing listens" "$(ports)" "[]"
printf '   0: 00000000:01BB 00000000:0000 0A\n   1: 0100007F:0016 0200007F:9C40 01\n' >> "$tmp/net/tcp"
printf '  sl\n   0: 00000000:0035 00000000:0000 07\n' > "$tmp/net/udp"
check "ports: the listening ones, UDP too on a host without IPv6" "$(ports)" "[53, 443]"
check "ports: and that is what goes out" "$(grep -c '^  "ports": $ports_list_json,$' "$src")" "1"

# No tool that asks somebody else is asked without a limit.
check "ask: df, tailscale, zerotier and NUT have one" \
    "$(grep -E '\$\((df|tailscale|zerotier-cli|upsc) ' "$src")$(grep -cE '\$\(bk_ask 5 (df|tailscale|zerotier-cli|upsc) ' "$src")" "10"

# A tool that never answers: the limit, what it said until then, and the lock
# closed inside $( ) only.
load bk_ask
began=$SECONDS
said=$(bk_ask 1 sh -c 'echo first; exec sleep 20'); rc=$?
check "ask: the limit holds and what was said stays" "$said $([ $((SECONDS - began)) -lt 5 ] && echo soon)" "first soon"
check "ask: the code of an ended command is one the disks look for" "$(case $rc in 124|143) echo yes ;; esac)" "yes"
check "ask: an answer and a failure pass through" "$(bk_ask 5 echo hello) $(bk_ask 5 sh -c 'exit 7'; echo $?)" "hello 7"
check "ask: works without the timeout command" "$(command() { return 1; }; bk_ask 5 echo hello)" "hello"
check "ask: a timeout that starts nothing costs the limit, not the answer" \
    "$(timeout() { return 127; }; bk_ask 5 echo hello) $(bk_ask 5 /no/such/tool; echo $?)" "hello 127"
exec 9> "$tmp/lock"
bk_ask 5 true
# /dev/fd/9 is there as long as the descriptor is open.
check "ask: inside \$( ) the lock is closed, outside it stays" \
    "$(bk_ask 5 sh -c '[ -e /dev/fd/9 ] && echo open || echo closed') $([ -e /dev/fd/9 ] && echo open || echo closed)" "closed open"
exec 9>&-

# The list of disks, by the shipped lines. What df says, and with what code,
# is by its options: PT, PTl and P. How they are mounted is in a file here.
disks=$(sed -n '/^filesystems_json=/,/^\[ -z "$filesystems_json" \]/p' "$src" | sed "s#\"/proc/mounts\"#\"$tmp/mounts\"#")
cat > "$tmp/mounts" <<'EOF_MOUNTS'
/dev/a / ext4 ro,relatime 0 0
/dev/a / ext4 rw,relatime,errors=remount-ro 0 0
/dev/b /srv ext4 ro,relatime 0 0
/dev/c /data ext4 rw,relatime,errors=remount-ro,emergency_ro 0 0
EOF_MOUNTS
row() { printf 'Filesystem Type 1024-blocks Used Available Capacity Mounted on\n'; printf '/dev/%s ext4 1000 400 600 40%% %s\n' "$@"; }
filesystems() ( # PT-CODE PT-SAYS PTl-CODE PTl-SAYS P-CODE P-SAYS
    codes=("$1" "$3" "$5") says=("$2" "$4" "$6")
    log_message() { echo "log" >> "$tmp/df.log"; }
    bk_ask() { # 5 df OPTIONS
        case "$3" in -PT) n=0 ;; -PTl) n=1 ;; -P) n=2 ;; esac
        echo "$1 $3" >> "$tmp/df.log"
        printf '%s' "${says[n]}"
        return "${codes[n]}"
    }
    rm -f "$tmp/df.log"
    eval "$disks"
    # shellcheck disable=SC2154 # the lines above set it
    echo "$filesystems_json" > "$tmp/df.json"
    echo "$(echo "$filesystems_json" | grep -o '"mount":"[^"]*"\|"fstype":"[^"]*"' | cut -d'"' -f4 | xargs) | $(xargs < "$tmp/df.log")"
)
both=$(row a / b /srv) one=$(row a /) bare=$(printf 'Filesystem 1024-blocks Used Available Capacity Mounted on\n/dev/a 1000 400 600 40%% /\n')
check "disks: one question when all of them answer" "$(filesystems 0 "$both" 0 wrong 0 wrong)" "/ ext4 /srv ext4 | 5 -PT"
check "disks: a mount that does not answer leaves the local ones" "$(filesystems 124 "" 0 "$both" 0 wrong)" "/ ext4 /srv ext4 | 5 -PT log 5 -PTl"
check "disks: busybox has no -l, so what it said until then" "$(filesystems 143 "$one" 1 "" 0 wrong)" "/ ext4 | 5 -PT log 5 -PTl"
check "disks: nobody answers and nobody is asked a third time" "$(filesystems 124 "" 124 "" 0 wrong)" " | 5 -PT log 5 -PTl"
check "disks: a df without -T is asked without it" "$(filesystems 1 "" 0 wrong 0 "$bare")" "/ | 5 -PT 5 -P"
disks_json() { filesystems "$@" > /dev/null; cat "$tmp/df.json"; }
check "disks: read-only by the last line of a mount, or by the mark of a new kernel after a fault" \
    "$(disks_json 0 "$(row a / b /srv c /data d /new)" 0 "" 0 "" | grep -o '"ro":[a-z]*' | cut -d: -f2 | xargs)" "false true true null"
check "disks: null when df says nothing, never an empty list" "$(disks_json 1 "" 1 "" 1 "")" "null"
check "disks: empty when it answered and none of them is a disk" \
    "$(disks_json 0 "$(printf 'Filesystem Type 1024-blocks Used Available Capacity Mounted on\ntmpfs tmpfs 10 0 10 0%% /run\n')" 0 "" 0 "")" "[]"

# The rankings, by the shipped lines, over this shell alone.
listing=$(sed -n '/^bk_ncpu=/,/^fi$/p' "$src")
tops() ( # STATE-OF-THE-LAST-RUN
    # shellcheck disable=SC2034 # the shipped lines read them
    st_procs=$1 bk_ps_snapshot="$$ 1 S 0.0 2048 sh one"
    eval "$listing"
    # shellcheck disable=SC2154 # and set these
    echo "$top_cpu_json $top_ram_json"
)
mine='{"name": "sh one", "cpu": null, "ram_mb": 2.0}'
check "tops: no CPU ranking without a run to compare with, null and not empty" "$(tops "")" "null [$mine]"
check "tops: compared, and nobody used the processor" "$(tops "0 $$:999999999")" "[] [$mine]"
check "tops: and that is what goes out" \
    "$(grep -cE '^  "top_(cpu|ram)_processes": \$top_(cpu|ram)_json,$' "$src")" "2"

# Tailscale the same way. The addresses are in the answer at the top, in Self
# and in each peer.
listing=$(sed -n '/^tailscale_up_json="null"$/,/^fi$/p' "$src")
node() { printf '"TailscaleIPs": [\n"100.64.0.%s"\n]' "$1"; }
tailnet() ( # PEER...
    tailscale() { :; }
    bk_ask() {
        printf '{\n  "BackendState": "Running",\n  %s,\n  "Self": {\n    "PublicKey": "nodekey:1a",\n    %s\n  },\n  "Peer": {\n' "$(node 1)" "$(node 1)"
        for n in $peers; do printf '    "nodekey:%s": {\n    "PublicKey": "nodekey:%s",\n    %s\n    },\n' "$n" "$n" "$(node "$n")"; done
        printf '  }\n}\n'
    }
    peers="$*"
    eval "$listing"
    # shellcheck disable=SC2154 # the lines above set them
    echo "$tailscale_up_json $tailscale_peers_json"
)
check "tailscale: the peers and not the machine itself" "$(tailnet 2 3) $(tailnet)" "true 2 true 0"

listing=$(sed -n '/^openvpn_tunnels_json="null"$/,/^fi$/p' "$src")
openvpns() ( # PIDS [INSTALLED]
    pids=$1
    pidof() { [ -z "$pids" ] || echo "$pids"; }
    [ -z "${2:-}" ] || openvpn() { :; }
    eval "$listing"
    # shellcheck disable=SC2154 # the lines above set it
    echo "$openvpn_tunnels_json"
)
check "openvpn: counted when it runs, null without it" "$(openvpns "12 34") $(openvpns "" yes) $(openvpns "")" "2 0 null"

# When the disks are asked again.
listing=$(sed -n '/^heavy_due=1$/,/^fi$/p' "$src")
mkdir -p "$tmp/tools"
for tool in find grep; do ln -s "$(command -v "$tool")" "$tmp/tools/$tool"; done
smart_due() ( # SAID [INSTALLED]
    HEAVY_CACHE_FILE="$tmp/heavy" HEAVY_OP_INTERVAL_HOURS=24
    printf 'smart\t%s\nusb\t0\n' "$1" > "$HEAVY_CACHE_FILE"
    PATH="$tmp/tools" # no smartctl of this machine
    [ -z "${2:-}" ] || smartctl() { :; }
    eval "$listing"
    # shellcheck disable=SC2154 # the lines above set it
    echo "$heavy_due"
)
check "smart: a verdict holds for the day, a missing tool until it is there" \
    "$(smart_due OK yes) $(smart_due "N/A (smartctl chybí)") $(smart_due "N/A (smartctl chybí)" yes)" "0 0 1"

# What the disks say, over the same table as test_agent_py.py.
load get_smart_status
mkdir -p "$tmp/smart"
cat > "$tmp/smart/lsblk" <<'EOF'
#!/bin/sh
for disk in $BK_DISKS; do echo "${disk%%:*} disk"; done
EOF
cat > "$tmp/smart/smartctl" <<'EOF'
#!/bin/sh
for dev; do :; done
for disk in $BK_DISKS; do
    IFS=:; set -- $disk; unset IFS
    [ "/dev/$1" = "$dev" ] || continue
    code=$2; shift 2
    [ "$code" = 0 ] && verdict=PASSED || verdict='FAILED!'
    echo "SMART overall-health self-assessment test result: $verdict"
    for reason; do
        case "$reason" in
            temperature) echo "- temperature is above or below threshold" ;;
            spare) echo "- available spare has fallen below threshold" ;;
            readonly) echo "- media has been placed in read only mode" ;;
        esac
    done
    echo
    exit "$code"
done
EOF
chmod +x "$tmp/smart/lsblk" "$tmp/smart/smartctl"
while IFS='|' read -r disks want; do
    case "$disks" in ''|'#'*) continue ;; esac
    check "smart: $disks" "$(PATH="$tmp/smart:$PATH" BK_DISKS="$disks" get_smart_status)" "${want# }"
done < "$(dirname "$0")/fixtures/smart_health.txt"

# What systemd lists as failed.
mkdir -p "$tmp/systemd"
eval "$(sed -n '/^bk_failed_units_json() {/,/^}/p' "$src" | sed "s#/run/systemd/system#$tmp/systemd#")"
bk_ask() { shift; "$@"; }
failed_units() ( # ANSWER [IGNORE] [EXIT CODE]
    IGNORE_UNITS="${2:-}"
    systemctl() { [ -z "$answer" ] || printf '%b\n' "$answer"; return "$rc"; }
    answer=$1 rc=${3:-0}
    bk_failed_units_json
)
check "units: none failed" "$(failed_units "")" '{"total": 0, "units": []}'
check "units: names, also after the dot of an older systemd and with a backslash" \
    "$(failed_units '● a.service loaded failed failed A\nmnt-my\\x2ddisk.mount loaded failed failed B')" '{"total": 2, "units": ["a.service", "mnt-my\\x2ddisk.mount"]}'
check "units: what this server does not want to hear of" \
    "$(failed_units 'a.service x x x\nb.timer x x x\nc.service x x x' "a, b.timer")" '{"total": 1, "units": ["c.service"]}'
check "units: twenty names and the number of all" \
    "$(failed_units "$(for i in $(seq 25); do printf 'u%s.service x\\n' "$i"; done)" | sed 's/"u[0-9]*.service"/u/g')" \
    "{\"total\": 25, \"units\": [$(printf 'u, %.0s' $(seq 19))u]}"
check "units: no answer is not none" "$(failed_units "" "" 124)" "null"
rm -r "$tmp/systemd"
check "units: without systemd" "$(failed_units "")" "null"

# When it asks again. $h/root is a Debian whose files are all of a week ago.
h="$tmp/due"; now=$(date +%s)
sh "$updates/host.sh" "$h" debian lists
mkdir -p "$h/root/etc/apt/apt.conf.d"
due() { # HOURS SECONDS-AGO [FILE CHANGED-SECONDS-AGO]: yes or no
    find "$h/root" -exec touch -h -d "@$((now - 604800))" {} +
    [ -z "${3:-}" ] || touch -d "@$((now - $4))" "$h/root/$3"
    echo "$((now - $2)) apt 4 3 1700000000 true" > "$h/cache"
    touch -d "@$((now - $2))" "$h/cache"
    if bk_updates_due "$h/cache" "$now" "$1" "$h/root"; then echo yes; else echo no; fi
}
check "due: not within the day" "$(due 24 86399)" "no"
check "due: after a day" "$(due 24 86400)" "yes"
check "due: after the hours of the setting" "$(due 2 7199) $(due 2 7200) $(due 08 28799)" "no yes no"
check "due: a setting that is no number is a day" "$(due 12h 80000) $(due "" 86400)" "no yes"
check "due: zero hours is one, not every run" "$(due 0 3599) $(due 0 3600)" "no yes"
check "due: an answer from the future" "$(due 24 -60)" "yes"
check "due: packages changed since" "$(due 24 3600 var/lib/dpkg/status 60)" "yes"
check "due: packages changed before the last answer" "$(due 24 3600 var/lib/dpkg/status 7200)" "no"
check "due: an upgrade in progress waits for ten minutes" \
    "$(due 24 599 var/lib/dpkg/status 1) $(due 24 600 var/lib/dpkg/status 1)" "no yes"
check "due: new lists, new settings" "$(due 24 3600 var/lib/apt/lists 60) $(due 24 3600 etc/apt/apt.conf.d 60)" "yes yes"
rm "$h/cache"
check "due: never asked" "$(bk_updates_due "$h/cache" "$now" 24 "$h/root" && echo yes)" "yes"
for left in "" "apt 4 3" '{"updates": 1}' "-5 apt"; do
    printf '%s\n' "$left" > "$h/cache"
    check "due: a cache that says '$left'" "$(bk_updates_due "$h/cache" "$now" 24 "$h/root" && echo yes)" "yes"
done

none='"pending": null, "security": null, "listed_at": null, "auto": null}'
check "json: an answer" "$(bk_updates_json "1790000000 apt 4 0 1700000000 false")" \
    '{"manager": "apt", "pending": 4, "security": 0, "listed_at": 1700000000, "auto": false}'
check "json: nothing is known" "$(bk_updates_json "1790000000 dnf - - - -")" "{\"manager\": \"dnf\", $none"
check "json: no block" "$(bk_updates_json "")$(bk_updates_json "1790000000 ")$(bk_updates_json "1 zypper 1 1 1 true")" "nullnullnull"
check "json: whatever a cache holds, no value breaks the payload" \
    "$(bk_updates_json '1 apt 007 1e5 -3 "yes')$(bk_updates_json '1 apt 4", "x 1.5 99999999999999999999')$(bk_updates_json '{"manager": "apt"}')" \
    "{\"manager\": \"apt\", $none{\"manager\": \"apt\", ${none}null"

[ "$fails" -eq 0 ] && echo "agent.sh units: all passed" || echo "agent.sh units: $fails failed"
exit "$fails"
