"""H4: TLS is always verified and the password only goes to a server that proved who it is."""
import secrets
import socket
import ssl
import subprocess
import threading
from datetime import datetime

import pytest
from pytest import fixture
from conftest import addr

from scribe import config, output

WHEN = datetime(2026, 12, 6, 10, 0)


def make_cert(tmp_path):
    key, crt = tmp_path / "k.pem", tmp_path / "c.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(crt), "-days", "2",
                    "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost"], check=True, capture_output=True)
    return key, crt


class FakeSmtp:
    """A tiny SMTP server: offers STARTTLS (or not), then reports every command line it was sent."""

    def __init__(self, tmp_path, starttls=True):
        self.key, self.crt = make_cert(tmp_path)
        self.starttls, self.seen, self.sock = starttls, [], socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(5)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            try:
                self.talk(conn)
            except (OSError, ssl.SSLError):
                pass
            finally:
                conn.close()

    def talk(self, conn):
        f = conn.makefile("rwb", buffering=0)
        f.write(b"220 fake ready\r\n")
        while True:
            line = f.readline()
            if not line:
                return
            cmd = line.decode(errors="replace").strip()
            self.seen.append(cmd.split(" ")[0].upper())
            if cmd.upper().startswith("EHLO"):
                f.write(b"250-fake\r\n" + (b"250-STARTTLS\r\n" if self.starttls else b"") + b"250 AUTH PLAIN LOGIN\r\n")
            elif cmd.upper() == "STARTTLS":
                f.write(b"220 go ahead\r\n")
                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                ctx.load_cert_chain(self.crt, self.key)
                conn = ctx.wrap_socket(conn, server_side=True)
                f = conn.makefile("rwb", buffering=0)
            elif cmd.upper().startswith("AUTH"):
                f.write(b"235 ok\r\n")
            elif cmd.upper() == "DATA":
                f.write(b"354 go\r\n")
                while f.readline() != b".\r\n":
                    pass
                f.write(b"250 queued\r\n")
                self.seen.append("DATA-DONE")
            elif cmd.upper() == "QUIT":
                f.write(b"221 bye\r\n")
                return
            else:
                f.write(b"250 ok\r\n")


@fixture
def msg():
    cfg = config.load({"SMTP_HOST": "localhost", "SMTP_USER": "u", "SMTP_TO": addr()})
    return output.build_email(cfg, WHEN, "## Summary\nThey met.", "# note", "2026-12-06-1000-meet.md")


def test_self_signed_server_is_refused_and_never_sees_the_password(tmp_path, msg):
    srv = FakeSmtp(tmp_path)
    with pytest.raises(ssl.SSLError):
        output.send_via("localhost", srv.port, "u", "hunter2-not-a-real-password", msg, timeout=5)
    assert "AUTH" not in srv.seen and "MAIL" not in srv.seen


def test_server_without_starttls_is_refused(tmp_path, msg):
    srv = FakeSmtp(tmp_path, starttls=False)
    with pytest.raises(ssl.SSLError):
        output.send_via("localhost", srv.port, "u", "pw", msg, timeout=5)
    assert "AUTH" not in srv.seen


def test_trusted_certificate_does_send(tmp_path, msg, monkeypatch):
    """Control: the same server is accepted once its certificate is trusted, so the refusals above are about trust."""
    srv = FakeSmtp(tmp_path)
    monkeypatch.setenv("SSL_CERT_FILE", str(srv.crt))
    output.send_via("localhost", srv.port, "u", "pw", msg, timeout=5)
    assert "AUTH" in srv.seen and "DATA-DONE" in srv.seen


def test_send_email_logs_only_class_name(tmp_path, capsys):
    srv = FakeSmtp(tmp_path)
    marker = "v-" + secrets.token_urlsafe(12)
    cfg = config.load({"SMTP_HOST": "localhost", "SMTP_USER": "u", "SMTP_TO": addr(), "SMTP_PASSWORD": marker})
    object.__setattr__(cfg, "smtp_port", srv.port)
    assert output.send_email(cfg, WHEN, "s", "# note body words", "n.md") is False
    out = capsys.readouterr().out
    assert out.strip() == "email not sent: SSLCertVerificationError"
    assert marker not in out and "note body" not in out


def test_message_is_plain_text_with_fixed_subject():
    cfg = config.load({"SMTP_HOST": "h", "SMTP_USER": "u", "SMTP_TO": addr()})
    m = output.build_email(cfg, WHEN, "## Summary\nSubject: forged\r\nBcc: x", "# note", "n.md")
    assert m["Subject"] == "Meeting notes 2026-12-06 10:00" and m["Bcc"] is None
    assert [p.get_content_type() for p in m.walk()] == ["multipart/mixed", "text/plain", "text/markdown"]
    assert output.DISCLAIMER in m.get_body().get_content()


def test_password_comes_from_file_first(tmp_path):
    f = tmp_path / "pw"
    a, b = secrets.token_urlsafe(8), secrets.token_urlsafe(8)
    f.write_text(a + "\n")
    s = config.load({"SMTP_PASSWORD_FILE": str(f), "SMTP_PASSWORD": b})
    assert config.smtp_password(s) == a
    assert config.smtp_password(config.load({"SMTP_PASSWORD": b})) == b


def test_no_debug_output_anywhere():
    from pathlib import Path
    for p in (Path(__file__).parent.parent / "scribe").glob("*.py"):
        assert "set_debuglevel" not in p.read_text(), p.name


def test_unreadable_password_file_stops_before_the_call(make_cfg, tmp_path):
    from scribe import main
    cfg = make_cfg(SMTP_HOST="mail.example.com", SMTP_USER="u", SMTP_TO=addr(), SMTP_PASSWORD_FILE=str(tmp_path / "missing"))
    args = main.parser().parse_args(["join", "--url", "https://meet.google.com/abc-defg-hij", "--start", "2099-01-01T00:00:00Z"])
    with pytest.raises(config.Stop) as e:
        main.cmd_join(args, cfg)
    assert "10001" in e.value.message and e.value.code == 2
