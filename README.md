# DNS Benchmark v3

Ferramenta para Windows que testa vários servidores DNS (IPv4 e IPv6), mostra
latência, jitter e taxa de sucesso, e aplica o DNS escolhido na tua ligação.

## Novidades da v3

- **Perfis de pontuação**: o "melhor" DNS depende do que precisas.
  - *Equilibrado* — uso geral.
  - *Gaming / Chamadas* — penaliza fortemente o jitter.
  - *Estabilidade* — prioriza nunca falhar.
  Trocar de perfil recalcula o ranking sem voltar a testar a rede.
- **Recomendação explicada**: o programa diz porque escolheu um servidor.
- **Repor automático (DHCP)**: volta aos DNS do router/ISP com um clique.
- **Exportar CSV** (separador `;`, compatível com o Excel em português).
- Correções: cache do resolver desligada (medições fiáveis), interface gráfica
  atualizada só na thread principal, parsing do `netsh` compatível com
  Windows em português (PT-PT), validação de IPs com `ipaddress`.

## Estrutura

| Ficheiro | Função |
|---|---|
| `dns_core.py` | Lógica: benchmark, pontuação, perfis, netsh, CSV (sem GUI) |
| `dns_benchmark.py` | Interface gráfica (Tkinter) |
| `tests/test_dns_core.py` | Testes unitários da lógica |

> Nota: o antigo `dns.py` foi renomeado. Um ficheiro com o nome `dns.py`
> faz sombra à biblioteca `dnspython` e impede o programa de arrancar.

## Instalação e execução

```bash
pip install -r requirements.txt
python dns_benchmark.py
```

Para **aplicar** DNS no Windows, executa como Administrador.

## Testes

```bash
pip install pytest
python -m pytest -q
```
