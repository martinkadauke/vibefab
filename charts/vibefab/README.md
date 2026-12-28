# vibeFab on Kubernetes

This chart runs the same container as [docker-compose.yml](../../docker-compose.yml): one pod, its data in a volume of its own.

## The image

There is no public image: vibeFab's Dockerfile fetches Bambu Studio, Blender and Claude Code from their makers, and an image of
ours does not pass them on. Build it on an x86-64 computer and push it to a registry your cluster can pull from:

```sh
docker build -f docker/Dockerfile -t registry.example.com/vibefab:1 .
docker push registry.example.com/vibefab:1
```

Keep the image in a registry of your own, not a public one.

## Install

```sh
helm install vibefab charts/vibefab \
  --set image.repository=registry.example.com/vibefab --set image.tag=1 \
  --set homeNetworks=192.168.1.0/24
```

Then `kubectl port-forward service/vibefab 8765` and http://localhost:8765 open it from your computer. [values.yaml](values.yaml)
says what each setting does.

## How phones get in

vibeFab lets in a device at home: one that reaches it directly, from an address in `homeNetworks`. Through a proxy, an Ingress
for example, no device counts as home. So a phone needs a direct way to the pod, at least once:

- **A LoadBalancer Service** (`service.type=LoadBalancer`, `service.externalTrafficPolicy=Local`, so vibeFab sees the phone's own
  address). Put the Service's address into `lanAddress`.
- **Or the node's network** (`hostNetwork=true`). Then vibeFab also hears printers and the mill on that network.

An Ingress with https adds the phone's camera and microphone, and the way in from outside (`ingress.enabled=true`, `ingress.host`,
`ingress.tls`). A device opens the https name once at home: vibeFab sends it to `lanAddress` for a moment and pairs it. After
that it gets in from anywhere. The Ingress must pass on long answers as they come (server-sent events). Traefik does that by
itself; for ingress-nginx set `nginx.ingress.kubernetes.io/proxy-buffering: "off"`.

**Set `homeNetworks`.** vibeFab counts every private address as home by default, 10.0.0.0/8 too, and in most clusters that
holds every pod.

## Keys

Sign in on the page, or give the keys to the chart: `keys.existingSecret` names a Secret, and each of its keys becomes a file of
that name in `/geheim`, as docker/start.sh expects (`anthropic_api_key`, `claude_code_oauth_token`), readable by vibeFab only.

## Machines

Without `hostNetwork`, vibeFab cannot hear machines call out: enter them by their address. The pod must be able to reach them.

## Back up

Everything lies in the two volumes, `/data` and `/mnt/documents`. They stay when the release is uninstalled.
