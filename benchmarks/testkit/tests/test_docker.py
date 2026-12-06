import unittest

from testkit.docker import DockerOps
from testkit.ssh import Result


class Host:
    name = "h1"


class FakeRemote:

    def __init__(self, out=""):
        self.out = out
        self.cmds = []

    def run(self, host, cmd, timeout=None, input=None):
        self.cmds.append(cmd)
        return Result(0, self.out)

    def popen(self, host, cmd, stdout=None):
        self.cmds.append(cmd)


def ops(runtime=None, out=""):
    o = DockerOps({}, runtime=runtime)
    o.remote = FakeRemote(out)
    return o


class ContainerCliTest(unittest.TestCase):

    def test_nerdctl_commands_use_the_namespace(self):
        o = ops({"container_cli": "nerdctl", "container_namespace": "testkit"})
        o.ping(Host())
        o.run(Host(), ["--name", "acc-1", "img:1"])
        o.exec_stream(Host(), "acc-1", "true", {"A": "1"}, None)
        o.remove_by_label(Host(), "testkit.run=r1")
        self.assertEqual(o.name, "nerdctl")
        self.assertEqual(o.remote.cmds[0], "nerdctl --namespace testkit info --format '{{.ServerVersion}}'")
        self.assertEqual(o.remote.cmds[1], "nerdctl --namespace testkit run -d --name acc-1 img:1")
        self.assertEqual(o.remote.cmds[2], "nerdctl --namespace testkit exec -e A=1 acc-1 sh -c true")
        self.assertIn("ids=$(nerdctl --namespace testkit ps -aq --filter label=testkit.run=r1)", o.remote.cmds[3])
        self.assertIn("nerdctl --namespace testkit rm -f $ids", o.remote.cmds[3])

    def test_docker_is_the_default(self):
        o = ops()
        o.ping(Host())
        o.pull(Host(), "img:1")
        self.assertEqual(o.remote.cmds, ["docker version --format '{{.Server.Version}}'", "docker pull img:1"])

    def test_states_inspect_each_container(self):
        o = ops({"container_cli": "nerdctl"}, out="/acc-1 running 0\nacc-2 exited 3\n")
        states = o.states(Host(), ["acc-1", "acc-2", "acc-3"])
        self.assertEqual(states, {"acc-1": ("running", 0), "acc-2": ("exited", 3), "acc-3": ("missing", None)})
        self.assertTrue(o.remote.cmds[0].startswith("for n in acc-1 acc-2 acc-3; do nerdctl --namespace testkit "
                                                    "inspect --format '{{.Name}} {{.State.Status}} "
                                                    "{{.State.ExitCode}}' \"$n\" 2>/dev/null; done"),
                        o.remote.cmds[0])


if __name__ == "__main__":
    unittest.main()
