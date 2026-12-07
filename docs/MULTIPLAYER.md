# Multiplayer

Two players on the same Wi-Fi, or on a mesh VPN that puts them on the same network, can play
games' **local wireless** modes together. This page covers what the builds can do, how to turn
it on, and what is out of reach.

---

## Play in five steps

1. **Same build on both devices.** Install the IPA on each one (each is signed for its own device). Both need the same game, the same game version, and the NX2Apple or Standard build - the Compat build has no networking.
2. **Same network.** Put both devices on the same Wi-Fi. Playing between two homes? Put them on one mesh VPN first, as in [Playing over the internet](#playing-over-the-internet).
3. **Allow local networking.** The first time LAN play runs, iOS asks for *Local Network* access: allow it. If it was denied, re-enable it in Settings -> Privacy & Security -> Local Network -> the app.
4. **Turn LAN play on.** In the app, open the game's settings -> **Controls** -> **LAN play** and switch it on, then press Play. A build made with `lan_play` already has it on, and the row reads *Set by an env file*.
5. **Use the game's own menu.** In game, open its local-wireless / LAN mode: one player creates a room, the rest pick it from the list. If a room never appears, put the other device's address under **Players on this network** (same settings screen, shown once LAN play is on).

---

## What each workflow can do

| | **NX2Apple IPA Builder** | **Standard IPA Builder** | **Compat (iOS 16/17 & Metal 3)** |
| --- | --- | --- | --- |
| Several controllers on one device (local co-op, split screen) | Yes | Yes | Yes |
| **LAN play** (local wireless, up to 8 players over the network) | **Yes**, opt-in | **Yes**, opt-in | **No** |
| Games' own internet code (TCP/UDP + TLS) | Partly | Partly | No |
| Nintendo's online service (NEX / npns / friends) | No | No | No |

The Compat track's fork carries no networking at all: its `dm/host/hle_net.c` answers the BSD
socket service from a process-local transport and its `dm/host` has no `ldn` implementation, so
the local-wireless service is simply absent. That is an engine limitation of the fork, not a
Pocket Builder setting. Porting it would mean bringing `hle_ldn.c`, `lan_discovery.m`,
`hle_net_backend.c` and `hle_net_resolve.c` across to the fork, which has not been done.

---

## How LAN play works

The engine emulates `nn::ldn` (local wireless) over the **ldn_mitm LAN protocol** on UDP/TCP
port `11452`. It can be the access point (host) or a station (joiner), supports eight nodes, and
speaks the same wire format as a Switch running
[ldn_mitm](https://github.com/spacemeowx2/ldn_mitm), so a real Switch can join an nxnative room
and the other way round.

Peers are found two ways:

- **Wi-Fi discovery**: each game serves a small HTTP page that says which game and protocol it
  runs, advertises it as `_http._tcp`, and is only accepted once that page answers. iOS asks for
  local network permission the first time this runs: allow it.
- **Fixed addresses** (`DM_LAN_PEERS`): a comma-separated list of IPv4 addresses. Each one must
  be on a subnet directly connected to the device. This is what you use for ethernet, and for
  players the Wi-Fi discovery cannot see.

Both are also in the app: **LAN play** turns the service on, and **Players on this network**
takes the addresses.

---

## Turning it on

### In the app (no rebuild)

Open the launcher's settings, turn **LAN play** on, then create or join a room in the game's own
LAN or local-wireless menu. The setting is remembered per game, but it is read when the game
starts: to change it, quit the app, flip the row and press Play again. A build dispatched with
`skip_launcher` has no launcher at all, so there LAN play has to come from `lan_play` or from
`Documents/env.txt`.

Equivalent `env.txt` lines, for a player who prefers a file in the app's `Documents` folder:

```text
DM_NETWORK=lan
DM_LAN_PEERS=192.168.1.24,192.168.1.31
```

### At build time (`lan_play` / `lan_peers`)

Both the **NX2Apple** and **Standard** workflows take two extra inputs:

| Input | Meaning |
| --- | --- |
| `lan_play` | Bake `DM_NETWORK=lan` into the app as a default. |
| `lan_peers` | Optional comma-separated IPv4 addresses, baked in as `DM_LAN_PEERS`. |

The build writes these into the app's bundled `dm/env.txt` through the engine's `--env-file`
switch, and `inspect-ipa` checks the finished IPA: the run summary says **LAN play: baked in**
along with the file it found, or warns that the engine pin has no `--env-file` support and the
setting has to be turned on inside the app.

Because an environment file sets the value, the launcher shows **LAN play** as
*Set by an env file* and greys the switch out. To turn it back off without rebuilding, put
`DM_NETWORK=off` in `Documents/env.txt` in the app's folder (Files app -> On My iPhone/iPad ->
the app's folder).

---

## Playing over the internet

LAN play expects the other players on the same network, so the trick is to give each device an
address on a shared network that spans the internet. A mesh VPN does exactly that, and needs no
change to the app:

1. Install the same mesh VPN on every device - **Tailscale** or **ZeroTier** both work; a plain
   WireGuard or OpenVPN LAN bridge works too.
2. Put all the devices in the same tailnet/network and check they get addresses in the same
   range (Tailscale hands out `100.x.y.z`).
3. Open the app, enable **LAN play**, and allow the local network prompt.
4. Either let Wi-Fi discovery find the others, or type their VPN addresses into **Players on
   this network** (or bake them with `lan_peers`).
5. Start the game's LAN/local-wireless mode on every device and have one create a room.

Things that stop it working:

- **Client isolation / guest networks** on the router: the devices cannot see each other even
  in the same subnet.
- A VPN that only routes traffic *out* to the internet and does not let peers reach each other.
- One device on Wi-Fi, the other on mobile data, with no VPN joining them.
- A peer address on a subnet the device is not directly connected to - the engine rejects it.

The traffic stays between the devices (or through your VPN): no Nintendo server is involved, and
no account or online subscription is used.

---

### `DM_NETWORK=online`, for games with their own servers

The engine has a third value the launcher never offers: `online` opens unrestricted IPv4 sockets
and turns on DNS, for a game that talks to servers of its own over the internet. It does **not**
enable LAN play - local wireless needs `lan` exactly - and it does not reach Nintendo's service.
Set it by hand in `Documents/env.txt` if a specific game needs it:

```text
DM_NETWORK=online
```

## What is not implemented

**Nintendo's own online service.** `nn::npns`, the friends service and NEX matchmaking talk to
Nintendo's servers with console and account credentials. None of the engines emulate that, and
Pocket Builder does not attempt it.

Some games ship their own netcode over ordinary sockets; those can reach the internet through
the engine's BSD socket service (`hle_net_backend.c`, `hle_net_resolve.c`, `hle_ssl.c`) in the
NX2Apple and Standard builds. That is per game and untested here - it is not a substitute for
the console's online service.
