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
                result = subprocess.run([*missing_pty, CLI, "--url", "http://example.com/"], capture_output=True, timeout=8)
                self.assertEqual(result.returncode, 2)
                self.assertIn(b"use an absolute HTTPS URL", result.stderr)
                self.exercise(ssh)
                self.exercise_unsupported_sixel(ssh)
                self.exercise_lab(ssh)
                self.exercise_text(ssh)
                self.exercise_text(ssh, lab=True)

    def exercise_text(self, ssh, lab=False):
        args = ["--lab", "--suite", "text"] if lab else ["--fixture", "--assist", "text", "--debug"]
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 34, 100, 0, 0))
        process = subprocess.Popen([*ssh, CLI, *args], stdin=slave, stdout=slave,
                                   stderr=subprocess.PIPE, env={**os.environ, "TERM": "xterm-256color" if lab else "vt100"})
        os.close(slave)
        buffer = bytearray()
        transcript = bytearray()

        def wait_for(expected):
            deadline = time.monotonic() + 10
            while expected not in buffer:
                remaining = max(0, deadline - time.monotonic())
                if not select.select([master], [], [], remaining)[0]:
                    self.fail(f"Did not see {expected!r}: {bytes(transcript[-2000:])!r}")
                data = os.read(master, 65536)
                buffer.extend(data)
                transcript.extend(data)
            del buffer[:buffer.index(expected) + len(expected)]

        def complete_rehearsal(click=False):
            wait_for(b"> Sample account  [_______________]")
            wait_for(b"Enter the sample shown here: demo-user")
            os.write(master, b"\t")
            wait_for(b"Focus: Next (button)")
            if click:
                rows = re.findall(rb"\x1b\[(\d+);1H\x1b\[2K\| - Sample account  \[_______________\]", transcript)
                self.assertTrue(rows, "No clickable account row in the dialog")
                row = rows[-1]
                os.write(master, b"\x1b[<0;10;" + row + b"M\x1b[<0;10;" + row + b"m")
                wait_for(b"Focus: Sample account (input field)")
                os.write(master, b"demo-useX")
            else:
                os.write(master, b"\x1b[Zdemo-useX")
            wait_for(b"> Sample account  [demo-useX]")
            os.write(master, b"\x7fr")
            wait_for(b"> Sample account  [demo-user]")
            os.write(master, b"\t")
            wait_for(b"- Sample account  [demo-user]")
            os.write(master, b"\x1b[Z")
            os.write(master, b"\r")
            wait_for(b"> Sample password  [ password hidden ]")
            os.write(master, b"fixture-wrong")
            wait_for(b"> Sample password  [*************]")
            os.write(master, b"\r")
            wait_for(b"That sample did not match. Try again.")
            os.write(master, b"\x01sample-pass\r")
            wait_for(b"> Number match  [_______________]")
            wait_for(b"Enter the sample shown here: 38")
            os.write(master, b"38")
            wait_for(b"> Number match  [38]")
            os.write(master, b"\r")
            wait_for(b"Rehearsal complete")

        try:
            if lab:
                wait_for(b"1/8 Quadrants baseline")
                wait_for(b"\x1b[38;2;")
                os.write(master, b"\x1b[18~")
                wait_for(b"2/8 Larger browser fonts")
                wait_for(b"\x1b[38;2;")
                os.write(master, b"\x1b[18~")
                wait_for(b"3/8 Browser image with terminal text")
                wait_for(b"> Sample account  [_______________]")
                os.write(master, b"\x1b[18~")
                wait_for(b"4/8 Text and input boxes")
            complete_rehearsal()
            if lab:
                os.write(master, b"\x1b[15~")
                wait_for(b"5/8 Web form as a terminal dialog")
                complete_rehearsal(click=True)
                os.write(master, b"\x1b[15~")
                wait_for(b"6/8 Page-colored dialog and aligned fields")
                wait_for(b"> Sample account")
                os.write(master, b"\x1b[17~")
                wait_for(b"7/8 Text at browser page positions")
                wait_for(b"> Sample account  [_______________]")
                os.write(master, b"\x1b[15~")
                wait_for(b"8/8 Page positions, colors, and large text")
                wait_for(b"\x1b[48;5;")
                wait_for(b"> Sample account  [_______________]")
                os.write(master, b"demo-user\r")
                wait_for(b"> Sample password  [ password hidden ]")
                os.write(master, b"sample-pass\r")
                wait_for(b"> Number match  [_______________]")
                wait_for("▀".encode())
                os.write(master, b"38\r")
                wait_for(b"Rehearsal complete")
            os.write(master, b"\x1b[15~" if lab else b"\x11")
            wait_for(EPILOGUE)
            for hidden in (b"hidden-heading", b"hidden-form-token", b"hidden-panel", b"hidden-panel-value",
                           b"invisible-panel", b"invisible-value", b"display-none-text", b"clipped-text"):
                self.assertNotIn(hidden, transcript)
            if lab:
                wait_for(b"Text and input boxes [text only, compact, 125%]: clear + input works")
                wait_for(b"Web form as a terminal dialog [text dialog, compact, 125%]: clear + input works")
                wait_for(b"Text at browser page positions [page layout, compact, 125%]: clear + input works")
                wait_for(b"Page positions, colors, and large text [page layout with colors and emphasis, compact, 125%]: clear + input works")
                wait_for(b"Commands for clear, interactive trials")
                for trial, assist in ((4, b"text"), (5, b"dialog"), (7, b"spatial-plain"), (8, b"spatial")):
                    wait_for(f"Trial {trial}: shell-flow-tester --viewport compact --zoom 125 --assist ".encode() + assist + b"\r\n")
            else:
                for sequence in (b"\x1b_G", b"\x1bP", b"\x1b[38;2;"):
                    self.assertNotIn(sequence, transcript)
                self.assertNotIn(b"fixture-wrong", transcript)
                print("SSH text mode verified: visible account edits and code, masked password, and number match")
            self.assertEqual(process.wait(timeout=5), 0)
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)
            process.stderr.close()
            os.close(master)

    def exercise_unsupported_sixel(self, ssh):
        master, slave = pty.openpty()
        process = subprocess.Popen([*ssh, CLI, "--fixture", "--renderer", "sixel"],
                                   stdin=slave, stdout=slave, stderr=subprocess.PIPE,
                                   env={**os.environ, "TERM": "xterm-256color"})
        os.close(slave)
        try:
            # A terminal that ignores the graphics probes must stay out of fullscreen.
            self.assertEqual(process.wait(timeout=8), 1)
            readable, _, _ = select.select([master], [], [], 1)
            self.assertTrue(readable)
            output = os.read(master, 4096)
            self.assertIn(b"\x1b[?2;4;0S", output)
            self.assertIn(b"The terminal did not confirm SIXEL graphics", output)
            self.assertNotIn(b"\x1b[?1049h", output)
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)
            process.stderr.close()
            os.close(master)

    def exercise_lab(self, ssh):
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 34, 100, 800, 544))
        process = subprocess.Popen([*ssh, CLI, "--lab"], stdin=slave, stdout=slave,
                                   stderr=subprocess.PIPE, env={**os.environ, "TERM": "xterm-256color"})
        os.close(slave)
        buffer = bytearray()

        def wait_for(expected):
            deadline = time.monotonic() + 12
            while expected not in buffer:
                readable, _, _ = select.select([master], [], [], max(0, deadline - time.monotonic()))
                if not readable:
                    self.fail(f"Did not see {expected!r} in the lab output")
                buffer.extend(os.read(master, 65536))
            del buffer[:buffer.index(expected) + len(expected)]

        try:
            wait_for(b"a=q,t=d,f=24;AAAA")
            os.write(master, b"\x1b[?65;1;6c\x1b[6;16;8t")
            wait_for(b"1/12 Old ANSI baseline")
            wait_for("▀".encode())
            os.write(master, b"\x1b[18~")
            wait_for(b"2/12 ANSI with larger page text")
            wait_for("▀".encode())
            os.write(master, b"\x1b[15~")
            remaining = [
                b"3/12 Quadrants at old viewport",
                b"4/12 Quadrants with smaller viewport",
                b"5/12 Current ANSI fallback",
                b"6/12 Quadrants with extra page zoom",
                b"7/12 Narrow layout and extra vertical room",
                b"8/12 Fine monochrome dots",
                b"9/12 Quadrants at tight viewport",
                b"10/12 Tight viewport with extra page zoom",
                b"11/12 Quadrants with stronger contrast",
                b"12/12 Fine monochrome dots at tight viewport",
            ]
            for title in remaining:
                wait_for(title)
                wait_for(b"\x1b[30;107m" if b"monochrome dots" in title else b"\x1b[38;2;")
                os.write(master, b"\x1b[17~")
            wait_for(EPILOGUE)
            wait_for(b"Selected renderer: quadrant")
            wait_for(b"Kitty graphics reply: no")
            wait_for(b"SIXEL advertised: no")
            wait_for(b"Old ANSI baseline [ansi, standard, 100%]: hard to read")
            wait_for(b"ANSI with larger page text [ansi, compact, 125%]: clear + input works")
            wait_for(b"--renderer ansi --viewport compact --zoom 125")
            self.assertEqual(process.wait(timeout=5), 0)
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)
            process.stderr.close()
            os.close(master)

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
