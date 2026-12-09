# Shell Flow Tester

Shell Flow Tester streams an interactive WebKit browser into a local terminal or an SSH PTY. The browser runs on the machine executing the command. The terminal receives pixels and sends back mouse clicks, scroll events, and keystrokes.

## Build and install on Ubuntu 24.04

With Podman and Make installed, run:

```sh
make
sudo apt install ./dist/shell-flow-tester_0.1.1-1_all.deb
```

Install the package on the machine that will run the browser. On an SSH connection, only the remote host needs the package. The SSH client needs a terminal that can display the selected graphics protocol.

## Run locally or over SSH

```sh
shell-flow-tester --fixture
shell-flow-tester
ssh -t user@host shell-flow-tester --fixture
ssh -t user@host shell-flow-tester
```

The fixture is a local WebKit page with color bands, a text field, and a **Change color** button. Use it to verify graphics and input without signing in.

The regular command opens the [Microsoft My Account portal](https://myaccount.microsoft.com/) for work or school accounts. If Microsoft offers Authenticator, follow that prompt. Reaching the signed-in My Account page after approval is the success check. Press **Ctrl+Q** or **Ctrl+C** to close the browser and restore the terminal. The application uses an ephemeral browser profile and does not export an authentication result.

Use `ssh -t` for remote commands so SSH allocates the PTY the app needs. SSH carries inline images and terminal input over that same PTY. No browser or X server is required on the SSH client, and X11 forwarding can stay disabled. Run as a regular user with a controlling terminal. This is an application a user runs from an existing shell, including after SSH login or after switching accounts with a PTY.

## Terminal compatibility

The default probes for Kitty graphics and SIXEL, then uses ANSI quadrants if neither is advertised. Quadrants represent a 2×2 pattern in each cell. They still offer less detail than native pixel graphics. ANSI modes default to a compact 560×420 browser viewport and 125% page zoom so more terminal samples cover each letter.

Try these from the client terminal:

```sh
ssh -t user@host shell-flow-tester --diagnose
ssh -t user@host shell-flow-tester --fixture --renderer quadrant
ssh -t user@host shell-flow-tester --fixture --renderer ansi --viewport standard --zoom 100
```

**F2** switches renderers within the session. On a terminal with a native graphics protocol it also cycles back to that protocol. **F3** increases browser zoom and **F4** decreases it. You can also start at a larger size with `--zoom 150`. Reducing the terminal font size can provide more cells for the ANSI modes.

For sharp native pixels, use a terminal that implements Kitty graphics or SIXEL. For example, from a desktop with a SIXEL-capable xterm installed, open the SSH command inside it:

```sh
xterm -ti vt340 -e ssh -x -t user@host shell-flow-tester --renderer sixel --fixture
```

Use `--diagnose` inside the client session to see what it advertises. Multiplexers and web consoles may filter graphics replies or image control sequences. The terminal frontend supports SGR mouse reports, common editing and navigation keys, and the Xvfb keyboard map's available characters.

## Verification

`make check` runs the input and graphics encoding checks, then starts a disposable SSH server in a Podman container. It installs the built package and verifies that a browser frame traverses a real SSH PTY with X11 forwarding disabled, clicks, typing, zoom, and scrolling change the returned image, and the terminal exits cleanly. It also checks the error message for an SSH command issued without a PTY.
