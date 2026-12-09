# Shell Flow Tester

Shell Flow Tester streams an interactive WebKit browser into a local terminal or an SSH PTY. The browser runs on the machine executing the command. The terminal receives pixels and sends back mouse clicks, scroll events, and keystrokes.

## Build and install on Ubuntu 24.04

With Podman and Make installed, run:

```sh
make
sudo apt install ./dist/shell-flow-tester_0.1.0-1_all.deb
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

SSH carries inline images and terminal input over the same PTY. No browser or X server is required on the SSH client, and X11 forwarding can stay disabled. Run as a regular user with a controlling terminal. This is an application a user runs from an existing shell, including after SSH login or after switching accounts with a PTY.

## Terminal compatibility

The default probes the terminal for Kitty graphics and SIXEL, then falls back to ANSI true-color half blocks. ANSI is useful for testing input, but its image resolution is limited by terminal rows and columns. For a readable Microsoft sign-in form, use a pixel graphics mode and a generously sized terminal.

Force a mode if needed. For example:

```sh
ssh -t user@host shell-flow-tester --renderer kitty
ssh -t user@host shell-flow-tester --renderer sixel
ssh -t user@host shell-flow-tester --renderer ansi --fixture
```

For the first trial, connect directly from your terminal. Multiplexers and web consoles may filter image control sequences. The terminal frontend supports SGR mouse reports, common editing and navigation keys, and the Xvfb keyboard map's available characters.

## Verification

`make check` runs the input and graphics encoding checks, then starts a disposable SSH server in a Podman container. It installs the built package and verifies that a browser frame traverses a real SSH PTY with X11 forwarding disabled, clicks and typing change the returned image, scrolling works, and the terminal exits cleanly.
