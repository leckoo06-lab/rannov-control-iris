# História do RANNOV CONTROL

Como o projeto foi construído, versão por versão. As datas exatas das versões antigas não foram
registradas na época: as versões até a v12 foram reconstruídas pelos comentários do próprio código
(cada arquivo diz em que versão nasceu). Os arquivos mais antigos da pasta são de 22/11/2026, e a
cópia de segurança mais antiga (v12.2) é de 23/11/2026. A partir de 03/12/2026 tudo tem data.

## Linha do tempo

| Versão | O que entrou | Arquivos principais |
| --- | --- | --- |
| v5 | **Modo Jogar**: saber qual jogo está aberto; atalhos e jogos da Steam | `jogo_atual.py`, `atalhos.py` |
| v6 | Leitura real das ventoinhas (nunca inventa RPM), luzes RGB pelo OpenRGB, não abrir jogo que já está aberto | `ventoinhas.py`, `openrgb.py`, `em_execucao.py` |
| v7 | **Agenda** com lembretes, casa inteligente, ver a tela do PC no celular, fluxo único da assistente, ferramentas da IA | `agenda.py`, `alarmes.py`, `casa.py`, `tela.py`, `assistente.py`, `luther_ferramentas.py` |
| v8 | Estado compartilhado entre os painéis do celular e do PC; escuta "Ei, Luther" com Vosk | `eventos.py`, `voz.py` |
| v9 | **Escuta fluida** tipo "modo voz" do ChatGPT: Silero VAD, Smart Turn, Whisper no PC, resposta em fluxo, interromper falando | `voz_fluida.py`, `turno_fala.py`, `stt_whisper.py`, `notificacao_pc.py` |
| v10 | Assistente com IA (na época, Claude pela nuvem) e **memória** | `ia.py`, `memoria.py`, `main.py` |
| v11 | Alarme resolvido por voz sem IA ("para", "soneca"), confirmação falada para ações perigosas | `confirmacao_voz.py`, `alarmes.py` |
| v12 | **Cérebro local** (Ollama), cuidador 24h e briefing da manhã, calculadora, clima e cotação, arquivos liberados, despertadores e timers, notas de voz, verificação de quem está falando, perfil do dono, cliente MCP, integrações, aba ROTINA | `cerebro_local.py`, `cuidador.py`, `calculadora.py`, `clima.py`, `arquivos.py`, `despertador.py`, `notas.py`, `locutor.py`, `perfil.py`, `mcp_cliente.py`, `integracoes.py`, `modos.py` |
| v12.1 | Diagnóstico de falhas; a assistente sabe o que consegue fazer ("meus poderes") | `diagnostico.py`, `poderes.py` |
| v12.2 (23/11) | MINHAS IAs, casa Tuya na rede local, navegar pastas, música estilo Alexa | `ias.py`, `api_v122.py`, `musica.py` |
| v12.3 | Separação entre comando e conversa | `comando.py` |
| v12.4 | **Professora de inglês**, utilidades sem IA, respostas rápidas sem IA | `ingles.py`, `utilidades.py`, `respostas_rapidas.py` |

## 03/12/2026: o dia em que nasceu a Íris

Neste dia o projeto mudou de cara. Cópias de segurança feitas antes de cada passo estão em
`C:\RannovBackups\`.

1. **11h20 — Cérebro só local.** Decisão: nada de créditos de nuvem. O cérebro passa a ser o qwen3:8b no
   Ollama, na RTX 3060. O qwen2.5:7b foi descartado porque escrevia as ferramentas como texto e a voz lia em voz alta.
2. **11h54 — Luther vira Íris.** O nome "Luther" confundia o Vosk com "luta". Novo nome, chamada só pelo
   nome, personalidade calorosa, modo professora de inglês.
3. **v12.5 — Voz clonada.** XTTS-v2 local uma voz real usada com autorização, num programa
   separado (`iris-voz`). Voz reserva feminina (SAPI Maria), nunca masculina. Filtro de "cacoetes".
4. **v12.6 — Voz sempre pronta.** A voz fica carregada e fala em fluxo (~2 s até o primeiro som); o
   cérebro ficou ~1 s mais rápido ao separar a parte fixa das instruções.
5. **14h10 — v13, holograma.** Entidade holográfica em Three.js no painel. Primeiro uma cabeça 3D, que o
   dono rejeitou.
6. **v13.1 — Só olhos e boca.** Olhos desenhados por shader, boca em forma de onda, cabelo de energia,
   modo tela cheia.
7. **22h12 — v13.2, janela própria.** A Íris aparece numa janela por cima de tudo, **só no monitor HP**,
   sem roubar o foco do jogo. Lição: o primeiro teste abriu no monitor Dell e atrapalhou um jogo; virou regra.
   Correções de voz: ela caía na voz do Windows em respostas longas e travava ao ser interrompida.
8. **22h42 — v13.3, estabilização.** Login que sobrevive ao reinício do servidor (senha só quando o PC
   liga), agenda por voz sem IA, trava contra "marquei" falso, corte do "rabicho" no fim das frases,
   janela que sai sozinha da tela.
9. **23h20 — Teste real e pesquisa.** Ela ainda se interrompe com o próprio eco e errou uma pergunta de
   agenda. Foi feita a pesquisa em `03-pesquisa-dialogo-por-voz.md` antes de qualquer nova correção.

## 04/12/2026: v13.4, as correções vindas da pesquisa

Pouco depois da meia-noite: cancelador de eco de verdade (o mesmo das videochamadas), interrupção que
confere se foi você antes de parar, a voz que não trava mais quando quem ouve cai, agenda que entende
"o que tem na agenda", e cérebro com temperatura baixa e aviso estruturado para não inventar ações.
Também foi descoberto que serviços iniciados de dentro de uma sessão do Claude morrem junto com ela.

## 06/12/2026: v13.5, cada programa no seu aparelho de som

A aba ÁUDIO passou a escolher onde cada programa toca (ex.: Chrome no home theater, Brave no fone), com a
regra salva e reaplicada sozinha quando o programa volta a tocar, e ganhou a faixa MICROFONE para alternar
entre o microfone principal e o do headset; a Íris passa a escutar o microfone escolhido na hora.
Na mesma tarde a gaveta TELAS virou um cartão por monitor (o que passa em cada tela, som e microfone de cada
programa, mover de tela sem roubar o foco), com detecção automática quando um aparelho é ligado ou desligado.

## Lições aprendidas

- Testar sem tocar som e sem abrir janela no monitor principal.
- Fazer cópia de segurança antes de mexer.
- Regras sem IA para o que é previsível (agenda, hora, contas); IA só para conversa.
- Conferir o que já existe no código antes de recomendar algo "novo".
- Serviços do RANNOV sobem sozinhos (iniciar.vbs), nunca presos a uma sessão de ferramenta.
