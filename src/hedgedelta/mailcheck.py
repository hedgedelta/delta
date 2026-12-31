"""Is an email address a real one? The shape, made-up and throwaway addresses, and whether its domain takes mail.

This cannot prove the person owns the address: that needs a code sent to it, and delta sends no email.
"""
from __future__ import annotations

import concurrent.futures
import re
import shutil
import socket
import subprocess

SHAPE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._%+-]{0,62}[A-Za-z0-9])?@(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,24}")

# Domains kept for documents and tests, never anyone's mail.
RESERVED = {"example.com", "example.net", "example.org", "example.in", "test.com", "domain.com", "email.com", "mail.com.invalid"}
RESERVED_ENDINGS = (".test", ".example", ".invalid", ".localhost", ".local", ".lan", ".internal")

# Throwaway inboxes anyone can read.
THROWAWAY = {
    "mailinator.com", "guerrillamail.com", "guerrillamail.net", "guerrillamail.org", "guerrillamailblock.com", "sharklasers.com",
    "grr.la", "10minutemail.com", "10minutemail.net", "tempmail.com", "temp-mail.org", "temp-mail.io", "tempmail.net",
    "tempmailo.com", "tempail.com", "tempr.email", "yopmail.com", "yopmail.net", "trashmail.com", "trashmail.net",
    "getnada.com", "nada.email", "dispostable.com", "maildrop.cc", "throwawaymail.com", "fakeinbox.com", "fakemail.net",
    "emailfake.com", "mintemail.com", "mohmal.com", "emailondeck.com", "burnermail.io", "spamgourmet.com", "mailnesia.com",
    "mytemp.email", "moakt.com", "discard.email", "inboxkitten.com", "mailcatch.com", "spambox.us", "mailpoof.com",
    "throwam.com", "linshiyouxiang.net", "emailtemporanea.net", "tmpmail.org", "tmpmail.net", "tmail.ws", "1secmail.com",
    "1secmail.org", "1secmail.net", "mail.tm", "mail.gw", "dropmail.me", "minutemail.com", "fake-mail.net", "spam4.me",
}

# Names people type when they do not want to give one.
MADE_UP = {"test", "testing", "tester", "fake", "asdf", "asdfg", "asdfgh", "asdfghjkl", "qwerty", "qwertyuiop", "abc", "abcd",
           "abcdef", "abc123", "xyz", "xyzabc", "null", "none", "nil", "noemail", "no-email", "noreply", "no-reply", "nobody",
           "dummy", "sample", "example", "foo", "bar", "foobar", "aaa", "zzz", "temp", "garbage", "junk", "spam", "nomail",
           "na", "n.a", "nothing", "anonymous", "anon", "123", "1234", "12345", "123456"}


class Bad(ValueError):
    """Why the address is refused, in words for the person."""


def tidy(text: str) -> str:
    """The address as it is stored: spaces gone, the domain in small letters."""
    s = text.strip()
    if "@" not in s:
        return s
    name, _, domain = s.rpartition("@")
    return f"{name}@{domain.lower()}"


def shape(address: str) -> str:
    """The address, tidied, if its shape and names are right; Bad otherwise. Nothing is looked up."""
    s = tidy(address)
    if not s:
        raise Bad("Type an email address.")
    if len(s) > 254 or not SHAPE.fullmatch(s) or ".." in s:
        raise Bad("That is not an email address. It looks like name@gmail.com.")
    name, _, domain = s.rpartition("@")
    if domain in RESERVED or domain.endswith(RESERVED_ENDINGS):
        raise Bad(f"{domain} is kept for examples; nobody gets mail there. Use your own address.")
    if domain in THROWAWAY or any(domain.endswith("." + d) for d in THROWAWAY):
        raise Bad(f"{domain} gives throwaway inboxes anyone can read. Use an address that is yours.")
    plain = name.lower().split("+")[0]
    if plain in MADE_UP or re.fullmatch(r"(.)\1+", plain) or re.fullmatch(r"\d{1,6}", plain):
        raise Bad("That looks like a made-up address. Use the one you read your mail at.")
    return s


def _mx(domain: str) -> str:
    """'yes' if the domain names a mail server, 'no' if it says it takes no mail, '' if the answer did not come."""
    tool = shutil.which("nslookup")
    if not tool:
        return ""
    try:
        r = subprocess.run([tool, "-timeout=3", "-retry=1", "-type=mx", domain], capture_output=True, text=True, timeout=10,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return ""
    found = re.findall(r"mail exchanger = (\S+)", r.stdout)
    if not found:
        return ""
    return "no" if all(x.strip(".") in ("", "(root)") for x in found) else "yes"


def _resolves(domain: str, wait: float = 15) -> bool | None:
    """True if the domain has an address, False if it has none, None if there was no answer in time."""
    pool = concurrent.futures.ThreadPoolExecutor(1)
    try:
        return bool(pool.submit(socket.getaddrinfo, domain, None).result(timeout=wait))
    except concurrent.futures.TimeoutError:
        return None
    except OSError:
        return False
    finally:
        pool.shutdown(wait=False)


def check(address: str) -> tuple[str, str]:
    """The address, tidied, and a note ('' when all is well). Bad if it cannot be anyone's mail."""
    s = shape(address)
    domain = s.rpartition("@")[2]
    mx = _mx(domain)
    if mx == "yes":
        return s, ""
    if mx == "no":
        raise Bad(f"{domain} says it takes no email. Use the address you read your mail at.")
    found = _resolves(domain)
    if found:
        return s, ""
    if found is False and _resolves("gmail.com", 8):  # the internet answers, so the domain itself is not there
        raise Bad(f"There is no domain {domain}, so this address gets no mail. Check the spelling.")
    return s, f"The internet did not answer, so {domain} could not be checked; it is saved as typed."
