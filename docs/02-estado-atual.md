# Onde estamos (estado atual)

Atualizado em 06/12/2026, versão v13.5. Atualize este arquivo sempre que algo mudar de lugar.

## O que é

O RANNOV CONTROL é uma **central de trabalho**: organiza o fluxo de trabalho, gerencia as IAs do dono,
mostra como está o computador e permite comandar tudo por voz, com uma assistente chamada **Íris** que
roda inteira no PC, sem pagar nuvem. O painel abre no navegador do PC e do celular; instalado no celular,
ele vira uma terceira tela de comando, ao lado dos dois monitores. Jogos são uma área secundária.

**Objetivo principal pendente:** completar a aba MINHAS IAs para dar acesso e gestão a Claude, Gemini,
Codex, Grok e outras. Hoje ela só mostra histórico, uso e custo estimado do Claude e da IA local
(`server/ias.py`).

## Como as peças se ligam

```
Microfone do PC ──► cancelador de eco (AEC3) ──► Vosk ("Íris") ──► Silero VAD + Smart Turn (fim da fala) ──► Whisper (texto)
                                                                                     │
          ┌──────────────────────────────────────────────────────────────────────────┘
          ▼
  Respostas sem IA (agenda, hora, contas, alarmes, utilidades)
          │ não resolveu
          ▼
  Cérebro local qwen3:8b (Ollama) + 63 ferramentas
          │
          ▼
  Voz clonada XTTS-v2 (iris-voz, porta 8766) ──► caixa de som
          │
          └──► Painel / janela da Íris (holograma reage ao estado e ao volume)
```

## Programas que rodam

| Programa | Onde | Porta | Ambiente |
| --- | --- | --- | --- |
| Servidor do painel | `server/main.py` | 8765 (rede de casa) | Python do sistema |
| Voz da Íris (XTTS-v2) | `iris-voz/servidor.py` | 8766 (só o PC) | venv Python 3.12 |
| Janela da Íris | `iris-janela/janela.py` | 8767 (trava de instância) | venv Python 3.12 (uv) |
| Cérebro | Ollama 0.40.19, qwen3:8b | 11434 | — |

Tudo sobe pelo `iniciar.vbs`.

## Partes do painel

**Certificado do RANNOV** (v13.10): autoridade própria em `dados/https/ca.pem`; o celular instala uma vez pela página `/certificado` e o https (8443) abre sem aviso. O mouse abre por http sem aviso.

**Reforço do fone** (v13.9): Equalizer APO instalado; faixa 🎧 REFORÇO DO FONE na aba ÁUDIO (0 a +15 dB, só no "Had fone"). **Copiar e colar celular ↔ PC** (v13.9) na tela de mouse (`server/transferencia.py`, recebidos em `Downloads\Do celular`).

Botão **📱 CELULAR** (v13.7): QR code de convite para entrar sem senha (10 min, uso único), compartilhar link, e o celular como mouse/teclado do PC em `/mouse` (`server/celular.py`, `dashboard/mouse.*`, WebSocket `/ws/mouse`). Endereço atual: `http://192.168.0.10:8765` ou `http://luther.local:8765`. Tela de mouse tem **🎤 MANDAR ÁUDIO** (v13.8): fala no celular → Whisper local → digitado no PC (`POST /api/ditado`); para o microfone abrir, o mouse usa `https://IP:8443/mouse` (certificado próprio em `dados/https/`).

Botão **⚡ MODO LEVE** no topo (v13.6): desliga IA, voz XTTS, escuta e janela 3D para jogar (`server/modo_leve.py`).

INÍCIO, JOGAR, CASA, AGENDA, ROTINA, NOTAS, TELA DO PC, ÁUDIO, TELAS, MINHAS IAs, SISTEMA, AJUSTES, e a Íris
(gaveta, tela cheia e janela própria no monitor secundário).

## O que a Íris sabe fazer (63 ferramentas)

| Grupo | Ferramentas |
| --- | --- |
| Agenda e tarefas | listar, criar, editar, apagar compromissos; concluir tarefa |
| Alarmes e tempo | timers, despertadores, lembrete em X minutos, adiar e dispensar alarme |
| PC | estado do PC, programas e janelas, fechar programa (com confirmação), abrir app ou site, área de transferência, modo das telas |
| Áudio | volume geral e por aplicativo, mudo, mídia, trocar saída de som, tocar música |

No painel (v13.5), a aba ÁUDIO é: **OUVIR EM** (saída padrão), **FALAR POR** (microfone padrão; a Íris segue),
**LIGAÇÕES** (aparelho de comunicação do Windows: onde ouve e por onde fala nas chamadas do WhatsApp/Discord/Teams),
volume geral, **CADA PROGRAMA** (volume, mudo e, como exceção, botões de aparelho; regras em
`config/audio_por_app.json`, aplicadas pelo vigia de `server/audio.py`, que devolve o programa ao padrão se o
aparelho some) e "TODOS OS APARELHOS E ÚLTIMAS TROCAS" (`/api/audio/mapa`). A gaveta TELAS mostra o que passa
em cada monitor e move programas entre telas sem roubar o foco. Não existe microfone por programa (foi retirado
por deixar apps sem microfone). A Íris ainda não tem ferramenta de voz para isso.
| Jogos | listar e abrir jogos (Steam, Epic, GOG, Ubisoft e manuais) |
| Casa | dispositivos e comandos (Tuya na rede local) |
| Tela | mostrar e descrever a tela |
| Arquivos | listar, ler, procurar e salvar, só nas pastas liberadas |
| Memória | lembrar, esquecer, listar e buscar memórias |
| Informação | clima, cotação de moedas, calculadora, cálculo de chapas ACM, briefing da manhã |
| Notas | criar, listar e apagar notas de voz |
| Rotina | modos, rotinas, encerrar conversa, "meus poderes" |
| Inglês | modo professora, anotar palavra |
| Outros | consultar especialista (outra IA configurada) |

## Peças e integrações usadas

| Peça | Para quê | Licença / custo |
| --- | --- | --- |
| Ollama + qwen3:8b | Cérebro | Grátis, local |
| Coqui XTTS-v2 | Voz clonada | Uso pessoal (CPML) |
| faster-whisper (small) | Fala → texto | Grátis, local |
| Vosk pt | Detectar "Íris" | Grátis, local |
| Silero VAD | Detectar voz | Grátis, local |
| Pipecat Smart Turn v3.2 | Fim da fala | Grátis, local |
| pywebrtc-audio (AEC3 do WebRTC) | Cancelar o eco da voz dela no microfone | Grátis, local |
| Three.js | Holograma | Grátis |
| pywebview | Janela própria | Grátis |
| Open-Meteo / AwesomeAPI | Clima e cotação | Grátis, sem chave |
| Tuya (rede local) | Casa | — |
| OpenRGB, MSI Afterburner, pycaw, nvidia-smi | Luzes, FPS, áudio, GPU | Grátis |
| Cliente MCP | Ligar ferramentas externas | — |

## Hardware

RTX 3060 12 GB, 16 GB de RAM, Windows 11. Monitor principal Dell U2713H (jogos); secundário HP 2009 (Íris).
Medido em 03/12 às 23h30, com jogo aberto: GPU em 10.784 de 12.288 MiB; o cérebro ocupa 5,6 GB.

## Regras do projeto

- Só local; nada de créditos de nuvem.
- A janela da Íris só aparece no monitor HP, nunca rouba o foco e nunca atrapalha jogo.
- Senha só quando o PC liga.
- Cópia de segurança em `C:\RannovBackups\` antes de mudanças.
- Testes não tocam som nem abrem janela no monitor principal.
- Serviços nunca são iniciados de dentro de uma sessão do Claude (morrem junto): usar o `iniciar.vbs` ou um processo independente.

## Problemas em aberto

Corrigidos na v13.4 (ver CHANGELOG): eco, agenda, ações inventadas, voz travando. Falta o teste real
do dono com caixa de som, e medir o Smart Turn em português. Etapa 4 (boca pela voz real, pausa no modo jogo, iPhone) está
pausada até a estabilização passar no checklist do dono.
