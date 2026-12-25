#!/bin/sh
# Runs inside a distro image (see ../run_linux_distros.sh): agent.sh and
# agent.py each twice with a plain --dry-run, 3 s apart so the second run has
# its deltas, and once more with package lists. No stub: the distro's own
# tools.
#
#   run-in-container.sh DISTRO - writes /work/out/DISTRO_{sh,py}{1,2,3}.{json,err,rc},
#   DISTRO_env.txt and DISTRO_lists.txt
set -u
d=$1
OUT=/work/out
mkdir -p /opt/bk "$OUT"
cp /work/agent/agent.sh /work/agent/agent.py /opt/bk/
cd /opt/bk || exit 1
{
    sed -n 's/^PRETTY_NAME=//p' /etc/os-release
    bash --version | head -n 1
    python3 --version
    echo "ps: $(readlink -f "$(command -v ps)")"
} > "$OUT/${d}_env.txt" 2>&1
sed 's/^/  /' "$OUT/${d}_env.txt"
run() { # KIND NUMBER
    if [ "$1" = sh ]; then
        bash agent.sh --dry-run > "$OUT/${d}_$1$2.json" 2> "$OUT/${d}_$1$2.err"
    else
        python3 agent.py --dry-run > "$OUT/${d}_$1$2.json" 2> "$OUT/${d}_$1$2.err"
    fi
    echo "$?" > "$OUT/${d}_$1$2.rc"
    echo "  $1$2 exit $(cat "$OUT/${d}_$1$2.rc")"
}
# In the second runs the server's settings allow the restart of two services,
# and it has one of them.
mkdir -p /etc/init.d
printf '#!/bin/sh\n[ "$1" = status ]\n' > /etc/init.d/teamspeak
chmod +x /etc/init.d/teamspeak
for k in sh py; do
    run "$k" 1
    sleep 3
    export STATUS_REMOTE_ACTIONS_ENABLED=1 STATUS_RESTART_SERVICES="teamspeak, nginx"
    run "$k" 2
    unset STATUS_REMOTE_ACTIONS_ENABLED STATUS_RESTART_SERVICES
done

# The third run is on a system as it runs somewhere: with its package lists,
# which the images come without, and started by systemd (sd_booted(3) looks
# for this directory). Fetching the lists is the harness's work, an agent
# never does it. The answers of the runs above are made eleven minutes old,
# so that the agents see the change by themselves.
mkdir -p /run/systemd/system
case "$d" in
    ubuntu) apt-get update ;;
    rocky) dnf makecache ;;
    alpine) apk update ;;
esac > "$OUT/${d}_lists.txt" 2>&1
then=$(( $(date +%s) - 660 ))
sed -i "s/^[0-9]*/$then/" agent-updates.cache
sed -i "s/\"asked_at\": [0-9]*/\"asked_at\": $then/" vps_agent_updates_cache.json.dryrun
touch -d "@$then" agent-updates.cache
run sh 3
run py 3
exit 0
