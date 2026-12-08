"""The Markdown note and the optional email. Everything from the call is other people's text: nothing in it may act."""
import os
import re
import smtplib
import ssl
from email.message import EmailMessage

from .config import CONTROL, one_line, smtp_password
from .summarise import HEADINGS, stamp

DISCLAIMER = ("Machine-written from what people said on the call. Anyone on the call can influence the summary; "
              "check it before you rely on it.")
SPECIALS = "\\`*_[]()!<>#|{}%~"
_ESCAPE = re.compile("([" + re.escape(SPECIALS) + "])")
_SCHEME = re.compile(r"(?i)(?<![A-Za-z0-9])(https?|ftp|file|javascript|data|obsidian|mailto|www)([:.])")


def esc(s):
    """Plain words in any Markdown viewer: no live link, image, heading, tag, code fence, embed or template marker."""
    s = re.sub(r"\s+", " ", CONTROL.sub(" ", str(s))).strip()
    s = _ESCAPE.sub(r"\\\1", s)
    s = _SCHEME.sub("\\1\u200b\\2", s)       # a bare address is not turned into a link
    s = s.replace("@", "\u200b@")
    if re.match(r"[-+=]|\d+[.)]", s):          # a line start that would make a list or a heading underline
        s = "\\" + s
    return s


def name_of(raw):
    return esc(one_line(raw, 80)) or "Unknown speaker"


def summary_block(summary):
    """The model's text with only our own headings and plain bullets kept as Markdown; everything else is neutralised."""
    out = []
    for line in str(summary).splitlines():
        t = line.strip()
        if t in HEADINGS:
            out.append(t)
        elif m := re.match(r"[-*\u2022]\s+(.*)", t):
            out.append("- " + esc(m.group(1)))
        elif t:
            out.append(esc(t))
        else:
            out.append("")
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def render_note(when, minutes, lines, summary):
    names = sorted({name_of(x["who"]) for x in lines})
    body = "\n".join(f"- \\[{stamp(x['t'])}\\] **{name_of(x['who'])}:** {esc(x['text'])}" for x in lines)
    return (f"# Meeting notes {when:%Y-%m-%d %H:%M}\n\n{DISCLAIMER}\n\n- When: {when:%Y-%m-%d %H:%M}\n"
            f"- Length: about {minutes} minute{'' if minutes == 1 else 's'}\n- Speakers: {', '.join(names) or 'none heard'}\n\n"
            f"{summary_block(summary)}\n\n## Transcript\n\n{body or 'Nothing was transcribed.'}\n")


def note_path(out_dir, when):
    out_dir.mkdir(parents=True, exist_ok=True)
    base = f"{when:%Y-%m-%d-%H%M}-meet"
    p, n = out_dir / f"{base}.md", 1
    while p.exists():
        n += 1
        p = out_dir / f"{base}-{n}.md"
    return p


def write_note(path, text):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    return path


def build_email(cfg, when, summary, note_text, note_name):
    """Plain text only; the subject is fixed text plus the date, and no text from the call goes in any header."""
    msg = EmailMessage()
    msg["Subject"] = f"Meeting notes {when:%Y-%m-%d %H:%M}"
    msg["From"] = cfg.smtp_from or cfg.smtp_user
    msg["To"] = cfg.smtp_to
    plain = "\n".join(CONTROL.sub(" ", ln) for ln in str(summary).splitlines())
    msg.set_content(f"{DISCLAIMER}\n\n{plain}\n\nThe full note is attached.\n")
    msg.add_attachment(note_text.encode(), maintype="text", subtype="markdown", filename=note_name)
    return msg


def send_via(host, port, user, password, msg, timeout=30):
    """TLS is always verified. 587 needs STARTTLS (refused if offered nowhere); 465 is TLS from the start."""
    ctx = ssl.create_default_context()
    if port == 465:
        server = smtplib.SMTP_SSL(host, 465, context=ctx, timeout=timeout)
    else:
        server = smtplib.SMTP(host, port, timeout=timeout)
    with server:
        if port != 465:
            server.ehlo()
            if not server.has_extn("starttls"):
                raise ssl.SSLError("server does not offer STARTTLS")
            server.starttls(context=ctx)
            server.ehlo()
        server.login(user, password)
        server.send_message(msg)


def send_email(cfg, when, summary, note_text, note_name):
    """Says only 'email sent' or the exception class: never the server's reply, addresses, password or note text."""
    msg = build_email(cfg, when, summary, note_text, note_name)
    try:
        send_via(cfg.smtp_host, cfg.smtp_port, cfg.smtp_user, smtp_password(cfg), msg)
    except Exception as e:
        print(f"email not sent: {type(e).__name__}", flush=True)
        return False
    print("email sent", flush=True)
    return True
