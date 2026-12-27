# What the resolvers of a router are started with

The files without `hand-` were written on 2026-12-27 by the packages' own
init scripts, run in `openwrt/rootfs` 24.10: `kresd5-*` by knot-resolver,
`kresd6-*` by knot-resolver6 and `unbound-turris-*` by unbound of
turris-cz/os-packages, `unbound-openwrt-*` by `unbound.sh` of
openwrt/packages (its `private-address` lines are cut out, one of them is a
network a provider really uses). `/etc/config/resolver` was the default one, with
`forward_custom` and `forward_upstream` set as the name says. `comment` has a
custom Lua file with the forwarding in comments only, `own` one with a rule of
its own. The init script of knot-resolver6 keeps only the last address of
several, so its files really name one server.

`kresd6-lua-*` were written by knot-resolver6-managerless 6.5.1 from Turris OS
9.1.6, run in its root filesystem. That is what `opkg install knot-resolver6`
brings there, and it writes a Lua file.

The `hand-` files are written by hand, for the forms a user may write.

Every address is a documentation one (RFC 5737, RFC 3849). Never put a real
server or a name of somebody's account here.
