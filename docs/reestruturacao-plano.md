# Onix – plano de reestruturação

Estado de partida (03/12/2026): `rpautomation/sefaz/MT.py` com 4.369 linhas, `rpautomation/prefeituras/MT_1.py`
com 3.119 e `aditional_routes/routes.py` com 1.717. Tudo num arquivo só por área, sem testes automatizados,
com ~30 scripts avulsos de teste e execução na raiz.

## Objetivo
Código separado por responsabilidade e testável sem acessar o portal real. Trocar o navegador
(Selenium → Playwright) sem reescrever regras, e consertar uma mudança de página num lugar só.

## Decisão (03/12/2026)
O motor de RPA é a biblioteca **contaudi_rpa** (`C:\Zaya-bot\packages\contaudi_rpa`), compartilhada
com o Zaya-bot. O Onix só tem a "cola" em `OnixWeb/rpa/` (bootstrap, nomes de pasta/arquivo).
Portais protegidos contra automação (SEFAZ-MT) usam Playwright padrão e **param** com
`PortalProtectionError` – sem stealth e sem resolver captcha.

## Estrutura alvo (referência; módulos de portal vivem na contaudi_rpa)
```
onix/                          # pacote novo (o OnixWeb atual continua funcionando até a virada)
  web/                         # Flask: blueprints por área (cadastros, rpas, historico, xml_reforma)
  core/
    modelos.py                 # dataclasses: Pessoa, Competencia, Tarefa, Resultado, Documento
    agendamentos.py            # agenda, fila, retomada (resume), travas de bloqueio
    entrega.py                 # pastas do cliente, nomes de arquivo, envio ao file server
  navegador/
    porta.py                   # interface única: abrir, esperar, clicar, baixar, print, html
    selenium_engine.py         # implementação atual (transição)
    playwright_engine.py       # implementação nova
  portais/
    sefaz_mt/
      sessao.py                # login por certificado, detecção de bloqueio/captcha (para, não contorna)
      paginas.py               # seletores e URLs num lugar só
      nfe.py  cte.py  nfce.py  # um módulo por tipo de documento
    prefeituras/
      primavera_do_leste/ ...
  execucao/
    runner.py                  # substitui _rodar_mes.py e os scripts de lote/watchdog
    cli.py                     # `python -m onix.execucao rodar --agendamento 1 --competencia 2026-11`
tests/
  fixtures/sefaz_mt/*.html     # páginas reais salvas (debug_sefaz), sem dados sensíveis
  test_*.py                    # regras e parsing testados offline
scripts/legado/                # scripts avulsos de hoje, até serem apagados
```

## Regras do trabalho
1. **Incremental, com o sistema funcionando.** Cada etapa entra num branch, com testes passando, e o
   Onix atual continua rodando o dia 1 até a nova versão de cada portal ter paridade comprovada.
2. **Testes antes de mexer.** Para cada função extraída, primeiro um teste do comportamento atual
   usando HTML salvo; depois a mudança.
3. **Sem burlar proteção.** A SEFAZ-MT tem captcha contra acesso automatizado desde 03/12/2026.
   O módulo `sefaz_mt` detecta captcha/bloqueio e **para**. Execução ao vivo da SEFAZ só depois de a
   SEFAZ autorizar ou oferecer canal oficial. O navegador padrão não usa modo "stealth".
4. **Commits pequenos**, com mensagem descrevendo o porquê.

## Etapas
| # | Etapa | Risco |
|---|---|---|
| 1 | ~~Commitar estado atual, limpar .bak, .gitignore~~ (feito em 03/12) | – |
| 2 | ~~Onix ligado à contaudi_rpa, pytest, scripts avulsos em `scripts/legado/`~~ (feito em 03/12) | baixo |
| 3 | ~~Regra de pastas/nomes do Onix (FISCAL PJ/RURAL, nomes do legado) testada~~ (feito em 03/12) | baixo |
| 4 | `navegador/porta` + `selenium_engine` (envolve o que existe hoje) | médio |
| 5 | Prefeitura Primavera do Leste no novo formato (dá para validar ao vivo) | médio |
| 6 | SEFAZ-MT no novo formato, validado só offline (fixtures) | médio |
| 7 | `execucao/runner` substitui `_rodar_mes.py` e scripts de lote | médio |
| 8 | Flask em blueprints; `routes.py` quebrado por área | médio |
| 9 | `playwright_engine` e troca portal a portal | médio |
| 10 | Remover código antigo e `scripts/legado/` | baixo |
