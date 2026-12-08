"""M6 and H1: the compose file and the Dockerfile keep the container locked down."""
import re
from pathlib import Path

ROOT = Path(__file__).parent.parent
COMPOSE = (ROOT / "compose.yaml").read_text()
DOCKERFILE = (ROOT / "Dockerfile").read_text()


def test_join_service_publishes_no_port():
    assert not re.search(r"^\s*ports:", COMPOSE, re.M)
    assert "expose:" not in COMPOSE


def test_hardening_settings_present():
    for needle in ["init: true", "shm_size: 1gb", "cap_drop: [ALL]", "no-new-privileges:true", "seccomp=./seccomp.json",
                   "pids_limit: 512", "mem_limit: 4g", "read_only: true", "driver: json-file", "max-size: 10m", 'max-file: "3"']:
        assert needle in COMPOSE, needle
    assert re.search(r"tmpfs:\s*\n\s*- /tmp", COMPOSE)
    assert "cap_add: [SYS_CHROOT]" in COMPOSE and COMPOSE.count("cap_add") == 1


def test_things_that_must_not_be_there():
    for bad in ["restart:", "ipc:", "privileged", "network_mode", "pid:", "/var/run/docker.sock", "seccomp:unconfined", "apparmor"]:
        assert bad not in COMPOSE, bad


def test_named_volumes_for_profile_work_and_models():
    for v in ("scribe-profile:/data/profile", "scribe-work:/data/work", "scribe-models:/models", "./notes:/data/out"):
        assert v in COMPOSE


def test_image_runs_as_the_scribe_user_before_the_entrypoint():
    base = DOCKERFILE.split("AS test")[0]
    assert "useradd -u 10001" in base
    assert re.search(r"USER scribe\s*\n(#.*\n)*ENTRYPOINT", base), "USER scribe must come right before ENTRYPOINT"
    final = DOCKERFILE.split("AS final")[1]
    assert "USER root" not in final


def test_chrome_comes_from_googles_signed_repository_with_its_fingerprint_checked():
    assert "EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796" in DOCKERFILE
    assert "signed-by=/usr/share/keyrings/google-chrome.gpg" in DOCKERFILE and "google-chrome-stable" in DOCKERFILE
    assert "playwright install" not in DOCKERFILE and "chromedriver" not in DOCKERFILE


def test_pins():
    assert re.search(r"^FROM python:\S+@sha256:[0-9a-f]{64}", DOCKERFILE, re.M)
    assert "--require-hashes --only-binary :all: --no-deps" in DOCKERFILE
    lines = (ROOT / "requirements.txt").read_text().splitlines()
    pinned = [i for i, ln in enumerate(lines) if re.match(r"[a-z0-9_.-]+==", ln)]
    assert len(pinned) > 20
    for i in pinned:
        assert lines[i].endswith("\\") and lines[i + 1].strip().startswith("--hash=sha256:")


def test_ci_uses_pinned_github_owned_actions_with_read_only_token():
    ci = (ROOT / ".github/workflows/ci.yml").read_text()
    assert "permissions:\n  contents: read" in ci and "pull_request_target" not in ci
    for m in re.finditer(r"uses:\s*(\S+)", ci):
        assert m.group(1).startswith("actions/") and re.search(r"@[0-9a-f]{40}$", m.group(1)), m.group(1)
    assert "docker compose config" in ci and "schedule:" in ci
    dep = (ROOT / ".github/dependabot.yml").read_text()
    for eco in ("pip", "docker", "github-actions"):
        assert f"package-ecosystem: {eco}" in dep
