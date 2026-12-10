# Shell Flow Tester

Shell Flow Tester streams an interactive WebKit browser into a local terminal or an SSH PTY. The browser runs on the machine executing the command. The terminal can show pixels, page text, or both and send input back to WebKit.

## Build and install on Ubuntu 24.04

With Podman and Make installed, run:

```sh
make
sudo apt install ./dist/shell-flow-tester_0.1.7-1_all.deb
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

## Guided terminal comparison

Run the same command from each terminal you want to compare:

```sh
ssh -t user@host shell-flow-tester --lab
```

Each trial opens a fresh local fixture. Read the small sentence, click **Change color**, and enter **Test** in the field. The page displays **Clicked** and **Typing OK** when those inputs register. Use **F5** for clear and interactive, **F6** for clear with an input problem, **F7** for hard to read, or **F8** for blank. A rating advances the trial. **Ctrl+Q** stops and prints a report, including untested cases. The lab never contacts Microsoft.

The lab runs 12 text-mode trials, including half-block ANSI, quadrants, higher-contrast quadrants, and monochrome Braille. It compares four viewport sizes down to 420×360 and zoom levels from 100% to 150%. Each detected native renderer adds two trials at 100% and 125% zoom. To explicitly try a native renderer that your terminal does not advertise, use `--lab --renderer kitty` or `--lab --renderer sixel`. Initial capability replies are recorded separately from your ratings. SIXEL uses the graphics size advertised by the client, with a 1000×1000 pixel limit when it sends no size.

For a larger XTerm comparison, use this command on the client:

```sh
xterm -hold -ti vt340 -geometry 120x44 -fa 'DejaVu Sans Mono' -fs 12 \
  -e ssh -x -t user@host shell-flow-tester --lab
```

## Text and form comparison

```sh
ssh -t user@host shell-flow-tester --lab --suite text
```

The eight trials use the same local form with sample account, password, and number-match steps. They compare the quadrant baseline, a larger minimum font in WebKit, an image with a terminal text panel, a flat text view, a plain dialog, a styled dialog, and two spatial views. The last two compare the original page layout with and without page colors and larger text. Follow each prompt until you see **Rehearsal complete** and use **F5** through **F8** to rate it. The report prints a live-run command for every trial rated clear with working input.

Click an input box or use **Tab** and **Shift+Tab** to move focus. A `>` and reverse video mark the focused control. Press **Enter** to submit. The text view mirrors visible field values and the page's masking, including changes from its **Show password** and **Hide password** controls. **Page Up** and **Page Down** read more of the page in the plain and styled views, and scroll WebKit in the spatial view.

Once the rehearsal works, try the same presentation on Microsoft sign-in:

```sh
ssh -t user@host shell-flow-tester --assist text
ssh -t user@host shell-flow-tester --assist dialog
ssh -t user@host shell-flow-tester --assist styled
ssh -t user@host shell-flow-tester --assist spatial
ssh -t user@host shell-flow-tester --assist spatial-plain
ssh -t user@host shell-flow-tester --assist panel
```

The text views use terminal text, keyboard input, and terminal mouse reports. The spatial view keeps the viewport's aspect ratio and places controls in corresponding terminal cells. It samples the browser's painted background and uses page text colors on 256-color terminals. Large headings are bold, and oversized short codes use several rows of block characters when space permits. Use `--assist spatial-plain` for the original layout. The plain and styled dialogs support reading rendered text beyond the current viewport. The readout skips hidden inputs and hidden content. Content drawn as images or inside separate frames may still require the pixel view.

For another OIDC flow, start at the application's sign-in URL. WebKit follows HTTPS redirects in the same session, and the `Site` line updates when sign-in moves to a federated provider.

```sh
ssh -t user@host 'shell-flow-tester --assist dialog --url "https://portal.example.com/sign-in"'
```

## A short command for regular use

The renderer is chosen automatically by `ssh -t user@host shell-flow-tester`. To make it a plain `ssh browser-test`, add a separate alias to the client SSH configuration:

```sshconfig
Host browser-test
    HostName localhost
    RequestTTY yes
    RemoteCommand shell-flow-tester
```

Change the host name as needed. You can copy a profile printed by the lab into `RemoteCommand` to pin settings that worked in that particular terminal.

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

Use `--diagnose` inside the client session to see what it advertises. An explicit native renderer in a regular run requires a positive reply before opening the browser. Use the lab to try a native renderer even if the client sends no reply. Multiplexers and web consoles may filter graphics replies or image control sequences. The terminal frontend supports SGR mouse reports, common editing and navigation keys, and the Xvfb keyboard map's available characters.

## Verification

`make check` runs the input and graphics encoding checks, then starts a disposable SSH server in a Podman container. It tests the packaged browser, the graphics and form labs, and the keyboard-only rehearsal with native graphics disabled. It also checks the error messages for missing PTYs and unsupported native graphics.
