#!/bin/sh
# Builds a made-up server for the tests of the "updates" block:
#
#   host.sh DIR TOKEN...          (the tokens of cases.txt)
#
# DIR/root is the ROOT the agents get, DIR/bin (put first in PATH) holds its
# package manager and its systemctl. They answer with output recorded on real
# systems, from the files beside this script, and they note in DIR/violations
# what an agent must never do: have apt do more than a simulation, let dnf or
# apk reach for the network, or wait for somebody else's lock.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
d=$1
shift
mkdir -p "$d/bin" "$d/root/etc"
r=$d/root
tool() { cat > "$d/bin/$1"; chmod +x "$d/bin/$1"; }  # NAME, the script on stdin
file() { mkdir -p "$(dirname "$1")"; : > "$1"; }
listed() { TZ=UTC0 touch -t 202311142213.20 "$@"; }  # 1700000000

for t in "$@"; do
    case "$t" in
        # --- apt: "lists" of the distribution, "security" ones, Ubuntu Pro's
        debian)
            file "$r/etc/debian_version"
            file "$r/var/lib/dpkg/status"
            mkdir -p "$r/var/lib/apt/lists" "$r/var/lib/apt/periodic"
            cp "$here/apt.txt" "$d/apt"
            cp "$here/apt-security.txt" "$d/apt-security"
            : > "$d/periodic"
            tool apt-get <<'EOF'
#!/bin/sh
d=${0%/bin/*} sim="" nolock="" suite=""
while [ $# -gt 0 ]; do
    case "$1" in
        -s) sim=1 ;;
        Debug::NoLocking=1) nolock=1 ;;
        -t) suite=$2; shift ;;
    esac
    shift
done
[ -n "$sim" ] || echo "apt-get asked to install" >> "$d/violations"
[ -n "$nolock" ] || echo "apt-get asked to take the lock" >> "$d/violations"
[ ! -e "$d/broken" ] || exit 100
case "$suite" in
    "") /bin/cat "$d/apt" ;;
    bookworm-security) /bin/cat "$d/apt-security" ;;
    *) exit 100 ;;
esac
EOF
            tool apt-config <<'EOF'
#!/bin/sh
d=${0%/bin/*}
[ "$*" = "shell up APT::Periodic::Unattended-Upgrade on APT::Periodic::Enable" ] || exit 1
[ ! -e "$d/broken" ] || exit 100
/bin/cat "$d/periodic"
EOF
            ;;
        lists) file "$r/var/lib/apt/lists/deb.debian.org_debian_dists_bookworm_main_binary-arm64_Packages" ;;
        security) file "$r/var/lib/apt/lists/security.debian.org_debian-security_dists_bookworm-security_InRelease" ;;
        pro) file "$r/var/lib/apt/lists/esm.ubuntu.com_infra_ubuntu_dists_noble-infra-security_InRelease" ;;
        stamp) : > "$r/var/lib/apt/periodic/update-success-stamp" ;;
        unattended) tool unattended-upgrade < /dev/null ;;
        up=*) echo "up='${t#up=}'" >> "$d/periodic" ;;
        enable=*) echo "on='${t#enable=}'" >> "$d/periodic" ;;

        # --- dnf: "meta" is downloaded metadata, "advisories" what
        # --security needs, "epel" a second repository that has them.
        rocky)
            file "$r/var/lib/rpm/rpmdb.sqlite"
            mkdir -p "$r/etc/dnf"
            cp "$here/dnf.txt" "$d/dnf"
            cp "$here/dnf-security.txt" "$d/dnf-security"
            tool dnf <<'EOF'
#!/bin/sh
d=${0%/bin/*} cached="" nolock="" out=dnf
for a in "$@"; do
    case "$a" in
        -C) cached=1 ;;
        --setopt=exit_on_lock=1) nolock=1 ;;
        --security) out=dnf-security ;;
        -q|check-update) ;;
        *) echo "dnf asked for $a" >> "$d/violations" ;;
    esac
done
[ -n "$cached" ] || echo "dnf allowed to download" >> "$d/violations"
[ -n "$nolock" ] || echo "dnf told to wait for the lock" >> "$d/violations"
[ ! -e "$d/broken" ] || exit 200
[ -s "$d/$out" ] || exit 0
/bin/cat "$d/$out"
exit 100
EOF
            ;;
        meta) file "$r/var/cache/dnf/baseos-48c60d2c66d6f6e7/repodata/fc07-primary.xml.gz" ;;
        advisories) file "$r/var/cache/dnf/baseos-48c60d2c66d6f6e7/repodata/c3d1-updateinfo.xml.gz" ;;
        epel) file "$r/var/cache/dnf/epel-0123456789abcdef/repodata/aa00-updateinfo.xml.gz" ;;
        dnf5)
            file "$r/var/cache/libdnf5/updates-3d1c18847d0d50ed/repodata/64cc-primary.xml.zck"
            file "$r/var/cache/libdnf5/updates-3d1c18847d0d50ed/repodata/35b0-updateinfo.xml.zck" ;;
        automatic) tool dnf-automatic < /dev/null ;;
        apply=*) printf '[commands]\nupgrade_type = default\napply_updates = %s\n' "${t#apply=}" > "$r/etc/dnf/automatic.conf" ;;
        apply5=*)
            mkdir -p "$r/etc/dnf/dnf5-plugins"
            printf '[commands]\napply_updates = %s\n' "${t#apply5=}" > "$r/etc/dnf/dnf5-plugins/automatic.conf" ;;
        only-obsoletes) sed -n '/^Obsoleting/,$p' "$here/dnf.txt" > "$d/dnf" ;;

        # --- apk
        alpine)
            file "$r/etc/alpine-release"
            file "$r/lib/apk/db/installed"
            mkdir -p "$r/var/cache/apk"
            cp "$here/apk.txt" "$d/apk"
            tool apk <<'EOF'
#!/bin/sh
d=${0%/bin/*}
[ "$*" = "--no-network version -l <" ] || echo "apk asked for: $*" >> "$d/violations"
[ ! -e "$d/broken" ] || exit 1
/bin/cat "$d/apk"
EOF
            ;;
        index) file "$r/var/cache/apk/APKINDEX.3cace40b.tar.gz" ;;

        # --- any of them
        nothing-waits)
            : > "$d/apt"; : > "$d/apt-security"; : > "$d/dnf"; : > "$d/dnf-security"
            sed -n 1p "$here/apk.txt" > "$d/apk" ;;
        broken) : > "$d/broken" ;;
        systemd)
            mkdir -p "$r/run/systemd/system"
            : > "$d/timers"
            tool systemctl <<'EOF'
#!/bin/sh
[ "$1" = is-enabled ] || exit 1
while read -r name state; do
    [ "$name" = "$2" ] || continue
    echo "$state"
    [ "$state" = enabled ]
    exit
done < "${0%/bin/*}/timers"
echo "Failed to get unit file state for $2: No such file or directory" >&2
exit 1
EOF
            ;;
        timer=*) echo "${t#timer=}" | tr : ' ' >> "$d/timers" ;;
        *) echo "host.sh: unknown token $t" >&2; exit 2 ;;
    esac
done
# When it all was downloaded, set last: every file above moved its directory.
[ ! -d "$r/var/lib/apt/lists" ] || listed "$r/var/lib/apt/lists"
find "$r/var/cache" -type f 2>/dev/null | while read -r f; do listed "$f"; done
[ ! -e "$r/var/lib/apt/periodic/update-success-stamp" ] \
    || TZ=UTC0 touch -t 202311142221.40 "$r/var/lib/apt/periodic/update-success-stamp"  # 1700000500
