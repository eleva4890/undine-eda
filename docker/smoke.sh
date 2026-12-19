#!/usr/bin/env bash
# Smoke test of the image (.github/workflows/docker.yml): it starts, serves the UI and its three projects (the sample
# `demo`, `sky130_ip` and `sky130_soc`), its command line works, `undine call` reaches the server over MCP, a changeset
# opens on each shipped clone (set up for Undine: git-setup) and is discarded again, a cell of sky130_ip meets its
# specs in the image's simulator, a testbench of sky130_soc passes in Verilator, and a named volume the image's
# projects are copied into works too. Usage: docker/smoke.sh IMAGE [docker|podman]; SMOKE_NAME names the containers
# and the volume (default undine-smoke)
set -euo pipefail
image=$1; docker=${2:-docker}; name=${SMOKE_NAME:-undine-smoke}; port=18700
# one container per `rm`: podman 4.9's `rm -f A B` removes nothing when B does not exist
trap '$docker logs $name 2>&1 | tail -50 || true; $docker rm -f $name >/dev/null 2>&1 || true
      $docker rm -f $name-vol >/dev/null 2>&1 || true; $docker volume rm -f $name-vol >/dev/null 2>&1 || true' EXIT
$docker run -d --name $name -p 127.0.0.1:$port:8700 "$image"
for _ in $(seq 90); do curl -fsS http://127.0.0.1:$port/api/health 2>/dev/null && break; sleep 2; done; echo
curl -fsS http://127.0.0.1:$port/api/health | grep -q '"mcp":true'
curl -fsS http://127.0.0.1:$port/api/projects | grep -q '"demo"'
curl -fsS http://127.0.0.1:$port/api/projects | grep -q '"sky130_ip"'
curl -fsS http://127.0.0.1:$port/api/projects | grep -q '"sky130_soc"'
curl -fsS http://127.0.0.1:$port/ | grep -qi '<!doctype html'
$docker exec $name undine doctor
# an image built with the commit (the workflow's UNDINE_COMMIT) says it: doctor's Undine row is `0.1.0 (0838ce0)`
$docker exec $name bash -c 'test -z "$UNDINE_COMMIT" || undine doctor | grep -qF "(${UNDINE_COMMIT:0:7})"'
$docker exec $name undine call list_cells --project demo | grep -q tb_inv
$docker exec $name undine call list_cells --project sky130_ip | grep -q '"ana_ota_5t"'
$docker exec $name undine call list_cells --project sky130_ip | grep -q '"dig_cpu_rv32i"'
for c in tt_sar8 tt_pll cf_mcu_core; do
  $docker exec $name undine call list_cells --project sky130_soc | grep -q "\"$c\""
done
# a changeset on the shipped git clone sky130_ip: opening it needs Undine's merge driver in the clone's config (the
# Dockerfile's `undine git-setup sky130_ip`; refused as not_set_up without it). It is a branch of the clone. Ending the
# CLI's session lets go of its writing (and the next `undine call` starts a session with no changeset); a person then
# discards it, which leaves only its record
ip=/home/undine/undine-projects/sky130_ip
cs=$($docker exec $name undine call open_changeset --project sky130_ip title=smoke | python3 -c '
import json, sys
d = json.load(sys.stdin)
assert d.get("id") and d.get("branch"), d
print(d["id"])
')
curl -fsS http://127.0.0.1:$port/api/p/sky130_ip/changesets | grep -q "\"$cs\""
$docker exec $name git -C $ip rev-parse -q --verify "refs/heads/undine/sky130_ip/$cs" >/dev/null
$docker exec $name undine session end >/dev/null
curl -fsS -X POST http://127.0.0.1:$port/api/p/sky130_ip/changesets/$cs/discard >/dev/null
$docker exec $name test -f "$ip/changesets/$cs.json"
test -z "$($docker exec $name git -C $ip status --porcelain)"
# every spec of the 5T OTA measured and met: check_specs' summary `met` is "<met>/<specs>" and counts only status
# "met" (not "not met", "not measured" or "not fully measured"), and nothing is still running or failed
$docker exec $name undine call check_specs --project sky130_ip lib=sky130_ana_ip cell=ana_ota_5t | python3 -c '
import json, sys
d = json.load(sys.stdin)
m, n = d["met"].split("/")
bad = [(s.get("id"), s.get("status")) for s in d["specs"] if s.get("status") != "met"]
pending, failures = d.get("pending"), d.get("failures")
assert int(n) > 0 and m == n and not pending and not failures, \
    f"ana_ota_5t: {m}/{n} met, {bad}, pending {pending}, failures {failures}"
'
# sky130_soc: its packages are installed as locked (the Dockerfile's `undine lib sync`), `lib status` exits 0 with no
# issue, and the clone is clean. Run in a container: soc_lib_ok CONTAINER
soc=/home/undine/undine-projects/sky130_soc
soc_lib_ok() {
  local st
  local rc=0
  st=$($docker exec "$1" undine lib status sky130_soc) || rc=$?
  test $rc -eq 0 && grep -Eq '^  sky130_ana_ip +dependency ok ' <<<"$st" \
    && grep -Eq '^  sky130_dig_ip +dependency ok ' <<<"$st" && grep -qx 'as locked' <<<"$st" && ! grep -q '^!' <<<"$st" \
    || { echo "$st"; echo "sky130_soc: lib status in $1 is not as expected" >&2; return 1; }
  test -z "$($docker exec "$1" git -C $soc status --porcelain)"
}
soc_lib_ok $name
# a changeset on sky130_soc, as on sky130_ip above; its .gitignore has /changesets/, so the record leaves the tree clean
cs=$($docker exec $name undine call open_changeset --project sky130_soc title=smoke | python3 -c '
import json, sys
d = json.load(sys.stdin)
assert d.get("id") and d.get("branch"), d
print(d["id"])
')
curl -fsS http://127.0.0.1:$port/api/p/sky130_soc/changesets | grep -q "\"$cs\""
$docker exec $name git -C $soc rev-parse -q --verify "refs/heads/undine/sky130_soc/$cs" >/dev/null
$docker exec $name undine session end >/dev/null
curl -fsS -X POST http://127.0.0.1:$port/api/p/sky130_soc/changesets/$cs/discard >/dev/null
test -z "$($docker exec $name git -C $soc status --porcelain)"
# the MCU's Wishbone testbench in Verilator (a few seconds): it prints PASS and nothing failed
$docker exec $name undine call run_rtl_sim --project sky130_soc lib=soc_cf_mcu cell=tb_cf_mcu_wb | python3 -c '
import json, sys
d = json.load(sys.stdin)
assert d.get("state") == "done" and not d.get("errors") and any(l.startswith("PASS") for l in d.get("printed", [])), d
'
# a fresh named volume: the first run copies the image's projects into it, and sky130_soc's installed packages
# (.undine/, git-ignored) come along, so it works there without a network
$docker run -d --name $name-vol -v $name-vol:/home/undine/undine-projects "$image" >/dev/null
soc_lib_ok $name-vol
$docker exec $name-vol test -d $soc/.undine/deps/sky130_ana_ip
$docker rm -f $name-vol >/dev/null && $docker volume rm $name-vol >/dev/null
$docker exec $name pixi run python -c 'import undine'
echo "smoke test passed"
