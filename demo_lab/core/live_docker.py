"""
Read-only view of the v2 containers and of Redis for the live page: every command is checked against a closed
list BEFORE it is started (allowed_argv), as an argument list, shell=False, with a time limit.

  docker inspect -f <fixed template> <names>     state, health, start and end time, exit code: never the environment
  docker stats --no-stream --format <template>   CPU, memory, network
  docker exec v2-fix3-redis sh -c <script>       decision D1 (31/10/2026): PING, INFO memory, INFO stats, DBSIZE and a
                                                 COUNT by SCAN with the prefix of the run

Container names are read in the two v2 compose files. The Redis password is expanded INSIDE the container: the host only
sends the name of the variable. Key names stay in the container (only their number comes out, through `wc -l`), no value
is ever read, and only the listed numeric fields of the output are kept. The stderr of a command is never passed on: a
failure gives a sober reason.
"""
import datetime
import re
import socket
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMPOSE_RELS = ("docker/docker-compose-fix3.yml", "docker/besu/docker-compose-besu.yml")
REDIS_CONTAINER = "v2-fix3-redis"
REDIS_VARIABLE = "REDIS_PASSWORD"
PROSODY_PORT = 15222
TIMEOUT_S = 8.0
PROBE_S = 0.3
INSPECT_TEMPLATE = ("{{.Name}}|{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{end}}|{{.State.StartedAt}}"
                    "|{{.State.FinishedAt}}|{{.State.ExitCode}}|{{.State.OOMKilled}}")
STATS_TEMPLATE = "{{.Name}}|{{.CPUPerc}}|{{.MemUsage}}|{{.NetIO}}"
REDIS_COMMANDS = {"ping": "PING", "memory": "INFO memory", "stats": "INFO stats", "dbsize": "DBSIZE"}
SCAN_PREFIX = "fix3:"
SAFE_RUN_ID = re.compile(r"[A-Za-z0-9_-]+")
REDIS_FIELDS = {"memory": ("used_memory", "used_memory_peak"),
                "stats": ("total_net_input_bytes", "total_net_output_bytes", "total_commands_processed",
                          "instantaneous_ops_per_sec")}
_REDIS_SCRIPT = re.compile(
    rf'export REDISCLI_AUTH="\${REDIS_VARIABLE}"'
    r"(?:; echo @@(?:ping|memory|stats|dbsize); redis-cli (?:PING|INFO memory|INFO stats|DBSIZE))*"
    rf"(?:; echo @@scan; redis-cli --scan --pattern '{SCAN_PREFIX}[A-Za-z0-9_-]+:\*' \| wc -l)?")
_MIB = {"B": 1 / 1048576, "KiB": 1 / 1024, "MiB": 1.0, "GiB": 1024.0, "TiB": 1048576.0}
_BYTES = {"B": 1.0, "kB": 10.0 ** 3, "MB": 10.0 ** 6, "GB": 10.0 ** 9, "TB": 10.0 ** 12}


class DockerUnavailable(RuntimeError):
    """A command could not give an answer; the message is sober and never contains an output of the command."""


class CommandRefused(ValueError):
    """A command outside the closed list: it is never started."""


def containers() -> tuple:
    """Allow-list: container_name values of the two v2 compose files."""
    names = []
    for rel in COMPOSE_RELS:
        names += re.findall(r"(?m)^\s+container_name:\s*([A-Za-z0-9_.-]+)\s*$", (ROOT / rel).read_text(encoding="utf-8"))
    return tuple(names)


def redis_script(keys, run_id=None) -> str:
    """Shell script of one read, run inside the Redis container."""
    parts = [f'export REDISCLI_AUTH="${REDIS_VARIABLE}"']
    for key in keys:
        if key not in REDIS_COMMANDS:
            raise CommandRefused(f"commande Redis hors liste : {key}")
        parts += [f"echo @@{key}", f"redis-cli {REDIS_COMMANDS[key]}"]
    if run_id is not None:
        if not SAFE_RUN_ID.fullmatch(str(run_id)):
            raise CommandRefused("identifiant de run refusé")
        parts += ["echo @@scan", f"redis-cli --scan --pattern '{SCAN_PREFIX}{run_id}:*' | wc -l"]
    return "; ".join(parts)


def allowed_argv(argv) -> bool:
    """True only for the closed list of read commands (also used by check 17 of the checker)."""
    argv = [str(a) for a in argv]
    if len(argv) < 3 or argv[0] != "docker":
        return False
    names = set(containers())
    if argv[1] == "inspect":
        return len(argv) >= 5 and argv[2] == "-f" and argv[3] == INSPECT_TEMPLATE and set(argv[4:]) <= names
    if argv[1] == "stats":
        return len(argv) >= 6 and argv[2:5] == ["--no-stream", "--format", STATS_TEMPLATE] and set(argv[5:]) <= names
    if argv[1] == "exec":
        return len(argv) == 6 and argv[2:5] == [REDIS_CONTAINER, "sh", "-c"] and bool(_REDIS_SCRIPT.fullmatch(argv[5]))
    return False


def _subprocess_runner(argv):
    return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", shell=False,
                          timeout=TIMEOUT_S, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def run(argv, runner=None):
    """The closed list is checked before anything is started. Returns the finished process."""
    if not allowed_argv(argv):
        raise CommandRefused("commande Docker hors liste")
    try:
        return (runner or _subprocess_runner)(list(argv))
    except subprocess.TimeoutExpired:
        raise DockerUnavailable("docker sans réponse dans le délai") from None
    except OSError:
        raise DockerUnavailable("docker introuvable") from None


def _epoch(text: str):
    """'2026-10-30T23:33:55.067178677Z' -> seconds since the epoch; None for the zero date of Docker."""
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)", text or "")
    if not m or m.group(1) == "0001":
        return None
    return datetime.datetime(*map(int, m.groups()), tzinfo=datetime.timezone.utc).timestamp()


def read_containers(names, runner=None) -> dict:
    """{name: {state, health, started_at, finished_at, exit_code, oom}}; a container that does not exist is 'absent'."""
    p = run(["docker", "inspect", "-f", INSPECT_TEMPLATE, *names], runner)
    out = {n: {"state": "absent", "health": None, "started_at": None, "finished_at": None, "exit_code": None, "oom": None}
           for n in names}
    lines = [x for x in (p.stdout or "").splitlines() if x.count("|") == 6]
    if not lines and p.returncode != 0 and "no such" not in (p.stderr or "").lower():
        raise DockerUnavailable("docker ne répond pas")
    for line in lines:
        name, state, health, started, finished, code, oom = line.split("|")
        name = name.lstrip("/")
        if name in out:
            out[name] = {"state": state, "health": health or None, "started_at": _epoch(started),
                         "finished_at": _epoch(finished), "exit_code": int(code) if code.lstrip("-").isdigit() else None,
                         "oom": oom == "true"}
    return out


def _size(text: str, units: dict):
    m = re.match(r"\s*([\d.]+)\s*([A-Za-z]+)", text or "")
    return float(m.group(1)) * units[m.group(2)] if m and m.group(2) in units else None


def read_stats(names, runner=None) -> dict:
    """{name: {cpu_pct, mem_mib, mem_limit_mib, net_in_bytes, net_out_bytes}} (about 2 s: read in the background)."""
    if not names:
        return {}
    p = run(["docker", "stats", "--no-stream", "--format", STATS_TEMPLATE, *names], runner)
    if p.returncode != 0:
        raise DockerUnavailable("docker stats sans réponse")
    out = {}
    for line in (p.stdout or "").splitlines():
        if line.count("|") != 3:
            continue
        name, cpu, mem, net = line.split("|")
        used, _, limit = mem.partition("/")
        rx, _, tx = net.partition("/")
        m = re.match(r"\s*([\d.]+)%", cpu)
        out[name] = {"cpu_pct": float(m.group(1)) if m else None, "mem_mib": _size(used, _MIB),
                     "mem_limit_mib": _size(limit, _MIB), "net_in_bytes": _size(rx, _BYTES),
                     "net_out_bytes": _size(tx, _BYTES)}
    return out


def parse_redis(stdout: str) -> dict:
    """Only the listed numeric fields are kept: nothing else of the output leaves this function."""
    sections, key = {}, None
    for line in (stdout or "").splitlines():
        m = re.fullmatch(r"@@(ping|memory|stats|dbsize|scan)", line.strip())
        if m:
            key = m.group(1)
            sections[key] = []
        elif key:
            sections[key].append(line.strip())
    out = {"pong": [x for x in sections.get("ping", []) if x] == ["PONG"]}
    for section, fields in REDIS_FIELDS.items():
        for line in sections.get(section, []):
            name, _, value = line.partition(":")
            if name in fields and value.isdigit():
                out[name] = int(value)
    for key, name in (("dbsize", "dbsize"), ("scan", "run_keys")):
        values = [x for x in sections.get(key, []) if x]
        out[name] = int(values[0].split()[-1]) if len(values) == 1 and values[0].split()[-1].isdigit() else None
    return out


def read_redis(run_id=None, runner=None) -> dict:
    """PING, memory, network counters, DBSIZE and the number of keys of the run (metadata only)."""
    script = redis_script(tuple(REDIS_COMMANDS), run_id)
    p = run(["docker", "exec", REDIS_CONTAINER, "sh", "-c", script], runner)
    if p.returncode != 0:
        raise DockerUnavailable("Redis ne répond pas")
    values = parse_redis(p.stdout)
    if not values["pong"]:
        raise DockerUnavailable("Redis ne répond pas au PING")
    return values


def probe_tcp(port: int) -> bool:
    """TCP connection only (Prosody: TLS required, no authentication is attempted)."""
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=PROBE_S):
            return True
    except OSError:
        return False
