# Adding a device to vibeFab

This page is written for the AI agent that does it (Claude Code, Codex, …), and for the person who asks it to. vibeFab does not try to support every maker. It gives each kind of device one clear place, so that adding yours is a short job.

**What to tell your agent:** "Add my *maker and model* to vibeFab, it is at *IP address*. Read docs/ADD_A_DEVICE.md first and follow it." The settings page (Dashboard, gear, Add device) has that text ready to copy.

Rules that hold for all of them:

- Only the home network, no cloud. Addresses, keys and names of one's own installation never go into the repository; they belong into the settings.
- Reading never changes anything. Nothing starts a print or a milling job, and nothing moves a machine, except the owner's own tap on the page made for it.
- A device that is off is normal: say `Nicht erreichbar` within two seconds, never hang.
- Sentences a person reads are plain German in the code, without jargon; `vibe/sprache/nachziehen.sh` adds the English.
- Try it against the real device, reading first. Switch something only when the owner says that nothing hangs on it.

## A socket, a relay, a light (the usual case)

One file, five names. Pattern: [`v10/work/geraete/shelly.py`](../v10/work/geraete/shelly.py), 60 lines. The interface is described at the top of [`v10/work/geraete/__init__.py`](../v10/work/geraete/__init__.py):

| name | what it does |
|---|---|
| `NAME` | the maker's name as the page shows it |
| `PORTS` | the TCP ports where the search should knock |
| `erkenne(ip, port)` | one harmless question: is it one of yours? Returns `dict(name, modell, kanaele)` or `None` |
| `stand(g)` | `dict(an=True/False, leistung=watts or None, heute=kWh or None)` |
| `schalte(g, an)` | switches it, raises `Fehler('…')` when it did not |

`g` is the device as saved: `adresse`, `kanal`, and whatever else you put into it. Use `frag()` for HTTP; it has the right timeouts.

Where the file goes:

- `v10/work/geraete/<maker>.py` if others could use it too (a pull request is welcome), or
- `<your data folder>/treiber/<maker>.py` if it is only for this installation. It survives updates. Restart the container afterwards: `docker compose restart vibefab`.

That is all. The search finds it, the setup offers it, the dashboard draws its tile, and it can be made the power socket of the printer, the mill or the shop vac.

Check it: `docker compose exec -u 1000 vibefab python3 -c "import sys; sys.path.insert(0,'/app/v10/work'); import geraete; print(geraete.erkenne('192.168.178.50', 80), geraete.stand(dict(id='x', weg='<maker>', adresse='192.168.178.50')))"`

Is it in Home Assistant already? Then no driver is needed: Settings, Home Assistant, pick it from the list.

## A 3D printer

Bambu Lab printers work out of the box: Bambu Studio brings the data for every model. Printers with Klipper or OctoPrint use Own Everything's own workshop (Projects, Settings, Workshop), sliced by Cura.

To give another maker the full comfort (plates laid out by themselves, spools from the inventory, state and camera on the page), three modules are involved:

| module | what it answers | what you provide |
|---|---|---|
| `werkstatt_drucker.py` | what the printer can do: bed, nozzles, layer heights, filaments | an entry in `MODELLE` and a catalogue file of the shape `bambu_katalog.py` writes (`bett`, `duesen`, `lagen`, `stamm`, `profile`) |
| `werkstatt_x2d.py` (`SLICER`) | parts in, print file out | a script for your slicer's command line with the same `auftrag.json` in and `aus/ergebnis.json` out |
| `werkstatt_x2d_netz.py` | the line to the printer: `lage()`, `laden()`, `liste()`, `spulen()` | the same functions for your printer's protocol. It must not be able to start a print |

Start with the first two: that already gives sliced files in the project's folder. `vibe/test/werkstatt/bank_drucker.py` slices for every model and shows whether it works.

## A mill

The mill part speaks to a Makera Carvera Air. `v10/vm/vibemill` is the engine: `app/carvera.py` holds the one line to the machine, `daten/maschine_carvera_air.toml` its travel and bed, `daten/fraeser.toml` the bits with their cutting values, `post_carvera.py` writes its G-code, `pruefer.py` checks every file before it goes out. Another machine needs its own version of the first, second and fourth, and an entry in `FRAESEN` in `werkstatt_einstellungen.py`. The checker is not optional: it is what keeps a wrong file off the machine.

## Something else

A camera: `werkstatt_kamera.py`. A television that speaks: `werkstatt_kanaele.py`. A computer that calculates along: `rechner_dienst.py`, no code needed, only a second container. When nothing fits, put it beside the module that is closest, keep its way of doing things, and describe it here.
