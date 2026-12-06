"""Command line entry point for testkit."""

import argparse
import os
import sys

from testkit import __version__, platforms

def build_parser():
    parser = argparse.ArgumentParser(
        prog="testkit",
        description="Run hardware acceptance tests (platforms: {}) on many nodes over SSH and build an HTML "
                    "report.".format(platforms.names()),
    )
    parser.add_argument("--version", action="version", version="testkit " + __version__)
    parser.add_argument("-n", "--network", default="network.yaml",
                        help="network file: hosts, racks, trays and addresses (default: %(default)s)")
    parser.add_argument("-t", "--tests", default="tests.yaml",
                        help="tests file: which tests to run and how (default: %(default)s)")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    init = sub.add_parser("init", help="write commented network.yaml and tests.yaml templates")
    init.add_argument("--dir", default=".", help="where to write the files (default: current directory)")
    init.add_argument("--racks", type=int, default=1, help="example racks in network.yaml (default: 1)")
    init.add_argument("--trays", type=int, default=2, help="example trays per rack (default: 2)")
    init.add_argument("--platform", choices=sorted(platforms.PLATFORMS), default=platforms.DEFAULT,
                      help="hardware platform of the hosts; selects the templates (default: %(default)s)")
    init.add_argument("--force", action="store_true", help="overwrite existing files")

    val = sub.add_parser("validate", help="check network.yaml and tests.yaml")
    val.add_argument("--ssh", action="store_true", help="also check that every host is reachable over SSH")

    plan = sub.add_parser("plan", help="print groups, ranks and the rendered command for every node")
    _add_selection(plan)
    plan.add_argument("-v", "--verbose", action="store_true", help="print env and command of every node")

    sub.add_parser("doctor", help="check local dependencies (python, PyYAML, ssh, rsync, sb)")

    pre = sub.add_parser("preflight", help="check that the hosts are ready for the selected items: ssh, docker, "
                                           "GPU runtime, GPUs, images, leftover containers, host tools, "
                                           "host-to-host ssh port (read only unless --pull)")
    _add_selection(pre)
    pre.add_argument("--pull", action="store_true",
                     help="fetch missing images as 'testkit run' does (tests.yaml image_pull)")
    pre.add_argument("--json", action="store_true", help="print host results as JSON")

    nic = sub.add_parser("nic", help="S3: discover GPUs and NICs (read only) and compare with the golden host")
    nic.add_argument("action", choices=["discover", "show"])
    nic.add_argument("host", nargs="?", help="host for 'show' (default: the golden host)")
    nic.add_argument("--hosts", help="hosts for 'discover' (default: all)")
    nic.add_argument("--exclude", help="hosts to leave out")

    nc = sub.add_parser("net-check", help="check addresses, MTU and routes of every host against network.yaml "
                                          "(read only)")
    nc.add_argument("--hosts", help="only these hosts: names or racks, comma-separated")
    nc.add_argument("--exclude", help="hosts to leave out, same syntax as --hosts")
    nc.add_argument("--no-ping", action="store_true", help="skip pings to gateways and peers")
    nc.add_argument("--static", action="store_true", help="only check the file, do not log in to hosts")
    nc.add_argument("--json", action="store_true", help="print host results as JSON")

    run = sub.add_parser("run", help="L0-L5: run enabled test items in the built-in order")
    _add_selection(run)
    run.add_argument("--from", dest="start_from", metavar="ITEM",
                     help="start at this item (or prefix) and run the enabled items after it, e.g. after a gate stop")
    run.add_argument("--force", action="store_true",
                     help="also run hosts that failed an earlier item (ignore stop_on_failure and full_rack)")
    run.add_argument("--no-gate", action="store_true",
                     help="do not stop the run when a gated item fails (tests.yaml gate)")

    st = sub.add_parser("status", help="show per-item and per-host results")
    st.add_argument("--host", help="show every item of one host")
    logs = sub.add_parser("logs", help="show a run, or the logs of one host in a run")
    logs.add_argument("run_id")
    logs.add_argument("--host")
    logs.add_argument("--item", help="only this item")
    logs.add_argument("--follow", action="store_true", help="stream live container logs over ssh")
    cancel = sub.add_parser("cancel", help="stop all containers of a run")
    cancel.add_argument("run_id")
    rep = sub.add_parser("report", help="S9: build the HTML report (and CSV) from local results")
    rep.add_argument("--out", help="output directory (default: <results_dir>/report)")
    rep.add_argument("--title", help="report title (default: report.title in tests.yaml)")
    rep.add_argument("--archive", action="store_true", help="also pack all run directories into raw-logs.tar.gz")
    rep.add_argument("--results", action="append", metavar="DIR",
                     help="results directory to read, repeat to merge several into one report (newest result "
                          "of each host and item wins; default: results_dir in tests.yaml)")
    return parser


def _add_selection(p):
    p.add_argument("items", nargs="*", help="only these items or prefixes, for example moe or moe.rack")
    p.add_argument("--hosts", help="narrow the host selection, for example R1, gb300-r1-t01 or tag:batch1")
    p.add_argument("--exclude", help="hosts to leave out, same syntax as --hosts")


def _print_problems(problems):
    for msg in problems.warnings:
        print("warning: " + msg)
    for msg in problems.errors:
        print("error: " + msg)


def cmd_init(args):
    from testkit import scaffold
    if args.racks < 1 or args.trays < 1:
        print("error: --racks and --trays must be at least 1")
        return 2
    os.makedirs(args.dir, exist_ok=True)
    files = {"network.yaml": scaffold.network_text(args.racks, args.trays, args.platform),
             "tests.yaml": scaffold.tests_text(args.platform)}
    exists = [n for n in files if os.path.exists(os.path.join(args.dir, n))]
    if exists and not args.force:
        print("error: {} already exists in {}; use --force to overwrite".format(", ".join(exists), args.dir))
        return 1
    for name, text in files.items():
        with open(os.path.join(args.dir, name), "w", encoding="utf-8") as f:
            f.write(text)
        print("wrote " + os.path.join(args.dir, name))
    print("platform: " + args.platform)
    print("edit the hosts and addresses in network.yaml, then run: testkit validate")
    return 0


def _load(args):
    from testkit.checks import check_tests
    from testkit.config import load_both
    cluster, tests, problems = load_both(args.network, args.tests)
    check_tests(tests, cluster, problems)
    return cluster, tests, problems


def cmd_validate(args):
    from testkit.checks import enabled_items
    cluster, tests, problems = _load(args)
    racks = ", ".join("{} {}".format(r, len(cluster.rack_hosts(r))) for r in cluster.racks)
    golden = [h.name for h in cluster.hosts if h.golden]
    print("{}: platform {}, {} hosts ({}), golden {}".format(args.network, cluster.platform or "-", len(cluster.hosts),
                                                             racks or "-", golden[0] if golden else "-"))
    items = [item.id for item, _ in enabled_items(tests)]
    print("{}: {} items enabled: {}".format(args.tests, len(items), ", ".join(items) or "-"))
    if args.ssh and cluster.hosts:
        from testkit.ssh import check_reachable
        result = check_reachable(cluster.ssh, cluster.hosts)
        bad = {n: m for n, (ok, m) in result.items() if not ok}
        print("ssh: {}/{} hosts reachable".format(len(result) - len(bad), len(result)))
        for name, msg in sorted(bad.items()):
            problems.error("{}: ssh failed: {}".format(name, msg))
    _print_problems(problems)
    print("result: {} error(s), {} warning(s)".format(len(problems.errors), len(problems.warnings)))
    return 0 if problems.ok else 1


def cmd_plan(args):
    from testkit.items import known_selector
    from testkit.plan import build_plan, format_plan
    from testkit.selection import SelectionError
    cluster, tests, problems = _load(args)
    for s in args.items:
        if not known_selector(s):
            problems.error("'{}' is not a test item or prefix".format(s))
    if not problems.ok:
        _print_problems(problems)
        return 1
    try:
        plans = build_plan(cluster, tests, args.items, only=args.hosts, exclude=args.exclude)
    except SelectionError as e:
        print("error: " + str(e))
        return 1
    if not plans:
        print("nothing to run: no enabled item matches")
        return 0
    sys.stdout.write(format_plan(plans, tests.runtime["master_port_base"], verbose=args.verbose))
    for msg in problems.warnings:
        print("warning: " + msg)
    return 0


def cmd_preflight(args):
    from testkit import preflight
    from testkit.docker import DockerOps
    from testkit.items import known_selector
    from testkit.plan import build_plan
    from testkit.selection import SelectionError
    cluster, tests, problems = _load(args)
    for s in args.items:
        if not known_selector(s):
            problems.error("'{}' is not a test item or prefix".format(s))
    if not problems.ok:
        _print_problems(problems)
        return 1
    try:
        hosts = _hosts(cluster, args)
        plans = build_plan(cluster, tests, args.items, only=args.hosts, exclude=args.exclude)
    except SelectionError as e:
        print("error: " + str(e))
        return 1
    if not hosts:
        print("no hosts selected")
        return 1
    if not args.json:
        for msg in problems.warnings:
            print("warning: " + msg)
    return preflight.run(cluster, tests, hosts, plans, DockerOps(cluster.ssh, runtime=tests.runtime), pull=args.pull, as_json=args.json,
                         out=lambda m: print(m, flush=True))


def _interrupt(signum, frame):
    raise KeyboardInterrupt


def cmd_run(args):
    import signal
    from testkit.docker import DockerOps
    from testkit.executor import run_items
    from testkit.items import known_selector
    from testkit.selection import SelectionError
    # Stop containers on Ctrl-C and on kill (TERM), also when started in the background.
    signal.signal(signal.SIGINT, _interrupt)
    signal.signal(signal.SIGTERM, _interrupt)
    cluster, tests, problems = _load(args)
    for s in args.items:
        if not known_selector(s):
            problems.error("'{}' is not a test item or prefix".format(s))
    if args.start_from and not known_selector(args.start_from):
        problems.error("--from '{}' is not a test item or prefix".format(args.start_from))
    if not problems.ok:
        _print_problems(problems)
        return 1
    for msg in problems.warnings:
        print("warning: " + msg)
    try:
        _, code = run_items(cluster, tests, args.items, args.hosts, args.exclude, DockerOps(cluster.ssh, runtime=tests.runtime),
                            force=args.force, out=lambda m: print(m, flush=True), start_from=args.start_from,
                            gate=not args.no_gate)
    except SelectionError as e:
        print("error: " + str(e))
        return 1
    return code


def _hosts(cluster, args):
    from testkit.selection import resolve
    hosts = resolve(cluster, args.hosts or "all")
    if args.exclude:
        drop = {h.name for h in resolve(cluster, args.exclude)}
        hosts = [h for h in hosts if h.name not in drop]
    return hosts


def cmd_nic(args, cluster, tests):
    from testkit import nic
    from testkit.selection import SelectionError
    if args.action == "show":
        name = args.host or next((h.name for h in cluster.hosts if h.golden), None)
        if not name:
            print("error: no host given and no golden host (tests.yaml golden)")
            return 1
        return nic.show(cluster, tests, name)
    try:
        hosts = _hosts(cluster, args)
    except SelectionError as e:
        print("error: " + str(e))
        return 1
    if not hosts:
        print("no hosts selected")
        return 1
    _, statuses = nic.discover(cluster, tests, hosts, out=lambda m: print(m, flush=True))
    bad = sum(1 for s in statuses.values() if s != "pass")
    print("{} hosts, {} with problems; details: testkit nic show <host>".format(len(statuses), bad))
    return 0 if not bad else 1


def _load_quiet(args):
    from testkit.config import load_both
    cluster, tests, _ = load_both(args.network, args.tests)
    return cluster, tests


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0
    if args.command == "init":
        return cmd_init(args)
    if args.command == "doctor":
        from testkit import doctor
        return doctor.run()
    from testkit.util import ConfigError
    try:
        if args.command == "net-check":
            from testkit import netcheck
            return netcheck.run(args.network, only=args.hosts, exclude=args.exclude, ping=not args.no_ping,
                                static=args.static, as_json=args.json)
        if args.command == "validate":
            return cmd_validate(args)
        if args.command == "plan":
            return cmd_plan(args)
        if args.command == "run":
            return cmd_run(args)
        if args.command == "preflight":
            return cmd_preflight(args)
        from testkit import runs
        cluster, tests = _load_quiet(args)
        if args.command == "status":
            return runs.status(tests, cluster, host=args.host)
        if args.command == "logs":
            from testkit.docker import DockerOps
            ops = {"cluster": cluster, "docker": DockerOps(cluster.ssh, runtime=tests.runtime)} if args.follow else None
            return runs.logs(tests, args.run_id, host=args.host, item=args.item, follow=args.follow, ops=ops)
        if args.command == "nic":
            return cmd_nic(args, cluster, tests)
        if args.command == "report":
            from testkit.report import write_report
            missing = [d for d in args.results or [] if not os.path.isdir(d)]
            if missing:
                print("error: results directory not found: " + ", ".join(missing))
                return 1
            data, written = write_report(cluster, tests, out_dir=args.out, title=args.title, archive=args.archive,
                                         results_dirs=args.results)
            n_fail = sum(1 for h in data["hosts"] if h["overall"] == "fail")
            print("{} hosts, {} items, {} hosts with own failures".format(len(data["hosts"]), len(data["items"]), n_fail))
            print("verdict: {}".format(data["verdict"]["status"]))
            for path in written:
                print("wrote " + path)
            return 0
        if args.command == "cancel":
            from testkit.docker import DockerOps
            return runs.cancel(tests, cluster, args.run_id, DockerOps(cluster.ssh, runtime=tests.runtime))
    except ConfigError as e:
        print("error: " + str(e))
        return 1
    return 2
