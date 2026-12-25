#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
DNS Benchmark v3 — interface gráfica (Windows).

Executa com:  python dns_benchmark.py   (como Administrador para aplicar DNS)
"""

from __future__ import annotations

import logging
import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import Any, List, Optional, Tuple

import dns_core as core
from dns_core import BenchmarkResult, DNSBenchmark, Profile

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("dns_benchmark")

APP_TITLE = "DNS Benchmark"
APP_VERSION = "v3"

# Paleta
BG = "#f3f5f9"
CARD = "#ffffff"
HEADER = "#0f172a"
HEADER_TEXT = "#f8fafc"
MUTED = "#64748b"
ACCENT = "#2563eb"
ACCENT_HOVER = "#1d4ed8"
TEXT = "#0f172a"
WARN = "#b45309"

FONT = ("Segoe UI", 10)
FONT_BOLD = ("Segoe UI", 10, "bold")
FONT_TITLE = ("Segoe UI", 16, "bold")
FONT_SMALL = ("Segoe UI", 9)
FONT_MONO = ("Consolas", 9)

COLUMNS = ("name", "ipv4", "ipv6", "latency", "jitter", "success", "score", "status")
HEADINGS = {
    "name": "Provedor", "ipv4": "IPv4", "ipv6": "IPv6",
    "latency": "Latência (ms)", "jitter": "Jitter (ms)",
    "success": "Sucesso (%)", "score": "Score", "status": "Estado",
}
WIDTHS = {"name": 200, "ipv4": 130, "ipv6": 250, "latency": 105,
          "jitter": 95, "success": 95, "score": 70, "status": 110}


def is_admin() -> bool:
    try:
        import ctypes
        return ctypes.windll.shell32.IsUserAnAdmin() != 0  # type: ignore[attr-defined]
    except Exception:
        return False


def row_values(r: BenchmarkResult) -> Tuple[Any, ...]:
    return (
        r.name,
        r.ipv4 or "-",
        r.ipv6 or "-",
        f"{r.avg_latency:.2f}" if r.avg_latency else "-",
        f"{r.jitter:.2f}" if r.jitter else "-",
        f"{r.success_rate:.1f}%" if r.success_rate else "0%",
        f"{r.score:.0f}" if r.score else "-",
        r.status,
    )


class DNSApp(tk.Tk):
    POLL_MS = 80

    def __init__(self) -> None:
        super().__init__()
        self.title(f"{APP_TITLE} {APP_VERSION} — Testa e escolhe o DNS mais rápido")
        self.geometry("1280x800")
        self.minsize(1040, 660)
        self.configure(bg=BG)

        self.results: List[BenchmarkResult] = []
        self._queue: "queue.Queue[Tuple[str, Any]]" = queue.Queue()
        self._running = False
        self._started_at = 0.0
        self._is_admin = is_admin()

        self.log_path = core.setup_file_logging()
        logger.info("INICIO %s %s", APP_TITLE, APP_VERSION)
        logger.info("AMBIENTE %s admin=%s", core.environment_summary(), self._is_admin)

        self._setup_style()
        self._build_ui()
        self._configure_tags()
        self._load_interfaces()
        self.after(self.POLL_MS, self._poll_queue)
        self._log(f"Registo técnico: {self.log_path}")

        if not self._is_admin:
            self._log("⚠ Sem privilégios de Administrador: testes funcionam, "
                      "mas não será possível aplicar DNS.")

    # ------------------------------------------------------------------ estilo
    def _setup_style(self) -> None:
        style = ttk.Style(self)
        if "clam" in style.theme_names():
            style.theme_use("clam")
        style.configure(".", font=FONT, background=BG, foreground=TEXT)
        style.configure("TFrame", background=BG)
        style.configure("Card.TFrame", background=CARD)
        style.configure("Card.TLabel", background=CARD, foreground=TEXT)
        style.configure("Muted.TLabel", background=BG, foreground=MUTED, font=FONT_SMALL)
        style.configure("CardMuted.TLabel", background=CARD, foreground=MUTED, font=FONT_SMALL)
        style.configure("TLabel", background=BG, foreground=TEXT)
        style.configure("Header.TFrame", background=HEADER)
        style.configure("Header.TLabel", background=HEADER, foreground=HEADER_TEXT, font=FONT_TITLE)
        style.configure("HeaderSub.TLabel", background=HEADER, foreground="#94a3b8", font=FONT_SMALL)
        style.configure("Warn.TLabel", background=BG, foreground=WARN, font=FONT_BOLD)

        style.configure("TButton", padding=(12, 6), background=CARD, foreground=TEXT,
                        bordercolor="#cbd5e1", focusthickness=0)
        style.map("TButton", background=[("active", "#e2e8f0"), ("disabled", "#f1f5f9")],
                  foreground=[("disabled", "#94a3b8")])
        style.configure("Accent.TButton", background=ACCENT, foreground="#ffffff",
                        bordercolor=ACCENT, font=FONT_BOLD)
        style.map("Accent.TButton", background=[("active", ACCENT_HOVER), ("disabled", "#93c5fd")],
                  foreground=[("disabled", "#eff6ff")])

        style.configure("TCombobox", padding=4, fieldbackground=CARD)
        style.configure("TCheckbutton", background=BG, font=FONT)
        style.map("TCheckbutton", background=[("active", BG)])

        style.configure("Treeview", background=CARD, fieldbackground=CARD, rowheight=26,
                        font=FONT, bordercolor="#e2e8f0")
        style.configure("Treeview.Heading", font=FONT_BOLD, background="#e2e8f0",
                        foreground=TEXT, padding=(6, 6))
        style.map("Treeview.Heading", background=[("active", "#cbd5e1")])
        style.map("Treeview", background=[("selected", "#bfdbfe")],
                  foreground=[("selected", TEXT)])

        style.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor="#e2e8f0",
                        bordercolor="#e2e8f0", lightcolor=ACCENT, darkcolor=ACCENT)

    # ---------------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        # Cabeçalho
        header = ttk.Frame(self, style="Header.TFrame", padding=(20, 14))
        header.pack(fill=tk.X)
        ttk.Label(header, text="DNS Benchmark", style="Header.TLabel").pack(side=tk.LEFT)
        ttk.Label(header,
                  text="Mede latência, jitter e fiabilidade — e aplica o melhor DNS com um clique",
                  style="HeaderSub.TLabel").pack(side=tk.LEFT, padx=16, pady=(6, 0))

        # Barra de controlo (cartão)
        bar = ttk.Frame(self, style="Card.TFrame", padding=12)
        bar.pack(fill=tk.X, padx=14, pady=(14, 0))

        ttk.Label(bar, text="Interface", style="Card.TLabel").pack(side=tk.LEFT, padx=(0, 6))
        self.interface_var = tk.StringVar()
        self.interface_combo = ttk.Combobox(bar, textvariable=self.interface_var,
                                            width=20, state="readonly")
        self.interface_combo.pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(bar, text="↻", width=3, command=self._load_interfaces).pack(side=tk.LEFT, padx=(0, 16))

        ttk.Label(bar, text="Perfil", style="Card.TLabel").pack(side=tk.LEFT, padx=(0, 6))
        self.profile_var = tk.StringVar()
        self._profiles = list(core.PROFILES.values())
        self.profile_combo = ttk.Combobox(bar, textvariable=self.profile_var, width=22,
                                          state="readonly",
                                          values=[p.label for p in self._profiles])
        self.profile_combo.current(0)
        self.profile_combo.pack(side=tk.LEFT, padx=(0, 16))
        self.profile_combo.bind("<<ComboboxSelected>>", self._on_profile_change)

        self.online_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text="Incluir lista online (+100)",
                        variable=self.online_var, style="TCheckbutton").pack(side=tk.LEFT, padx=(0, 16))

        self.start_btn = ttk.Button(bar, text="▶  Iniciar teste (F5)", style="Accent.TButton",
                                    command=self._start_benchmark)
        self.start_btn.pack(side=tk.RIGHT, padx=4)

        # Ações (cartão)
        actions = ttk.Frame(self, style="Card.TFrame", padding=(12, 0, 12, 12))
        actions.pack(fill=tk.X, padx=14, pady=(8, 0))
        self.apply_btn = ttk.Button(actions, text="✔ Aplicar selecionado",
                                    command=self._apply_selected, state=tk.DISABLED)
        self.apply_btn.pack(side=tk.LEFT, padx=(0, 6), pady=(10, 0))
        self.best_btn = ttk.Button(actions, text="🏆 Aplicar melhor",
                                   command=self._apply_best, state=tk.DISABLED)
        self.best_btn.pack(side=tk.LEFT, padx=6, pady=(10, 0))
        self.revert_btn = ttk.Button(actions, text="↺ Repor automático (DHCP)",
                                     command=self._revert_dns)
        self.revert_btn.pack(side=tk.LEFT, padx=6, pady=(10, 0))
        self.export_btn = ttk.Button(actions, text="⤓ Exportar CSV",
                                     command=self._export_csv, state=tk.DISABLED)
        self.export_btn.pack(side=tk.LEFT, padx=6, pady=(10, 0))
        ttk.Button(actions, text="📄 Abrir logs", command=self._open_logs).pack(side=tk.LEFT, padx=6, pady=(10, 0))

        self.profile_hint = ttk.Label(actions, text="", style="CardMuted.TLabel")
        self.profile_hint.pack(side=tk.RIGHT, pady=(10, 0))

        # Recomendação (destaque)
        self.reco_var = tk.StringVar(value="Inicia um teste para ver a recomendação.")
        self.reco = tk.Label(self, textvariable=self.reco_var, anchor="w", justify="left",
                             bg="#eff6ff", fg="#1e3a8a", font=FONT, padx=14, pady=10,
                             wraplength=1200)
        self.reco.pack(fill=tk.X, padx=14, pady=(10, 0))

        self.progress = ttk.Progressbar(self, mode="determinate", maximum=100)
        self.progress.pack(fill=tk.X, padx=14, pady=(10, 0))

        # Tabela (cartão)
        table_card = ttk.Frame(self, style="Card.TFrame", padding=8)
        table_card.pack(fill=tk.BOTH, expand=True, padx=14, pady=(10, 0))
        self.tree = ttk.Treeview(table_card, columns=COLUMNS, show="headings", selectmode="browse")
        vsb = ttk.Scrollbar(table_card, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vsb.pack(side=tk.RIGHT, fill=tk.Y)
        for c in COLUMNS:
            self.tree.heading(c, text=HEADINGS[c])
            self.tree.column(c, width=WIDTHS[c], anchor=tk.CENTER,
                             stretch=c in ("name", "ipv6"))
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.tree.bind("<Double-1>", lambda _e: self._apply_selected())
        self.bind("<F5>", lambda _e: self._start_benchmark())

        # Legenda
        legend = ttk.Frame(self, padding=(14, 8, 14, 0))
        legend.pack(fill=tk.X)
        ttk.Label(legend, text="Legenda:", style="Muted.TLabel").pack(side=tk.LEFT, padx=(0, 8))
        for label in ("Excelente", "Muito Bom", "Bom", "Regular", "Ruim"):
            fg, bg = core.STATUS_COLORS[label]
            tk.Label(legend, text=label, bg=bg, fg=fg, padx=8, pady=2,
                     font=("Segoe UI", 8, "bold")).pack(side=tk.LEFT, padx=3)

        # Registo
        log_card = ttk.Frame(self, style="Card.TFrame", padding=8)
        log_card.pack(fill=tk.X, padx=14, pady=(8, 0))
        self.log_area = scrolledtext.ScrolledText(log_card, height=6, state=tk.DISABLED,
                                                  font=FONT_MONO, relief=tk.FLAT,
                                                  background="#0b1220", foreground="#e2e8f0",
                                                  insertbackground="#e2e8f0", padx=8, pady=6)
        self.log_area.pack(fill=tk.X)

        # Barra de estado
        self.status_var = tk.StringVar(value="Pronto")
        status = ttk.Label(self, textvariable=self.status_var, style="Muted.TLabel", padding=(14, 6, 14, 10))
        status.pack(fill=tk.X, side=tk.BOTTOM)

        self._set_buttons(busy=False)

    def _configure_tags(self) -> None:
        for status, (fg, bg) in core.STATUS_COLORS.items():
            self.tree.tag_configure(status, background=bg, foreground=fg)

    # ----------------------------------------------------------------- helpers
    def _log(self, msg: str) -> None:
        self.log_area.configure(state=tk.NORMAL)
        self.log_area.insert(tk.END, f"{time.strftime('%H:%M:%S')}  {msg}\n")
        self.log_area.see(tk.END)
        self.log_area.configure(state=tk.DISABLED)
        logger.info("GUI %s", msg)

    def _open_logs(self) -> None:
        folder = os.path.dirname(self.log_path)
        try:
            if sys.platform == "win32":
                os.startfile(folder)  # type: ignore[attr-defined]
            else:
                messagebox.showinfo("Logs", f"Ficheiro de registo:\n{self.log_path}")
        except OSError as exc:
            messagebox.showerror("Logs", f"Não foi possível abrir a pasta:\n{exc}\n\n{self.log_path}")

    def _set_buttons(self, busy: bool) -> None:
        has_results = bool(self.results)
        has_iface = bool(self.interface_var.get())
        self.start_btn.configure(state=tk.DISABLED if busy else tk.NORMAL)
        self.revert_btn.configure(state=tk.DISABLED if busy or not has_iface else tk.NORMAL)
        self.export_btn.configure(state=tk.NORMAL if has_results and not busy else tk.DISABLED)
        self.best_btn.configure(state=tk.NORMAL if (has_results and not busy and core.best_result(self.results)) else tk.DISABLED)
        self._refresh_apply_selected()

    def _refresh_apply_selected(self) -> None:
        busy = self._running
        has_sel = bool(self.tree.selection())
        self.apply_btn.configure(state=tk.NORMAL if (has_sel and not busy) else tk.DISABLED)

    def _current_profile(self) -> Profile:
        idx = self.profile_combo.current()
        return self._profiles[idx if idx >= 0 else 0]

    def _load_interfaces(self) -> None:
        names, err = core.list_interfaces()
        self.interface_combo["values"] = names
        if names:
            if self.interface_var.get() not in names:
                self.interface_var.set(names[0])
            self._log(f"Interfaces detetadas: {', '.join(names)}")
        else:
            self.interface_var.set("")
            self._log(f"Nenhuma interface disponível. {err}")
        self._set_buttons(busy=self._running)

    def _on_profile_change(self, _event=None) -> None:
        profile = self._current_profile()
        self.profile_hint.configure(text=profile.description)
        if self.results:
            # Recalcula as pontuações sem voltar a testar a rede.
            for r in self.results:
                r.score = r.compute_score(profile)
            core.sort_results(self.results)
            self._rebuild_tree()
            self._update_recommendation()
            self._log(f"Perfil alterado para «{profile.label}». Ranking recalculado.")

    def _rebuild_tree(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for r in self.results:
            tag = r.status if r.status in core.STATUS_COLORS else "Pendente"
            self.tree.insert("", tk.END, values=row_values(r), tags=(tag,))

    def _update_recommendation(self) -> None:
        best = core.best_result(self.results)
        if best:
            self.reco_var.set("🏆 Recomendado:  " + core.describe_result(best, self._current_profile()))
        elif self.results:
            self.reco_var.set("Nenhum servidor atingiu 90% de sucesso. Verifica a ligação à Internet.")
        else:
            self.reco_var.set("Inicia um teste para ver a recomendação.")

    def _selected_result(self) -> Optional[BenchmarkResult]:
        sel = self.tree.selection()
        if not sel:
            return None
        name = self.tree.item(sel[0])["values"][0]
        for r in self.results:
            if r.name == name:
                return r
        return None

    def _require_admin_and_interface(self) -> Optional[str]:
        if not self._is_admin:
            messagebox.showerror("Permissão negada",
                                 "Executa a aplicação como Administrador para alterar o DNS do Windows.")
            return None
        iface = self.interface_var.get()
        if not iface:
            messagebox.showerror("Interface", "Seleciona uma interface de rede.")
            return None
        return iface

    # ------------------------------------------------------------- benchmark
    def _start_benchmark(self) -> None:
        if self._running:
            return
        self._running = True
        self._started_at = time.perf_counter()
        self.results.clear()
        self.tree.delete(*self.tree.get_children())
        self.progress.configure(value=0, mode="determinate")
        self.reco_var.set("A testar servidores…")
        self._set_buttons(busy=True)
        self.status_var.set("A testar…")
        self._log("Início do teste.")

        profile = self._current_profile()
        include_online = self.online_var.get()
        threading.Thread(target=self._worker, args=(include_online, profile),
                         daemon=True).start()

    def _worker(self, include_online: bool, profile: Profile) -> None:
        """Corre em thread separada. Só usa a fila para falar com a GUI."""
        logger.info("TESTE inicio perfil=%s lista_online=%s", profile.key, include_online)
        try:
            servers = list(core.EMBEDDED_DNS)
            if include_online:
                self._queue.put(("log", "A descarregar lista pública online…"))
                extra = core.fetch_online_dns_list(timeout=10, max_entries=100)
                self._queue.put(("log", f"Lista online: {len(extra)} servidores adicionados."))
                servers = core.merge_server_lists(servers, extra)

            self._queue.put(("log", f"A testar {len(servers)} servidores ({profile.label})…"))
            self._queue.put(("total", len(servers)))
            bench = DNSBenchmark(servers, core.TEST_DOMAINS, timeout=2.0,
                                 attempts_per_domain=3, profile=profile)
            results = bench.run(progress_callback=lambda r: self._queue.put(("result", r)))
            logger.info("TESTE fim servidores=%d", len(results))
            self._queue.put(("done", results))
        except Exception as exc:  # pragma: no cover
            logger.exception("Erro no benchmark")
            self._queue.put(("error", str(exc)))

    def _poll_queue(self) -> None:
        try:
            while True:
                kind, payload = self._queue.get_nowait()
                if kind == "log":
                    self._log(payload)
                elif kind == "total":
                    self._total = payload
                    self.progress.configure(maximum=max(1, payload), value=0)
                elif kind == "result":
                    self._on_result(payload)
                elif kind == "done":
                    self._finish(payload)
                elif kind == "error":
                    self._log(f"Erro: {payload}")
                    self._finish([])
        except queue.Empty:
            pass
        self.after(self.POLL_MS, self._poll_queue)

    def _on_result(self, r: BenchmarkResult) -> None:
        self.results.append(r)
        if r.success_rate < 100:
            # Diagnóstico: mostra o motivo das falhas no registo.
            self._log(f"{r.name}: {r.success_rate:.0f}% sucesso — {r.error or 'sem detalhes'}")
        tag = r.status if r.status in core.STATUS_COLORS else "Pendente"
        self.tree.insert("", tk.END, values=row_values(r), tags=(tag,))
        self.progress.configure(value=len(self.results))
        self.status_var.set(f"A testar… {len(self.results)}/{getattr(self, '_total', '?')}")

    def _finish(self, results: List[BenchmarkResult]) -> None:
        self._running = False
        self.results = list(results)
        core.sort_results(self.results)
        self._rebuild_tree()
        elapsed = time.perf_counter() - self._started_at
        self.progress.configure(value=self.progress["maximum"])
        self._update_recommendation()
        if self.results:
            best = core.best_result(self.results)
            summary = f"Concluído em {elapsed:.1f} s — {len(self.results)} servidores testados."
            self._log(summary + (f" Melhor: {best.name} (score {best.score:.0f})." if best else ""))
            self.status_var.set(summary)
        else:
            self._log("Teste terminado sem resultados.")
            self.status_var.set("Sem resultados")
        self._set_buttons(busy=False)

    # ----------------------------------------------------------------- ações
    def _on_tree_select(self, _event=None) -> None:
        self._refresh_apply_selected()

    def _apply_selected(self) -> None:
        if self._running:
            return
        r = self._selected_result()
        if r is None:
            messagebox.showinfo("Seleção", "Seleciona um servidor na tabela.")
            return
        iface = self._require_admin_and_interface()
        if not iface:
            return
        ipv4 = r.ipv4 or None
        ipv6 = r.ipv6 or None
        if not ipv4 and not ipv6:
            messagebox.showerror("DNS", "Este servidor não tem IPv4 nem IPv6 utilizável.")
            return
        if not messagebox.askyesno(
            "Confirmar",
            f"Aplicar o DNS de «{r.name}» na interface «{iface}»?\n\n"
            f"IPv4: {ipv4 or '(nenhum)'}\nIPv6: {ipv6 or '(nenhum)'}",
        ):
            return
        self._do_apply(iface, r.name, ipv4, ipv6)

    def _apply_best(self) -> None:
        if self._running:
            return
        best = core.best_result(self.results)
        if best is None:
            messagebox.showwarning("Sem servidor qualificado",
                                   "Nenhum servidor atingiu ≥ 90% de sucesso. Corre um teste primeiro.")
            return
        iface = self._require_admin_and_interface()
        if not iface:
            return
        if not messagebox.askyesno(
            "Aplicar melhor DNS",
            f"🏆 {core.describe_result(best, self._current_profile())}\n\n"
            f"IPv4: {best.ipv4 or '(nenhum)'}\nIPv6: {best.ipv6 or '(nenhum)'}\n\n"
            f"Aplicar na interface «{iface}»?",
        ):
            return
        self._do_apply(iface, best.name, best.ipv4 or None, best.ipv6 or None)

    def _do_apply(self, iface: str, name: str, ipv4: Optional[str], ipv6: Optional[str]) -> None:
        ok, msg = core.apply_dns(iface, ipv4, ipv6)
        if ok:
            self._log(f"DNS de «{name}» aplicado em «{iface}». {msg}")
            messagebox.showinfo("Sucesso", f"DNS de «{name}» aplicado em «{iface}».\n{msg}")
        else:
            self._log(f"Falha ao aplicar «{name}»: {msg}")
            messagebox.showerror("Erro", f"Falha ao aplicar o DNS:\n{msg}")

    def _revert_dns(self) -> None:
        iface = self._require_admin_and_interface()
        if not iface:
            return
        if not messagebox.askyesno("Repor automático",
                                   f"Repor os DNS automáticos (DHCP) na interface «{iface}»?"):
            return
        ok, msg = core.revert_dns(iface)
        if ok:
            self._log(f"DNS de «{iface}» reposto para automático. {msg}")
            messagebox.showinfo("Sucesso", f"DNS de «{iface}» reposto para automático.")
        else:
            self._log(f"Falha ao repor DNS: {msg}")
            messagebox.showerror("Erro", f"Falha ao repor o DNS:\n{msg}")

    def _export_csv(self) -> None:
        if not self.results:
            return
        path = filedialog.asksaveasfilename(
            title="Exportar resultados", defaultextension=".csv",
            filetypes=[("CSV", "*.csv")], initialfile="dns_benchmark.csv")
        if not path:
            return
        try:
            core.export_csv(self.results, path)
        except OSError as exc:
            messagebox.showerror("Erro", f"Não foi possível guardar o ficheiro:\n{exc}")
            return
        self._log(f"Resultados exportados para {path}")


def main() -> None:
    if sys.platform != "win32":
        logger.warning("Esta aplicação foi pensada para Windows: "
                       "a aplicação de DNS via netsh só funciona nesse sistema.")
    app = DNSApp()
    app.mainloop()


if __name__ == "__main__":
    main()
