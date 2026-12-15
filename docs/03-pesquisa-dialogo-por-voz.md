# Pesquisa: por que o diálogo por voz com a Íris falha, e quem já resolveu isso

Pesquisa feita em 03/12/2026, antes de qualquer correção. **Atualização 04/12:** itens 1, 2 (agenda), 3 e 4 da
ordem sugerida foram aplicados na v13.4 (ver CHANGELOG); falta medir o Smart Turn em português.
Objetivo: saber onde estamos errando, onde outras pessoas erraram igual e conseguiram superar, e o que
ninguém resolveu ainda (aí a gente cria).

> **Correção do primeiro relatório.** O relatório anterior, publicado como documento, recomendava três
> coisas que a Íris **já tem**: o detector de fim de turno Smart Turn v3.2 (desde a v9), o detector de voz
> Silero VAD (desde a v9) e a economia de VRAM do Ollama (`OLLAMA_FLASH_ATTENTION=1` e
> `OLLAMA_KV_CACHE_TYPE=q8_0`, desde a v12.5). Esta pesquisa conferiu o código antes de comparar.

---

## Resumo em uma tabela

| Área | Como a Íris faz hoje | Onde estamos atrás | Quem já superou | Situação |
| --- | --- | --- | --- | --- |
| Eco / interrupção | Guarda de eco por **proporção de volume** (mic ÷ caixa) | Não subtrai o som da caixa: só compara volume | Cancelamento de eco com o áudio que toca como referência | **Maior problema. Solução conhecida.** |
| Fim de turno | Silero VAD + Smart Turn v3.2 + 1,2 s de silêncio (até 3 s se a frase parecer incompleta) | O Smart Turn erra muito em português (estudo abaixo) | Ajustar pelo silêncio e testar com gravações nossas | Parcialmente conhecida |
| Transcrição | Whisper small (GPU), filtros de alucinação, lista de frases fantasmas | Modelo pequeno; nenhum problema grave achado | Mesmas técnicas que já usamos | **Já estamos no padrão** |
| Palavra "Íris" | Vosk acha o nome, Whisper confirma (2 etapas) | Vosk é genérico; não foi treinado no nome | Verificador próprio treinado com áudio da casa | Conhecida, mas trabalhosa |
| Cérebro (ações) | Regras sem IA primeiro (respostas_rapidas, agenda_voz); depois qwen3:8b; trava contra "marquei" falso | Temperatura 0,55 nas decisões; não devolve erro estruturado ao modelo | Roteador primeiro, temperatura baixa nas ferramentas, erro estruturado | **Solução conhecida e medida** |
| Agenda | agenda_voz determinística | Bug: "agenda" substantivo lido como verbo | — | Erro nosso, simples |
| Voz (XTTS) | Streaming, frases cortadas por nós, corte do "rabicho", teto de tokens | Primeiro som ~1 s | DeepSpeed acelera (difícil no Windows) | Bom o suficiente por ora |
| VRAM com jogo | Modo jogo libera cérebro e voz; KV q8_0; num_ctx 6144 | Placa em ~10,8 GB de 12 GB com jogo aberto | `keep_alive 0` / `ollama stop` ao detectar jogo | **Já estamos no padrão** |

---

## 1. Eco e auto-interrupção (o problema principal)

### O que aconteceu aqui
No teste das 23h18 de 03/12, enquanto ela dizia "51% de chance de chuva", o microfone transcreveu
"E um." e "Aqui, cinco." como se fosse você falando por cima. Ela se interrompeu duas vezes.

### Como a Íris faz hoje
`server/voz_fluida.py`, função `_quer_interromper`: mede o volume do microfone nos últimos ~200 ms,
divide pelo volume do que a caixa tocou no mesmo tempo e aprende qual é a proporção "normal" do eco
(`eco_k`). Só interrompe se houver voz (VAD ≥ 0,7) e o microfone ficar 2,2 vezes acima do eco esperado,
em 5 de 7 quadros. O próprio código diz: "Guarda de eco simples (sem cancelador de eco)".

### Onde erramos
Volume não separa a voz dela da sua. Numa sala, o eco muda de força a cada palavra (reverberação,
posição da caixa), então em algum momento o eco passa do limite e vira "interrupção". Quem usa só volume
relata exatamente o nosso sintoma.

### Quem passou por isso e como superou
- **Microsoft Foundry voice agent** ([repo](https://github.com/beyondelastic/foundry-voice-agent)): manda
  o microfone num canal e tudo o que a caixa toca no outro, e o serviço **subtrai a referência** do
  microfone. É a implementação de referência mais clara encontrada. O mesmo repo avisa que o cancelamento
  do próprio navegador não cobre áudio tocado por fora dele.
- **decafclaw** ([issue #1709](https://github.com/lmorchard/decafclaw/issues/1709)) e **Epic-Jarvis**
  ([PR #696](https://github.com/darknight11ish/Epic-Jarvis/pull/696)): o mesmo problema ("a voz dela
  dispara interrupção falsa"); a saída planejada é AEC com referência.
- **box3-assistant** ([issue #22](https://github.com/dflaten/box3-assistant/issues/22)): diagnóstico igual
  ao nosso, "não há referência de eco, então qualquer reconhecedor ouve a própria voz"; correção: entregar
  o áudio tocado ao cancelador.
- **frockbot** ([PR #593](https://github.com/timoconnellaus/frockbot/pull/593)): sem AEC eficaz,
  **desligaram** a interrupção por voz no computador. É a saída mais segura enquanto não há AEC.
- **customer-assistant** ([PR #29](https://github.com/fatiiiiima/customer-assistant/pull/29)): exige
  **0,3 s de fala real** antes de interromper, para tosse, estalo e eco baixo não cortarem a fala.
- **Conduit** ([PR #1194](https://github.com/cogwheel0/conduit/pull/1194)): usa o microfone "de chamada"
  (com AEC do sistema) **e** um filtro de transcrição: só conta como interrupção se o texto fizer sentido.
- Fóruns da OpenAI ([eco no viva-voz](https://community.openai.com/t/realtime-api-echo-issue-when-on-speaker-phone/1370092),
  [responde a si mesma](https://community.openai.com/t/realtime-api-starts-to-answer-itself-with-mic-speaker-setup/977801)):
  as soluções que funcionaram foram ligar o cancelador de eco do sistema, abaixar a própria voz enquanto
  escuta, ou fone de ouvido.

### Armadilhas que outros já documentaram (para não repetirmos)
- **Atraso errado = AEC não cancela.** O cancelador precisa saber quanto tempo leva entre o som ir para a
  caixa e voltar pelo microfone. Com o atraso errado ou variando, ele cancela por 2–3 s e depois para
  ([discuss-webrtc](https://groups.google.com/g/discuss-webrtc/c/yVSqozMsUtY),
  [como usar o AEC do WebRTC](https://groups.google.com/g/discuss-webrtc/c/p-5HLfE-KL8)).
  No [pywebrtc-audio](https://github.com/strands-labs/pywebrtc-audio) isso é o `stream_delay_ms`; o valor 0
  deixa o estimador interno achar sozinho, e um valor medido acelera.
- **Eco longo de sala:** aumentar `num_filters` (ex.: 16) cobre eco de 600–950 ms.
- **Blocos de 10 ms:** o motor do WebRTC só aceita áudio em pedaços de 10 ms
  ([audio_processing.h](https://webrtc.googlesource.com/src/+/adf823269b536b5f5c4f19bb67bcf23dd294b801/webrtc/modules/audio_processing/include/audio_processing.h)).
  Nossos quadros são de 32 ms (512 amostras a 16 kHz): precisam ser reagrupados.
- **Teste isolado:** desligar redução de ruído e ganho automático ao calibrar o AEC, senão o eco que sobra
  muda de cara.
- **Falha silenciosa:** se a referência parar de chegar, o AEC deixa o eco passar sem avisar. Registrar no log.
- **AEC do Windows** ([Voice Capture DSP](https://learn.microsoft.com/en-us/windows/win32/medfound/voicecapturedmo)):
  existe, mas não há exemplo em Python e não funciona com saída USB/Bluetooth
  ([APIs de áudio do Windows 11](https://learn.microsoft.com/en-gb/windows-hardware/drivers/audio/windows-11-apis-for-audio-processing-objects)).

### Vantagem que nós temos
Todo áudio da Íris já passa pelo nosso código: `notificacao_pc.py` guarda em `_tocando` o PCM exato que
está saindo na caixa. A referência já existe; falta subtraí-la de verdade em vez de comparar volume.

### Conclusão da área
Caminho comprovado por outros: **AEC com referência (pywebrtc-audio) + exigir ~0,3 s de fala real +
conferir se o texto ouvido faz sentido antes de parar a fala dela.** Enquanto não houver AEC, a opção
`interromper_falando` pode ficar desligada (como fez o frockbot), e o teste do fone de ouvido confirma o
diagnóstico.

---

## 2. Fim de turno (quando ela decide que você terminou)

### Como a Íris faz hoje
Silero VAD a cada 32 ms; depois de 1,2 s de silêncio, o Smart Turn v3.2 avalia se você terminou; se a
frase parece incompleta ("…e", "…que"), espera até 3 s (`server/voz.py`, `silencio_fim_ms` e
`silencio_max_ms`).

### Achado novo
Um estudo com 77 minutos de fala real em português ([turn-taking-study](https://huggingface.co/marcosremar2/turn-taking-study/blob/main/README.md))
mediu o Smart Turn v3.1: **acerta 84,9% dos fins de fala, mas dá alarme falso em 54,9% das pausas no
meio da frase**. O Silero sozinho ficou em ~95% de acerto e ~5% de alarme falso. O próprio estudo tem
números que se contradizem e testou a v3.1, não a v3.2 que usamos. Também a RealtimeVoiceChat avisa que o
detector de turno dela foi treinado só em inglês.

### Onde podemos estar errando
Se você sente que ela "corta" você no meio, a causa provável é o Smart Turn dizendo "terminou" numa pausa
de pensamento. Ninguém publicou ainda uma medida da v3.2 em português.

### Conclusão da área
Lacuna real: **ninguém mediu a v3.2 em português**. Dá para criarmos: gravar frases nossas com pausas
(sem tocar som, só microfone) e medir antes de mexer no valor.

---

## 3. Transcrição (Whisper)

Já seguimos as técnicas que a comunidade recomenda
([discussão #679](https://github.com/openai/whisper/discussions/679),
[#1606](https://github.com/openai/whisper/discussions/1606),
[debora-whisper #69](https://github.com/alexandre-machado/debora-whisper/issues/69)):
`condition_on_previous_text=False`, descarte por `no_speech_prob` e `avg_logprob`, descarte de repetições
e lista de frases fantasmas em português ("legendas pela comunidade", "legenda Adriana", "obrigado por
assistir"). O VAD do próprio Whisper está desligado porque o nosso Silero já recorta a fala antes.

O que faltaria: medir se o `large-v3-turbo` int8 (~1,5 GB) erra menos em português que o `small`
([modelo](https://huggingface.co/deepdml/faster-whisper-large-v3-turbo-ct2),
[ranking pt](https://models.handy.computer/languages/pt)). Só vale depois do AEC, porque ele inventa mais em
áudio curto e ruidoso.

---

## 4. Palavra de ativação "Íris"

Hoje: Vosk procura "iris/ires/eris" e o Whisper confirma. É o mesmo princípio de "segunda etapa" que o
openWakeWord recomenda ([verificador próprio](https://github.com/dscripka/openWakeWord/blob/main/docs/custom_verifier_models.md)).
O que os outros fazem a mais: treinar o verificador com **áudio da própria casa e com os falsos disparos
já registrados** — o nosso `logs/acoes.log` já guarda cada "voz_ativacao_descartada", que é exatamente esse
material. Alternativa pronta: [livekit-wakeword](https://github.com/livekit/livekit-wakeword) (números
do próprio projeto, não verificados). Para português há um [estudo](https://pequi-mecanico-home.github.io/pdf/paper_wakeword.pdf).

---

## 5. Cérebro local: ações inventadas e respostas ruins

### Como a Íris faz hoje
Primeiro regras sem IA (`respostas_rapidas.py`, `agenda_voz.py`, `utilidades.py`, calculadora); depois o
qwen3:8b com ferramentas, `think:false`, **temperatura 0,55**; se ela diz "marquei" sem usar ferramenta,
tenta de novo e depois admite que não conseguiu (`_AFIRMA_ACAO` em `cerebro_local.py`). Ollama 0.40.19.

### Quem superou
- **Roteador primeiro:** a comunidade do Home Assistant chegou ao mesmo desenho que o nosso: regras
  determinísticas antes, modelo depois
  ([experimento com roteador pequeno](https://community.home-assistant.io/t/experiment-using-a-tiny-local-llm-as-a-home-assistant-command-router-without-intents/995434),
  [roteador em camadas](https://github.com/steverhysjenks/HA-multilayered-LLM-Voice-Assistant-intent-local-cloud-)).
  Mas há relatos de a camada de regras falhar calada e o modelo inventar
  ([fórum](https://community.home-assistant.io/t/conversation-agent-ignoring-prefer-handling-locally/1007403)) —
  foi o que aconteceu com a nossa agenda.
- **Erro estruturado zera ferramenta inventada:** um estudo sobre ferramentas inventadas
  ([Lacuna](https://lacuna.tiptreesystems.com/work/who-hallucinates-tools-how-often-and-what-fixes-it/wrk_7f6647024df1cf92f42aca52132602ba))
  mediu o Qwen3 inventando chamadas em até 10,4% dos casos, 70% delas de ações que mudam algo. **Devolver
  ao modelo uma mensagem de erro estruturada levou isso a zero no Qwen3-8B.** A nossa trava de "marquei"
  é parecida, mas manda um aviso em texto livre.
- **Saída com esquema e temperatura baixa:** o Ollama aceita um esquema JSON em `format`, que força
  nomes e valores válidos ([docs](https://docs.ollama.com/capabilities/structured-outputs)); para decidir
  ações, a recomendação é temperatura 0. Nós usamos 0,55 para tudo.
- **Versão do Ollama:** houve versões que fizeram o Qwen3 inventar chamadas
  ([ollama#11135](https://github.com/ollama/ollama/issues/11135)); outros problemas conhecidos:
  [#10976](https://github.com/ollama/ollama/issues/10976), [#19524](https://github.com/ollama/ollama/issues/19524).

### Conclusão da área
Caminho comprovado: **temperatura baixa quando há ferramenta em jogo, erro estruturado quando ela afirma
ação sem ferramenta, e um teste automático para cada frase que já falhou** (como fizemos com a agenda).

---

## 6. Agenda (erro nosso)

- "O que tem na **agenda** para a semana que vem?" foi lido como pedido para marcar, porque "agenda" está
  na lista de verbos (`_CRIAR_V` em `agenda_voz.py`). A pergunta caiu no modelo, que respondeu "a agenda
  está vazia" sem consultar.
- "Tenho evento dia 11" virou o compromisso "Evento dia 11".
- Correção: "agenda" só é verbo quando não vem depois de "na/a/da/minha"; incluir as frases que falharam
  no `testes/teste_agenda_voz.py`.

---

## 7. Voz (XTTS-v2)

Já aplicamos o que a comunidade sugere para o fim de frase estranho (pontuação, frases curtas,
velocidade 1,0) e criamos o corte do "rabicho", que ninguém documentou
([discussão #4146](https://github-users.yhajoa.workers.dev/coqui-ai/TTS/discussions/4146),
[HF 24](https://huggingface.co:443/coqui/XTTS-v2/discussions/24),
[TTS Arena #50](https://huggingface.co/spaces/TTS-AGI/TTS-Arena/discussions/50)).
O que existe a mais: DeepSpeed (`use_deepspeed=True`) acelera a geração
([docs Coqui](https://coqui-tts.readthedocs.io/en/latest/_sources/models/xtts.md.txt)), mas é difícil de
instalar no Windows. A Baseten mede ~200 ms até o primeiro som numa GPU de servidor
([guia](https://www.baseten.co/blog/streaming-real-time-text-to-speech-with-xtts-v2/)); nós medimos ~1 s
na 3060. Alternativas: Kokoro (rápido, sem clonagem) como voz reserva no lugar da voz do Windows;
Chatterbox multilíngue (clona, mais VRAM, qualidade em português não medida)
([comparação](https://localaimaster.com/blog/best-local-tts-models), [Chatterbox](https://theaibench.ai/models/chatterbox/)).

---

## 8. VRAM e jogos

Placa medida em 03/12 às 23h30: **10.784 MiB de 12.288 MiB** com Hollow Knight aberto; qwen3:8b ocupando
5,6 GB, contexto 6144. Já seguimos o padrão: flash attention, cache q8_0, modo jogo que libera cérebro e voz.
A comunidade faz igual: `keep_alive 0` ou `ollama stop` ao abrir jogo
([keep_alive](https://llmhardware.io/guides/ollama-keep-alive),
[recarregamento](https://runaihome.com/blog/ollama-model-keeps-reloading-vram-fix-2026/)).
Lacuna: **ninguém publicou detecção automática de jogo** para liberar a placa; nós temos `jogo_atual.py`
e o modo jogo, então isso é algo que nós criamos.

---

## O que ninguém resolveu (nós criamos)

1. Medir o Smart Turn v3.2 em português, com as nossas pausas.
2. Liberar a GPU automaticamente quando um jogo abre (já temos as peças).
3. Corte do "rabicho" do XTTS no fim da frase (já criado na v13.3).

## Ordem sugerida para agir (quando você autorizar)

1. Agenda: corrigir "agenda" substantivo × verbo e o título; teste automático.
2. Interrupção: até ter AEC, exigir fala real de ~0,3 s **e** texto que faça sentido; testar com fone.
3. AEC com referência (pywebrtc-audio), com as armadilhas acima.
4. Cérebro: temperatura baixa nas ferramentas + erro estruturado.
5. Medir o Smart Turn em português antes de mexer.
