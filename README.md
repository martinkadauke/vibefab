# vibeFab

Your workshop, run by you and an AI agent. Say or photograph what you want to have; vibeFab designs it in CAD, plans how it is made with the machines and the material you really own,
slices it for your 3D printer, computes and checks the toolpaths for your mill, and shows you every step by hand. It runs on your own computer, in one Docker container, and is made for the phone in your hand
at the machine. In English and German.

vibeFab is a fork of **[Own Everything](https://github.com/makermate/own_everything) by [makermate](https://github.com/makermate)**. The builder, the CAD agent, the stress tests, the parts lists, the assembly guides and much more
come from there. Without it there would be no vibeFab. Thank you! Its own README is kept in [docs/OWN_EVERYTHING.md](docs/OWN_EVERYTHING.md).

<p>
<img src="docs/media/vibefab-setup.png" width="32%" alt="Setup: a photo of a spool becomes an entry in the stock">
<img src="docs/media/vibefab-projects.png" width="32%" alt="Projects: say what you want to build">
<img src="docs/media/vibefab-stock.png" width="32%" alt="The stock: filament, bits, boards, screws">
</p>

## What vibeFab adds

- **Your workshop decides.** The agent only designs what your machines, bits and material can make, and takes what is in stock first. Put things into the stock with a photo.
- **3D printing** with every current Bambu Lab printer: plates laid out by themselves, sliced with Bambu Studio, state, camera and time-lapse on the page. Klipper and OctoPrint printers use Own Everything's workshop.
- **Milling and lasering** with a Makera Carvera Air: toolpaths for wood, plastic, aluminium and brass, from above and on the 4th axis, a simulation and a checker for every file, a guided start, probing, height maps, recovery after a stop.
- **Step by step.** A project shows what comes next: print, mill, glue, cast, solder, wait until it is dry. Your phone tells you when a machine needs you.
- **Everything in one container.** Computing, slicing, Blender photos, speech recognition and the sealed box for foreign code are all inside. A second computer can help, but none is needed.
- **Open to your devices.** A socket, a printer, a mill of another make: one small file, written by your own AI agent. [docs/ADD_A_DEVICE.md](docs/ADD_A_DEVICE.md) tells it how.

## What you need

- A computer that stays on, with an **x86-64 processor** (Intel or AMD; Bambu Studio has no Linux build for ARM), 8 GB of memory or more (16 GB for large parts and photos), 20 GB of free disk space.
- **Docker** with Compose: [Docker Engine](https://docs.docker.com/engine/install/) on Linux, [Docker Desktop](https://www.docker.com/products/docker-desktop/) on Windows.
- **Claude**: a Claude subscription (Pro, Max) or an API key from the [Claude Console](https://console.anthropic.com). What you write to the agent, your pictures and your project's files go to Anthropic, as with Claude Code.
- Machines are optional. Without any, vibeFab plans for hand tools and for shops.

## Install

```sh
git clone https://github.com/martinkadauke/vibefab.git
cd vibefab
docker compose up -d --build
```

The first build takes 15 to 40 minutes: it fetches Bambu Studio, Blender, the CAD kernel and Claude Code from their makers. Then open **http://localhost:8765**, or from your phone `http://<address of the computer>:8765`.

**Windows (Docker Desktop):** switch on *Settings, Resources, Network, Enable host networking*. Then your phone reaches vibeFab, and vibeFab finds your machines. Without it, take the line `network_mode: host` out of
[docker-compose.yml](docker-compose.yml) and the two `ports` lines in; machines are then entered by their address.

**On Linux** look up your user with `id` and put its numbers behind `PUID` and `PGID` in [docker-compose.yml](docker-compose.yml): the files in `./files` belong to it then. A network share can take the place of `./files`.

**On Kubernetes:** a Helm chart in [charts/vibefab](charts/vibefab/README.md).

Smaller: `docker compose build --build-arg MIT_BLENDER=0 --build-arg MIT_BAMBU=0` leaves out Blender (no photos) and Bambu Studio (no slicing).

## The first start

A short setup asks for the few things vibeFab must know:

1. **Language, name, country, light or dark.**
2. **Claude.** With a subscription: tap *Sign in*, allow it on Claude's page, paste the code. Or paste an API key.
3. **Your devices.** vibeFab searches your network for printers, the mill, sockets, Home Assistant. Tap what is yours, or enter model and address by hand. For a Bambu Lab printer the page shows where its access code stands on the screen.
4. **Your stock.** With a printer: photograph a spool. Without one: a box of screws. The page shows an example.

**Your earlier prints:** in the print archive (or in the settings, under your printer) tap *Earlier prints*. vibeFab brings in your whole history: from your Bambu account (a code by mail, no password), from the printer's own storage, from Klipper, or from files.

Everything can be changed later: Dashboard, gear. There you also find speech recognition (switch it on once, it downloads 1.1 GB and stays on your computer), circuit boards with [Kelvin](https://trykelvin.app), Home Assistant,
music from Jellyfin, push messages, and the connection for Claude Code and Claude Desktop (MCP).

On the phone, open the menu of your browser and choose *Add to home screen*: vibeFab is then an app.

## A second computer that calculates along

Slicing, toolpaths and photos can go to a stronger computer in the house:

```sh
git clone https://github.com/martinkadauke/vibefab.git && cd vibefab
docker compose --profile rechner up -d --build rechner
docker compose logs rechner          # shows its key
```

Enter its address and key in vibeFab: Settings, Compute.

## Update, back up, remove

```sh
git pull && docker compose up -d --build          # update; projects and settings stay

docker compose stop          # back up: everything lies in the volume "daten" and in ./files
docker run --rm -v vibefab_daten:/data -v "$PWD":/to debian tar czf /to/vibefab-backup.tar.gz -C /data .
docker compose start

docker compose down          # remove the container; "down -v" also deletes your projects
```

## Safety

- **A mill can hurt you and break things.** vibeFab checks every file before it goes to the machine, but it cannot see your workpiece. Nothing moves unless you press start, and you stay at the machine with a hand at the emergency stop. Use it at your own risk; there is no warranty.
- **Home network only.** Whoever is in your home network can use vibeFab. Do not forward its port to the internet. From outside use a VPN, or a reverse proxy with https; then set `VIBE_PUBLIC_HOST` to its name and `VIBE_PROXY_IPS` to the proxy's address, and devices are paired once.
  `VIBE_HEIMNETZ_OHNE_KOPPELN: 0` asks for pairing at home as well; `VIBE_HEIMNETZE` narrows down what counts as home.
- **Your own login.** With a login of your own for the home (OpenID Connect: Authelia, Authentik, Keycloak and the like), a device pairs itself by
  signing in there, from anywhere, through the https name. Set `VIBE_OIDC_ISSUER`, `VIBE_OIDC_CLIENT_ID` and `VIBE_OIDC_ALLOWED` (who may: e-mail
  addresses, user names, `group:<name>`), and put the client secret into `/geheim/oidc_client_secret`. The login sends the browser back to
  `https://<VIBE_PUBLIC_HOST>/oidc/callback`.
- **Keys** stay in the container's volume, readable only for vibeFab, and never appear on a page.
- **Foreign code** (Kelvin, and what the agent writes to look into your files) runs in a sealed box: a user of its own, no network, no keys, no way to your other projects.

More in [SECURITY.md](SECURITY.md).

## Settings beyond the page

Environment variables in [docker-compose.yml](docker-compose.yml), all optional:

| | |
|---|---|
| `TZ`, `PUID`, `PGID`, `UMASK` | time zone; whom the files belong to and with which rights |
| `VIBE_PORT` | another port than 8765 |
| `VIBE_PUBLIC_HOST`, `VIBE_PROXY_IPS`, `VIBE_HEIMNETZE`, `VIBE_HEIMNETZ_OHNE_KOPPELN` | access from outside, see Safety |
| `VIBE_OIDC_ISSUER`, `VIBE_OIDC_CLIENT_ID`, `VIBE_OIDC_ALLOWED` | signing in with your own login, see Safety |
| `VIBE_LANG`, `BOARD_OWNER_NAME`, `BOARD_SHIP_TO` | language, name and country, if you prefer them here |
| `VIBEMILL_NAS_NAME` | what the shared folder is called on your other computers (`\\server\files`), so that paths in notes can be opened there |
| `ANTHROPIC_API_KEY`, `CLAUDE_CODE_OAUTH_TOKEN` | instead of signing in on the page; or as files `/geheim/anthropic_api_key`, `/geheim/claude_code_oauth_token` in a folder mounted read-only |

## For developers and their agents

- [AGENTS.md](AGENTS.md): how to work in this repository. [docs/ADD_A_DEVICE.md](docs/ADD_A_DEVICE.md): sockets, printers, mills. [docs/CAD_PLAYBOOK.md](docs/CAD_PLAYBOOK.md): what the design agent knows.
- `v10/work` the server (Python, no framework), `v10/page` the pages (plain JavaScript and CSS), `v10/vm` vibemill, the engine at the mill. File and function names in vibeFab's own part are German; comments are English.
- Tests: `bash vibe/test/alle.sh` runs them in the running container with data of their own. `bash vibe/test/frisch.sh` starts a fresh, empty vibeFab beside the real one, on port 8798.
- A new text in the interface is written in German; `bash vibe/sprache/nachziehen.sh` adds the English.

## Licence

As with Own Everything, two permissive licences: the code under the [Apache License 2.0](LICENSE), the hardware design of the example project Universal Commuter under the
[CERN Open Hardware Licence 2, permissive](LICENSE-HARDWARE). Third parties: [NOTICE](NOTICE). Bambu Lab, Makera, Carvera, Claude and the other names belong to their owners; vibeFab is not connected with them.
