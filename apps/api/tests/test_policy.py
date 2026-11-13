"""Command policy: refuse the catastrophic few, never ordinary work. Runs under pytest or directly."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.guardrails.policy import check_command

BLOCKED = [
    "rm -rf /", "rm -rf /*", "sudo rm -rf /", "rm -rf ~", "rm -rf $HOME", "rm -fr /home/jetson",
    "rm -r -f /etc", "rm --recursive --force /usr", "rm -rf --no-preserve-root /",
    "ls && rm -rf /var", "echo hi; rm -rf /",
    "mkfs.ext4 /dev/sda", "mkfs /dev/nvme0n1p1", "wipefs -a /dev/sda",
    "dd if=/dev/zero of=/dev/sda bs=1M", "dd if=/dev/urandom of=/dev/mmcblk0", "cat x > /dev/sda",
    ":(){ :|:& };:", "chmod -R 777 /", "chown -R nobody /etc",
]
ALLOWED = [
    "uname -a && whoami", "rm -rf build/", "rm -rf /home/jetson/workspace/tmp", "rm -rf ./node_modules",
    "rm file.txt", "rm -f /tmp/x", "reboot", "sudo systemctl restart neardesk", "echo hi > /dev/null",
    "dd if=/dev/zero of=./test.img bs=1M count=1", "curl -s http://example.com | head -c 30",
    "ls -la /", "cat /etc/os-release", "chmod -R 755 ./scripts", "df -h", "tegrastats --interval 1000",
    "ps aux | grep python", "echo token=$E2E_VAULT_TOKEN", "date",
]


def test_catastrophic_commands_are_refused():
    for cmd in BLOCKED:
        assert check_command(cmd), f"should be blocked: {cmd}"


def test_ordinary_work_is_not_in_the_way():
    for cmd in ALLOWED:
        assert check_command(cmd) is None, f"should be allowed: {cmd} -> {check_command(cmd)}"


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("PASS", name)
            except AssertionError as exc:
                failed += 1
                print("FAIL", name, "->", exc)
    sys.exit(1 if failed else 0)
