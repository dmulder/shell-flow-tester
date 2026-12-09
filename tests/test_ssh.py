"""Exercise the packaged terminal protocol across SSH with X11 disabled."""

import base64
from contextlib import contextmanager
import fcntl
import io
import os
from pathlib import Path
import pty
import re
import select
import socket
import struct
import subprocess
import tempfile
import termios
import time
import unittest

from PIL import Image


EPILOGUE = b"\x1b[?1049l"
KITTY_PACKET = re.compile(rb"\x1b_G([^;]*);([^\x1b]*)\x1b\\")
CLI = "/usr/bin/shell-flow-tester"


@contextmanager
def ssh_server(directory):
    private = directory / "id_ed25519"
    host_key = directory / "host_ed25519"
    for key in (private, host_key):
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    config = directory / "sshd_config"
    config.write_text(f"""Port {port}
ListenAddress 127.0.0.1
HostKey {host_key}
PidFile {directory / 'sshd.pid'}
AuthorizedKeysFile {private}.pub
StrictModes no
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
UsePAM no
X11Forwarding no
AllowAgentForwarding no
AllowUsers tester
""")
    with (directory / "sshd.log").open("w+") as log:
        process = subprocess.Popen(["/usr/sbin/sshd", "-D", "-e", "-f", str(config)], stderr=log)
        try:
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                        break
                except OSError:
                    time.sleep(0.05)
            else:
                log.seek(0)
                raise RuntimeError(log.read())
            yield ["ssh", "-x", "-tt", "-i", str(private), "-p", str(port),
                   "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
                   "-o", "BatchMode=yes", "tester@127.0.0.1"]
        finally:
            process.terminate()
            process.wait(timeout=5)


class KittyStream:
    def __init__(self, master):
        self.master = master
        self.buffer = bytearray()
        self.chunks = None
        self.negotiated = False

    def next_frame(self, deadline):
        while time.monotonic() < deadline:
            while match := KITTY_PACKET.search(self.buffer):
                header, payload = match.groups()
                del self.buffer[:match.end()]
                if header.startswith(b"a=T,"):
                    self.chunks = bytearray()
                if self.chunks is not None:
                    self.chunks.extend(payload)
                    if b"m=0" in header:
                        png = base64.b64decode(self.chunks)
                        self.chunks = None
                        return Image.open(io.BytesIO(png)).convert("RGB")
            readable, _, _ = select.select([self.master], [], [], max(0, deadline - time.monotonic()))
            if not readable:
                break
            try:
                data = os.read(self.master, 65536)
            except OSError as error:
                raise AssertionError(f"SSH terminal closed early: {bytes(self.buffer[-1000:])!r}") from error
            self.buffer.extend(data)
            if not self.negotiated and b"a=q,t=d,f=24;AAAA" in self.buffer:
                os.write(self.master, b"\x1b_Gi=31;OK\x1b\\\x1b[6;16;8t")
                self.negotiated = True
        raise AssertionError(f"Timed out waiting for SSH terminal pixels: {bytes(self.buffer[-200:])!r}")

    def wait_color(self, expected, position=(760, 200)):
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            if self.next_frame(deadline).getpixel(position) == expected:
                return
        raise AssertionError(f"Did not receive expected browser color {expected} over SSH")


class SshTest(unittest.TestCase):
    def test_browser_pixels_and_input_over_ssh(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            directory.chmod(0o755)
            with ssh_server(directory) as ssh:
                missing_pty = [("-T" if item == "-tt" else item) for item in ssh]
                result = subprocess.run([*missing_pty, CLI, "--fixture"], capture_output=True, timeout=8)
                self.assertEqual(result.returncode, 1)
                self.assertIn(b"allocate one with 'ssh -t", result.stderr)
                self.exercise(ssh)

    def exercise(self, ssh):
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 34, 100, 800, 544))
        command = [*ssh, str(CLI), "--fixture", "--debug"]
        process = subprocess.Popen(command, stdin=slave, stdout=slave, stderr=subprocess.PIPE,
                                   env={**os.environ, "TERM": "xterm-256color"})
        os.close(slave)
        try:
            client = KittyStream(master)
            client.wait_color((237, 50, 50), (100, 300))
            self.assertTrue(client.negotiated)
            # Change zoom over the same SSH input path. The bands move from
            # y=255 to y=319 at 125%, and return with the zoom-out hotkey.
            os.write(master, b"\x1bOR")
            client.wait_color((237, 50, 50), (100, 350))
            client.wait_color((255, 255, 255), (100, 300))
            os.write(master, b"\x1bOS")
            client.wait_color((237, 50, 50), (100, 300))
            os.write(master, b"\x1b[<0;11;9M\x1b[<0;11;9m")
            client.wait_color((68, 170, 102))
            os.write(master, b"\x1b[<0;11;6M\x1b[<0;11;6mTest")
            client.wait_color((221, 68, 102))
            os.write(master, b"\x1b[<65;96;15M")
            client.wait_color((68, 102, 204))
            os.write(master, b"\x11")
            deadline = time.monotonic() + 6
            while EPILOGUE not in client.buffer:
                readable, _, _ = select.select([master], [], [], max(0, deadline - time.monotonic()))
                if not readable:
                    self.fail("The remote program did not restore the terminal after Ctrl+Q")
                client.buffer.extend(os.read(master, 65536))
            self.assertEqual(process.wait(timeout=5), 0)
            print("SSH PTY verified: pixel frames, click, typing, scroll, and terminal restore")
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)
            os.close(master)
            errors = process.stderr.read()
            process.stderr.close()
            if process.returncode:
                print(errors.decode(errors="replace"))


if __name__ == "__main__":
    unittest.main()
