# Pesquisa: cada programa tocando num aparelho de som diferente (06/12/2026)

Pedido do dono: "Chrome no home theater, Brave no fone" e escolher entre dois microfones a qualquer hora.

## O que o Windows oferece

- **Saída/entrada padrão do PC:** `IPolicyConfig::SetDefaultEndpoint` (interface COM não documentada, a mesma
  do painel de Som). Já usada desde a v5 para a saída; na v13.5 passou a servir também para o microfone
  (fluxo de captura), nos três papéis (console, multimídia, comunicações).
- **Aparelho por programa:** não existe API documentada. O próprio Windows (Configurações > Som > Mixer de
  volume > "Dispositivo de saída" de cada app) usa a classe WinRT interna
  `Windows.Media.Internal.AudioPolicyConfig`, interface `IAudioPolicyConfigFactory`
  (IID `ab3d4648-e242-459f-b02f-541c70306324` do Windows 10 21H2 em diante). Métodos usados:
  `SetPersistedDefaultAudioEndpoint(pid, fluxo, papel, id)` e `GetPersistedDefaultAudioEndpoint` (posições
  25 e 26 da tabela de métodos). O id do aparelho vai no formato
  `\?\SWD#MMDEVAPI#{id do aparelho}#{e6327cad-dcec-4949-ae8a-991e976a79d2}` (saída) ou
  `...#{2eef81be-33fa-4800-9670-1cd474972c3f}` (entrada); id vazio = volta a seguir o padrão.

## Quem já resolveu

- **EarTrumpet** (código aberto, C#): mesma interface, mesmo formato de id; aplica nos papéis multimídia e
  console. Fonte: `EarTrumpet/Interop/MMDeviceAPI/IAudioPolicyConfigFactoryVariantFor21H2.cs` e
  `DataModel/WindowsAudio/Internal/AudioPolicyConfigService.cs` (github.com/File-New-Project/EarTrumpet).
- **SoundSwitch:** confirma a ativação pelo nome da classe WinRT e a variante do Windows 11.
- **PerAppAudio / ScreenSoundSwitch (relatos):** a troca só é aceita para um processo que já tem sessão de
  áudio (senão dá E_INVALIDARG); a escolha vale por programa (.exe), não por janela ou aba; em alguns builds
  do Windows 11 (26200) só passa a valer quando o programa abre um som novo.
- **Alternativa descartada:** NirSoft SoundVolumeCommandLine (`svcl /SetAppDefault`) faz o mesmo, mas seria um
  programa externo a mais; a chamada direta em Python (ctypes) funcionou.

## Como ficou no RANNOV

- Regra por nome do programa em `config/audio_por_app.json`; um vigia a cada 4 s aplica a regra a processos
  novos que começam a tocar (resolve o "só aceita quem já tem som").
- Microfone: troca o padrão do Windows e reinicia o PortAudio da escuta da Íris (ele só relê os aparelhos ao
  reiniciar), esperando ela terminar de falar.
- Testado em 06/12/2026 sem mudança audível (Brave apontado para o aparelho que já era o padrão e liberado).
