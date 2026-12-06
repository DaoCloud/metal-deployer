#!/bin/bash
# S6 SuperBench, run inside the sbcli image on the rank 0 host of a group (host network).
# testkit mounts /testkit with: inventory (Ansible, name = mgmt IP for MPI, ansible_host = LOM IP)
# and id_ed25519 (a key added to every host only for this run). Results go to /results/sb.
#
# Env: TESTKIT_SB_CONFIG      config file name, e.g. config_gb300_multi_node.yaml
#      TESTKIT_SB_CONFIG_DIR  where configs and rules are (default /workspace in the sbcli image)
#      TESTKIT_SB_RULE        rule file name for "sb result summary"
#      TESTKIT_SB_WORKER      worker image already present on every host (sb deploy --no-image-pull)
#      TESTKIT_SB_INCLUDE / TESTKIT_SB_EXCLUDE   comma-separated benchmark names (empty: all enabled ones)
#      TESTKIT_SB_OVERRIDES   space separated extra key=value config overrides
#      SB_CONTAINER_CLI       container CLI on the workers (runtime.container_cli), e.g. "nerdctl --namespace testkit";
#                             read by sb (sbcli image with patches/container-cli.patch)
# Exit: 0 when sb produced results (benchmark failures are judged by testkit), 2 otherwise.
set -u
OUT=/results/sb
CFG_DIR=${TESTKIT_SB_CONFIG_DIR:-/workspace}
CFG="$CFG_DIR/$TESTKIT_SB_CONFIG"
INV=/testkit/inventory
mkdir -p "$OUT"
[ -f "$CFG" ] || { echo "config not found: $CFG"; exit 2; }
if [ "${SB_CONTAINER_CLI:-docker}" != docker ] && ! grep -rqs SB_CONTAINER_CLI \
        "$(python3 -c 'import os, superbench; print(os.path.dirname(superbench.__file__))' 2>/dev/null)/runner/runner.py"; then
    echo "this sbcli image runs docker on the workers; runtime.container_cli needs an sbcli image built with"
    echo "patches/container-cli.patch (benchmarks/superbenchmark/image)"
    exit 2
fi
cp "$CFG" "$OUT/"

# Benchmark selection: rewrite superbench.enable from include/exclude.
ENABLE=$(python3 - "$CFG" <<'EOF'
import os, sys, yaml
with open(sys.argv[1]) as f:
    cfg = yaml.safe_load(f)
enabled = cfg["superbench"].get("enable") or list(cfg["superbench"].get("benchmarks", {}))
inc = [x for x in os.environ.get("TESTKIT_SB_INCLUDE", "").split(",") if x]
exc = set(x for x in os.environ.get("TESTKIT_SB_EXCLUDE", "").split(",") if x)
sel = [b for b in enabled if (not inc or b in inc) and b not in exc]
unknown = [b for b in inc if b not in enabled]
if unknown:
    sys.stderr.write("benchmarks not in {}: {}\n".format(os.path.basename(sys.argv[1]), ", ".join(unknown)))
    sys.exit(1)
print("[" + ",".join('"%s"' % b for b in sel) + "]" if (inc or exc) else "")
EOF
) || exit 2
OVERRIDE=()
VALUES=()
[ -n "$ENABLE" ] && VALUES+=("superbench.enable=$ENABLE")
# TESTKIT_SB_OVERRIDES: space separated key=value, e.g. the ib-traffic pairing file made by testkit.
for v in ${TESTKIT_SB_OVERRIDES:-}; do VALUES+=("$v"); done
[ ${#VALUES[@]} -gt 0 ] && OVERRIDE=(--config-override "${VALUES[@]}")
echo "config $TESTKIT_SB_CONFIG ${VALUES[*]}"
echo "hosts: $(grep -c ansible_host "$INV")"

echo "== sb deploy"
sb deploy -f "$INV" --no-image-pull -i "$TESTKIT_SB_WORKER" --output-dir "$OUT/deploy" || { echo "sb deploy failed"; exit 2; }
# sb's ssh_config names workers by hostname, but the inventory (and so the MPI hostfile) uses mgmt IPs:
# add a catch-all with the worker sshd port so mpirun reaches the workers by IP.
SSH_PORT=$(awk '/^ *Port /{print $2; exit}' "$OUT/deploy/ssh_config" 2>/dev/null)
if [ -n "$SSH_PORT" ]; then
    ansible all -i "$INV" -m shell -a "printf 'Host *\\n    Port $SSH_PORT\\n    IdentityFile /root/.ssh/key\\n    StrictHostKeyChecking no\\n' >> ~/sb-workspace/.ssh/config" \
        > "$OUT/deploy/ssh_config_fix.log" 2>&1 || { echo "cannot add Host * to the workers' ssh_config"; exit 2; }
fi
echo "== sb run"
# Relative output dir: workers write under ~/sb-workspace (mounted at /root), which fetch_results pulls back;
# an absolute path stays inside the worker container. Unique per run so old worker files are not fetched.
RUN_DIR=run-$(date +%Y%m%d-%H%M%S)-$$
(cd "$OUT" && sb run -f "$INV" --config-file "$CFG" --output-dir "$RUN_DIR" --get-info "${OVERRIDE[@]}")
echo $? > "$OUT/run.rc"
[ -d "$OUT/$RUN_DIR" ] && mv "$OUT/$RUN_DIR" "$OUT/run"
if [ -n "${TESTKIT_SB_RULE:-}" ] && [ -s "$OUT/run/results-summary.jsonl" ]; then
    sb result summary --data-file "$OUT/run/results-summary.jsonl" --rule-file "$CFG_DIR/$TESTKIT_SB_RULE" \
        --output-file-format md --output-dir "$OUT/summary" > "$OUT/summary.log" 2>&1 || true
fi
[ -s "$OUT/run/results-summary.jsonl" ] || { echo "sb run produced no results-summary.jsonl"; exit 2; }
echo "done: sb run exit $(cat "$OUT/run.rc")"
exit 0
