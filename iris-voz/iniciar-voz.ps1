# Liga o servidor da VOZ da Íris (XTTS-v2 na placa de vídeo, só em 127.0.0.1:8766).
# Na primeira vez baixa o modelo XTTS-v2 (~1,9 GB). Licença: Coqui Public Model License (uso pessoal, não comercial).
# Rodar este script = você concorda com essa licença.
Set-Location C:\RannovControl\iris-voz
$env:COQUI_TOS_AGREED = "1"
& .\.venv\Scripts\python.exe servidor.py *> C:\RannovControl\logs\voz-iris.log
