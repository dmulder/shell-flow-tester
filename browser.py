#!/usr/bin/python3
"""Serve one browser session on the connected Unix socket on stdin."""

import argparse
import html
import io
import json
import logging
import os
import socket

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import GLib, Gtk, WebKit2
from PIL import Image
from Xlib import X, XK, display
from Xlib.ext import xtest


from lab import TEXT_VIEWS
from page_text import PAGE_TEXT
from wire import BACKDROP_SIZE, HEIGHT, INPUT, KEY, MAX_ZOOM, MIN_ZOOM, MOVE, PRESS, RELEASE, WIDTH, ZOOM, pack_screen


MICROSOFT_URL = "https://myaccount.microsoft.com/"
FIXTURE = """<!doctype html><body style="background:#fff; height:2000px">
<h1 style="position:absolute; left:40px; top:125px">Local browser check</h1>
<p style="position:absolute; left:40px; top:183px">Click Change color, type Test, or scroll.</p>
<div style="position:absolute; left:40px; top:255px; width:85%; height:105px;
 background:linear-gradient(to right, #ed3232 33%, #10bf62 33%, #10bf62 66%, #284ee8 66%)"></div>
<input id="test" aria-label="Type Test" style="position:absolute; left:40px; top:40px">
<output id="typing" style="position:absolute; left:220px; top:44px"></output>
<small style="position:absolute; left:40px; top:225px">Small text check: Can you read this sentence?</small>
<button style="position:absolute; left:40px; top:100px"
 onclick="document.body.style.background='#44aa66'; this.textContent='Clicked'">Change color</button>
<script>
window.onscroll = () => document.body.style.background = '#4466cc';
document.querySelector('input').oninput = e => {
  if (e.target.value === 'Test') {
    document.body.style.background = '#dd4466';
    document.querySelector('#typing').textContent = 'Typing OK';
  }
};
</script>"""

FORM_FIXTURE = """<!doctype html><meta charset="utf-8">
<title>Local sign-in rehearsal</title>
<style>
  body { margin: 0; padding: 1em; font: 16px sans-serif; background: #e6edf5; color: #202020; }
  form { max-width: 30em; margin: 0 auto; background: #fff; padding: .5em 1em 1em; }
  h1 { font-size: 1.5em; }
  label, input, output { display: block; }
  input { box-sizing: border-box; width: 100%; }
  button { margin-top: .6em; padding: .35em .7em; background: #255d9c; color: white; border: 0; }
  #match-code { font-size: 44px; font-weight: bold; text-align: center; }
  #match-code[hidden] { display: none; }
  input, button { font: inherit; }
</style>
<form>
  <h1>Local sign-in rehearsal<span hidden>hidden-heading</span></h1>
  <p id="instructions"></p>
  <output id="match-code" hidden>38</output>
  <label for="sample"></label>
  <input id="sample" autocomplete="off" maxlength="32">
  <button type="submit">Next</button>
  <output id="feedback" aria-live="polite"></output>
  <input type="hidden" value="hidden-form-token">
  <div hidden><input disabled aria-label="hidden-panel" value="hidden-panel-value"></div>
  <div style="position:absolute; opacity:0; pointer-events:none">
    <input disabled aria-label="invisible-panel" value="invisible-value">
  </div>
  <div style="display:none">display-none-text</div>
  <div style="position:absolute; clip:rect(0,0,0,0)">clipped-text</div>
</form>
<script>
const form = document.querySelector("form");
const input = form.querySelector("input");
const label = form.querySelector("label");
const instruction = form.querySelector("#instructions");
const matchCode = form.querySelector("#match-code");
const feedback = form.querySelector("#feedback");
const button = form.querySelector("button");
const steps = [
  ["Sample account", "text", "demo-user", "off"],
  ["Sample password", "password", "sample-pass", "current-password"],
  ["Number match", "text", "38", "one-time-code"]
];
let step = 0;
function prompt() {
  const [name, type, sample, autocomplete] = steps[step];
  label.textContent = name;
  instruction.textContent = "Enter the sample shown here: " + sample;
  matchCode.hidden = step !== 2;
  input.type = type;
  input.autocomplete = autocomplete;
  input.value = "";
  button.textContent = step === steps.length - 1 ? "Finish" : "Next";
  input.focus();
}
form.addEventListener("input", () => {
  feedback.textContent = "";
});
form.addEventListener("submit", event => {
  event.preventDefault();
  if (input.value !== steps[step][2]) {
    feedback.textContent = "That sample did not match. Try again.";
    input.focus();
    return;
  }
  feedback.textContent = "";
  if (++step < steps.length) {
    prompt();
  } else {
    form.replaceChildren(Object.assign(document.createElement("h1"), {textContent: "Rehearsal complete"}));
  }
});
prompt();
</script>"""


def sample_backdrop(image):
    # The dominant color in each patch preserves surfaces without leaving a second copy of the text.
    indexed = image.quantize(colors=48, method=Image.Quantize.FASTOCTREE)
    palette = indexed.getpalette()
    width, height = BACKDROP_SIZE
    colors = bytearray()
    for row in range(height):
        top, bottom = row * image.height // height, (row + 1) * image.height // height
        for col in range(width):
            left, right = col * image.width // width, (col + 1) * image.width // width
            _, index = max(indexed.crop((left, top, right, bottom)).getcolors())
            colors.extend(palette[3 * index:3 * index + 3])
    return bytes(colors)


class Browser:
    def __init__(self, connection, options):
        self.connection = connection
        self.connection.setblocking(False)
        self.fixture = options.fixture
        self.url = options.url
        self.form_fixture = options.form_fixture
        self.assist = options.assist
        self.sample_colors = options.sample_colors
        self.min_font_size = options.min_font_size
        self.width, self.height = options.width, options.height
        self.zoom = options.zoom
        self.fallback_page = False
        self.received = bytearray()
        self.pending = memoryview(b"")
        self.previous = None
        self.png = b""
        self.backdrop = b""
        self.lines = ()
        self.sent_lines = None
        self.text_pending = False
        self.closed = False
        self.window = None
        self.x11 = None
        self.buttons = set()
        self.modifier_keys = {}
        GLib.io_add_watch(connection.fileno(), GLib.PRIORITY_DEFAULT,
                          GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, self.read)

    def open(self):
        self.x11 = display.Display()
        self.root = self.x11.screen().root
        self.modifier_keys = {
            mask: self.x11.keysym_to_keycode(XK.string_to_keysym(name))
            for mask, name in ((X.ShiftMask, "Shift_L"), (X.ControlMask, "Control_L"),
                               (X.Mod1Mask, "Alt_L"))
        }
        self.window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        self.window.set_default_size(self.width, self.height)
        self.window.set_decorated(False)
        self.window.set_resizable(False)
        self.window.move(0, 0)
        self.webview = WebKit2.WebView.new_with_context(WebKit2.WebContext.new_ephemeral())
        self.webview.get_settings().set_enable_developer_extras(False)
        if self.min_font_size:
            self.webview.get_settings().set_minimum_font_size(self.min_font_size)
        self.webview.set_zoom_level(self.zoom / 100)
        self.webview.connect("decide-policy", self.navigation)
        self.webview.connect("load-failed", self.load_failed)
        self.webview.connect("permission-request", self.deny_permission)
        self.webview.connect("run-file-chooser", self.cancel_chooser)
        self.webview.connect("context-menu", lambda *_: True)
        self.webview.connect("web-process-terminated", lambda *_: self.stop("WebKit process exited"))
        self.window.add(self.webview)
        self.window.show_all()
        self.webview.grab_focus()
        xwindow = self.x11.create_resource_object("window", self.window.get_window().get_xid())
        self.window.get_display().sync()
        xwindow.set_input_focus(X.RevertToParent, X.CurrentTime)
        self.x11.flush()
        if self.fixture:
            self.webview.load_html(FORM_FIXTURE if self.form_fixture else FIXTURE, None)
        else:
            self.webview.load_uri(self.url or MICROSOFT_URL)
        GLib.timeout_add(100, self.capture)
        if self.assist != "off":
            GLib.timeout_add(200, self.read_page_text)

    def read_page_text(self):
        if self.closed:
            return GLib.SOURCE_REMOVE
        if not self.text_pending:
            self.text_pending = True
            self.webview.evaluate_javascript(PAGE_TEXT, -1, "shell-flow-text", None, None, self.page_text_ready)
        return GLib.SOURCE_CONTINUE

    def page_text_ready(self, view, result, _data=None):
        self.text_pending = False
        try:
            value = view.evaluate_javascript_finish(result)
            self.lines = tuple(json.loads(value.to_string()))
        except (GLib.Error, TypeError, ValueError):
            self.lines = ()

    def load_failed(self, view, _event, _uri, error):
        if error.matches(WebKit2.network_error_quark(), WebKit2.NetworkError.CANCELLED):
            return False
        logging.warning("WebKit load failed (%s, code %s)", error.domain, error.code)
        if self.fixture or self.fallback_page:
            return False
        self.fallback_page = True
        summary = html.escape(f"{error.domain}, code {error.code}")
        view.load_html(f"""<!doctype html><body style="background:#fee4d5;color:#381408;font:24px sans-serif;padding:32px">
            <h1>Sign-in page could not load</h1><p>WebKit reported {summary}.</p></body>""", None)
        return True

    @staticmethod
    def deny_permission(_view, request):
        request.deny()
        return True

    @staticmethod
    def cancel_chooser(_view, request):
        request.cancel()
        return True

    def navigation(self, _view, decision, kind):
        if kind == WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION:
            decision.ignore()
            return True
        if kind == WebKit2.PolicyDecisionType.NAVIGATION_ACTION:
            uri = decision.get_navigation_action().get_request().get_uri()
            if not uri.startswith("https://") and uri != "about:blank":
                logging.info("WebKit ignored a non-HTTPS navigation")
                decision.ignore()
                return True
        if kind == WebKit2.PolicyDecisionType.RESPONSE and not decision.is_mime_type_supported():
            decision.ignore()
            return True
        return False

    def read(self, _fd, condition):
        try:
            data = self.connection.recv(4096)
            if not data:
                return self.stop("client disconnected")
            self.received.extend(data)
            while len(self.received) >= INPUT.size:
                message = INPUT.unpack_from(self.received)
                del self.received[:INPUT.size]
                self.input(*message)
            self.x11.flush()
        except BlockingIOError:
            return not condition & (GLib.IO_HUP | GLib.IO_ERR) or self.stop("socket closed")
        except (OSError, ValueError) as error:
            return self.stop(str(error))
        return GLib.SOURCE_CONTINUE

    def input(self, kind, value, x, y_or_key):
        if kind == KEY:
            self.key(y_or_key, value)
            return
        if kind == ZOOM:
            if MIN_ZOOM <= y_or_key <= MAX_ZOOM:
                self.webview.set_zoom_level(y_or_key / 100)
            return
        if kind not in (MOVE, PRESS, RELEASE) or x >= self.width or y_or_key >= self.height:
            return
        xtest.fake_input(self.x11, X.MotionNotify, x=x, y=y_or_key)
        if kind == PRESS and 1 <= value <= 7 and value not in self.buttons:
            self.buttons.add(value)
            xtest.fake_input(self.x11, X.ButtonPress, value)
        elif kind == RELEASE and value in self.buttons:
            self.buttons.remove(value)
            xtest.fake_input(self.x11, X.ButtonRelease, value)

    def key(self, keysym, modifiers):
        if 0xffe1 <= keysym <= 0xffee:
            return  # Each keystroke carries its modifier state.
        candidates = [(code, level) for code, level in self.x11.keysym_to_keycodes(keysym)
                      if level in (0, 1)]
        if not candidates:
            return
        code, level = candidates[0]
        # For shifted punctuation, use the level selected by the compositor.
        # Retain Shift for non-printing keys such as Shift+Tab and Shift+arrows.
        if 0x20 <= keysym <= 0xff:
            modifiers &= ~X.ShiftMask
        if level:
            modifiers |= X.ShiftMask
        held = [code for mask, code in self.modifier_keys.items()
                if code and modifiers & mask]
        for modifier in held:
            xtest.fake_input(self.x11, X.KeyPress, modifier)
        xtest.fake_input(self.x11, X.KeyPress, code)
        xtest.fake_input(self.x11, X.KeyRelease, code)
        for modifier in reversed(held):
            xtest.fake_input(self.x11, X.KeyRelease, modifier)

    def capture(self):
        if self.closed:
            return GLib.SOURCE_REMOVE
        if self.pending:
            return GLib.SOURCE_CONTINUE
        try:
            changed = (self.assist not in TEXT_VIEWS or self.sample_colors) and self.capture_image()
            if changed or self.lines != self.sent_lines:
                self.send_frame(pack_screen(self.png, self.lines, self.backdrop))
                self.sent_lines = self.lines
        except (OSError, ValueError) as error:
            return self.stop(f"X11 capture failed: {error}")
        return GLib.SOURCE_CONTINUE

    def capture_image(self):
        capture = self.root.get_image(0, 0, self.width, self.height, X.ZPixmap, 0xffffffff)
        if capture.data == self.previous:
            return False
        self.previous = capture.data
        # Xvfb uses BGRX for its little-endian 24-bit screen.
        image = Image.frombytes("RGB", (self.width, self.height), capture.data, "raw", "BGRX")
        if self.sample_colors:
            backdrop = sample_backdrop(image)
            changed = backdrop != self.backdrop
            self.backdrop = backdrop
            return changed
        encoded = io.BytesIO()
        image.save(encoded, format="PNG", compress_level=1)
        self.png = encoded.getvalue()
        return True

    def send_frame(self, frame):
        if self.closed:
            return
        self.pending = memoryview(frame)
        GLib.io_add_watch(self.connection.fileno(), GLib.PRIORITY_DEFAULT,
                          GLib.IO_OUT | GLib.IO_HUP | GLib.IO_ERR, self.write)

    def write(self, _fd, condition):
        if self.closed or condition & (GLib.IO_HUP | GLib.IO_ERR):
            return self.stop("socket closed")
        try:
            self.pending = self.pending[self.connection.send(self.pending):]
        except BlockingIOError:
            return GLib.SOURCE_CONTINUE
        except OSError as error:
            return self.stop(str(error))
        return bool(self.pending)

    def stop(self, reason):
        if not self.closed:
            self.closed = True
            logging.info("%s", reason)
            Gtk.main_quit()
        return GLib.SOURCE_REMOVE


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixture", action="store_true")
    parser.add_argument("--url")
    parser.add_argument("--form-fixture", action="store_true")
    parser.add_argument("--assist", default="off")
    parser.add_argument("--sample-colors", action="store_true")
    parser.add_argument("--min-font-size", type=int, default=0)
    parser.add_argument("--width", type=int, default=WIDTH)
    parser.add_argument("--height", type=int, default=HEIGHT)
    parser.add_argument("--zoom", type=int, default=100)
    options = parser.parse_args()
    with socket.socket(fileno=os.dup(0)) as peer:
        browser = Browser(peer, options)
        browser.open()
        Gtk.main()
        if browser.window:
            browser.window.destroy()
        if browser.x11:
            browser.x11.close()
