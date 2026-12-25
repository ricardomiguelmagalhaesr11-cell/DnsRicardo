#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
DNS Benchmark Tool v2 - Professional
- Usa dnspython (biblioteca real de DNS)
- Lista curada embutida (IPv4 + IPv6) + busca online opcional
- Cores na tabela + Score inteligente
- Botão "Aplicar Melhor Automaticamente" via netsh
"""

import ctypes
import logging
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import dns.exception
import dns.resolver
import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Lista curada embutida (32 servidores IPv4 + IPv6)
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
    {"name": "Freenom World",         "ipv4": "80.80.80.80",     "ipv6": ""},
]

TEST_DOMAINS: List[str] = [
    "google.com", "cloudflare.com", "example.com", "wikipedia.org",
    "github.com", "microsoft.com", "amazon.com", "facebook.com",
]

# ---------------------------------------------------------------------------
# Busca online opcional (public-dns.info)
# ---------------------------------------------------------------------------
def fetch_online_dns_list(timeout: int = 10, max_entries: int = 100) -> List[Dict[str, Any]]:
    try:
        url = "https://public-dns.info/nameservers.txt"
        req = urllib.request.Request(url, headers={"User-Agent": "DNSBenchmark/2.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            text = resp.read().decode("utf-8", errors="replace")

        servers: List[Dict[str, Any]] = []
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if ":" in line:
                if not all(c in "0123456789abcdefABCDEF:" for c in line):
                    continue
                servers.append({"name": f"PublicDNS v6 {line[:22]}", "ipv4": "", "ipv6": line})
            else:
                parts = line.split(".")
                if len(parts) != 4:
                    continue
                try:
                    if not all(0 <= int(p) <= 255 for p in parts):
                        continue
                except ValueError:
                    continue
                servers.append({"name": f"PublicDNS v4 {line}", "ipv4": line, "ipv6": ""})
            if len(servers) >= max_entries:
                break
        return servers
    except Exception as exc:
        logger.warning("Falha ao buscar lista online: %s", exc)
        return []


# ---------------------------------------------------------------------------
# Utilitários Windows
# ---------------------------------------------------------------------------
def is_admin() -> bool:
    try:
        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception:
        return False


def _decode_bytes(b: bytes) -> str:
    if not b:
        return ""
    for enc in ("oem", "cp850", "mbcs", "utf-8"):
        try:
            return b.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return b.decode("utf-8", errors="replace")


def run_netsh(args: List[str]) -> Tuple[bool, str]:
    try:
        result = subprocess.run(["netsh"] + args, capture_output=True, check=False, timeout=15)
        raw_out = result.stdout if isinstance(result.stdout, (bytes, bytearray)) else b""
        raw_err = result.stderr if isinstance(result.stderr, (bytes, bytearray)) else b""
        out = _decode_bytes(raw_out).strip()
        err = _decode_bytes(raw_err).strip()
        if result.returncode == 0:
            return True, out
        return False, err or out or f"netsh retornou código {result.returncode}"
    except subprocess.TimeoutExpired:
        return False, "Tempo esgotado ao executar netsh."
    except FileNotFoundError:
        return False, "netsh não encontrado. Recurso exclusivo do Windows."
    except Exception as exc:
        return False, f"Erro inesperado: {exc}"


_INTERFACE_CACHE: Optional[List[str]] = None


def get_windows_interfaces(force_refresh: bool = False) -> List[str]:
    global _INTERFACE_CACHE
    if _INTERFACE_CACHE is not None and not force_refresh:
        return list(_INTERFACE_CACHE)
    ok, out = run_netsh(["interface", "show", "interface"])
    if not ok:
        logger.warning("Não foi possível listar interfaces: %s", out)
        _INTERFACE_CACHE = ["Wi-Fi", "Ethernet"]
        return list(_INTERFACE_CACHE)
    interfaces: List[str] = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        if parts[0].lower() in ("admin", "---"):
            continue
        name = " ".join(parts[3:]).strip()
        if name and name.lower() != "name":
            interfaces.append(name)
    if not interfaces:
        interfaces = ["Wi-Fi", "Ethernet"]
    _INTERFACE_CACHE = interfaces
    logger.info("Interfaces detectadas: %s", interfaces)
    return list(interfaces)


def apply_dns_windows(interface: str, ipv4: Optional[str], ipv6: Optional[str]) -> Tuple[bool, str]:
    msgs: List[str] = []
    if ipv4:
        ok, msg = run_netsh(["interface", "ipv4", "set", "dnsservers",
                             f'name="{interface}"', "static", ipv4, "primary"])
        if not ok:
            return False, f"Falha IPv4: {msg}"
        msgs.append(f"IPv4={ipv4}")
    if ipv6:
        ok, msg = run_netsh(["interface", "ipv6", "set", "dnsservers",
                             f'name="{interface}"', "static", ipv6, "primary"])
        if not ok:
            return False, f"Falha IPv6: {msg}"
        msgs.append(f"IPv6={ipv6}")
    if not msgs:
        return False, "Nenhum endereço DNS fornecido."
    return True, " | ".join(msgs)


# ---------------------------------------------------------------------------
# Resultado + Score inteligente
# ---------------------------------------------------------------------------
@dataclass
class BenchmarkResult:
    name: str
    ipv4: str
    ipv6: str
    avg_latency: float = 0.0
    jitter: float = 0.0
    success_rate: float = 0.0
    score: float = 0.0
    status: str = "Pendente"
    error: str = ""

    def classify(self) -> str:
        """Classificação com cores: verde → verde claro → amarelo → vermelho."""
        if self.success_rate >= 90 and self.avg_latency and self.avg_latency <= 30:
            return "Excelente"     # verde escuro
        if self.success_rate >= 90 and self.avg_latency and self.avg_latency <= 80:
            return "Muito Bom"     # verde claro
        if self.success_rate >= 70 and self.avg_latency and self.avg_latency <= 150:
            return "Bom"           # amarelo
        if self.success_rate >= 50:
            return "Regular"       # laranja
        return "Ruim"              # vermelho

    def compute_score(self) -> float:
        """
        Score 0-100: 70% latência (menor é melhor) + 30% sucesso.
        Jitter penaliza (piora) o score.
        """
        if not self.avg_latency or self.success_rate == 0:
            return 0.0
        # Latência: 10ms → 100, 200ms → 0
        lat_score = max(0.0, min(100.0, (200.0 - self.avg_latency) / 190.0 * 100.0))
        succ_score = self.success_rate
        jitter_pen = min(20.0, self.jitter * 0.5)
        return round(lat_score * 0.7 + succ_score * 0.3 - jitter_pen, 1)


# ---------------------------------------------------------------------------
# Benchmark com dnspython (com cache LRU por servidor)
# ---------------------------------------------------------------------------
class DNSBenchmark:
    def __init__(self, servers: List[Dict[str, Any]], domains: List[str],
                 timeout: float = 2.0, attempts_per_domain: int = 3):
        self.servers = servers
        self.domains = domains
        self.timeout = timeout
        self.attempts = attempts_per_domain

    def _benchmark_server(self, server: Dict[str, Any]) -> BenchmarkResult:
        result = BenchmarkResult(
            name=server["name"],
            ipv4=server.get("ipv4", "") or "",
            ipv6=server.get("ipv6", "") or "",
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
        try:
            resolver.cache = dns.resolver.LRUCache(max_size=1000)
        except Exception:
            pass

        latencies: List[float] = []
        successes = 0
        total = 0

        for domain in self.domains:
            for _ in range(self.attempts):
                total += 1
                try:
                    start = time.perf_counter()
                    resolver.resolve(domain, qtype)
                    elapsed = (time.perf_counter() - start) * 1000.0
                    latencies.append(elapsed)
                    successes += 1
                except (dns.exception.Timeout,
                        dns.resolver.NXDOMAIN,
                        dns.resolver.NoAnswer,
                        dns.resolver.NoNameservers,
                        dns.exception.DNSException):
                    pass
                except Exception as exc:
                    logger.debug("Erro inesperado em %s (%s): %s", server["name"], ip, exc)

        if latencies:
            avg = sum(latencies) / len(latencies)
            variance = sum((x - avg) ** 2 for x in latencies) / len(latencies)
            result.avg_latency = round(avg, 2)
            result.jitter = round(variance ** 0.5, 2)

        result.success_rate = round((successes / total) * 100.0, 1) if total else 0.0
        result.score = result.compute_score()
        result.status = result.classify()
        return result

    def run(self, progress_callback=None) -> List[BenchmarkResult]:
        results: List[BenchmarkResult] = []
        workers = min(16, max(1, len(self.servers)))
        with ThreadPoolExecutor(max_workers=workers) as executor:
            future_map = {executor.submit(self._benchmark_server, s): s for s in self.servers}
            for future in as_completed(future_map):
                server = future_map[future]
                try:
                    res = future.result()
                except Exception as exc:
                    res = BenchmarkResult(
                        name=server["name"],
                        ipv4=server.get("ipv4", "") or "",
                        ipv6=server.get("ipv6", "") or "",
                        status="Erro", error=str(exc),
                    )
                results.append(res)
                if progress_callback:
                    progress_callback(res)

        results.sort(key=lambda r: (-r.score, r.avg_latency or 9999))
        return results


# ---------------------------------------------------------------------------
# Cores por status
# ---------------------------------------------------------------------------
STATUS_COLORS = {
    "Excelente":  ("#0b6623", "#ffffff"),  # verde escuro / branco
    "Muito Bom":  ("#3cb371", "#ffffff"),  # verde médio
    "Bom":        ("#e6c419", "#000000"),  # amarelo
    "Regular":    ("#e69519", "#000000"),  # laranja
    "Ruim":       ("#b22222", "#ffffff"),  # vermelho
    "Erro":       ("#7f0000", "#ffffff"),  # vermelho escuro
    "Sem IP":     ("#555555", "#ffffff"),  # cinza
    "Pendente":   ("#ffffff", "#000000"),
}


# ---------------------------------------------------------------------------
# GUI
# ---------------------------------------------------------------------------
class DNSApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("DNS Benchmark v2 - Professional (dnspython + Cores + Auto-Best)")
        self.geometry("1250x760")
        self.minsize(1000, 620)

        self.results: List[BenchmarkResult] = []
        self._benchmark_thread: Optional[threading.Thread] = None
        self._is_running = False

        self._build_ui()
        self._configure_tags()

    def _build_ui(self):
        top = ttk.Frame(self, padding=10)
        top.pack(fill=tk.X)

        ttk.Label(top, text="Interface:").pack(side=tk.LEFT, padx=(0, 5))
        ifaces = get_windows_interfaces()
        self.interface_var = tk.StringVar(value=ifaces[0] if ifaces else "Wi-Fi")
        self.interface_combo = ttk.Combobox(
            top, textvariable=self.interface_var, values=ifaces,
            width=22, state="readonly"
        )
        self.interface_combo.pack(side=tk.LEFT, padx=(0, 12))

        self.start_btn = ttk.Button(top, text="▶ Iniciar Benchmark", command=self._start_benchmark)
        self.start_btn.pack(side=tk.LEFT, padx=4)

        self.apply_btn = ttk.Button(top, text="✅ Aplicar Selecionado",
                                    command=self._apply_selected_dns, state=tk.DISABLED)
        self.apply_btn.pack(side=tk.LEFT, padx=4)

        self.best_btn = ttk.Button(top, text="🏆 Aplicar Melhor",
                                   command=self._apply_best_dns, state=tk.DISABLED)
        self.best_btn.pack(side=tk.LEFT, padx=4)

        ttk.Button(top, text="🔄 Interfaces", command=self._refresh_interfaces).pack(side=tk.LEFT, padx=4)

        self.online_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text="Lista online (+100)",
                        variable=self.online_var).pack(side=tk.LEFT, padx=12)

        self.progress = ttk.Progressbar(self, mode="indeterminate")
        self.progress.pack(fill=tk.X, padx=10, pady=(0, 5))

        tree_frame = ttk.Frame(self)
        tree_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)

        cols = ("name", "ipv4", "ipv6", "latency", "jitter", "success", "score", "status")
        self.tree = ttk.Treeview(tree_frame, columns=cols, show="headings", height=18)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        vsb.pack(side=tk.RIGHT, fill=tk.Y)
        self.tree.configure(yscrollcommand=vsb.set)

        headings = {
            "name": "Provedor", "ipv4": "IPv4", "ipv6": "IPv6",
            "latency": "Latência (ms)", "jitter": "Jitter (ms)",
            "success": "Sucesso (%)", "score": "Score", "status": "Status",
        }
        widths = {"name": 190, "ipv4": 130, "ipv6": 230, "latency": 100,
                  "jitter": 90, "success": 90, "score": 70, "status": 110}
        for c, h in headings.items():
            self.tree.heading(c, text=h)
            self.tree.column(c, width=widths[c], anchor=tk.CENTER)

        # Legenda de cores
        legend = ttk.Frame(self, padding=(10, 0))
        legend.pack(fill=tk.X)
        ttk.Label(legend, text="Legenda:").pack(side=tk.LEFT, padx=(0, 8))
        for label, color_pair in STATUS_COLORS.items():
            if label in ("Pendente", "Sem IP", "Erro"):
                continue
            fg, bg = color_pair
            lbl = tk.Label(legend, text=label, bg=bg, fg=fg,
                           padx=8, pady=2, font=("Segoe UI", 8, "bold"))
            lbl.pack(side=tk.LEFT, padx=3)

        self.log_area = scrolledtext.ScrolledText(self, height=7, state=tk.DISABLED,
                                                  font=("Consolas", 9))
        self.log_area.pack(fill=tk.X, padx=10, pady=(5, 10))

        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.tree.bind("<Double-1>", self._on_tree_double_click)

    def _configure_tags(self):
        for status, (fg, bg) in STATUS_COLORS.items():
            self.tree.tag_configure(status, background=bg, foreground=fg)

    def _log(self, msg: str):
        self.log_area.configure(state=tk.NORMAL)
        self.log_area.insert(tk.END, f"{time.strftime('%H:%M:%S')} - {msg}\n")
        self.log_area.see(tk.END)
        self.log_area.configure(state=tk.DISABLED)

    def _refresh_interfaces(self):
        ifaces = get_windows_interfaces(force_refresh=True)
        self.interface_combo["values"] = ifaces
        if ifaces:
            self.interface_var.set(ifaces[0])
        self._log(f"Interfaces atualizadas: {', '.join(ifaces)}")

    def _start_benchmark(self):
        if self._is_running:
            messagebox.showwarning("Aviso", "Benchmark já em execução.")
            return
        self._is_running = True
        self.start_btn.configure(state=tk.DISABLED)
        self.apply_btn.configure(state=tk.DISABLED)
        self.best_btn.configure(state=tk.DISABLED)
        self.progress.start()
        self.tree.delete(*self.tree.get_children())
        self.results.clear()
        self._log("Iniciando benchmark...")

        include_online = self.online_var.get()
        self._benchmark_thread = threading.Thread(
            target=self._run_benchmark, args=(include_online,), daemon=True
        )
        self._benchmark_thread.start()

    def _run_benchmark(self, include_online: bool):
        try:
            servers = list(EMBEDDED_DNS)
            if include_online:
                self.after(0, self._log, "Buscando lista pública online...")
                extra = fetch_online_dns_list(timeout=10, max_entries=100)
                self.after(0, self._log, f"Lista online: {len(extra)} servidores adicionados.")
                seen = {s.get("ipv4") for s in servers if s.get("ipv4")}
                seen |= {s.get("ipv6") for s in servers if s.get("ipv6")}
                for s in extra:
                    ip4, ip6 = s.get("ipv4"), s.get("ipv6")
                    if (ip4 and ip4 in seen) or (ip6 and ip6 in seen):
                        continue
                    servers.append(s)
                    if ip4:
                        seen.add(ip4)
                    if ip6:
                        seen.add(ip6)

            self.after(0, self._log, f"Testando {len(servers)} servidores (dnspython)...")
            bench = DNSBenchmark(servers, TEST_DOMAINS, timeout=2.0, attempts_per_domain=3)
            results = bench.run(progress_callback=self._on_result)
            self.after(0, self._finish_benchmark, results)
        except Exception as exc:
            logger.exception("Erro no benchmark")
            self.after(0, self._log, f"Erro: {exc}")
            self.after(0, self._finish_benchmark, [])

    def _on_result(self, result: BenchmarkResult):
        self.after(0, self._add_result, result)

    def _add_result(self, result: BenchmarkResult):
        self.results.append(result)
        values = (
            result.name,
            result.ipv4 or "-",
            result.ipv6 or "-",
            f"{result.avg_latency:.2f}" if result.avg_latency else "-",
            f"{result.jitter:.2f}" if result.jitter else "-",
            f"{result.success_rate:.1f}%" if result.success_rate else "0%",
            f"{result.score:.0f}" if result.score else "-",
            result.status,
        )
        tag = result.status if result.status in STATUS_COLORS else "Pendente"
        self.tree.insert("", tk.END, values=values, tags=(tag,))

    def _finish_benchmark(self, results: List[BenchmarkResult]):
        self._is_running = False
        self.progress.stop()
        self.start_btn.configure(state=tk.NORMAL)
        if results:
            self.apply_btn.configure(state=tk.NORMAL)
            self.best_btn.configure(state=tk.NORMAL)
            # Reordena a tabela visualmente por score (o benchmark já ordenou a lista,
            # mas a Treeview é populada em ordem de chegada)
            self._reorder_tree()
            best = results[0]
            self._log(
                f"Concluído. Melhor: {best.name} "
                f"(score {best.score}, {best.avg_latency} ms, {best.success_rate}%)"
            )
        else:
            self._log("Benchmark finalizado sem resultados.")

    def _reorder_tree(self):
        """Repopula a treeview ordenada por score desc."""
        self.tree.delete(*self.tree.get_children())
        for r in sorted(self.results, key=lambda x: (-x.score, x.avg_latency or 9999)):
            values = (
                r.name,
                r.ipv4 or "-",
                r.ipv6 or "-",
                f"{r.avg_latency:.2f}" if r.avg_latency else "-",
                f"{r.jitter:.2f}" if r.jitter else "-",
                f"{r.success_rate:.1f}%" if r.success_rate else "0%",
                f"{r.score:.0f}" if r.score else "-",
                r.status,
            )
            tag = r.status if r.status in STATUS_COLORS else "Pendente"
            self.tree.insert("", tk.END, values=values, tags=(tag,))

    def _on_tree_select(self, _event):
        self.apply_btn.configure(state=tk.NORMAL if self.tree.selection() else tk.DISABLED)

    def _on_tree_double_click(self, _event):
        if self.tree.selection():
            self._apply_selected_dns()

    def _apply_selected_dns(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("Seleção", "Selecione um servidor na tabela.")
            return
        if not is_admin():
            messagebox.showerror("Permissão negada",
                                 "Execute como Administrador para alterar o DNS do Windows.")
            return

        vals = self.tree.item(sel[0])["values"]
        name, ipv4, ipv6 = vals[0], vals[1], vals[2]
        interface = self.interface_var.get()
        if not interface:
            messagebox.showerror("Interface", "Selecione uma interface.")
            return

        ipv4_arg = None if ipv4 in ("-", "", None) else str(ipv4)
        ipv6_arg = None if ipv6 in ("-", "", None) else str(ipv6)
        if not ipv4_arg and not ipv6_arg:
            messagebox.showerror("DNS", "Servidor sem IPv4/IPv6 utilizável.")
            return

        if not messagebox.askyesno(
            "Confirmar",
            f"Aplicar DNS de '{name}' em '{interface}'?\n\n"
            f"IPv4: {ipv4_arg or '(nenhum)'}\nIPv6: {ipv6_arg or '(nenhum)'}"
        ):
            return

        ok, msg = apply_dns_windows(interface, ipv4_arg, ipv6_arg)
        if ok:
            self._log(f"DNS aplicado em '{interface}': {msg}")
            messagebox.showinfo("Sucesso", f"DNS aplicado com sucesso.\n{msg}")
        else:
            self._log(f"Falha ao aplicar DNS: {msg}")
            messagebox.showerror("Erro", f"Falha ao aplicar DNS:\n{msg}")

    def _apply_best_dns(self):
        if not self.results:
            messagebox.showinfo("Sem dados", "Execute o benchmark primeiro.")
            return
        if not is_admin():
            messagebox.showerror("Permissão negada",
                                 "Execute como Administrador para alterar o DNS do Windows.")
            return

        # Vencedor: maior score com sucesso ≥ 90%
        qualified = [r for r in self.results if r.success_rate >= 90 and r.avg_latency > 0]
        if not qualified:
            messagebox.showwarning("Sem servidor qualificado",
                                   "Nenhum servidor atingiu ≥90% de sucesso.")
            return

        best = max(qualified, key=lambda r: r.score)
        interface = self.interface_var.get()
        if not interface:
            messagebox.showerror("Interface", "Selecione uma interface.")
            return

        if not messagebox.askyesno(
            "Aplicar Melhor DNS",
            f"🏆 Melhor servidor encontrado:\n\n"
            f"Provedor: {best.name}\n"
            f"Score: {best.score}\n"
            f"Latência: {best.avg_latency} ms\n"
            f"Jitter: {best.jitter} ms\n"
            f"Sucesso: {best.success_rate}%\n\n"
            f"IPv4: {best.ipv4 or '(nenhum)'}\n"
            f"IPv6: {best.ipv6 or '(nenhum)'}\n\n"
            f"Aplicar em '{interface}'?"
        ):
            return

        ok, msg = apply_dns_windows(
            interface,
            best.ipv4 or None,
            best.ipv6 or None,
        )
        if ok:
            self._log(f"🏆 Melhor DNS aplicado ({best.name}): {msg}")
            messagebox.showinfo("Sucesso",
                                f"DNS de '{best.name}' aplicado em '{interface}'.\n{msg}")
        else:
            self._log(f"Falha ao aplicar melhor DNS: {msg}")
            messagebox.showerror("Erro", f"Falha ao aplicar:\n{msg}")


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def main():
    if sys.platform != "win32":
        logger.warning(
            "Este programa foi projetado para Windows. "
            "A aplicação de DNS via netsh não funcionará em outros SOs."
        )
    app = DNSApp()
    app.mainloop()


if __name__ == "__main__":
    main()