"""
Núcleo do DNS Benchmark (sem interface gráfica — testável em qualquer SO).

- Mede latência, jitter e taxa de sucesso com dnspython.
- Pontuação configurável por perfil (Equilibrado, Gaming, Estabilidade).
- Utilitários Windows (netsh) para listar interfaces, aplicar, repor DNS
  automático e exportar resultados para CSV.
"""

from __future__ import annotations

import csv
import ipaddress
import logging
import logging.handlers
import os
import platform
import statistics
import sys
import tempfile
from collections import Counter
import subprocess
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import dns.exception
import dns.resolver
import dns.version

logger = logging.getLogger(__name__)

LOG_FILE_NAME = "dns_benchmark.log"


def default_log_dir() -> str:
    """Pasta 'logs' ao lado do programa; se não for gravável, usa a pasta temporária."""
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
    try:
        os.makedirs(here, exist_ok=True)
        probe_path = os.path.join(here, ".write_test")
        with open(probe_path, "w", encoding="utf-8") as fh:
            fh.write("ok")
        os.remove(probe_path)
        return here
    except OSError:
        fallback = os.path.join(tempfile.gettempdir(), "dns_benchmark_logs")
        os.makedirs(fallback, exist_ok=True)
        return fallback


def setup_file_logging(log_dir: Optional[str] = None) -> str:
    """
    Regista tudo (DEBUG) num ficheiro com rotação (2 MB × 3 ficheiros).
    Devolve o caminho do ficheiro para o mostrar na interface.
    """
    log_dir = log_dir or default_log_dir()
    path = os.path.join(log_dir, LOG_FILE_NAME)
    handler = logging.handlers.RotatingFileHandler(
        path, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter(
        "%(asctime)s.%(msecs)03d [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"))
    handler.setLevel(logging.DEBUG)
    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    # Evita handlers duplicados se for chamado de novo (ex.: testes).
    for h in list(root.handlers):
        if isinstance(h, logging.handlers.RotatingFileHandler) and getattr(h, "baseFilename", "") == path:
            root.removeHandler(h)
            h.close()
    root.addHandler(handler)
    return path


def environment_summary() -> str:
    try:
        dnspy = dns.version.version  # type: ignore[attr-defined]
    except Exception:
        dnspy = "desconhecido"
    return (f"python={sys.version.split()[0]} plataforma={platform.platform()} "
            f"dnspython={dnspy} profiles={','.join(PROFILES)} "
            f"abort_after={ABORT_AFTER_CONSECUTIVE_FAILURES}")

USER_AGENT = "DNSBenchmark/3.0"
PUBLIC_DNS_URL = "https://public-dns.info/nameservers.txt"

# ---------------------------------------------------------------------------
# Dados
# ---------------------------------------------------------------------------
EMBEDDED_DNS: List[Dict[str, Any]] = [
    {"name": "Cloudflare",            "ipv4": "1.1.1.1",         "ipv6": "2606:4700:4700::1111"},
    {"name": "Cloudflare Sec",        "ipv4": "1.0.0.1",         "ipv6": "2606:4700:4700::1001"},
    {"name": "Google Public DNS",     "ipv4": "8.8.8.8",         "ipv6": "2001:4860:4860::8888"},
    {"name": "Google Public DNS Sec", "ipv4": "8.8.4.4",         "ipv6": "2001:4860:4860::8844"},
    {"name": "Quad9",                 "ipv4": "9.9.9.9",         "ipv6": "2620:fe::fe"},
    {"name": "Quad9 Sec",             "ipv4": "149.112.112.112", "ipv6": "2620:fe::9"},
    {"name": "OpenDNS",               "ipv4": "208.67.222.222",  "ipv6": "2620:119:35::35"},
    {"name": "OpenDNS Sec",           "ipv4": "208.67.220.220",  "ipv6": "2620:119:53::53"},
    {"name": "AdGuard DNS",           "ipv4": "94.140.14.14",    "ipv6": "2a10:50c0::ad1:ff"},
    {"name": "AdGuard DNS Sec",       "ipv4": "94.140.15.15",    "ipv6": "2a10:50c0::ad2:ff"},
    {"name": "CleanBrowsing",         "ipv4": "185.228.168.9",   "ipv6": "2a0d:2a00:1::2"},
    {"name": "CleanBrowsing Sec",     "ipv4": "185.228.169.9",   "ipv6": "2a0d:2a00:2::2"},
    {"name": "DNS4EU",                "ipv4": "86.54.11.100",    "ipv6": "2a13:1001::86:54:11:100"},
    {"name": "DNS4EU Sec",            "ipv4": "86.54.11.200",    "ipv6": "2a13:1001::86:54:11:200"},
    {"name": "Mullvad DNS",           "ipv4": "194.242.2.2",     "ipv6": "2a07:e340::2"},
    {"name": "Mullvad DNS Sec",       "ipv4": "194.242.2.4",     "ipv6": "2a07:e340::4"},
    {"name": "Control D",             "ipv4": "76.76.2.0",       "ipv6": "2606:1a40::2"},
    {"name": "Control D Sec",         "ipv4": "76.76.2.1",       "ipv6": "2606:1a40::3"},
    {"name": "NextDNS",               "ipv4": "45.90.28.0",      "ipv6": "2a07:a8c0::"},
    {"name": "NextDNS Sec",           "ipv4": "45.90.30.0",      "ipv6": "2a07:a8c1::"},
    {"name": "Yandex DNS",            "ipv4": "77.88.8.8",       "ipv6": "2a02:6b8::feed:0ff"},
    {"name": "Yandex DNS Sec",        "ipv4": "77.88.8.1",       "ipv6": "2a02:6b8:0:1::feed:bad"},
    {"name": "DNS.WATCH",             "ipv4": "84.200.69.80",    "ipv6": "2001:1608:10:25::1c04:b12f"},
    {"name": "DNS.WATCH Sec",         "ipv4": "84.200.70.40",    "ipv6": "2001:1608:10:25::924c:b29e"},
    {"name": "DNS.SB",                "ipv4": "185.222.222.222", "ipv6": "2a09::"},
    {"name": "DNS.SB Sec",            "ipv4": "45.11.45.11",     "ipv6": "2a11::"},
    {"name": "Hurricane Electric",    "ipv4": "74.82.42.42",     "ipv6": "2001:470:20::2"},
    {"name": "dns0.eu",               "ipv4": "193.110.81.0",    "ipv6": "2a0f:fc80::"},
    {"name": "dns0.eu Sec",           "ipv4": "185.253.5.0",     "ipv6": "2a0f:fc81::"},
    {"name": "Verisign",              "ipv4": "64.6.64.6",       "ipv6": "2620:74:1b::1:1"},
    {"name": "Comodo Secure",         "ipv4": "8.26.56.26",      "ipv6": ""},
]

TEST_DOMAINS: List[str] = [
    "google.com", "cloudflare.com", "example.com", "wikipedia.org",
    "github.com", "microsoft.com", "amazon.com", "facebook.com",
]


# ---------------------------------------------------------------------------
# Perfis de pontuação (a inovação: o "melhor" depende do que precisas)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Profile:
    key: str
    label: str
    description: str
    w_latency: float      # peso da latência (0-1)
    w_success: float      # peso da taxa de sucesso (0-1); w_latency + w_success = 1
    jitter_factor: float  # penalização por ms de jitter
    jitter_cap: float     # penalização máxima por jitter


PROFILES: Dict[str, Profile] = {p.key: p for p in (
    Profile("equilibrado", "Equilibrado",
            "Equilíbrio entre velocidade e fiabilidade (uso geral).",
            0.7, 0.3, 0.5, 20.0),
    Profile("gaming", "Gaming / Chamadas",
            "Prioriza resposta rápida e jitter baixo.",
            0.6, 0.4, 1.5, 30.0),
    Profile("estabilidade", "Estabilidade",
            "Prioriza nunca falhar, mesmo que seja um pouco mais lento.",
            0.2, 0.8, 0.5, 20.0),
)}
DEFAULT_PROFILE = PROFILES["equilibrado"]


# ---------------------------------------------------------------------------
# Resultado + classificação
# ---------------------------------------------------------------------------
STATUS_COLORS: Dict[str, Tuple[str, str]] = {
    "Excelente": ("#ffffff", "#0b6623"),
    "Muito Bom": ("#ffffff", "#3cb371"),
    "Bom":       ("#000000", "#e6c419"),
    "Regular":   ("#000000", "#e69519"),
    "Ruim":      ("#ffffff", "#b22222"),
    "Erro":      ("#ffffff", "#7f0000"),
    "Sem IP":    ("#ffffff", "#555555"),
    "Pendente":  ("#000000", "#ffffff"),
}


@dataclass
class BenchmarkResult:
    name: str
    ipv4: str
    ipv6: str
    avg_latency: float = 0.0   # mediana (p50) das respostas bem-sucedidas, em ms
    jitter: float = 0.0        # desvio-padrão das respostas, em ms
    p95: float = 0.0           # percentil 95, em ms
    success_rate: float = 0.0
    score: float = 0.0
    status: str = "Pendente"
    error: str = ""

    def classify(self) -> str:
        """Classificação para cores: verde → amarelo → vermelho."""
        if self.success_rate >= 90 and self.avg_latency and self.avg_latency <= 30:
            return "Excelente"
        if self.success_rate >= 90 and self.avg_latency and self.avg_latency <= 80:
            return "Muito Bom"
        if self.success_rate >= 70 and self.avg_latency and self.avg_latency <= 150:
            return "Bom"
        if self.success_rate >= 50:
            return "Regular"
        return "Ruim"

    def compute_score(self, profile: Profile = DEFAULT_PROFILE) -> float:
        """Pontuação 0-100 segundo o perfil escolhido."""
        if not self.avg_latency or self.success_rate <= 0:
            return 0.0
        # Latência: 0 ms → 100, 200 ms ou mais → 0
        lat_score = max(0.0, min(100.0, (200.0 - self.avg_latency) / 200.0 * 100.0))
        penalty = min(profile.jitter_cap, self.jitter * profile.jitter_factor)
        raw = (lat_score * profile.w_latency
               + self.success_rate * profile.w_success
               - penalty)
        return round(max(0.0, min(100.0, raw)), 1)

    @property
    def qualified(self) -> bool:
        """Elegível para 'Aplicar melhor': ≥ 90 % de sucesso e com latência medida."""
        return self.success_rate >= 90 and self.avg_latency > 0


def describe_result(result: BenchmarkResult, profile: Profile = DEFAULT_PROFILE) -> str:
    """Texto curto, em português, a explicar porque um servidor foi escolhido."""
    return (
        f"{result.name}: {result.avg_latency:.1f} ms de latência (mediana), "
        f"jitter de {result.jitter:.1f} ms e {result.success_rate:.0f}% de sucesso. "
        f"Pontuação {result.score:.0f} no perfil «{profile.label}»."
    )


# ---------------------------------------------------------------------------
# Benchmark
# ---------------------------------------------------------------------------
ProgressCallback = Callable[[BenchmarkResult], None]


# Paragem antecipada: após N falhas seguidas o servidor é dado como inacessível.
ABORT_AFTER_CONSECUTIVE_FAILURES = 4


class DNSBenchmark:
    def __init__(self, servers: Sequence[Dict[str, Any]], domains: Sequence[str],
                 timeout: float = 2.0, attempts_per_domain: int = 3,
                 profile: Profile = DEFAULT_PROFILE, max_workers: int = 4):
        self.servers = list(servers)
        self.domains = list(domains)
        self.timeout = timeout
        self.attempts = max(1, attempts_per_domain)
        self.profile = profile
        # Poucos workers em paralelo: rajadas grandes de UDP causam perda de
        # pacotes no router/ISP, o que se confunde com servidores lentos.
        self.max_workers = max(1, max_workers)

    def benchmark_server(self, server: Dict[str, Any]) -> BenchmarkResult:
        result = BenchmarkResult(
            name=server["name"],
            ipv4=server.get("ipv4") or "",
            ipv6=server.get("ipv6") or "",
        )

        ip = server.get("ipv4") or server.get("ipv6")
        if not ip:
            result.status = "Sem IP"
            return result

        qtype = "A" if server.get("ipv4") else "AAAA"

        resolver = dns.resolver.Resolver(configure=False)
        resolver.nameservers = [ip]
        resolver.timeout = self.timeout
        resolver.lifetime = self.timeout + 1.0
        # Cache desligada: caso contrário as tentativas seguintes medem a
        # cache local e não o servidor, o que falseava latência e jitter.
        resolver.cache = None

        failures: Counter = Counter()

        def probe(domain: str) -> Optional[float]:
            """Uma consulta. Devolve a latência em ms, ou None se falhar."""
            start = time.perf_counter()
            try:
                resolver.resolve(domain, qtype)
            except dns.exception.DNSException as exc:  # timeout, NXDOMAIN, NoAnswer...
                ms = (time.perf_counter() - start) * 1000.0
                failures[type(exc).__name__] += 1
                logger.debug("FALHA server=%s ip=%s dominio=%s tipo=%s erro=%s tempo=%.1fms",
                             server["name"], ip, domain, qtype, type(exc).__name__, ms)
                return None
            except Exception as exc:  # pragma: no cover - defensivo
                failures[type(exc).__name__] += 1
                logger.debug("ERRO-INESPERADO server=%s ip=%s dominio=%s erro=%r",
                             server["name"], ip, domain, exc)
                return None
            ms = (time.perf_counter() - start) * 1000.0
            logger.debug("OK server=%s ip=%s dominio=%s tipo=%s tempo=%.1fms",
                         server["name"], ip, domain, qtype, ms)
            return ms

        # Aquecimento: uma consulta descartada (não conta para as estatísticas).
        probe(self.domains[0])

        latencies: List[float] = []
        successes = 0
        total = 0
        consecutive_failures = 0
        aborted = False

        for domain in self.domains:
            for _ in range(self.attempts):
                total += 1
                elapsed = probe(domain)
                if elapsed is None:
                    consecutive_failures += 1
                    if consecutive_failures >= ABORT_AFTER_CONSECUTIVE_FAILURES:
                        aborted = True
                        break
                    continue
                consecutive_failures = 0
                successes += 1
                latencies.append(elapsed)
            if aborted:
                break

        if latencies:
            result.avg_latency = round(statistics.median(latencies), 2)
            result.jitter = round(statistics.pstdev(latencies), 2) if len(latencies) > 1 else 0.0
            ordered = sorted(latencies)
            idx = min(len(ordered) - 1, max(0, round(0.95 * len(ordered)) - 1))
            result.p95 = round(ordered[idx], 2)

        # Diagnóstico: o que correu mal (ex.: Timeout, NXDOMAIN, NoNameservers).
        parts = [f"{k}×{v}" for k, v in failures.most_common()]
        if aborted:
            parts.insert(0, f"interrompido após {ABORT_AFTER_CONSECUTIVE_FAILURES} falhas seguidas")
        result.error = "; ".join(parts)

        result.success_rate = round(successes / total * 100.0, 1) if total else 0.0
        result.score = result.compute_score(self.profile)
        result.status = result.classify()
        logger.info("RESULTADO server=%s ip=%s mediana=%.2fms p95=%.2fms jitter=%.2fms "
                    "sucesso=%.1f%% (%d/%d) estado=%s erros=[%s]",
                    result.name, ip, result.avg_latency, result.p95, result.jitter,
                    result.success_rate, successes, total, result.status, result.error)
        return result

    def run(self, progress_callback: Optional[ProgressCallback] = None) -> List[BenchmarkResult]:
        results: List[BenchmarkResult] = []
        if not self.servers:
            return results
        workers = min(self.max_workers, len(self.servers))
        with ThreadPoolExecutor(max_workers=workers) as executor:
            future_map = {executor.submit(self.benchmark_server, s): s for s in self.servers}
            for future in as_completed(future_map):
                server = future_map[future]
                try:
                    res = future.result()
                except Exception as exc:  # pragma: no cover - defensivo
                    res = BenchmarkResult(
                        name=server["name"],
                        ipv4=server.get("ipv4") or "",
                        ipv6=server.get("ipv6") or "",
                        status="Erro", error=str(exc),
                    )
                results.append(res)
                if progress_callback:
                    progress_callback(res)

        sort_results(results)
        return results


def sort_results(results: List[BenchmarkResult]) -> None:
    """Ordena in-place: maior pontuação primeiro, depois menor latência."""
    results.sort(key=lambda r: (-r.score, r.avg_latency or 9999.0))


def best_result(results: Iterable[BenchmarkResult]) -> Optional[BenchmarkResult]:
    qualified = [r for r in results if r.qualified]
    return max(qualified, key=lambda r: r.score) if qualified else None


# ---------------------------------------------------------------------------
# Lista online (opcional)
# ---------------------------------------------------------------------------
def parse_nameserver_lines(text: str, max_entries: int = 100) -> List[Dict[str, Any]]:
    """Converte o texto do public-dns.info em entradas de servidor válidas."""
    servers: List[Dict[str, Any]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        try:
            addr = ipaddress.ip_address(line)
        except ValueError:
            continue
        if addr.version == 4:
            servers.append({"name": f"PublicDNS {line}", "ipv4": line, "ipv6": ""})
        else:
            servers.append({"name": f"PublicDNS {line[:22]}", "ipv4": "", "ipv6": line})
        if len(servers) >= max_entries:
            break
    return servers


def fetch_online_dns_list(timeout: int = 10, max_entries: int = 100) -> List[Dict[str, Any]]:
    try:
        req = urllib.request.Request(PUBLIC_DNS_URL, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            text = resp.read().decode("utf-8", errors="replace")
        return parse_nameserver_lines(text, max_entries)
    except Exception as exc:
        logger.warning("Falha ao buscar lista online: %s", exc)
        return []


def merge_server_lists(base: Sequence[Dict[str, Any]],
                       extra: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Junta listas sem duplicar IPs."""
    merged = list(base)
    seen = {s.get("ipv4") for s in merged if s.get("ipv4")}
    seen |= {s.get("ipv6") for s in merged if s.get("ipv6")}
    for s in extra:
        ip4, ip6 = s.get("ipv4"), s.get("ipv6")
        if (ip4 and ip4 in seen) or (ip6 and ip6 in seen):
            continue
        merged.append(s)
        if ip4:
            seen.add(ip4)
        if ip6:
            seen.add(ip6)
    return merged


# ---------------------------------------------------------------------------
# Exportação
# ---------------------------------------------------------------------------
CSV_FIELDS = ["Provedor", "IPv4", "IPv6", "Latência (ms)", "Jitter (ms)",
              "Sucesso (%)", "Score", "Status"]


def export_csv(results: Sequence[BenchmarkResult], path: str) -> None:
    # utf-8-sig: o Excel em Windows abre acentos corretamente
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh, delimiter=";")
        writer.writerow(CSV_FIELDS)
        for r in results:
            writer.writerow([r.name, r.ipv4, r.ipv6, f"{r.avg_latency:.2f}",
                             f"{r.jitter:.2f}", f"{r.success_rate:.1f}",
                             f"{r.score:.1f}", r.status])


# ---------------------------------------------------------------------------
# Windows: netsh
# ---------------------------------------------------------------------------
NETSH_TIMEOUT = 15

# Valores de "Estado Admin" possíveis em Windows em inglês e português.
ADMIN_STATES = {
    "enabled", "disabled",
    "habilitado", "habilitada", "desabilitado", "desabilitada",
    "ativado", "ativada", "desativado", "desativada",
}


def decode_console_bytes(data: bytes) -> str:
    if not data:
        return ""
    for enc in ("oem", "cp850", "cp1252", "utf-8"):
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", errors="replace")


def run_command(argv: List[str], timeout: int = NETSH_TIMEOUT) -> Tuple[bool, str]:
    try:
        proc = subprocess.run(argv, capture_output=True, check=False, timeout=timeout)
    except FileNotFoundError:
        return False, f"Comando '{argv[0]}' não encontrado (recurso exclusivo do Windows)."
    except subprocess.TimeoutExpired:
        return False, "Tempo esgotado ao executar o comando."
    except OSError as exc:
        return False, f"Erro inesperado: {exc}"

    out = decode_console_bytes(proc.stdout).strip()
    err = decode_console_bytes(proc.stderr).strip()
    if proc.returncode == 0:
        return True, out
    return False, err or out or f"código de saída {proc.returncode}"


def parse_netsh_interfaces(text: str) -> List[str]:
    """
    Extrai os nomes das interfaces da saída de `netsh interface show interface`.
    Formato: Estado-admin  Estado  Tipo  Nome da interface
    """
    names: List[str] = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 4 or parts[0].lower() not in ADMIN_STATES:
            continue
        name = " ".join(parts[3:])
        if name and name not in names:
            names.append(name)
    return names


def list_interfaces() -> Tuple[List[str], str]:
    ok, out = run_command(["netsh", "interface", "show", "interface"])
    if not ok:
        return [], out
    names = parse_netsh_interfaces(out)
    return names, ("" if names else "Nenhuma interface encontrada.")


def _name_arg(interface: str) -> str:
    # Um único argumento "name=<nome>": o subprocess trata dos espaços.
    return f"name={interface}"


def build_set_dns_commands(interface: str, ipv4: Optional[str],
                           ipv6: Optional[str]) -> List[List[str]]:
    cmds: List[List[str]] = []
    if ipv4:
        cmds.append(["netsh", "interface", "ipv4", "set", "dnsservers",
                     _name_arg(interface), "static", ipv4, "primary"])
    if ipv6:
        cmds.append(["netsh", "interface", "ipv6", "set", "dnsservers",
                     _name_arg(interface), "static", ipv6, "primary"])
    return cmds


def build_revert_commands(interface: str) -> List[List[str]]:
    """Repõe os DNS automáticos (DHCP) em IPv4 e IPv6."""
    return [
        ["netsh", "interface", "ipv4", "set", "dnsservers", _name_arg(interface), "source=dhcp"],
        ["netsh", "interface", "ipv6", "set", "dnsservers", _name_arg(interface), "source=dhcp"],
    ]


def _family_label(argv: Sequence[str]) -> str:
    return "IPv6" if "ipv6" in argv else "IPv4"


def apply_commands(cmds: Sequence[Sequence[str]]) -> Tuple[bool, str]:
    if not cmds:
        return False, "Nada a aplicar."
    done: List[str] = []
    for argv in cmds:
        ok, msg = run_command(list(argv))
        if not ok:
            return False, f"Falha em {_family_label(argv)}: {msg}"
        done.append(_family_label(argv))
    return True, "Alterações aplicadas (" + ", ".join(done) + ")."


def apply_dns(interface: str, ipv4: Optional[str], ipv6: Optional[str]) -> Tuple[bool, str]:
    if not ipv4 and not ipv6:
        return False, "Servidor sem IPv4/IPv6 utilizável."
    return apply_commands(build_set_dns_commands(interface, ipv4, ipv6))


def revert_dns(interface: str) -> Tuple[bool, str]:
    return apply_commands(build_revert_commands(interface))
