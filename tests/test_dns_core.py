import csv
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import dns_core as core  # noqa: E402
from dns_core import BenchmarkResult, DNSBenchmark  # noqa: E402


# --------------------------------------------------------------- pontuação
def make(lat=20.0, jit=1.0, succ=100.0, name="x"):
    return BenchmarkResult(name=name, ipv4="1.1.1.1", ipv6="",
                           avg_latency=lat, jitter=jit, success_rate=succ)


def test_default_profile_keeps_original_formula_for_typical_values():
    r = make(lat=50, jit=4, succ=100)
    # lat_score = (200-50)/200*100 = 75 ; 75*0.7 + 100*0.3 - min(20, 4*0.5)=2
    assert r.compute_score() == pytest.approx(75 * 0.7 + 30 - 2)


def test_no_latency_or_no_success_scores_zero():
    assert make(lat=0).compute_score() == 0.0
    assert make(succ=0).compute_score() == 0.0


def test_score_is_clamped_between_0_and_100():
    assert 0 <= make(lat=1000, succ=0, jit=500).compute_score() <= 100
    assert make(lat=0.001, succ=100, jit=0).compute_score() <= 100


def test_gaming_profile_punishes_jitter_more_than_stability():
    jittery = make(lat=20, jit=10, succ=100)
    g = jittery.compute_score(core.PROFILES["gaming"])
    s = jittery.compute_score(core.PROFILES["estabilidade"])
    assert g < s


def test_profile_weights_sum_to_one():
    for p in core.PROFILES.values():
        assert p.w_latency + p.w_success == pytest.approx(1.0)


def test_classify_thresholds():
    assert make(lat=10, succ=100).classify() == "Excelente"
    assert make(lat=50, succ=95).classify() == "Muito Bom"
    assert make(lat=120, succ=75).classify() == "Bom"
    assert make(lat=200, succ=60).classify() == "Regular"
    assert make(lat=200, succ=10).classify() == "Ruim"


def test_qualified_requires_90_percent_and_latency():
    assert make(lat=10, succ=90).qualified
    assert not make(lat=10, succ=89.9).qualified
    assert not make(lat=0, succ=100).qualified


def test_best_result_only_considers_qualified():
    a = make(lat=5, succ=50, name="rapido-mas-falha")
    b = make(lat=40, succ=100, name="ok")
    c = make(lat=60, succ=100, name="ok2")
    for r in (a, b, c):
        r.score = r.compute_score()
    assert core.best_result([a, b, c]).name in ("ok", "ok2")
    assert core.best_result([a]) is None


def test_describe_result_mentions_profile_and_name():
    r = make(lat=12, jit=1, succ=100, name="Cloudflare")
    r.score = r.compute_score()
    text = core.describe_result(r, core.PROFILES["gaming"])
    assert "Cloudflare" in text and "Gaming" in text


# ------------------------------------------------------------- benchmark
class FakeResolver:
    """Simula um resolver: falha para servidores 'bad' e responde com latência fixa."""
    calls = []

    def __init__(self, configure=False):
        self.nameservers = []
        self.timeout = 1
        self.lifetime = 1
        self.cache = object()

    def resolve(self, domain, qtype):
        FakeResolver.calls.append((self.nameservers[0], domain, qtype, self.cache))
        if self.nameservers[0].startswith("10."):
            import dns.exception
            raise dns.exception.Timeout()
        return None


def test_benchmark_disables_cache_and_counts_failures(monkeypatch):
    FakeResolver.calls = []
    monkeypatch.setattr(core.dns.resolver, "Resolver", FakeResolver)
    servers = [
        {"name": "ok", "ipv4": "1.1.1.1", "ipv6": ""},
        {"name": "bad", "ipv4": "10.0.0.1", "ipv6": ""},
        {"name": "nothing", "ipv4": "", "ipv6": ""},
    ]
    res = {r.name: r for r in DNSBenchmark(servers, ["a.com", "b.com"], attempts_per_domain=2).run()}
    assert res["ok"].success_rate == 100.0
    assert res["ok"].status != "Pendente"
    assert res["bad"].success_rate == 0.0
    assert res["nothing"].status == "Sem IP"
    # cache desligada em todas as chamadas
    assert all(c[3] is None for c in FakeResolver.calls)


def test_run_reports_progress_for_each_server(monkeypatch):
    monkeypatch.setattr(core.dns.resolver, "Resolver", FakeResolver)
    servers = [{"name": f"s{i}", "ipv4": f"1.1.1.{i+1}", "ipv6": ""} for i in range(5)]
    seen = []
    DNSBenchmark(servers, ["a.com"], attempts_per_domain=1).run(progress_callback=seen.append)
    assert len(seen) == 5


def test_run_with_no_servers_returns_empty():
    assert DNSBenchmark([], ["a.com"]).run() == []


# ----------------------------------------------------------- listas online
def test_parse_nameserver_lines_validates_ips():
    text = "# comentário\n8.8.8.8\nlixo\n999.1.1.1\n2001:4860:4860::8888\n\n"
    out = core.parse_nameserver_lines(text)
    assert [s["ipv4"] for s in out if s["ipv4"]] == ["8.8.8.8"]
    assert [s["ipv6"] for s in out if s["ipv6"]] == ["2001:4860:4860::8888"]


def test_parse_nameserver_lines_respects_max():
    text = "\n".join(f"1.1.1.{i}" for i in range(1, 50))
    assert len(core.parse_nameserver_lines(text, max_entries=10)) == 10


def test_merge_server_lists_removes_duplicates():
    base = [{"name": "A", "ipv4": "1.1.1.1", "ipv6": ""}]
    extra = [{"name": "dup", "ipv4": "1.1.1.1", "ipv6": ""},
             {"name": "new", "ipv4": "2.2.2.2", "ipv6": ""}]
    merged = core.merge_server_lists(base, extra)
    assert [s["name"] for s in merged] == ["A", "new"]


def test_embedded_list_has_no_duplicate_ips():
    ips = [s["ipv4"] for s in core.EMBEDDED_DNS]
    assert len(ips) == len(set(ips))


# ---------------------------------------------------------------- netsh
PT_OUTPUT = """
Estado Admin  Estado        Tipo        Nome da interface
-------------------------------------------------------------
Ativado       Conetado      Dedicado    Wi-Fi
Desativado    Desconetado   Dedicado    Ethernet 2
Ativado       Conetado      Dedicado    Ligação Local
"""

EN_OUTPUT = """
Admin State    State          Type             Interface Name
-------------------------------------------------------------------------
Enabled        Connected      Dedicated        Ethernet
Disabled       Disconnected   Dedicated        Wi-Fi Direct
"""


def test_parse_netsh_interfaces_portuguese():
    assert core.parse_netsh_interfaces(PT_OUTPUT) == ["Wi-Fi", "Ethernet 2", "Ligação Local"]


def test_parse_netsh_interfaces_english_and_headers_ignored():
    assert core.parse_netsh_interfaces(EN_OUTPUT) == ["Ethernet", "Wi-Fi Direct"]


def test_set_dns_commands_are_single_name_argument():
    cmds = core.build_set_dns_commands("Wi-Fi", "1.1.1.1", "2606:4700:4700::1111")
    assert cmds[0] == ["netsh", "interface", "ipv4", "set", "dnsservers",
                       "name=Wi-Fi", "static", "1.1.1.1", "primary"]
    assert cmds[1][2] == "ipv6"
    assert core.build_set_dns_commands("Ethernet 2", "8.8.8.8", None)[0][5] == "name=Ethernet 2"


def test_revert_commands_use_dhcp():
    cmds = core.build_revert_commands("Wi-Fi")
    assert len(cmds) == 2
    assert all(c[-1] == "source=dhcp" for c in cmds)


def test_apply_dns_rejects_empty_addresses():
    ok, msg = core.apply_dns("Wi-Fi", None, None)
    assert ok is False and "IPv4" in msg


def test_apply_commands_stops_on_first_failure(monkeypatch):
    calls = []

    def fake_run(argv, timeout=15):
        calls.append(argv)
        return False, "acesso negado"

    monkeypatch.setattr(core, "run_command", fake_run)
    ok, msg = core.apply_dns("Wi-Fi", "1.1.1.1", "2606:4700:4700::1111")
    assert not ok and "IPv4" in msg and "acesso negado" in msg
    assert len(calls) == 1


def test_run_command_handles_missing_binary():
    ok, msg = core.run_command(["comando-que-nao-existe-xyz"])
    assert ok is False and msg


# ----------------------------------------------------------------- CSV
def test_export_csv_roundtrip(tmp_path):
    r = make(lat=12.5, jit=1.25, succ=100, name="Cloudflare")
    r.score = r.compute_score()
    r.status = r.classify()
    path = tmp_path / "out.csv"
    core.export_csv([r], str(path))
    with open(path, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.reader(fh, delimiter=";"))
    assert rows[0] == core.CSV_FIELDS
    assert rows[1][0] == "Cloudflare"
    assert rows[1][3] == "12.50"


# ------------------------------------------- medição robusta (v3.1)
def test_latency_uses_median_so_one_spike_does_not_dominate(monkeypatch):
    # Cronómetro falso: 1 aquecimento + 6 medições (ms): 10, 12, 11, 900, 10, 11
    durations_ms = [10, 12, 11, 900, 10, 11]
    readings = [0.0, 0.001]  # aquecimento: início, fim
    for d in durations_ms:
        readings += [0.0, d / 1000.0]
    clock = iter(readings)
    monkeypatch.setattr(core.time, "perf_counter", lambda: next(clock))

    class Ok(FakeResolver):
        def resolve(self, domain, qtype):
            return None

    monkeypatch.setattr(core.dns.resolver, "Resolver", Ok)
    server = {"name": "s", "ipv4": "1.1.1.1", "ipv6": ""}
    r = DNSBenchmark([server], ["a.com", "b.com", "c.com"], attempts_per_domain=2).benchmark_server(server)
    assert r.success_rate == 100.0
    assert r.avg_latency == pytest.approx(11.0)   # mediana; a média seria ~160 ms
    assert r.p95 == pytest.approx(900.0)


def test_dead_server_is_aborted_early(monkeypatch):
    calls = []

    class Dead:
        def __init__(self, configure=False):
            self.nameservers = []
            self.cache = object()
        def resolve(self, domain, qtype):
            calls.append(domain)
            import dns.exception
            raise dns.exception.Timeout()

    monkeypatch.setattr(core.dns.resolver, "Resolver", Dead)
    domains = [f"d{i}.com" for i in range(8)]
    r = DNSBenchmark([{"name": "dead", "ipv4": "10.9.9.9", "ipv6": ""}],
                     domains, attempts_per_domain=3).benchmark_server(
        {"name": "dead", "ipv4": "10.9.9.9", "ipv6": ""})
    assert r.status == "Ruim"
    assert "interrompido" in r.error and "Timeout" in r.error
    # aquecimento (1) + 4 falhas seguidas, em vez de 1 + 24 consultas
    assert len(calls) == 1 + core.ABORT_AFTER_CONSECUTIVE_FAILURES


def test_default_workers_is_low_to_avoid_udp_bursts():
    assert DNSBenchmark([], ["a.com"]).max_workers <= 4


def test_file_logging_records_each_probe(tmp_path, monkeypatch):
    import logging

    class Dead(FakeResolver):
        def resolve(self, domain, qtype):
            import dns.exception
            raise dns.exception.Timeout()

    monkeypatch.setattr(core.dns.resolver, "Resolver", Dead)
    path = core.setup_file_logging(str(tmp_path))
    try:
        DNSBenchmark([{"name": "dead", "ipv4": "10.9.9.9", "ipv6": ""}],
                     ["a.com", "b.com"], attempts_per_domain=1).run()
        for h in logging.getLogger().handlers:
            h.flush()
        text = open(path, encoding="utf-8").read()
        assert "FALHA server=dead" in text
        assert "RESULTADO server=dead" in text
        assert "erro=Timeout" in text
        assert core.environment_summary().startswith("python=")
    finally:
        for h in list(logging.getLogger().handlers):
            if getattr(h, "baseFilename", "") == path:
                logging.getLogger().removeHandler(h)
                h.close()
